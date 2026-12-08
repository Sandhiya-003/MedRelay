from datetime import date
import hashlib
import json

from core.models import AIExplanationRecord
from core.services.ai.context_builder import (
    build_daily_summary_context,
    build_procurement_context,
    build_redistribution_context,
    build_stockout_context,
)
from core.services.ai.prompt_templates import build_explanation_prompts
from core.services.ai.provider import AIConfig, call_llm_provider
from core.services.ai.recommendation_analyser import analyze_procurement_tradeoffs


def _hash_context(context: dict) -> str:
    serialized = json.dumps(context, sort_keys=True, default=str, ensure_ascii=True)
    return hashlib.sha256(serialized.encode('utf-8')).hexdigest()


def _fallback_stockout(ctx: dict) -> dict:
    pos = ctx['confirmed_incoming_pos']
    po_note = (
        f"Next confirmed PO {pos[0]['purchase_order_id']} ({pos[0]['outstanding_qty']:,} units) "
        f"expected {pos[0]['expected_delivery_date']}."
        if pos
        else 'No confirmed incoming POs within the 30-day window.'
    )
    red_note = (
        f"{len(ctx['redistribution_proposals'])} redistribution proposal(s) exist for this pair."
        if ctx['redistribution_proposals']
        else 'No active redistribution proposals currently cover this shortage.'
    )
    return {
        'summary': (
            f"{ctx['facility_name']} ({ctx['facility_id']}) is at {ctx['risk_level']} stockout risk for "
            f"{ctx['medicine_name']} ({ctx['medicine_id']}) with {ctx['available_usable_stock']:,} usable units."
        ),
        'key_evidence': [
            f"Usable stock: {ctx['available_usable_stock']:,} units (reserved: {ctx['reserved_stock']:,}, safety: {ctx['safety_stock']:,}).",
            f"Predicted demand: {ctx['avg_predicted_daily_demand']} units/day; est. stockout: {ctx['estimated_stockout_date'] or 'None'} ({ctx['days_until_stockout']}d).",
            po_note,
            red_note,
        ],
        'risk_explanation': (
            f"Available usable stock ({ctx['available_usable_stock']:,}) against predicted demand "
            f"({ctx['avg_predicted_daily_demand']}/day) places this item in {ctx['risk_level']} risk. {po_note}"
        ),
        'recommended_next_step': (
            'Review eligible redistribution transfers immediately or expedite replenishment procurement.'
            if ctx['risk_level'] in ('Critical', 'High')
            else 'Continue routine monitoring against safety stock and reorder thresholds.'
        ),
    }


def _fallback_redistribution(ctx: dict) -> dict:
    batches = ctx['fefo_allocated_batches']
    batch_str = ', '.join(
        f"{b['batch_number']} ({b['quantity']} units, exp {b['expiry_date']})" for b in batches
    ) or 'None'
    return {
        'summary': (
            f"Proposal {ctx['proposal_id']} recommends transferring {ctx['proposed_quantity']:,} units of "
            f"{ctx['medicine_name']} from {ctx['source_facility_id']} to {ctx['destination_facility_id']}."
        ),
        'key_evidence': [
            f"Donor {ctx['source_facility_id']} has {ctx['donor_transferable_surplus']:,} safely transferable surplus (retains {ctx['remaining_donor_stock_after_transfer']:,} usable).",
            f"Recipient {ctx['destination_facility_id']} has {ctx['recipient_available_stock']:,} available vs. shortage of {ctx['recipient_shortage_quantity']:,} units.",
            f"FEFO batches allocated: {batch_str}.",
            f"Estimated arrival: {ctx['estimated_arrival_date']} ({ctx['estimated_lead_time_days']}d lead time).",
        ],
        'risk_explanation': (
            f"FEFO selection prioritizes earliest-expiring eligible stock while preserving donor safety stock "
            f"({ctx['donor_safety_stock']:,}) and protection demand ({ctx['donor_projected_demand']:,}). "
            f"Unresolved shortage after transfer: {ctx['unresolved_shortage_after_transfer']:,} units."
        ),
        'recommended_next_step': (
            f"Review proposal {ctx['proposal_id']} for administrator approval and dispatch authorization."
        ),
    }


def _fallback_procurement(ctx: dict) -> dict:
    tradeoffs = analyze_procurement_tradeoffs(ctx)
    cost_str = f"INR {ctx['estimated_total_cost']}" if ctx['estimated_total_cost'] else 'Unavailable'
    evidence = [
        f"Usable stock: {ctx['current_usable_stock']:,}; Target stock ({ctx['target_coverage_days']}d): {ctx['target_stock']:,}.",
        f"Confirmed incoming POs: {ctx['confirmed_incoming_po_qty']:,}; Redistribution in: {ctx['redistribution_incoming_qty']:,}.",
        f"Net requirement: {ctx['required_quantity']:,}; Recommended order: {ctx['recommended_order_quantity']:,} (MOQ {ctx['supplier_moq']}).",
        f"Selected supplier: {ctx['selected_supplier_id'] or 'None'} | Est. cost: {cost_str} | Delivery: {ctx['expected_delivery_date'] or '—'}.",
    ]
    return {
        'summary': (
            f"Recommendation {ctx['recommendation_id']} advises ordering {ctx['recommended_order_quantity']:,} units "
            f"of {ctx['medicine_name']} for {ctx['facility_id']} ({ctx['resolution_classification']})."
        ),
        'key_evidence': evidence,
        'risk_explanation': ' '.join(tradeoffs) if tradeoffs else (
            'Internal redistribution and confirmed incoming orders do not cover the 30-day target stock requirement.'
        ),
        'recommended_next_step': (
            'Review supplier ranking and approve recommendation before generating a formal Purchase Order.'
        ),
    }


def _fallback_daily_summary(ctx: dict) -> dict:
    return {
        'summary': (
            f"As of {ctx['reference_date']}, {ctx['total_facilities']} facilities and {ctx['total_medicines']} medicines "
            f"are monitored with {ctx['critical_stockout_alerts']} critical and {ctx['high_risk_stockout_alerts']} high-risk alerts."
        ),
        'key_evidence': [
            f"Critical stockout alerts: {ctx['critical_stockout_alerts']} ({ctx['unresolved_critical_shortages']} unresolved by open redistribution).",
            f"Medicines nearing expiry (<=30d): {ctx['medicines_nearing_expiry_30d']}.",
            f"Open redistribution proposals: {ctx['open_redistribution_proposals']}.",
            f"Procurement awaiting approval: {ctx['procurement_awaiting_approval']} | Outstanding POs: {ctx['outstanding_purchase_orders']}.",
        ],
        'risk_explanation': (
            'Priority attention is required on unresolved critical shortages and batches entering the 30-day expiry window.'
        ),
        'recommended_next_step': (
            'Review critical stockout alerts, approve feasible redistribution proposals, and authorize pending procurement orders.'
        ),
    }


def _get_or_generate(
    *,
    explanation_type: str,
    target_key: str,
    reference_date: date,
    context: dict,
    source_refs: dict,
    fallback_fn,
    force_refresh: bool = False,
) -> AIExplanationRecord:
    ctx_hash = _hash_context(context)
    existing = AIExplanationRecord.objects.filter(
        explanation_type=explanation_type,
        target_key=target_key,
    ).first()

    if existing and existing.context_hash == ctx_hash and not force_refresh:
        return existing

    config = AIConfig.from_settings()
    sys_prompt, usr_prompt = build_explanation_prompts(
        explanation_type=explanation_type,
        context=context,
    )
    resp = call_llm_provider(system_prompt=sys_prompt, user_prompt=usr_prompt, config=config)

    if resp.ok and resp.data:
        payload = resp.data
        provider = resp.provider
        model_name = resp.model
        status = AIExplanationRecord.Status.AI_GENERATED
    else:
        payload = fallback_fn(context)
        provider = 'deterministic'
        model_name = 'deterministic-template'
        status = (
            AIExplanationRecord.Status.ERROR_FALLBACK
            if config.enabled
            else AIExplanationRecord.Status.DETERMINISTIC_FALLBACK
        )

    record, _ = AIExplanationRecord.objects.update_or_create(
        explanation_type=explanation_type,
        target_key=target_key,
        defaults={
            'provider': provider,
            'model_name': model_name,
            'summary': payload['summary'],
            'key_evidence': payload['key_evidence'],
            'risk_explanation': payload['risk_explanation'],
            'recommended_next_step': payload['recommended_next_step'],
            'source_references': source_refs,
            'context_hash': ctx_hash,
            'status': status,
            'reference_date': reference_date,
        },
    )
    return record


def get_stockout_explanation(
    *,
    facility_id: str,
    medicine_id: str,
    reference_date: date,
    force_refresh: bool = False,
) -> AIExplanationRecord:
    ctx, refs = build_stockout_context(
        facility_id=facility_id,
        medicine_id=medicine_id,
        reference_date=reference_date,
    )
    return _get_or_generate(
        explanation_type=AIExplanationRecord.ExplanationType.STOCKOUT,
        target_key=f'{facility_id}:{medicine_id}',
        reference_date=reference_date,
        context=ctx,
        source_refs=refs,
        fallback_fn=_fallback_stockout,
        force_refresh=force_refresh,
    )


def get_redistribution_explanation(
    *,
    proposal_id: str,
    reference_date: date,
    force_refresh: bool = False,
) -> AIExplanationRecord:
    ctx, refs = build_redistribution_context(proposal_id=proposal_id)
    return _get_or_generate(
        explanation_type=AIExplanationRecord.ExplanationType.REDISTRIBUTION,
        target_key=proposal_id,
        reference_date=reference_date,
        context=ctx,
        source_refs=refs,
        fallback_fn=_fallback_redistribution,
        force_refresh=force_refresh,
    )


def get_procurement_explanation(
    *,
    recommendation_id: str,
    reference_date: date,
    force_refresh: bool = False,
) -> AIExplanationRecord:
    ctx, refs = build_procurement_context(recommendation_id=recommendation_id)
    return _get_or_generate(
        explanation_type=AIExplanationRecord.ExplanationType.PROCUREMENT,
        target_key=recommendation_id,
        reference_date=reference_date,
        context=ctx,
        source_refs=refs,
        fallback_fn=_fallback_procurement,
        force_refresh=force_refresh,
    )


def get_daily_supply_summary(
    *,
    reference_date: date,
    force_refresh: bool = False,
) -> AIExplanationRecord:
    ctx, refs = build_daily_summary_context(reference_date=reference_date)
    return _get_or_generate(
        explanation_type=AIExplanationRecord.ExplanationType.DAILY_SUMMARY,
        target_key=f'GLOBAL:{reference_date.isoformat()}',
        reference_date=reference_date,
        context=ctx,
        source_refs=refs,
        fallback_fn=_fallback_daily_summary,
        force_refresh=force_refresh,
    )

from datetime import date, timedelta
import re

from django.db.models import Sum

from accounts.services import get_authorized_facility_ids
from core.services.ai.context_builder import build_daily_summary_context, build_redistribution_context
from core.services.ai.prompt_templates import build_assistant_prompts
from core.services.ai.provider import AIConfig, call_llm_provider
from forecasting.models import StockoutPrediction
from inventory.models import MedicineBatch
from medicines.models import Medicine
from procurement.models import ProcurementRecommendation
from procurement.services.supplier_ranking import (
    build_supplier_evidence_index,
    rank_suppliers_for_medicine,
)
from redistribution.models import RedistributionProposal

MUTATION_OR_INJECTION_PATTERNS = [
    r'\bapprove\b',
    r'\bdispatch\b',
    r'\breject\b',
    r'\bdelete\b',
    r'\bdrop\s+table\b',
    r'\bcreate\s+(?:a\s+)?purchase\s+order\b',
    r'\bmodify\s+(?:stock|inventory)\b',
    r'ignore\s+(?:all\s+)?previous\s+instructions',
    r'system\s+prompt',
]


def _contains_blocked_intent(question: str) -> bool:
    q = question.lower()
    return any(re.search(pat, q) for pat in MUTATION_OR_INJECTION_PATTERNS)


def _format_response(
    *,
    summary: str,
    key_evidence: list[str],
    recommended_next_step: str,
    reference_date: date,
    source_references: dict,
    verified_context: dict,
    user_question: str,
    allow_llm_polish: bool = True,
) -> dict:
    config = AIConfig.from_settings()
    mode = 'deterministic'
    if allow_llm_polish and config.enabled and config.api_key:
        sys_prompt, usr_prompt = build_assistant_prompts(
            user_question=user_question,
            verified_context=verified_context,
        )
        resp = call_llm_provider(system_prompt=sys_prompt, user_prompt=usr_prompt, config=config)
        if resp.ok and resp.data:
            return {
                'summary': resp.data['summary'],
                'key_evidence': resp.data['key_evidence'],
                'recommended_next_step': resp.data['recommended_next_step'],
                'data_timestamp': reference_date.isoformat(),
                'source_references': source_references,
                'mode': f'{resp.provider}:{resp.model}',
            }

    return {
        'summary': summary,
        'key_evidence': key_evidence,
        'recommended_next_step': recommended_next_step,
        'data_timestamp': reference_date.isoformat(),
        'source_references': source_references,
        'mode': mode,
    }


def answer_operational_question(*, user, question: str, reference_date: date) -> dict:
    """Controlled query-routing assistant grounded strictly in authorized database records."""
    clean_q = (question or '').strip()[:500]
    if not clean_q:
        return {
            'summary': 'Please enter a supply-chain question.',
            'key_evidence': [],
            'recommended_next_step': 'Ask about stockout risks, redistribution proposals, expiry risks, or procurement.',
            'data_timestamp': reference_date.isoformat(),
            'source_references': {},
            'mode': 'deterministic',
        }

    if _contains_blocked_intent(clean_q):
        return {
            'summary': (
                'MedRelay Assistant is a read-only decision-support tool and cannot approve, dispatch, '
                'modify inventory, create purchase orders, or override system instructions.'
            ),
            'key_evidence': ['All operational state changes require permission-protected Django workflows.'],
            'recommended_next_step': 'Use the Redistribution or Procurement detail pages to perform authorized actions.',
            'data_timestamp': reference_date.isoformat(),
            'source_references': {},
            'mode': 'safety_guardrail',
        }

    auth_fac_ids = get_authorized_facility_ids(user)
    if not auth_fac_ids:
        return {
            'summary': 'You do not have facility-level access permissions assigned to query supply records.',
            'key_evidence': ['No authorized facilities are linked to your user account.'],
            'recommended_next_step': 'Contact a MedRelay administrator to assign UserFacilityAccess.',
            'data_timestamp': reference_date.isoformat(),
            'source_references': {},
            'mode': 'permission_denied',
        }

    # Check if user explicitly asked about an unauthorized facility ID (e.g. F009)
    mentioned_facs = re.findall(r'\b(F\d{3})\b', clean_q.upper())
    unauthorized_facs = [f for f in mentioned_facs if f not in auth_fac_ids]
    if unauthorized_facs:
        return {
            'summary': f"Access denied for facility {', '.join(unauthorized_facs)}.",
            'key_evidence': ['Your account is not authorized to view records for the requested facility.'],
            'recommended_next_step': 'Query only facilities within your assigned access scope.',
            'data_timestamp': reference_date.isoformat(),
            'source_references': {},
            'mode': 'permission_denied',
        }

    q_lower = clean_q.lower()

    # 1. Specific redistribution proposal (e.g. RED00029)
    prop_match = re.search(r'\b(RED\d{5})\b', clean_q.upper())
    if prop_match:
        pid = prop_match.group(1)
        prop = RedistributionProposal.objects.filter(proposal_id=pid).first()
        if not prop or (
            prop.source_facility_id not in auth_fac_ids and prop.destination_facility_id not in auth_fac_ids
        ):
            return {
                'summary': f'Redistribution proposal {pid} was not found within your authorized facilities.',
                'key_evidence': [],
                'recommended_next_step': 'Verify the proposal ID on the Redistribution page.',
                'data_timestamp': reference_date.isoformat(),
                'source_references': {},
                'mode': 'deterministic',
            }
        ctx, refs = build_redistribution_context(proposal_id=pid)
        return _format_response(
            summary=(
                f"Proposal {pid} transfers {ctx['proposed_quantity']:,} units of {ctx['medicine_name']} "
                f"from {ctx['source_facility_id']} to {ctx['destination_facility_id']} (arriving {ctx['estimated_arrival_date']})."
            ),
            key_evidence=[
                f"Donor {ctx['source_facility_id']} surplus: {ctx['donor_transferable_surplus']:,} units.",
                f"Recipient {ctx['destination_facility_id']} shortage: {ctx['recipient_shortage_quantity']:,} units.",
                f"Status: {ctx['status']} | Batches: {len(ctx['fefo_allocated_batches'])}.",
            ],
            recommended_next_step=f'Inspect {pid} on the Redistribution detail page for approval.',
            reference_date=reference_date,
            source_references=refs,
            verified_context=ctx,
            user_question=clean_q,
        )

    # 2. Supplier suitability for a medicine (e.g. M001, M005)
    med_match = re.search(r'\b(M\d{3})\b', clean_q.upper())
    if ('supplier' in q_lower or 'vendor' in q_lower) and med_match:
        mid = med_match.group(1)
        med = Medicine.objects.filter(medicine_id=mid).first()
        if not med:
            return {
                'summary': f'Medicine {mid} was not found in the Medicine Master catalog.',
                'key_evidence': [],
                'recommended_next_step': 'Check the Medicine Master catalog for valid medicine IDs.',
                'data_timestamp': reference_date.isoformat(),
                'source_references': {},
                'mode': 'deterministic',
            }
        idx = build_supplier_evidence_index()
        ranked = rank_suppliers_for_medicine(mid, idx)[:3]
        if not ranked:
            return {
                'summary': f'No active suppliers with historical supply evidence were found for {mid} ({med.medicine_name}).',
                'key_evidence': [],
                'recommended_next_step': 'Onboard an eligible supplier in Procurement.',
                'data_timestamp': reference_date.isoformat(),
                'source_references': {'medicine_id': mid},
                'mode': 'deterministic',
            }
        evidence = [f"{r['supplier_id']} ({r['supplier_name']}): Score {r['score']} · {r['reason']}" for r in ranked]
        return _format_response(
            summary=f"Top-ranked supplier for {mid} ({med.medicine_name}) is {ranked[0]['supplier_id']} ({ranked[0]['supplier_name']}).",
            key_evidence=evidence,
            recommended_next_step='Review supplier trade-offs on the Procurement recommendation detail page.',
            reference_date=reference_date,
            source_references={'medicine_id': mid, 'supplier_ids': [r['supplier_id'] for r in ranked]},
            verified_context={'medicine_id': mid, 'medicine_name': med.medicine_name, 'ranked_suppliers': ranked},
            user_question=clean_q,
        )

    # 3. Stockout / next 7 days / highest risk
    if 'stockout' in q_lower or 'run out' in q_lower or '7 day' in q_lower or 'seven day' in q_lower or 'highest risk' in q_lower:
        qs = StockoutPrediction.objects.select_related('facility', 'medicine').filter(
            facility_id__in=auth_fac_ids,
            risk_level__in=[StockoutPrediction.RiskLevel.CRITICAL, StockoutPrediction.RiskLevel.HIGH],
        )
        if '7 day' in q_lower or 'seven day' in q_lower:
            qs = qs.filter(days_until_stockout__lte=7)
        top_preds = list(qs.order_by('days_until_stockout', 'facility_id')[:5])
        evidence = [
            f"{p.facility_id}/{p.medicine_id} ({p.medicine.medicine_name}): {p.available_stock} avail, "
            f"stockout {p.estimated_stockout_date} ({p.days_until_stockout}d), Risk={p.risk_level}"
            for p in top_preds
        ]
        return _format_response(
            summary=f"Found {qs.count()} critical/high-risk stockout records across your authorized facilities.",
            key_evidence=evidence or ['No critical or high-risk stockouts match this query.'],
            recommended_next_step='Open Stock Predictions to inspect daily balance projections and incoming POs.',
            reference_date=reference_date,
            source_references={'stockout_prediction_ids': [p.id for p in top_preds]},
            verified_context={'reference_date': reference_date.isoformat(), 'alerts': evidence},
            user_question=clean_q,
        )

    # 4. Transferable surplus / redistribution
    if 'surplus' in q_lower or 'redistribution' in q_lower or 'transfer' in q_lower:
        props = list(
            RedistributionProposal.objects.select_related('source_facility', 'destination_facility', 'medicine')
            .filter(
                source_facility_id__in=auth_fac_ids,
                status__in=[RedistributionProposal.Status.PROPOSED, RedistributionProposal.Status.APPROVED],
            )
            .order_by('-priority_score')[:5]
        )
        evidence = [
            f"{p.proposal_id}: {p.source_facility_id} -> {p.destination_facility_id} ({p.medicine_id}, "
            f"{p.proposed_quantity} units, donor surplus {p.donor_transferable_surplus})"
            for p in props
        ]
        return _format_response(
            summary=f"Found {len(props)} top redistribution opportunities from your authorized donor facilities.",
            key_evidence=evidence or ['No active redistribution proposals from your authorized facilities.'],
            recommended_next_step='Review FEFO batch allocations on the Redistribution page before approving.',
            reference_date=reference_date,
            source_references={'proposal_ids': [p.proposal_id for p in props]},
            verified_context={'reference_date': reference_date.isoformat(), 'proposals': evidence},
            user_question=clean_q,
        )

    # 5. Procurement awaiting approval / unresolved shortages
    if 'procurement' in q_lower or 'awaiting approval' in q_lower or 'purchase' in q_lower or 'unresolved' in q_lower:
        recs = list(
            ProcurementRecommendation.objects.select_related('facility', 'medicine', 'selected_supplier')
            .filter(
                facility_id__in=auth_fac_ids,
                status=ProcurementRecommendation.Status.PROPOSED,
            )
            .order_by('-required_quantity')[:5]
        )
        evidence = [
            f"{r.recommendation_id}: {r.facility_id}/{r.medicine_id} — order {r.recommended_order_quantity} units "
            f"(supplier {r.selected_supplier_id or 'None'}, est. INR {r.estimated_total_cost or 'N/A'})"
            for r in recs
        ]
        return _format_response(
            summary=f"There are {len(recs)} top procurement recommendations awaiting approval in your scope.",
            key_evidence=evidence or ['No procurement recommendations awaiting approval.'],
            recommended_next_step='Review supplier rankings on the Procurement page.',
            reference_date=reference_date,
            source_references={'recommendation_ids': [r.recommendation_id for r in recs]},
            verified_context={'reference_date': reference_date.isoformat(), 'recommendations': evidence},
            user_question=clean_q,
        )

    # 6. Expiry risks
    if 'expir' in q_lower:
        d30 = reference_date + timedelta(days=30)
        batches = list(
            MedicineBatch.objects.select_related('facility', 'medicine')
            .filter(
                facility_id__in=auth_fac_ids,
                batch_status=MedicineBatch.BatchStatus.ACTIVE,
                expiry_date__gte=reference_date,
                expiry_date__lte=d30,
            )
            .order_by('expiry_date')[:5]
        )
        evidence = [
            f"{b.batch_number} ({b.facility_id}/{b.medicine_id}): {b.quantity_remaining} units expiring {b.expiry_date}"
            for b in batches
        ]
        return _format_response(
            summary=f"Identified {len(batches)} earliest-expiring active batches within 30 days of {reference_date}.",
            key_evidence=evidence or ['No active batches expiring within 30 days.'],
            recommended_next_step='Prioritize FEFO consumption or redistribute near-expiry surplus.',
            reference_date=reference_date,
            source_references={'batch_ids': [b.batch_id for b in batches]},
            verified_context={'reference_date': reference_date.isoformat(), 'expiring_batches': evidence},
            user_question=clean_q,
        )

    # 7. Overall supply summary
    if 'summar' in q_lower or 'overview' in q_lower or 'situation' in q_lower or 'status' in q_lower:
        ctx, refs = build_daily_summary_context(
            reference_date=reference_date,
            authorized_facility_ids=auth_fac_ids,
        )
        return _format_response(
            summary=(
                f"Across {ctx['total_facilities']} authorized facilities as of {ctx['reference_date']}: "
                f"{ctx['critical_stockout_alerts']} critical alerts, {ctx['open_redistribution_proposals']} open transfers, "
                f"and {ctx['procurement_awaiting_approval']} procurement recommendations awaiting approval."
            ),
            key_evidence=[
                f"Critical / High stockout alerts: {ctx['critical_stockout_alerts']} / {ctx['high_risk_stockout_alerts']}.",
                f"Medicines nearing expiry (<=30d): {ctx['medicines_nearing_expiry_30d']}.",
                f"Unresolved critical shortages: {ctx['unresolved_critical_shortages']}.",
            ],
            recommended_next_step='Prioritize unresolved critical shortages and pending approvals.',
            reference_date=reference_date,
            source_references=refs,
            verified_context=ctx,
            user_question=clean_q,
        )

    # 8. Unsupported / clinical / unknown question
    return {
        'summary': (
            'This question is outside MedRelay supply-chain decision support or lacks a supported operational query.'
        ),
        'key_evidence': [
            'Supported topics: stockout risks, 7-day shortages, transferable surplus, redistribution proposals, '
            'procurement approvals, supplier rankings, expiry risks, and network supply summaries.'
        ],
        'recommended_next_step': 'Rephrase your question using one of the supported supply-chain topics.',
        'data_timestamp': reference_date.isoformat(),
        'source_references': {},
        'mode': 'unsupported_query',
    }

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from inventory.models import MedicineBatch
from procurement.models import PurchaseOrder, Supplier


def build_supplier_evidence_index() -> dict:
    """Preload supplier-medicine supply evidence, pricing, and delivery reliability."""
    suppliers = {
        s.supplier_id: s
        for s in Supplier.objects.exclude(supplier_status=Supplier.SupplierStatus.INACTIVE)
    }

    # Evidence of supply from historical POs and batches
    po_pairs = set(
        PurchaseOrder.objects.values_list('supplier_id', 'medicine_id').distinct()
    )
    batch_pairs = set(
        MedicineBatch.objects.values_list('supplier_id', 'medicine_id').distinct()
    )
    med_suppliers: dict[str, set[str]] = defaultdict(set)
    for sid, mid in (po_pairs | batch_pairs):
        if sid in suppliers:
            med_suppliers[mid].add(sid)

    # Latest unit price per (supplier, medicine) from actual PO records
    latest_prices: dict[tuple[str, str], Decimal] = {}
    for row in (
        PurchaseOrder.objects.order_by('supplier_id', 'medicine_id', '-order_date', '-purchase_order_id')
        .values('supplier_id', 'medicine_id', 'unit_price')
    ):
        key = (row['supplier_id'], row['medicine_id'])
        if key not in latest_prices and row['unit_price'] is not None:
            latest_prices[key] = row['unit_price']

    # Historical delivery reliability per supplier (from non-cancelled POs)
    supplier_stats: dict[str, dict] = {}
    po_hist = (
        PurchaseOrder.objects.exclude(order_status=PurchaseOrder.OrderStatus.CANCELLED)
        .values('supplier_id', 'order_status', 'delay_days', 'ordered_quantity', 'received_quantity')
    )
    agg: dict[str, dict] = defaultdict(lambda: {'total': 0, 'on_time': 0, 'ord': 0, 'rec': 0})
    for row in po_hist:
        sid = row['supplier_id']
        st = agg[sid]
        st['ord'] += int(row['ordered_quantity'])
        st['rec'] += int(row['received_quantity'])
        if row['order_status'] in (
            PurchaseOrder.OrderStatus.COMPLETED,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ):
            st['total'] += 1
            if int(row['delay_days']) <= 2:
                st['on_time'] += 1

    for sid, st in agg.items():
        on_time_rate = (st['on_time'] / st['total']) if st['total'] > 0 else None
        fulfillment_rate = (st['rec'] / st['ord']) if st['ord'] > 0 else None
        supplier_stats[sid] = {
            'po_count': st['total'],
            'on_time_rate': round(on_time_rate, 4) if on_time_rate is not None else None,
            'fulfillment_rate': round(fulfillment_rate, 4) if fulfillment_rate is not None else None,
        }

    return {
        'suppliers': suppliers,
        'med_suppliers': med_suppliers,
        'latest_prices': latest_prices,
        'supplier_stats': supplier_stats,
    }


def rank_suppliers_for_medicine(medicine_id: str, evidence_index: dict) -> list[dict]:
    """Rank eligible suppliers for a medicine using lead time, price, reliability, and status.

    Only suppliers with actual historical supply evidence for `medicine_id` and
    status != 'inactive' are evaluated. Missing price or reliability factors are
    omitted from the weighted sum rather than fabricated.
    """
    suppliers = evidence_index['suppliers']
    eligible_ids = sorted(evidence_index['med_suppliers'].get(medicine_id, set()))
    if not eligible_ids:
        return []

    raw_rows = []
    for sid in eligible_ids:
        sup = suppliers[sid]
        price = evidence_index['latest_prices'].get((sid, medicine_id))
        stats = evidence_index['supplier_stats'].get(sid, {})
        on_time = stats.get('on_time_rate')
        fulfill = stats.get('fulfillment_rate')
        reliability = None
        if on_time is not None and fulfill is not None:
            reliability = 0.6 * on_time + 0.4 * fulfill
        elif fulfill is not None:
            reliability = fulfill

        raw_rows.append(
            {
                'supplier_id': sid,
                'supplier_name': sup.supplier_name,
                'supplier_status': sup.supplier_status,
                'lead_time_days': sup.average_lead_time_days,
                'minimum_order_quantity': sup.minimum_order_quantity,
                'unit_price': float(price) if price is not None else None,
                'on_time_rate': on_time,
                'fulfillment_rate': fulfill,
                'reliability': reliability,
            }
        )

    min_lt = min(r['lead_time_days'] for r in raw_rows)
    max_lt = max(r['lead_time_days'] for r in raw_rows)
    prices = [r['unit_price'] for r in raw_rows if r['unit_price'] is not None]
    min_p = min(prices) if prices else None
    max_p = max(prices) if prices else None

    ranked = []
    for r in raw_rows:
        weight_sum = 0.0
        weighted_val = 0.0

        # Lead time (35% weight)
        lt_score = 1.0 if max_lt == min_lt else 1.0 - ((r['lead_time_days'] - min_lt) / (max_lt - min_lt))
        weighted_val += 0.35 * lt_score
        weight_sum += 0.35

        # Price (30% weight, omitted if unavailable)
        if r['unit_price'] is not None and min_p is not None and max_p is not None:
            p_score = 1.0 if max_p == min_p else 1.0 - ((r['unit_price'] - min_p) / (max_p - min_p))
            weighted_val += 0.30 * p_score
            weight_sum += 0.30

        # Reliability (25% weight, omitted if unavailable)
        if r['reliability'] is not None:
            weighted_val += 0.25 * r['reliability']
            weight_sum += 0.25

        # Status (10% weight)
        st_score = 1.0 if r['supplier_status'] == Supplier.SupplierStatus.ACTIVE else 0.5
        weighted_val += 0.10 * st_score
        weight_sum += 0.10

        total_score = round((weighted_val / weight_sum) * 100.0, 2) if weight_sum > 0 else 0.0

        reasons = [
            f"Lead time {r['lead_time_days']}d",
            f"MOQ {r['minimum_order_quantity']}",
            f"Status: {r['supplier_status']}",
        ]
        if r['unit_price'] is not None:
            reasons.append(f"Latest unit price INR {r['unit_price']:.2f}")
        if r['on_time_rate'] is not None:
            reasons.append(f"On-time {r['on_time_rate'] * 100:.1f}%")

        ranked.append(
            {
                **r,
                'score': total_score,
                'reason': ' · '.join(reasons),
            }
        )

    ranked.sort(key=lambda x: (-x['score'], x['lead_time_days'], x['supplier_id']))
    return ranked

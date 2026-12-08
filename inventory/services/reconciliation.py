from datetime import date

from django.db.models import Q, Sum

from inventory.models import Inventory, MedicineBatch


def reconcile_inventory_and_batches(reference_date: date) -> dict:
    """Compare Inventory stock balances against MedicineBatch quantities without mutating records.

    Checks:
      1. Inventory.current_stock == sum(active, unexpired batch quantity_remaining)
      2. Inventory.quarantined_stock == sum(quarantined batch quantity_remaining)
      3. Inventory.expired_stock_pending_disposal == sum(expired batch quantity_remaining)
      4. Inventory.reserved_stock <= Inventory.current_stock
    """
    batch_aggs = (
        MedicineBatch.objects.values('facility_id', 'medicine_id')
        .annotate(
            active_qty=Sum(
                'quantity_remaining',
                filter=Q(batch_status=MedicineBatch.BatchStatus.ACTIVE, expiry_date__gte=reference_date),
            ),
            quarantined_qty=Sum(
                'quantity_remaining',
                filter=Q(batch_status=MedicineBatch.BatchStatus.QUARANTINED),
            ),
            expired_qty=Sum(
                'quantity_remaining',
                filter=Q(batch_status=MedicineBatch.BatchStatus.EXPIRED),
            ),
        )
    )
    batch_map = {
        (row['facility_id'], row['medicine_id']): {
            'active': int(row['active_qty'] or 0),
            'quarantined': int(row['quarantined_qty'] or 0),
            'expired': int(row['expired_qty'] or 0),
        }
        for row in batch_aggs
    }

    mismatches = []
    total_pairs = 0
    inv_totals = {'current': 0, 'quarantined': 0, 'expired': 0}
    batch_totals = {'active': 0, 'quarantined': 0, 'expired': 0}

    for inv in Inventory.objects.order_by('facility_id', 'medicine_id'):
        total_pairs += 1
        key = (inv.facility_id, inv.medicine_id)
        b = batch_map.get(key, {'active': 0, 'quarantined': 0, 'expired': 0})

        inv_totals['current'] += inv.current_stock
        inv_totals['quarantined'] += inv.quarantined_stock
        inv_totals['expired'] += inv.expired_stock_pending_disposal

        batch_totals['active'] += b['active']
        batch_totals['quarantined'] += b['quarantined']
        batch_totals['expired'] += b['expired']

        if (
            inv.current_stock != b['active']
            or inv.quarantined_stock != b['quarantined']
            or inv.expired_stock_pending_disposal != b['expired']
            or inv.reserved_stock > inv.current_stock
        ):
            mismatches.append(
                {
                    'inventory_id': inv.inventory_id,
                    'facility_id': inv.facility_id,
                    'medicine_id': inv.medicine_id,
                    'inv_current': inv.current_stock,
                    'batch_active': b['active'],
                    'inv_quarantined': inv.quarantined_stock,
                    'batch_quarantined': b['quarantined'],
                    'inv_expired': inv.expired_stock_pending_disposal,
                    'batch_expired': b['expired'],
                    'reserved_stock': inv.reserved_stock,
                }
            )

    return {
        'reference_date': reference_date.isoformat(),
        'pairs_checked': total_pairs,
        'mismatch_count': len(mismatches),
        'mismatches': mismatches,
        'inventory_totals': inv_totals,
        'batch_totals': batch_totals,
        'is_reconciled': len(mismatches) == 0,
    }

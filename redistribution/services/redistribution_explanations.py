from datetime import date


def build_redistribution_explanation(
    *,
    source_facility_id: str,
    source_facility_name: str,
    destination_facility_id: str,
    destination_facility_name: str,
    medicine_name: str,
    donor_usable_stock: int,
    donor_projected_demand: int,
    donor_safety_stock: int,
    donor_transferable_surplus: int,
    recipient_available_stock: int,
    recipient_shortage_quantity: int,
    recipient_stockout_date: date | None,
    proposed_quantity: int,
    lead_time_days: int,
    estimated_arrival_date: date,
    arrives_before_stockout: bool,
    batch_summary: str,
) -> str:
    """Generate a deterministic, verifiable explanation from calculated database figures."""
    parts = [
        f'{source_facility_name} ({source_facility_id}) has {donor_usable_stock:,} usable units of {medicine_name}.',
        f'After accounting for its forecast demand ({donor_projected_demand:,} units over the protection window) '
        f'and safety stock requirement ({donor_safety_stock:,} units), {donor_transferable_surplus:,} units are safely transferable.',
        f'{destination_facility_name} ({destination_facility_id}) has {recipient_available_stock:,} usable units '
        f'with a projected shortage of {recipient_shortage_quantity:,} units',
    ]
    if recipient_stockout_date is not None:
        parts[-1] += f' (estimated stockout on {recipient_stockout_date.isoformat()}).'
    else:
        parts[-1] += '.'

    timing_phrase = (
        'before the projected stockout date'
        if arrives_before_stockout
        else 'with shortest available transport lead time'
    )
    parts.append(
        f'The proposed transfer of {proposed_quantity:,} units ({batch_summary}) has an estimated lead time of '
        f'{lead_time_days} day(s) arriving {estimated_arrival_date.isoformat()} ({timing_phrase}).'
    )
    return ' '.join(parts)

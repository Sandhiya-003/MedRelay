from dataclasses import dataclass
from datetime import date

from inventory.models import MedicineBatch


@dataclass
class BatchAllocationLine:
    batch: MedicineBatch
    quantity: int
    remaining_shelf_life_days: int


def allocate_fefo_batches(
    *,
    candidate_batches: list[MedicineBatch],
    batch_ledger: dict[str, int],
    quantity_needed: int,
    reference_date: date,
    arrival_date: date,
    min_shelf_life_days: int = 14,
) -> tuple[list[BatchAllocationLine], int, int]:
    """Allocate transferable quantities from active batches in FEFO order.

    Excludes expired, quarantined, and depleted batches, and enforces a minimum
    remaining shelf life at the expected arrival date.
    Returns (allocations, total_allocated, rejected_for_expiry_count).
    """
    allocations: list[BatchAllocationLine] = []
    remaining_needed = quantity_needed
    total_allocated = 0
    rejected_for_expiry = 0

    # Ensure FEFO order (earliest expiry first)
    ordered = sorted(candidate_batches, key=lambda b: (b.expiry_date, b.batch_id))

    for batch in ordered:
        if remaining_needed <= 0:
            break
        if batch.batch_status != MedicineBatch.BatchStatus.ACTIVE:
            continue
        if batch.expiry_date < reference_date:
            continue

        available_in_batch = batch_ledger.get(batch.batch_id, 0)
        if available_in_batch <= 0:
            continue

        shelf_life_at_arrival = (batch.expiry_date - arrival_date).days
        if shelf_life_at_arrival < min_shelf_life_days:
            rejected_for_expiry += 1
            continue

        take = min(remaining_needed, available_in_batch)
        if take <= 0:
            continue

        allocations.append(
            BatchAllocationLine(
                batch=batch,
                quantity=take,
                remaining_shelf_life_days=shelf_life_at_arrival,
            )
        )
        batch_ledger[batch.batch_id] = available_in_batch - take
        remaining_needed -= take
        total_allocated += take

    return allocations, total_allocated, rejected_for_expiry

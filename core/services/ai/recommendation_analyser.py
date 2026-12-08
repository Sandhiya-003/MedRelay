def analyze_procurement_tradeoffs(context: dict) -> list[str]:
    """Deterministic analysis of MOQ excess and supplier price vs. lead-time trade-offs."""
    notes = []
    moq_excess = context.get('moq_excess_quantity', 0)
    if moq_excess > 0:
        notes.append(
            f"Supplier MOQ ({context.get('supplier_moq')}) exceeds the net requirement "
            f"({context.get('required_quantity')}) by {moq_excess:,} units."
        )
    ranking = context.get('supplier_comparison') or []
    if len(ranking) >= 2:
        top = ranking[0]
        alt = ranking[1]
        notes.append(
            f"Top-ranked {top.get('supplier_id')} balances {top.get('lead_time_days')}d lead time "
            f"and price {top.get('unit_price')} vs. runner-up {alt.get('supplier_id')} "
            f"({alt.get('lead_time_days')}d, price {alt.get('unit_price')})."
        )
    return notes

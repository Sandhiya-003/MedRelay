from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from forecasting.models import ForecastResult, StockoutPrediction
from inventory.models import Inventory
from procurement.models import PurchaseOrder


def classify_stockout_risk(
    *,
    available_stock: int,
    safety_stock: int,
    reorder_level: int,
    days_until_stockout: int | None,
    safety_breach_days: int | None,
    incoming_po_before_stockout: bool,
) -> tuple[str, str]:
    """Deterministic risk classification based on stockout horizon, safety buffer, and incoming POs.

    Rules:
    - Critical: available_stock == 0; OR stockout <= 7 days without an incoming PO before stockout;
      OR already below safety_stock with stockout <= 7 days.
    - High: stockout <= 14 days without an incoming PO before stockout; OR safety stock breach <= 7 days;
      OR stockout <= 7 days even when a PO is scheduled.
    - Medium: stockout <= 30 days; OR safety stock breach within 30 days; OR available_stock <= reorder_level.
    - Low: available_stock > reorder_level and no stockout or safety-stock breach within 30 days.
    """
    if (
        available_stock == 0
        or (days_until_stockout is not None and days_until_stockout <= 7 and not incoming_po_before_stockout)
        or (available_stock < safety_stock and days_until_stockout is not None and days_until_stockout <= 7)
    ):
        return (
            StockoutPrediction.RiskLevel.CRITICAL,
            'Immediate replenishment or emergency transfer review',
        )

    if (
        (days_until_stockout is not None and days_until_stockout <= 14 and not incoming_po_before_stockout)
        or (safety_breach_days is not None and safety_breach_days <= 7)
        or (days_until_stockout is not None and days_until_stockout <= 7)
    ):
        return (
            StockoutPrediction.RiskLevel.HIGH,
            'Expedite open order or initiate replenishment',
        )

    if (
        (days_until_stockout is not None and days_until_stockout <= 30)
        or (safety_breach_days is not None)
        or (available_stock <= reorder_level)
    ):
        return (
            StockoutPrediction.RiskLevel.MEDIUM,
            'Monitor consumption and prepare scheduled reorder',
        )

    return (
        StockoutPrediction.RiskLevel.LOW,
        'Adequate cover; routine monitoring',
    )


def build_deterministic_explanation(
    *,
    facility_id: str,
    facility_name: str,
    medicine_name: str,
    available_stock: int,
    avg_demand: float,
    safety_stock: int,
    safety_breach_date: date | None,
    estimated_stockout_date: date | None,
    days_until_stockout: int | None,
    next_po_date: date | None,
    next_po_quantity: int,
    incoming_po_before_stockout: bool,
) -> str:
    """Generate a transparent, deterministic explanation from calculated database values."""
    parts = [
        f'{facility_name} ({facility_id}) has {available_stock:,} usable units of {medicine_name} available '
        f'(safety stock: {safety_stock:,} units).',
        f'Based on the predicted average daily demand of {avg_demand:.1f} units/day,',
    ]

    if available_stock == 0:
        parts.append('usable inventory is currently depleted (0 days remaining).')
    elif safety_breach_date is not None:
        parts.append(
            f'stock is projected to fall below its safety threshold on {safety_breach_date.isoformat()}.'
        )
    else:
        parts.append('stock remains above its safety threshold over the next 30 days.')

    if estimated_stockout_date is not None and days_until_stockout is not None:
        parts.append(
            f'Estimated stockout date is {estimated_stockout_date.isoformat()} ({days_until_stockout} days remaining).'
        )

    if next_po_date is not None and next_po_quantity > 0:
        timing = 'before' if incoming_po_before_stockout else 'after'
        parts.append(
            f'A confirmed purchase order for {next_po_quantity:,} units is expected on '
            f'{next_po_date.isoformat()} ({timing} projected stockout).'
        )
    else:
        parts.append('No confirmed incoming purchase order is scheduled within the projection window.')

    return ' '.join(parts)


def generate_stockout_predictions(reference_date: date, *, horizon_days: int = 30) -> dict:
    """Run deterministic 30-day stockout projections for all facility-medicine inventory pairs."""
    horizon_end = reference_date + timedelta(days=horizon_days - 1)

    inventories = list(
        Inventory.objects.select_related('facility', 'medicine').order_by('facility_id', 'medicine_id')
    )
    if not inventories:
        raise ValueError('No Inventory records found to compute stockout predictions.')

    # Load forecasts for [reference_date, horizon_end]
    forecasts_qs = ForecastResult.objects.filter(
        forecast_date__gte=reference_date,
        forecast_date__lte=horizon_end,
    ).order_by('facility_id', 'medicine_id', 'forecast_date')

    forecast_map: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
    for row in forecasts_qs.values('facility_id', 'medicine_id', 'forecast_date', 'predicted_daily_consumption'):
        forecast_map[(row['facility_id'], row['medicine_id'])][row['forecast_date']] = float(
            row['predicted_daily_consumption']
        )

    # Load confirmed incoming purchase orders within the projection window (outstanding qty only)
    open_pos = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ],
        expected_delivery_date__gte=reference_date,
        expected_delivery_date__lte=horizon_end,
        ordered_quantity__gt=F('received_quantity'),
    ).order_by('expected_delivery_date', 'purchase_order_id')

    po_map: dict[tuple[str, str], dict[date, int]] = defaultdict(lambda: defaultdict(int))
    next_po_map: dict[tuple[str, str], tuple[date, int]] = {}
    for po in open_pos.values(
        'facility_id',
        'medicine_id',
        'expected_delivery_date',
        'ordered_quantity',
        'received_quantity',
    ):
        outstanding = max(0, int(po['ordered_quantity']) - int(po['received_quantity']))
        if outstanding <= 0:
            continue
        key = (po['facility_id'], po['medicine_id'])
        exp_date = po['expected_delivery_date']
        po_map[key][exp_date] += outstanding
        if key not in next_po_map:
            next_po_map[key] = (exp_date, outstanding)

    now_ts = timezone.now()
    prediction_objs: list[StockoutPrediction] = []
    risk_counts = {
        StockoutPrediction.RiskLevel.CRITICAL: 0,
        StockoutPrediction.RiskLevel.HIGH: 0,
        StockoutPrediction.RiskLevel.MEDIUM: 0,
        StockoutPrediction.RiskLevel.LOW: 0,
    }

    for inv in inventories:
        key = (inv.facility_id, inv.medicine_id)
        avail = inv.available_stock
        pair_fcst = forecast_map.get(key, {})
        pair_pos = po_map.get(key, {})
        next_po_info = next_po_map.get(key)
        next_po_date = next_po_info[0] if next_po_info else None
        next_po_qty = next_po_info[1] if next_po_info else 0

        daily_demands = [
            pair_fcst.get(reference_date + timedelta(days=d), 0.0)
            for d in range(horizon_days)
        ]
        avg_demand = sum(daily_demands) / horizon_days if horizon_days > 0 else 0.0

        balance = float(avail)
        estimated_stockout_date: date | None = None
        days_until_stockout: int | None = None
        safety_breach_date: date | None = None
        proj_7d = int(round(balance))
        proj_14d = int(round(balance))
        proj_30d = int(round(balance))
        trajectory = []

        if avail == 0:
            estimated_stockout_date = reference_date
            days_until_stockout = 0
        if avail < inv.safety_stock:
            safety_breach_date = reference_date

        for d in range(horizon_days):
            sim_date = reference_date + timedelta(days=d)
            opening = balance
            incoming = float(pair_pos.get(sim_date, 0))
            demand = daily_demands[d]
            raw_closing = opening + incoming - demand

            if raw_closing < inv.safety_stock and safety_breach_date is None:
                safety_breach_date = sim_date

            if raw_closing <= 0.0 and estimated_stockout_date is None:
                estimated_stockout_date = sim_date
                days_until_stockout = d

            # Physical stock cannot go negative: unmet demand during a stockout
            # does not accumulate as negative inventory debt against future POs.
            balance = max(0.0, raw_closing)
            closing_int = int(round(balance))

            if d == 6:
                proj_7d = closing_int
            elif d == 13:
                proj_14d = closing_int
            elif d == 29:
                proj_30d = closing_int

            trajectory.append(
                {
                    'date': sim_date.isoformat(),
                    'opening': round(opening, 1),
                    'demand': round(demand, 1),
                    'incoming_po': int(incoming),
                    'closing': round(balance, 1),
                }
            )

        # Extrapolate beyond 30 days if still in stock and demand > 0
        if estimated_stockout_date is None and avg_demand > 0.0:
            extra_days = int(balance / avg_demand)
            days_until_stockout = horizon_days + extra_days
            estimated_stockout_date = reference_date + timedelta(days=days_until_stockout)

        incoming_po_before_stockout = False
        if next_po_date is not None:
            if estimated_stockout_date is None or next_po_date <= estimated_stockout_date:
                incoming_po_before_stockout = True

        safety_breach_days = (
            (safety_breach_date - reference_date).days if safety_breach_date is not None else None
        )

        risk_level, attention = classify_stockout_risk(
            available_stock=avail,
            safety_stock=inv.safety_stock,
            reorder_level=inv.reorder_level,
            days_until_stockout=days_until_stockout,
            safety_breach_days=safety_breach_days,
            incoming_po_before_stockout=incoming_po_before_stockout,
        )
        risk_counts[risk_level] += 1

        explanation = build_deterministic_explanation(
            facility_id=inv.facility_id,
            facility_name=inv.facility.facility_name,
            medicine_name=inv.medicine.medicine_name,
            available_stock=avail,
            avg_demand=avg_demand,
            safety_stock=inv.safety_stock,
            safety_breach_date=safety_breach_date,
            estimated_stockout_date=estimated_stockout_date,
            days_until_stockout=days_until_stockout,
            next_po_date=next_po_date,
            next_po_quantity=next_po_qty,
            incoming_po_before_stockout=incoming_po_before_stockout,
        )

        prediction_objs.append(
            StockoutPrediction(
                facility_id=inv.facility_id,
                medicine_id=inv.medicine_id,
                reference_date=reference_date,
                current_stock=inv.current_stock,
                reserved_stock=inv.reserved_stock,
                available_stock=avail,
                safety_stock=inv.safety_stock,
                reorder_level=inv.reorder_level,
                avg_predicted_daily_demand=Decimal(f'{avg_demand:.2f}'),
                estimated_stockout_date=estimated_stockout_date,
                days_until_stockout=days_until_stockout,
                safety_breach_date=safety_breach_date,
                projected_stock_7d=proj_7d,
                projected_stock_14d=proj_14d,
                projected_stock_30d=proj_30d,
                incoming_po_before_stockout=incoming_po_before_stockout,
                next_po_date=next_po_date,
                next_po_quantity=next_po_qty,
                risk_level=risk_level,
                recommended_attention=attention,
                explanation=explanation,
                daily_projection_json=trajectory,
                generated_at=now_ts,
            )
        )

    with transaction.atomic():
        StockoutPrediction.objects.bulk_create(
            prediction_objs,
            batch_size=500,
            update_conflicts=True,
            unique_fields=['facility', 'medicine'],
            update_fields=[
                'reference_date',
                'current_stock',
                'reserved_stock',
                'available_stock',
                'safety_stock',
                'reorder_level',
                'avg_predicted_daily_demand',
                'estimated_stockout_date',
                'days_until_stockout',
                'safety_breach_date',
                'projected_stock_7d',
                'projected_stock_14d',
                'projected_stock_30d',
                'incoming_po_before_stockout',
                'next_po_date',
                'next_po_quantity',
                'risk_level',
                'recommended_attention',
                'explanation',
                'daily_projection_json',
                'generated_at',
            ],
        )

    return {
        'reference_date': reference_date,
        'pairs_evaluated': len(prediction_objs),
        'risk_counts': risk_counts,
    }

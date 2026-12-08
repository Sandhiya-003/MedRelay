from datetime import date, timedelta

import numpy as np
import pandas as pd
from django.db.models import Count

from forecasting.models import ConsumptionHistory


def load_consumption_dataframe(
    *,
    reference_date: date,
    lookback_days: int | None = None,
) -> pd.DataFrame:
    """Load ConsumptionHistory strictly prior to reference_date into a clean DataFrame.

    Raises no future-leakage: only rows with consumption_date < reference_date are returned.
    Missing dates are NOT silently filled with zeros because zero-demand days are
    explicitly recorded in the dataset.
    """
    qs = ConsumptionHistory.objects.filter(consumption_date__lt=reference_date)
    if lookback_days is not None:
        start_date = reference_date - timedelta(days=lookback_days)
        qs = qs.filter(consumption_date__gte=start_date)

    rows = qs.values(
        'facility_id',
        'medicine_id',
        'consumption_date',
        'quantity_consumed',
        'day_of_week',
        'demand_category',
    ).order_by('facility_id', 'medicine_id', 'consumption_date')

    df = pd.DataFrame.from_records(rows)
    if df.empty:
        return pd.DataFrame(
            columns=[
                'facility_id',
                'medicine_id',
                'consumption_date',
                'quantity_consumed',
                'day_of_week',
                'demand_category',
            ]
        )

    df['consumption_date'] = pd.to_datetime(df['consumption_date'])
    df['quantity_consumed'] = pd.to_numeric(df['quantity_consumed'], errors='coerce')
    return df


def analyse_consumption_history(reference_date: date) -> dict:
    """Run comprehensive data quality, seasonality, and demand-pattern analysis."""
    df = load_consumption_dataframe(reference_date=reference_date)
    if df.empty:
        return {
            'total_records': 0,
            'min_date': None,
            'max_date': None,
            'calendar_days': 0,
            'pair_count': 0,
            'missing_date_slots': 0,
            'duplicate_pairs': 0,
            'negative_or_invalid_count': 0,
            'zero_demand_rows': 0,
            'zero_demand_share': 0.0,
            'intermittent_pairs': 0,
            'spike_rows': 0,
            'demand_categories': [],
            'weekday_profile': [],
            'top_facilities': [],
            'top_medicines': [],
        }

    total_records = int(len(df))
    min_date = df['consumption_date'].min().date()
    max_date = df['consumption_date'].max().date()
    calendar_days = (max_date - min_date).days + 1
    pair_count = int(df.groupby(['facility_id', 'medicine_id']).ngroups)
    expected_slots = pair_count * calendar_days
    missing_date_slots = max(0, expected_slots - total_records)

    duplicate_pairs = int(
        df.duplicated(subset=['facility_id', 'medicine_id', 'consumption_date']).sum()
    )
    invalid_mask = df['quantity_consumed'].isna() | (df['quantity_consumed'] < 0)
    negative_or_invalid_count = int(invalid_mask.sum())

    zero_mask = df['quantity_consumed'] == 0
    zero_demand_rows = int(zero_mask.sum())
    zero_demand_share = round(zero_demand_rows / total_records, 4)

    # Intermittent-demand pairs: > 25% zero-consumption days
    pair_zero_share = df.assign(is_zero=zero_mask).groupby(['facility_id', 'medicine_id'])['is_zero'].mean()
    intermittent_pairs = int((pair_zero_share > 0.25).sum())

    # Unusual consumption spikes: quantity > pair_mean + 3 * pair_std (with std > 0)
    pair_stats = df.groupby(['facility_id', 'medicine_id'])['quantity_consumed'].transform('mean')
    pair_std = df.groupby(['facility_id', 'medicine_id'])['quantity_consumed'].transform('std').fillna(0.0)
    spike_mask = (pair_std > 0) & (df['quantity_consumed'] > pair_stats + 3.0 * pair_std)
    spike_rows = int(spike_mask.sum())

    cat_summary = (
        df.assign(is_zero=zero_mask)
        .groupby('demand_category', as_index=False)
        .agg(
            rows=('quantity_consumed', 'count'),
            mean_qty=('quantity_consumed', 'mean'),
            zero_share=('is_zero', 'mean'),
        )
        .sort_values('rows', ascending=False)
    )
    demand_categories = [
        {
            'demand_category': row['demand_category'],
            'rows': int(row['rows']),
            'mean_qty': round(float(row['mean_qty']), 2),
            'zero_share': round(float(row['zero_share']), 4),
        }
        for _, row in cat_summary.iterrows()
    ]

    weekday_order = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
    wd = (
        df.groupby('day_of_week', as_index=False)['quantity_consumed']
        .mean()
        .set_index('day_of_week')
        .reindex(weekday_order)
        .reset_index()
    )
    weekday_profile = [
        {
            'day_of_week': row['day_of_week'],
            'mean_qty': round(float(row['quantity_consumed']), 2) if not np.isnan(row['quantity_consumed']) else 0.0,
        }
        for _, row in wd.iterrows()
    ]

    fac_summary = (
        df.groupby('facility_id', as_index=False)['quantity_consumed']
        .agg(['count', 'sum', 'mean'])
        .reset_index()
        .sort_values('sum', ascending=False)
        .head(5)
    )
    top_facilities = [
        {
            'facility_id': row['facility_id'],
            'total_qty': int(row['sum']),
            'mean_qty': round(float(row['mean']), 2),
        }
        for _, row in fac_summary.iterrows()
    ]

    med_summary = (
        df.groupby('medicine_id', as_index=False)['quantity_consumed']
        .agg(['count', 'sum', 'mean'])
        .reset_index()
        .sort_values('sum', ascending=False)
        .head(5)
    )
    top_medicines = [
        {
            'medicine_id': row['medicine_id'],
            'total_qty': int(row['sum']),
            'mean_qty': round(float(row['mean']), 2),
        }
        for _, row in med_summary.iterrows()
    ]

    return {
        'total_records': total_records,
        'min_date': min_date,
        'max_date': max_date,
        'calendar_days': calendar_days,
        'pair_count': pair_count,
        'missing_date_slots': missing_date_slots,
        'duplicate_pairs': duplicate_pairs,
        'negative_or_invalid_count': negative_or_invalid_count,
        'zero_demand_rows': zero_demand_rows,
        'zero_demand_share': zero_demand_share,
        'intermittent_pairs': intermittent_pairs,
        'spike_rows': spike_rows,
        'demand_categories': demand_categories,
        'weekday_profile': weekday_profile,
        'top_facilities': top_facilities,
        'top_medicines': top_medicines,
    }

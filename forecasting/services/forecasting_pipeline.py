from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression

from forecasting.models import ForecastResult, ModelEvaluation
from forecasting.services.data_analysis import load_consumption_dataframe

FEATURE_COLUMNS = [
    'day_of_week_num',
    'month',
    'week_of_year',
    'lag_1',
    'lag_7',
    'lag_14',
    'roll_mean_7',
    'roll_mean_14',
    'roll_mean_30',
]

MODEL_VERSION = 'v1'
ARTIFACTS_DIR = Path(settings.BASE_DIR) / 'forecasting' / 'artifacts'


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """Compute MAE, RMSE, and WAPE on non-negative predictions.

    WAPE = sum(|y_true - y_pred|) / sum(y_true) handles zero-demand days cleanly
    without division-by-zero issues common in MAPE.
    """
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.clip(np.asarray(y_pred, dtype=float), 0.0, None)
    errors = np.abs(y_true - y_pred)
    mae = float(np.mean(errors))
    rmse = float(np.sqrt(np.mean((y_true - y_pred) ** 2)))
    total_actual = float(np.sum(y_true))
    wape = float(np.sum(errors) / total_actual) if total_actual > 0.0 else 0.0
    return {'mae': mae, 'rmse': rmse, 'wape': wape}


def build_lag_and_calendar_features(df: pd.DataFrame) -> pd.DataFrame:
    """Build strictly causal (leak-free) lag, rolling, and calendar features.

    Every lag and rolling statistic for date `t` uses only observations at `<= t - 1`.
    """
    if df.empty:
        return df.copy()

    work = df.sort_values(['facility_id', 'medicine_id', 'consumption_date']).copy()
    work['consumption_date'] = pd.to_datetime(work['consumption_date'])

    work['day_of_week_num'] = work['consumption_date'].dt.dayofweek
    work['month'] = work['consumption_date'].dt.month
    work['week_of_year'] = work['consumption_date'].dt.isocalendar().week.astype(int)

    grouped = work.groupby(['facility_id', 'medicine_id'], sort=False)['quantity_consumed']
    work['lag_1'] = grouped.shift(1)
    work['lag_7'] = grouped.shift(7)
    work['lag_14'] = grouped.shift(14)

    # Shift by 1 before rolling so target date t is never included in its own rolling mean
    shifted = grouped.shift(1)
    work['roll_mean_7'] = shifted.groupby([work['facility_id'], work['medicine_id']], sort=False).transform(
        lambda s: s.rolling(7, min_periods=1).mean()
    )
    work['roll_mean_14'] = shifted.groupby([work['facility_id'], work['medicine_id']], sort=False).transform(
        lambda s: s.rolling(14, min_periods=1).mean()
    )
    work['roll_mean_30'] = shifted.groupby([work['facility_id'], work['medicine_id']], sort=False).transform(
        lambda s: s.rolling(30, min_periods=1).mean()
    )

    return work


def split_chronological(
    featured_df: pd.DataFrame,
    *,
    test_days: int = 30,
    val_days: int = 30,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split time-series observations chronologically into train, validation, and test sets."""
    if featured_df.empty:
        empty = featured_df.copy()
        return empty, empty, empty

    clean = featured_df.dropna(subset=['lag_1', 'lag_7', 'lag_14', 'roll_mean_7', 'roll_mean_14', 'roll_mean_30']).copy()
    if clean.empty:
        return clean, clean, clean

    max_date = clean['consumption_date'].max()
    min_date = clean['consumption_date'].min()
    total_days = (max_date - min_date).days + 1

    # Adapt split sizes gracefully on smaller synthetic test fixtures
    eff_test_days = min(test_days, max(1, total_days // 4))
    eff_val_days = min(val_days, max(1, total_days // 4))

    test_start = max_date - pd.Timedelta(days=eff_test_days - 1)
    val_start = test_start - pd.Timedelta(days=eff_val_days)

    train_df = clean[clean['consumption_date'] < val_start].copy()
    val_df = clean[(clean['consumption_date'] >= val_start) & (clean['consumption_date'] < test_start)].copy()
    test_df = clean[clean['consumption_date'] >= test_start].copy()

    return train_df, val_df, test_df


class MovingAverageBaseline:
    """14-day trailing moving average baseline model."""

    def fit(self, X, y):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.clip(X['roll_mean_14'].to_numpy(dtype=float), 0.0, None)


def _get_candidate_models() -> list[tuple[str, object]]:
    candidates: list[tuple[str, object]] = [
        ('MovingAverageBaseline', MovingAverageBaseline()),
        ('LinearRegression', LinearRegression()),
        (
            'RandomForestRegressor',
            RandomForestRegressor(
                n_estimators=40,
                max_depth=12,
                min_samples_leaf=5,
                n_jobs=-1,
                random_state=42,
            ),
        ),
    ]
    try:
        from xgboost import XGBRegressor

        candidates.append(
            (
                'XGBRegressor',
                XGBRegressor(
                    n_estimators=60,
                    max_depth=6,
                    learning_rate=0.08,
                    subsample=0.8,
                    random_state=42,
                    n_jobs=-1,
                ),
            )
        )
    except ImportError:
        pass
    return candidates


def train_and_evaluate_models(reference_date: date, *, test_days: int = 30, val_days: int = 30) -> dict:
    """Train candidate models chronologically, evaluate on holdout, and persist best model."""
    df = load_consumption_dataframe(reference_date=reference_date)
    if df.empty:
        raise ValueError('No consumption history found prior to reference_date.')

    featured = build_lag_and_calendar_features(df)
    train_df, val_df, test_df = split_chronological(featured, test_days=test_days, val_days=val_days)

    if train_df.empty or test_df.empty:
        raise ValueError('Insufficient consumption history to form chronological train/test splits.')

    # Combine train + val for final fit after verifying chronological split
    fit_df = pd.concat([train_df, val_df], ignore_index=True) if not val_df.empty else train_df
    X_train = fit_df[FEATURE_COLUMNS]
    y_train = fit_df['quantity_consumed'].to_numpy(dtype=float)

    X_test = test_df[FEATURE_COLUMNS]
    y_test = test_df['quantity_consumed'].to_numpy(dtype=float)

    train_start = fit_df['consumption_date'].min().date()
    train_end = fit_df['consumption_date'].max().date()
    eval_start = test_df['consumption_date'].min().date()
    eval_end = test_df['consumption_date'].max().date()

    results = []
    fitted_models = {}

    for model_name, estimator in _get_candidate_models():
        estimator.fit(X_train, y_train)
        preds = np.clip(estimator.predict(X_test), 0.0, None)
        metrics = compute_metrics(y_test, preds)
        results.append(
            {
                'model_name': model_name,
                'mae': metrics['mae'],
                'rmse': metrics['rmse'],
                'wape': metrics['wape'],
            }
        )
        fitted_models[model_name] = estimator

    results.sort(key=lambda r: (r['wape'], r['mae']))
    best_name = results[0]['model_name']

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    artifact_path = ARTIFACTS_DIR / 'best_model.joblib'
    joblib.dump(
        {
            'model_name': best_name,
            'model_version': MODEL_VERSION,
            'estimator': fitted_models[best_name],
            'feature_columns': FEATURE_COLUMNS,
            'trained_until': eval_end.isoformat(),
        },
        artifact_path,
    )

    with transaction.atomic():
        ModelEvaluation.objects.filter(
            evaluation_scope='global',
            evaluation_period_start=eval_start,
            evaluation_period_end=eval_end,
        ).update(is_best_model=False)

        for row in results:
            ModelEvaluation.objects.update_or_create(
                model_name=row['model_name'],
                model_version=MODEL_VERSION,
                evaluation_scope='global',
                evaluation_period_start=eval_start,
                evaluation_period_end=eval_end,
                defaults={
                    'mae': Decimal(f"{row['mae']:.4f}"),
                    'rmse': Decimal(f"{row['rmse']:.4f}"),
                    'wape': Decimal(f"{row['wape']:.4f}"),
                    'training_period_start': train_start,
                    'training_period_end': train_end,
                    'sample_count': len(test_df),
                    'is_best_model': (row['model_name'] == best_name),
                },
            )

    return {
        'best_model': best_name,
        'results': results,
        'train_start': train_start,
        'train_end': train_end,
        'eval_start': eval_start,
        'eval_end': eval_end,
        'test_samples': len(test_df),
        'artifact_path': str(artifact_path),
    }


def _load_best_estimator():
    artifact_path = ARTIFACTS_DIR / 'best_model.joblib'
    if artifact_path.is_file():
        payload = joblib.load(artifact_path)
        return payload['model_name'], payload['model_version'], payload['estimator']
    return 'MovingAverageBaseline', MODEL_VERSION, MovingAverageBaseline()


def generate_forecasts(reference_date: date, *, horizon_days: int = 30) -> dict:
    """Generate non-negative multi-step daily forecasts for all facility-medicine pairs."""
    df = load_consumption_dataframe(reference_date=reference_date, lookback_days=45)
    if df.empty:
        raise ValueError('No recent consumption history found to seed multi-step forecasts.')

    model_name, model_version, estimator = _load_best_estimator()

    # Build a 30-day rolling history array per (facility_id, medicine_id)
    pairs = []
    histories = []
    for (fid, mid), grp in df.sort_values('consumption_date').groupby(['facility_id', 'medicine_id'], sort=True):
        vals = grp['quantity_consumed'].to_numpy(dtype=float)
        if len(vals) < 30:
            pad = np.full(30 - len(vals), float(np.mean(vals)) if len(vals) > 0 else 0.0, dtype=float)
            vals = np.concatenate([pad, vals])
        else:
            vals = vals[-30:]
        pairs.append((fid, mid))
        histories.append(vals.tolist())

    history_matrix = np.array(histories, dtype=float)  # shape: (n_pairs, 30)
    now_ts = timezone.now()
    forecast_objs: list[ForecastResult] = []

    for step in range(horizon_days):
        target_date = reference_date + timedelta(days=step)
        if step < 7:
            horizon_bucket = 7
        elif step < 14:
            horizon_bucket = 14
        else:
            horizon_bucket = 30

        X_step = pd.DataFrame(
            {
                'day_of_week_num': np.full(len(pairs), target_date.weekday(), dtype=int),
                'month': np.full(len(pairs), target_date.month, dtype=int),
                'week_of_year': np.full(len(pairs), target_date.isocalendar().week, dtype=int),
                'lag_1': history_matrix[:, -1],
                'lag_7': history_matrix[:, -7],
                'lag_14': history_matrix[:, -14],
                'roll_mean_7': np.mean(history_matrix[:, -7:], axis=1),
                'roll_mean_14': np.mean(history_matrix[:, -14:], axis=1),
                'roll_mean_30': np.mean(history_matrix[:, -30:], axis=1),
            }
        )

        preds = np.clip(estimator.predict(X_step), 0.0, None)

        # Slide window forward by 1 day with predicted values
        history_matrix = np.column_stack([history_matrix[:, 1:], preds])

        for idx, (fid, mid) in enumerate(pairs):
            forecast_objs.append(
                ForecastResult(
                    facility_id=fid,
                    medicine_id=mid,
                    forecast_date=target_date,
                    predicted_daily_consumption=Decimal(f'{float(preds[idx]):.2f}'),
                    forecast_horizon=horizon_bucket,
                    model_name=model_name,
                    model_version=model_version,
                    generated_at=now_ts,
                )
            )

    with transaction.atomic():
        ForecastResult.objects.bulk_create(
            forecast_objs,
            batch_size=2000,
            update_conflicts=True,
            unique_fields=['facility', 'medicine', 'forecast_date'],
            update_fields=[
                'predicted_daily_consumption',
                'forecast_horizon',
                'model_name',
                'model_version',
                'generated_at',
            ],
        )

    return {
        'model_name': model_name,
        'model_version': model_version,
        'pairs_forecasted': len(pairs),
        'horizon_days': horizon_days,
        'records_upserted': len(forecast_objs),
        'start_date': reference_date,
        'end_date': reference_date + timedelta(days=horizon_days - 1),
    }

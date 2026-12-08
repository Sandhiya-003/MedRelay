from django.db import models


class ConsumptionHistory(models.Model):
    """Historical daily consumption per facility and medicine."""

    consumption_id = models.CharField(max_length=20, primary_key=True)
    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='consumption_history',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.PROTECT,
        related_name='consumption_history',
    )
    consumption_date = models.DateField(db_index=True)
    quantity_consumed = models.PositiveIntegerField()
    day_of_week = models.CharField(max_length=16)
    demand_category = models.CharField(max_length=32, db_index=True)

    class Meta:
        ordering = ['-consumption_date', 'facility_id', 'medicine_id']
        verbose_name_plural = 'consumption history'
        constraints = [
            models.UniqueConstraint(
                fields=['facility', 'medicine', 'consumption_date'],
                name='uniq_consumption_fac_med_date',
            ),
        ]
        indexes = [
            models.Index(
                fields=['facility', 'medicine', '-consumption_date'],
                name='cons_fac_med_date_idx',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.consumption_id} ({self.facility_id}/{self.medicine_id} @ {self.consumption_date})'


class ModelEvaluation(models.Model):
    """Chronological holdout evaluation metrics for forecasting models."""

    model_name = models.CharField(max_length=64, db_index=True)
    model_version = models.CharField(max_length=32, default='v1')
    evaluation_scope = models.CharField(max_length=100, default='global')
    mae = models.DecimalField(max_digits=12, decimal_places=4)
    rmse = models.DecimalField(max_digits=12, decimal_places=4)
    wape = models.DecimalField(max_digits=10, decimal_places=4)
    training_period_start = models.DateField()
    training_period_end = models.DateField()
    evaluation_period_start = models.DateField()
    evaluation_period_end = models.DateField()
    sample_count = models.PositiveIntegerField(default=0)
    is_best_model = models.BooleanField(default=False, db_index=True)
    evaluated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['wape', 'mae', 'model_name']
        constraints = [
            models.UniqueConstraint(
                fields=[
                    'model_name',
                    'model_version',
                    'evaluation_scope',
                    'evaluation_period_start',
                    'evaluation_period_end',
                ],
                name='uniq_model_eval_run',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.model_name} ({self.model_version}) · WAPE={self.wape}'

    @property
    def wape_percent(self) -> float:
        return round(float(self.wape) * 100.0, 2)


class ForecastResult(models.Model):
    """Predicted daily consumption per facility-medicine pair."""

    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.CASCADE,
        related_name='forecast_results',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.CASCADE,
        related_name='forecast_results',
    )
    forecast_date = models.DateField(db_index=True)
    predicted_daily_consumption = models.DecimalField(max_digits=12, decimal_places=2)
    forecast_horizon = models.PositiveIntegerField(db_index=True)
    model_name = models.CharField(max_length=64)
    model_version = models.CharField(max_length=32, default='v1')
    generated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['facility_id', 'medicine_id', 'forecast_date']
        constraints = [
            models.UniqueConstraint(
                fields=['facility', 'medicine', 'forecast_date'],
                name='uniq_forecast_fac_med_date',
            ),
        ]
        indexes = [
            models.Index(
                fields=['facility', 'medicine', 'forecast_horizon', 'forecast_date'],
                name='fcst_fac_med_hor_date_idx',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.facility_id}/{self.medicine_id} @ {self.forecast_date}: {self.predicted_daily_consumption}'


class StockoutPrediction(models.Model):
    """Deterministic inventory projection and stockout risk assessment."""

    class RiskLevel(models.TextChoices):
        CRITICAL = 'Critical', 'Critical'
        HIGH = 'High', 'High'
        MEDIUM = 'Medium', 'Medium'
        LOW = 'Low', 'Low'

    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.CASCADE,
        related_name='stockout_predictions',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.CASCADE,
        related_name='stockout_predictions',
    )
    reference_date = models.DateField()
    current_stock = models.PositiveIntegerField()
    reserved_stock = models.PositiveIntegerField()
    available_stock = models.PositiveIntegerField()
    safety_stock = models.PositiveIntegerField()
    reorder_level = models.PositiveIntegerField()
    avg_predicted_daily_demand = models.DecimalField(max_digits=10, decimal_places=2)
    estimated_stockout_date = models.DateField(null=True, blank=True, db_index=True)
    days_until_stockout = models.IntegerField(null=True, blank=True, db_index=True)
    safety_breach_date = models.DateField(null=True, blank=True)
    projected_stock_7d = models.IntegerField()
    projected_stock_14d = models.IntegerField()
    projected_stock_30d = models.IntegerField()
    incoming_po_before_stockout = models.BooleanField(default=False)
    next_po_date = models.DateField(null=True, blank=True)
    next_po_quantity = models.PositiveIntegerField(default=0)
    risk_level = models.CharField(
        max_length=16,
        choices=RiskLevel.choices,
        db_index=True,
    )
    recommended_attention = models.CharField(max_length=120)
    explanation = models.TextField()
    daily_projection_json = models.JSONField(default=list, blank=True)
    generated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['days_until_stockout', 'facility_id', 'medicine_id']
        constraints = [
            models.UniqueConstraint(
                fields=['facility', 'medicine'],
                name='uniq_stockout_fac_med',
            ),
        ]
        indexes = [
            models.Index(fields=['risk_level', 'days_until_stockout'], name='stockout_risk_days_idx'),
        ]

    def __str__(self) -> str:
        return f'{self.facility_id}/{self.medicine_id} [{self.risk_level}]'

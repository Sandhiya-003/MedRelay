from django.contrib import admin

from .models import ConsumptionHistory, ForecastResult, ModelEvaluation, StockoutPrediction


@admin.register(ConsumptionHistory)
class ConsumptionHistoryAdmin(admin.ModelAdmin):
    list_display = (
        'consumption_id',
        'facility',
        'medicine',
        'consumption_date',
        'quantity_consumed',
        'demand_category',
    )
    list_filter = ('demand_category', 'facility')
    search_fields = ('consumption_id', 'facility__facility_name', 'medicine__medicine_name')
    raw_id_fields = ('facility', 'medicine')


@admin.register(ModelEvaluation)
class ModelEvaluationAdmin(admin.ModelAdmin):
    list_display = (
        'model_name',
        'model_version',
        'evaluation_scope',
        'mae',
        'rmse',
        'wape',
        'is_best_model',
        'evaluated_at',
    )
    list_filter = ('is_best_model', 'model_name')


@admin.register(ForecastResult)
class ForecastResultAdmin(admin.ModelAdmin):
    list_display = (
        'facility',
        'medicine',
        'forecast_date',
        'predicted_daily_consumption',
        'forecast_horizon',
        'model_name',
    )
    list_filter = ('forecast_horizon', 'model_name', 'facility')
    raw_id_fields = ('facility', 'medicine')


@admin.register(StockoutPrediction)
class StockoutPredictionAdmin(admin.ModelAdmin):
    list_display = (
        'facility',
        'medicine',
        'available_stock',
        'avg_predicted_daily_demand',
        'estimated_stockout_date',
        'days_until_stockout',
        'risk_level',
    )
    list_filter = ('risk_level', 'incoming_po_before_stockout', 'facility')
    search_fields = ('facility__facility_name', 'medicine__medicine_name')
    raw_id_fields = ('facility', 'medicine')

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
from django.test import TestCase
from django.urls import reverse

from facilities.models import Facility
from forecasting.models import ConsumptionHistory, ForecastResult, StockoutPrediction
from forecasting.services.forecasting_pipeline import (
    build_lag_and_calendar_features,
    generate_forecasts,
    split_chronological,
    train_and_evaluate_models,
)
from forecasting.services.stockout_engine import classify_stockout_risk, generate_stockout_predictions
from inventory.models import Inventory
from medicines.models import Medicine
from procurement.models import PurchaseOrder, Supplier


class ForecastingAndStockoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ref_date = date(2026, 12, 7)
        cls.facility = Facility.objects.create(
            facility_id='F950',
            facility_name='Forecast Test Hospital',
            facility_type='Government Hospital',
            city='Madurai',
            district='Madurai',
            state='Tamil Nadu',
            pincode='625001',
            latitude=Decimal('9.925200'),
            longitude=Decimal('78.119800'),
            contact_person='Dr. Forecast',
            operational_status='operational',
        )
        cls.med_a = Medicine.objects.create(
            medicine_id='M950',
            medicine_name='Amoxicillin 500 mg Capsule',
            generic_name='Amoxicillin',
            brand_name='',
            category='Antibiotics',
            dosage_form='capsule',
            strength='500 mg',
            unit_of_measure='capsule',
            storage_requirement='Ambient',
            essential_medicine_flag=True,
        )
        cls.med_b = Medicine.objects.create(
            medicine_id='M951',
            medicine_name='Metformin 500 mg Tablet',
            generic_name='Metformin',
            brand_name='',
            category='Antidiabetics',
            dosage_form='tablet',
            strength='500 mg',
            unit_of_measure='tablet',
            storage_requirement='Ambient',
            essential_medicine_flag=True,
        )
        cls.supplier = Supplier.objects.create(
            supplier_id='S950',
            supplier_name='Test Supplier',
            city='Chennai',
            state='Tamil Nadu',
            average_lead_time_days=4,
            minimum_order_quantity=25,
            supplier_status='active',
        )

        # Create 90 days of consumption history ending 2026-12-06
        rows = []
        idx = 1
        start = cls.ref_date - timedelta(days=90)
        for day_offset in range(90):
            d = start + timedelta(days=day_offset)
            for med, qty in ((cls.med_a, 20 + (day_offset % 5)), (cls.med_b, 10 + (day_offset % 3))):
                rows.append(
                    ConsumptionHistory(
                        consumption_id=f'C95{idx:05d}',
                        facility=cls.facility,
                        medicine=med,
                        consumption_date=d,
                        quantity_consumed=qty,
                        day_of_week=d.strftime('%A'),
                        demand_category='stable',
                    )
                )
                idx += 1
        ConsumptionHistory.objects.bulk_create(rows)

        # Inventory A: current 150, reserved 50 -> available 100, safety 80, reorder 140
        cls.inv_a = Inventory.objects.create(
            inventory_id='INV9501',
            facility=cls.facility,
            medicine=cls.med_a,
            current_stock=150,
            reserved_stock=50,
            minimum_stock_level=100,
            safety_stock=80,
            reorder_level=140,
            last_updated=date(2026, 12, 6),
        )
        # Inventory B: current 120, reserved 20 -> available 100, safety 60, reorder 120, with incoming PO before stockout
        cls.inv_b = Inventory.objects.create(
            inventory_id='INV9502',
            facility=cls.facility,
            medicine=cls.med_b,
            current_stock=120,
            reserved_stock=20,
            minimum_stock_level=80,
            safety_stock=60,
            reorder_level=120,
            last_updated=date(2026, 12, 6),
        )

        # Confirmed PO for med_b arriving in 3 days (before stockout at ~10 days)
        # Ordered 200, already received 50 -> outstanding 150
        PurchaseOrder.objects.create(
            purchase_order_id='PO95001',
            facility=cls.facility,
            supplier=cls.supplier,
            medicine=cls.med_b,
            order_date=date(2026, 12, 1),
            ordered_quantity=200,
            received_quantity=50,
            expected_delivery_date=cls.ref_date + timedelta(days=3),
            actual_delivery_date=None,
            order_status='partially_fulfilled',
            unit_price=Decimal('2.00'),
            delay_days=0,
        )

    def test_chronological_split_and_no_future_leakage(self):
        dates = pd.date_range('2026-09-01', periods=80, freq='D')
        df1 = pd.DataFrame(
            {
                'facility_id': ['F950'] * 80,
                'medicine_id': ['M950'] * 80,
                'consumption_date': dates,
                'quantity_consumed': np.arange(1, 81, dtype=float),
            }
        )
        df2 = df1.copy()
        # Mutate the final 20 days; earlier features must remain identical
        df2.loc[60:, 'quantity_consumed'] = 9999.0

        f1 = build_lag_and_calendar_features(df1)
        f2 = build_lag_and_calendar_features(df2)

        pd.testing.assert_frame_equal(f1.iloc[:60].reset_index(drop=True), f2.iloc[:60].reset_index(drop=True))

        train_df, val_df, test_df = split_chronological(f1, test_days=15, val_days=15)
        self.assertLess(train_df['consumption_date'].max(), val_df['consumption_date'].min())
        self.assertLess(val_df['consumption_date'].max(), test_df['consumption_date'].min())

    def test_pipeline_non_negative_forecasts_and_idempotency(self):
        eval_summary = train_and_evaluate_models(self.ref_date, test_days=15, val_days=15)
        self.assertIn(eval_summary['best_model'], ['MovingAverageBaseline', 'LinearRegression', 'RandomForestRegressor', 'XGBRegressor'])

        fcst_1 = generate_forecasts(self.ref_date, horizon_days=30)
        self.assertEqual(fcst_1['records_upserted'], 60)  # 2 pairs x 30 days
        self.assertFalse(ForecastResult.objects.filter(predicted_daily_consumption__lt=0).exists())

        # Re-run must not duplicate ForecastResult rows
        generate_forecasts(self.ref_date, horizon_days=30)
        self.assertEqual(ForecastResult.objects.count(), 60)

        # Stockout engine uses reserved stock (available = 100) and incoming PO outstanding qty (150)
        so_summary = generate_stockout_predictions(self.ref_date, horizon_days=30)
        self.assertEqual(so_summary['pairs_evaluated'], 2)

        # Re-run must not duplicate StockoutPrediction rows
        generate_stockout_predictions(self.ref_date, horizon_days=30)
        self.assertEqual(StockoutPrediction.objects.count(), 2)

        pred_a = StockoutPrediction.objects.get(facility=self.facility, medicine=self.med_a)
        pred_b = StockoutPrediction.objects.get(facility=self.facility, medicine=self.med_b)

        self.assertEqual(pred_a.available_stock, 100)
        self.assertIsNotNone(pred_a.safety_breach_date)
        self.assertIsNotNone(pred_a.estimated_stockout_date)
        self.assertFalse(pred_a.incoming_po_before_stockout)
        self.assertIn(pred_a.risk_level, ['Critical', 'High'])

        self.assertEqual(pred_b.available_stock, 100)
        self.assertTrue(pred_b.incoming_po_before_stockout)
        self.assertEqual(pred_b.next_po_quantity, 150)

    def test_risk_classification_rules(self):
        risk, _ = classify_stockout_risk(
            available_stock=0,
            safety_stock=50,
            reorder_level=100,
            days_until_stockout=0,
            safety_breach_days=0,
            incoming_po_before_stockout=False,
        )
        self.assertEqual(risk, 'Critical')

        risk_low, _ = classify_stockout_risk(
            available_stock=500,
            safety_stock=50,
            reorder_level=100,
            days_until_stockout=45,
            safety_breach_days=None,
            incoming_po_before_stockout=False,
        )
        self.assertEqual(risk_low, 'Low')

    def test_predictions_ui_and_medicine_forecast_chart(self):
        train_and_evaluate_models(self.ref_date, test_days=15, val_days=15)
        generate_forecasts(self.ref_date, horizon_days=30)
        generate_stockout_predictions(self.ref_date, horizon_days=30)

        resp_idx = self.client.get(reverse('forecasting:index'))
        self.assertEqual(resp_idx.status_code, 200)
        self.assertContains(resp_idx, 'Stock Predictions')

        resp_det = self.client.get(reverse('forecasting:detail', args=['F950', 'M950']))
        self.assertEqual(resp_det.status_code, 200)
        self.assertContains(resp_det, 'Risk Assessment Explanation')

        resp_med = self.client.get(reverse('medicines:detail', args=['M950']), {'horizon': '14'})
        self.assertEqual(resp_med.status_code, 200)
        self.assertContains(resp_med, 'Demand Forecast Visualization')

    def test_stockout_day_clamping_does_not_backlog_negative_debt(self):
        """Regression test for Phase 2 F009/M002 7-day projection audit.

        When stock hits 0 on Day 2 before a PO arrives on Day 6, unmet demand
        on stockout days (Days 2-5) must not carry forward as negative debt
        against the Day 6 PO delivery.
        """
        fcst_rows = []
        demands = [80.65, 82.15, 73.37, 74.03, 74.46, 59.97, 33.12]
        med_c = Medicine.objects.create(
            medicine_id='M952',
            medicine_name='Audit Test Medicine',
            generic_name='AuditGen',
            brand_name='',
            category='Antibiotics',
            dosage_form='tablet',
            strength='500 mg',
            unit_of_measure='tablet',
            storage_requirement='Ambient',
            essential_medicine_flag=True,
        )
        Inventory.objects.create(
            inventory_id='INV9503',
            facility=self.facility,
            medicine=med_c,
            current_stock=220,
            reserved_stock=11,
            minimum_stock_level=400,
            safety_stock=334,
            reorder_level=751,
            last_updated=date(2026, 12, 6),
        )
        PurchaseOrder.objects.create(
            purchase_order_id='PO95002',
            facility=self.facility,
            supplier=self.supplier,
            medicine=med_c,
            order_date=date(2026, 12, 1),
            ordered_quantity=2210,
            received_quantity=0,
            expected_delivery_date=self.ref_date + timedelta(days=6),
            actual_delivery_date=None,
            order_status='pending',
            unit_price=Decimal('10.00'),
            delay_days=0,
        )
        for d_idx in range(30):
            d = self.ref_date + timedelta(days=d_idx)
            qty = demands[d_idx] if d_idx < len(demands) else 70.0
            fcst_rows.append(
                ForecastResult(
                    facility=self.facility,
                    medicine=med_c,
                    forecast_date=d,
                    predicted_daily_consumption=Decimal(f'{qty:.2f}'),
                    forecast_horizon=7 if d_idx < 7 else (14 if d_idx < 14 else 30),
                    model_name='Test',
                    model_version='v1',
                )
            )
        ForecastResult.objects.bulk_create(fcst_rows)
        generate_stockout_predictions(self.ref_date, horizon_days=30)
        pred = StockoutPrediction.objects.get(facility=self.facility, medicine=med_c)
        self.assertEqual(pred.available_stock, 209)
        self.assertEqual(pred.days_until_stockout, 2)
        # Day 6: 0 + 2210 - 33.12 = 2176.88 -> 2177 (no negative debt from days 2-5)
        self.assertEqual(pred.projected_stock_7d, 2177)

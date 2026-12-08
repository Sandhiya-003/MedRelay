from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserFacilityAccess
from facilities.models import Facility
from forecasting.models import ConsumptionHistory, ForecastResult, StockoutPrediction
from forecasting.services.forecasting_pipeline import generate_forecasts, train_and_evaluate_models
from forecasting.services.stockout_engine import generate_stockout_predictions
from inventory.models import Inventory, MedicineBatch
from inventory.services.reconciliation import reconcile_inventory_and_batches
from medicines.models import Medicine
from procurement.models import ProcurementRecommendation, PurchaseOrder, Supplier
from procurement.services.procurement_workflow import (
    approve_recommendation,
    convert_to_purchase_order,
    generate_recommendations,
)
from procurement.services.requirement_engine import evaluate_facility_medicine_requirements
from redistribution.models import RedistributionProposal, TransportRoute
from redistribution.services.redistribution_engine import (
    approve_proposal,
    dispatch_proposal,
    generate_proposals,
    receive_proposal,
)


class EndToEndSupplyChainTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ref_date = date(2026, 12, 7)
        cls.admin_user = User.objects.create_superuser(
            username='e2e_admin',
            password='Password123!',
            email='e2e@example.com',
        )
        cls.fac_donor = Facility.objects.create(
            facility_id='F970',
            facility_name='E2E Donor Hub',
            facility_type='Medical College Hospital',
            city='Tiruchirappalli',
            district='Tiruchirappalli',
            state='Tamil Nadu',
            pincode='620001',
            latitude=Decimal('10.805000'),
            longitude=Decimal('78.685600'),
            contact_person='Dr. E2E Donor',
            operational_status='operational',
        )
        cls.fac_recip = Facility.objects.create(
            facility_id='F971',
            facility_name='E2E Recipient Hospital',
            facility_type='Government Hospital',
            city='Madurai',
            district='Madurai',
            state='Tamil Nadu',
            pincode='625001',
            latitude=Decimal('9.925200'),
            longitude=Decimal('78.119800'),
            contact_person='Dr. E2E Recip',
            operational_status='operational',
        )
        cls.fac_isolated = Facility.objects.create(
            facility_id='F972',
            facility_name='E2E Isolated Clinic',
            facility_type='Primary Health Centre',
            city='Erode',
            district='Erode',
            state='Tamil Nadu',
            pincode='638001',
            latitude=Decimal('11.341000'),
            longitude=Decimal('77.717200'),
            contact_person='Dr. E2E Isolated',
            operational_status='operational',
        )

        cls.med_red = Medicine.objects.create(
            medicine_id='M970',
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
        cls.med_proc = Medicine.objects.create(
            medicine_id='M971',
            medicine_name='Ceftriaxone 1 g Vial',
            generic_name='Ceftriaxone',
            brand_name='',
            category='Antibiotics',
            dosage_form='injection',
            strength='1 g',
            unit_of_measure='vial',
            storage_requirement='Ambient',
            essential_medicine_flag=True,
        )

        cls.supplier = Supplier.objects.create(
            supplier_id='S970',
            supplier_name='E2E Pharma',
            city='Chennai',
            state='Tamil Nadu',
            average_lead_time_days=4,
            minimum_order_quantity=50,
            supplier_status='active',
        )
        cls.po_seed = PurchaseOrder.objects.create(
            purchase_order_id='PO97001',
            facility=cls.fac_donor,
            supplier=cls.supplier,
            medicine=cls.med_red,
            order_date=date(2026, 9, 1),
            ordered_quantity=1500,
            received_quantity=1500,
            expected_delivery_date=date(2026, 9, 5),
            actual_delivery_date=date(2026, 9, 5),
            order_status='completed',
            unit_price=Decimal('2.00'),
            delay_days=0,
        )
        PurchaseOrder.objects.create(
            purchase_order_id='PO97002',
            facility=cls.fac_recip,
            supplier=cls.supplier,
            medicine=cls.med_proc,
            order_date=date(2026, 9, 1),
            ordered_quantity=200,
            received_quantity=200,
            expected_delivery_date=date(2026, 9, 5),
            actual_delivery_date=date(2026, 9, 5),
            order_status='completed',
            unit_price=Decimal('25.00'),
            delay_days=0,
        )

        # 60 days consumption history (10/day)
        cons = []
        idx = 1
        start = cls.ref_date - timedelta(days=60)
        for d_off in range(60):
            d = start + timedelta(days=d_off)
            for fac in (cls.fac_donor, cls.fac_recip, cls.fac_isolated):
                for med in (cls.med_red, cls.med_proc):
                    cons.append(
                        ConsumptionHistory(
                            consumption_id=f'C97{idx:05d}',
                            facility=fac,
                            medicine=med,
                            consumption_date=d,
                            quantity_consumed=10,
                            day_of_week=d.strftime('%A'),
                            demand_category='stable',
                        )
                    )
                    idx += 1
        ConsumptionHistory.objects.bulk_create(cons)

        # Inventories for med_red: donor has 1000 usable, recip has 20 usable -> resolved by redistribution!
        Inventory.objects.create(
            inventory_id='INV9701',
            facility=cls.fac_donor,
            medicine=cls.med_red,
            current_stock=1000,
            reserved_stock=0,
            minimum_stock_level=120,
            safety_stock=80,
            reorder_level=160,
            last_updated=date(2026, 12, 6),
        )
        MedicineBatch.objects.create(
            batch_id='B97001',
            facility=cls.fac_donor,
            medicine=cls.med_red,
            batch_number='M970-E2E-01',
            quantity_received=1000,
            quantity_remaining=1000,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=90),
            received_date=date(2026, 9, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('2.00'),
            batch_status='active',
            purchase_order=cls.po_seed,
        )
        Inventory.objects.create(
            inventory_id='INV9702',
            facility=cls.fac_recip,
            medicine=cls.med_red,
            current_stock=20,
            reserved_stock=0,
            minimum_stock_level=100,
            safety_stock=60,
            reorder_level=140,
            last_updated=date(2026, 12, 6),
        )
        MedicineBatch.objects.create(
            batch_id='B97002',
            facility=cls.fac_recip,
            medicine=cls.med_red,
            batch_number='M970-E2E-02',
            quantity_received=20,
            quantity_remaining=20,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=60),
            received_date=date(2026, 9, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('2.00'),
            batch_status='active',
            purchase_order=cls.po_seed,
        )

        # Inventories for med_proc: NO donor has surplus (donor 50, recip 10, isolated 10) -> requires procurement!
        # Also attach expired & quarantined batches at recip to verify exclusion.
        Inventory.objects.create(
            inventory_id='INV9703',
            facility=cls.fac_donor,
            medicine=cls.med_proc,
            current_stock=50,
            reserved_stock=0,
            minimum_stock_level=100,
            safety_stock=80,
            reorder_level=140,
            last_updated=date(2026, 12, 6),
        )
        MedicineBatch.objects.create(
            batch_id='B97003',
            facility=cls.fac_donor,
            medicine=cls.med_proc,
            batch_number='M971-E2E-01',
            quantity_received=50,
            quantity_remaining=50,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=90),
            received_date=date(2026, 9, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('25.00'),
            batch_status='active',
            purchase_order=cls.po_seed,
        )
        Inventory.objects.create(
            inventory_id='INV9704',
            facility=cls.fac_recip,
            medicine=cls.med_proc,
            current_stock=10,
            reserved_stock=0,
            minimum_stock_level=80,
            safety_stock=50,
            reorder_level=120,
            last_updated=date(2026, 12, 6),
            quarantined_stock=30,
            expired_stock_pending_disposal=25,
        )
        MedicineBatch.objects.create(
            batch_id='B97004',
            facility=cls.fac_recip,
            medicine=cls.med_proc,
            batch_number='M971-E2E-ACT',
            quantity_received=10,
            quantity_remaining=10,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=90),
            received_date=date(2026, 9, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('25.00'),
            batch_status='active',
            purchase_order=cls.po_seed,
        )
        MedicineBatch.objects.create(
            batch_id='B97005',
            facility=cls.fac_recip,
            medicine=cls.med_proc,
            batch_number='M971-E2E-QUAR',
            quantity_received=30,
            quantity_remaining=30,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=90),
            received_date=date(2026, 9, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('25.00'),
            batch_status='quarantined',
            quarantine_reason='Damaged seal',
            purchase_order=cls.po_seed,
        )
        MedicineBatch.objects.create(
            batch_id='B97006',
            facility=cls.fac_recip,
            medicine=cls.med_proc,
            batch_number='M971-E2E-EXP',
            quantity_received=25,
            quantity_remaining=25,
            manufacturing_date=date(2024, 1, 1),
            expiry_date=cls.ref_date - timedelta(days=10),
            received_date=date(2024, 5, 1),
            supplier=cls.supplier,
            unit_cost=Decimal('25.00'),
            batch_status='expired',
            purchase_order=cls.po_seed,
        )

        # Isolated clinic has suspended route -> med_red shortage remains unresolved!
        Inventory.objects.create(
            inventory_id='INV9705',
            facility=cls.fac_isolated,
            medicine=cls.med_red,
            current_stock=5,
            reserved_stock=0,
            minimum_stock_level=80,
            safety_stock=50,
            reorder_level=100,
            last_updated=date(2026, 12, 6),
        )
        MedicineBatch.objects.create(
            batch_id='B97007',
            facility=cls.fac_isolated,
            medicine=cls.med_red,
            batch_number='M970-E2E-ISO',
            quantity_received=5,
            quantity_remaining=5,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=90),
            received_date=date(2026, 9, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('2.00'),
            batch_status='active',
            purchase_order=cls.po_seed,
        )

        TransportRoute.objects.create(
            route_id='R970',
            source_facility=cls.fac_donor,
            destination_facility=cls.fac_recip,
            distance_km=Decimal('120.00'),
            estimated_transport_hours=Decimal('4.00'),
            transport_cost=Decimal('1200.00'),
            transport_mode='road_van',
            route_status='active',
        )
        TransportRoute.objects.create(
            route_id='R971',
            source_facility=cls.fac_donor,
            destination_facility=cls.fac_isolated,
            distance_km=Decimal('180.00'),
            estimated_transport_hours=Decimal('6.00'),
            transport_cost=Decimal('1800.00'),
            transport_mode='road_van',
            route_status='suspended',
        )

    def test_end_to_end_scenarios_a_b_c_d_and_reconciliation(self):
        # 1. Pipeline: Train -> Forecast -> Stockout
        train_and_evaluate_models(self.ref_date, test_days=10, val_days=10)
        generate_forecasts(self.ref_date, horizon_days=30)
        generate_stockout_predictions(self.ref_date, horizon_days=30)

        # Verify reconciliation before transfers
        rec_before = reconcile_inventory_and_batches(self.ref_date)
        self.assertTrue(rec_before['is_reconciled'])

        # 2. Scenario A: Redistribution resolves F971/M970, while F972/M970 (suspended route) stays unresolved (Scenario D)
        red_summary = generate_proposals(reference_date=self.ref_date)
        self.assertGreaterEqual(red_summary['proposals_created'], 1)
        self.assertFalse(
            RedistributionProposal.objects.filter(destination_facility=self.fac_isolated).exists()
        )

        prop = RedistributionProposal.objects.get(
            source_facility=self.fac_donor,
            destination_facility=self.fac_recip,
            medicine=self.med_red,
        )
        approve_proposal(proposal_id=prop.proposal_id, actor=self.admin_user)
        dispatch_proposal(proposal_id=prop.proposal_id, actor=self.admin_user)
        receive_proposal(proposal_id=prop.proposal_id, actor=self.admin_user)

        # Verify reconciliation AFTER dispatch + receipt (no double counting, 0 mismatches)
        rec_after = reconcile_inventory_and_batches(self.ref_date)
        self.assertTrue(rec_after['is_reconciled'])

        # Re-run stockout prediction: F971/M970 risk is no longer Critical
        generate_stockout_predictions(self.ref_date, horizon_days=30)
        updated_pred = StockoutPrediction.objects.get(facility=self.fac_recip, medicine=self.med_red)
        self.assertEqual(updated_pred.available_stock, 20 + prop.proposed_quantity)

        # 3. Scenario B & C: F971/M971 has no donor surplus, and expired/quarantined batches are excluded
        generate_recommendations(reference_date=self.ref_date)
        proc_rec = ProcurementRecommendation.objects.get(facility=self.fac_recip, medicine=self.med_proc)
        # Usable stock must be 10 (excluding 30 quarantined + 25 expired)
        self.assertEqual(proc_rec.current_usable_stock, 10)
        self.assertEqual(proc_rec.resolution_classification, 'redistribution_unavailable')

        approve_recommendation(recommendation_id=proc_rec.recommendation_id, actor=self.admin_user)
        po = convert_to_purchase_order(recommendation_id=proc_rec.recommendation_id, actor=self.admin_user)

        # Inventory unchanged until PO receipt, while incoming PO is reflected in subsequent evaluation
        self.assertEqual(Inventory.objects.get(facility=self.fac_recip, medicine=self.med_proc).current_stock, 10)
        ev_after_po = evaluate_facility_medicine_requirements(
            reference_date=self.ref_date,
            facility_id='F971',
            medicine_id='M971',
        )[0]
        self.assertEqual(ev_after_po.confirmed_incoming_po_qty, po.ordered_quantity)
        self.assertEqual(ev_after_po.required_quantity, 0)

    def test_facility_access_url_manipulation_blocked(self):
        generate_forecasts(self.ref_date, horizon_days=30)
        generate_stockout_predictions(self.ref_date, horizon_days=30)
        generate_proposals(reference_date=self.ref_date)
        generate_recommendations(reference_date=self.ref_date)

        # Create user with access ONLY to F970 (not F971)
        scoped = User.objects.create_user(username='e2e_scoped', password='Password123!')
        UserFacilityAccess.objects.create(user=scoped, facility=self.fac_donor)
        self.client.force_login(scoped)

        # Allowed facility detail succeeds
        self.assertEqual(
            self.client.get(reverse('forecasting:detail', args=['F970', 'M970'])).status_code,
            200,
        )
        # Restricted facility detail blocked with 403
        self.assertEqual(
            self.client.get(reverse('forecasting:detail', args=['F971', 'M970'])).status_code,
            403,
        )
        # Restricted procurement detail blocked with 403
        proc_rec = ProcurementRecommendation.objects.filter(facility=self.fac_recip).first()
        if proc_rec:
            self.assertEqual(
                self.client.get(reverse('procurement:detail', args=[proc_rec.recommendation_id])).status_code,
                403,
            )

        # User with NO facility access gets 403 on any facility detail
        no_fac_user = User.objects.create_user(username='e2e_nofac', password='Password123!')
        self.client.force_login(no_fac_user)
        self.assertEqual(
            self.client.get(reverse('forecasting:detail', args=['F970', 'M970'])).status_code,
            403,
        )

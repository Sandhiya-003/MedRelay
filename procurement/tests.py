from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserFacilityAccess
from facilities.models import Facility
from forecasting.models import ForecastResult, StockoutPrediction
from inventory.models import Inventory, MedicineBatch
from medicines.models import Medicine
from procurement.models import (
    ProcurementAuditLog,
    ProcurementRecommendation,
    PurchaseOrder,
    Supplier,
)
from procurement.services.procurement_workflow import (
    approve_recommendation,
    convert_to_purchase_order,
    generate_recommendations,
    reject_recommendation,
)
from procurement.services.requirement_engine import evaluate_facility_medicine_requirements
from procurement.services.supplier_ranking import (
    build_supplier_evidence_index,
    rank_suppliers_for_medicine,
)
from redistribution.models import RedistributionProposal, TransportRoute


class ProcurementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ref_date = date(2026, 12, 7)

        cls.fac_1 = Facility.objects.create(
            facility_id='F990',
            facility_name='Procurement Test Hospital',
            facility_type='Government Hospital',
            city='Chennai',
            district='Chennai',
            state='Tamil Nadu',
            pincode='600001',
            latitude=Decimal('13.082700'),
            longitude=Decimal('80.270700'),
            contact_person='Dr. Proc',
            operational_status='operational',
        )
        cls.fac_2 = Facility.objects.create(
            facility_id='F991',
            facility_name='Donor Facility',
            facility_type='Medical College Hospital',
            city='Madurai',
            district='Madurai',
            state='Tamil Nadu',
            pincode='625001',
            latitude=Decimal('9.925200'),
            longitude=Decimal('78.119800'),
            contact_person='Dr. Donor',
            operational_status='operational',
        )

        cls.med_a = Medicine.objects.create(
            medicine_id='M990',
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
        cls.med_no_sup = Medicine.objects.create(
            medicine_id='M991',
            medicine_name='Orphan Drug 10 mg',
            generic_name='Orphan',
            brand_name='',
            category='Emergency',
            dosage_form='tablet',
            strength='10 mg',
            unit_of_measure='tablet',
            storage_requirement='Ambient',
            essential_medicine_flag=False,
        )

        cls.sup_fast = Supplier.objects.create(
            supplier_id='S990',
            supplier_name='Fast Pharma',
            city='Chennai',
            state='Tamil Nadu',
            average_lead_time_days=3,
            minimum_order_quantity=100,
            supplier_status='active',
        )
        cls.sup_slow = Supplier.objects.create(
            supplier_id='S991',
            supplier_name='Slow Pharma',
            city='Salem',
            state='Tamil Nadu',
            average_lead_time_days=10,
            minimum_order_quantity=50,
            supplier_status='active',
        )
        cls.sup_inactive = Supplier.objects.create(
            supplier_id='S992',
            supplier_name='Inactive Pharma',
            city='Erode',
            state='Tamil Nadu',
            average_lead_time_days=2,
            minimum_order_quantity=10,
            supplier_status='inactive',
        )

        # Historical POs providing supply evidence + pricing
        cls.po_hist_fast = PurchaseOrder.objects.create(
            purchase_order_id='PO99001',
            facility=cls.fac_1,
            supplier=cls.sup_fast,
            medicine=cls.med_a,
            order_date=date(2026, 9, 1),
            ordered_quantity=500,
            received_quantity=500,
            expected_delivery_date=date(2026, 9, 4),
            actual_delivery_date=date(2026, 9, 4),
            order_status='completed',
            unit_price=Decimal('4.00'),
            delay_days=0,
        )
        PurchaseOrder.objects.create(
            purchase_order_id='PO99002',
            facility=cls.fac_1,
            supplier=cls.sup_slow,
            medicine=cls.med_a,
            order_date=date(2026, 9, 1),
            ordered_quantity=500,
            received_quantity=400,
            expected_delivery_date=date(2026, 9, 11),
            actual_delivery_date=date(2026, 9, 18),
            order_status='delayed',
            unit_price=Decimal('5.50'),
            delay_days=7,
        )
        PurchaseOrder.objects.create(
            purchase_order_id='PO99003',
            facility=cls.fac_1,
            supplier=cls.sup_inactive,
            medicine=cls.med_a,
            order_date=date(2025, 1, 1),
            ordered_quantity=200,
            received_quantity=200,
            expected_delivery_date=date(2025, 1, 3),
            actual_delivery_date=date(2025, 1, 3),
            order_status='completed',
            unit_price=Decimal('2.00'),
            delay_days=0,
        )
        # Partially fulfilled open PO: ordered 150, received 50 -> 100 outstanding
        PurchaseOrder.objects.create(
            purchase_order_id='PO99004',
            facility=cls.fac_1,
            supplier=cls.sup_fast,
            medicine=cls.med_a,
            order_date=date(2026, 12, 5),
            ordered_quantity=150,
            received_quantity=50,
            expected_delivery_date=cls.ref_date + timedelta(days=5),
            actual_delivery_date=None,
            order_status='partially_fulfilled',
            unit_price=Decimal('4.00'),
            delay_days=0,
        )
        # Cancelled PO: must NOT be counted
        PurchaseOrder.objects.create(
            purchase_order_id='PO99005',
            facility=cls.fac_1,
            supplier=cls.sup_fast,
            medicine=cls.med_a,
            order_date=date(2026, 12, 5),
            ordered_quantity=999,
            received_quantity=0,
            expected_delivery_date=cls.ref_date + timedelta(days=5),
            actual_delivery_date=None,
            order_status='cancelled',
            unit_price=Decimal('4.00'),
            delay_days=0,
        )

        # Inventory: current 120, reserved 20 -> usable 100; safety 80; 30d demand 300 -> target 380
        cls.inv_1 = Inventory.objects.create(
            inventory_id='INV9901',
            facility=cls.fac_1,
            medicine=cls.med_a,
            current_stock=120,
            reserved_stock=20,
            minimum_stock_level=120,
            safety_stock=80,
            reorder_level=160,
            last_updated=date(2026, 12, 6),
        )
        MedicineBatch.objects.create(
            batch_id='B99001',
            facility=cls.fac_1,
            medicine=cls.med_a,
            batch_number='M990-ACT',
            quantity_received=120,
            quantity_remaining=120,
            manufacturing_date=date(2026, 1, 1),
            expiry_date=date(2027, 6, 1),
            received_date=date(2026, 9, 4),
            supplier=cls.sup_fast,
            unit_cost=Decimal('4.00'),
            batch_status='active',
            purchase_order=cls.po_hist_fast,
        )
        # Expired & quarantined batches must be excluded
        MedicineBatch.objects.create(
            batch_id='B99002',
            facility=cls.fac_1,
            medicine=cls.med_a,
            batch_number='M990-EXP',
            quantity_received=50,
            quantity_remaining=50,
            manufacturing_date=date(2024, 1, 1),
            expiry_date=date(2026, 10, 1),
            received_date=date(2024, 5, 1),
            supplier=cls.sup_fast,
            unit_cost=Decimal('4.00'),
            batch_status='expired',
            purchase_order=cls.po_hist_fast,
        )

        # Inventory for med_no_sup
        Inventory.objects.create(
            inventory_id='INV9902',
            facility=cls.fac_1,
            medicine=cls.med_no_sup,
            current_stock=10,
            reserved_stock=0,
            minimum_stock_level=50,
            safety_stock=30,
            reorder_level=70,
            last_updated=date(2026, 12, 6),
        )

        StockoutPrediction.objects.create(
            facility=cls.fac_1,
            medicine=cls.med_a,
            reference_date=cls.ref_date,
            current_stock=120,
            reserved_stock=20,
            available_stock=100,
            safety_stock=80,
            reorder_level=160,
            avg_predicted_daily_demand=Decimal('10.00'),
            estimated_stockout_date=cls.ref_date + timedelta(days=10),
            days_until_stockout=10,
            safety_breach_date=cls.ref_date + timedelta(days=2),
            projected_stock_7d=130,
            projected_stock_14d=60,
            projected_stock_30d=0,
            incoming_po_before_stockout=True,
            risk_level='High',
            recommended_attention='Expedite',
            explanation='High test',
        )

        fcsts = []
        for med in (cls.med_a, cls.med_no_sup):
            for d_idx in range(30):
                fcsts.append(
                    ForecastResult(
                        facility=cls.fac_1,
                        medicine=med,
                        forecast_date=cls.ref_date + timedelta(days=d_idx),
                        predicted_daily_consumption=Decimal('10.00'),
                        forecast_horizon=7 if d_idx < 7 else (14 if d_idx < 14 else 30),
                        model_name='Test',
                        model_version='v1',
                    )
                )
        ForecastResult.objects.bulk_create(fcsts)

    def test_requirement_math_with_partial_redistribution_and_po(self):
        # Approved redistribution of 80 units incoming to fac_1
        route = TransportRoute.objects.create(
            route_id='R990',
            source_facility=self.fac_2,
            destination_facility=self.fac_1,
            distance_km=Decimal('120.00'),
            estimated_transport_hours=Decimal('4.00'),
            transport_cost=Decimal('1200.00'),
            transport_mode='road_van',
            route_status='active',
        )
        RedistributionProposal.objects.create(
            proposal_id='RED99001',
            source_facility=self.fac_2,
            destination_facility=self.fac_1,
            medicine=self.med_a,
            route=route,
            reference_date=self.ref_date,
            donor_usable_stock=500,
            donor_projected_demand=50,
            donor_safety_stock=100,
            donor_transferable_surplus=350,
            recipient_available_stock=100,
            recipient_shortage_quantity=120,
            recipient_shortage_severity='High',
            proposed_quantity=80,
            estimated_lead_time_days=2,
            estimated_arrival_date=self.ref_date + timedelta(days=2),
            recommendation_priority='High',
            explanation='Approved test transfer',
            status='approved',
        )
        # Unapproved proposed transfer of 500 must NOT be counted
        RedistributionProposal.objects.create(
            proposal_id='RED99002',
            source_facility=self.fac_2,
            destination_facility=self.fac_1,
            medicine=self.med_a,
            route=route,
            reference_date=self.ref_date,
            donor_usable_stock=500,
            donor_projected_demand=50,
            donor_safety_stock=100,
            donor_transferable_surplus=350,
            recipient_available_stock=100,
            recipient_shortage_quantity=120,
            recipient_shortage_severity='High',
            proposed_quantity=500,
            estimated_lead_time_days=2,
            estimated_arrival_date=self.ref_date + timedelta(days=2),
            recommendation_priority='High',
            explanation='Unapproved proposal',
            status='proposed',
        )

        evals = evaluate_facility_medicine_requirements(
            reference_date=self.ref_date,
            facility_id='F990',
            medicine_id='M990',
        )
        self.assertEqual(len(evals), 1)
        ev = evals[0]
        # Usable=100, Incoming PO=100, Approved Red=80 -> Projected=280; Target=80+300=380 -> Deficit=100
        self.assertEqual(ev.current_usable_stock, 100)
        self.assertEqual(ev.confirmed_incoming_po_qty, 100)
        self.assertEqual(ev.redistribution_incoming_qty, 80)
        self.assertEqual(ev.projected_stock_position, 280)
        self.assertEqual(ev.target_stock, 380)
        self.assertEqual(ev.required_quantity, 100)
        self.assertEqual(ev.resolution_classification, 'redistribution_partial')
        self.assertEqual(ev.selected_supplier_id, 'S990')
        self.assertEqual(ev.recommended_order_quantity, 100)

    def test_supplier_ranking_and_no_supplier_case(self):
        idx = build_supplier_evidence_index()
        ranked = rank_suppliers_for_medicine('M990', idx)
        # Inactive S992 excluded; S990 ranks above S991 (faster, cheaper, 100% on-time)
        self.assertEqual([r['supplier_id'] for r in ranked], ['S990', 'S991'])
        self.assertEqual(rank_suppliers_for_medicine('M991', idx), [])

    def test_dry_run_idempotency_approval_revalidation_and_po_creation(self):
        dry = generate_recommendations(reference_date=self.ref_date, dry_run=True)
        self.assertEqual(dry['recommendations_created'], 2)
        self.assertEqual(ProcurementRecommendation.objects.count(), 0)

        live = generate_recommendations(reference_date=self.ref_date, dry_run=False)
        self.assertEqual(live['recommendations_created'], 2)
        self.assertEqual(ProcurementRecommendation.objects.count(), 2)

        # Idempotent re-run
        generate_recommendations(reference_date=self.ref_date, dry_run=False)
        self.assertEqual(ProcurementRecommendation.objects.count(), 2)

        rec = ProcurementRecommendation.objects.get(facility=self.fac_1, medicine=self.med_a)
        admin_user = User.objects.create_user(username='proc_admin', password='Password123!')

        # Unapproved recommendation cannot create PO
        with self.assertRaises(ValidationError):
            convert_to_purchase_order(recommendation_id=rec.recommendation_id, actor=admin_user)

        approve_recommendation(recommendation_id=rec.recommendation_id, actor=admin_user)
        po = convert_to_purchase_order(recommendation_id=rec.recommendation_id, actor=admin_user)
        self.assertEqual(po.source_recommendation_id, rec.recommendation_id)
        self.assertEqual(po.ordered_quantity, rec.recommended_order_quantity)

        # Duplicate PO creation prevented
        with self.assertRaises(ValidationError):
            convert_to_purchase_order(recommendation_id=rec.recommendation_id, actor=admin_user)

        # Audit logs recorded
        events = list(ProcurementAuditLog.objects.filter(recommendation=rec).values_list('event_type', flat=True))
        self.assertEqual(events, ['po_created', 'approved', 'generated'])

    def test_revalidation_blocks_po_when_shortage_already_resolved(self):
        generate_recommendations(reference_date=self.ref_date)
        rec = ProcurementRecommendation.objects.get(facility=self.fac_1, medicine=self.med_a)
        admin_user = User.objects.create_user(username='proc_admin2', password='Password123!')
        approve_recommendation(recommendation_id=rec.recommendation_id, actor=admin_user)

        # Simulate incoming stock resolving the shortage before PO creation
        Inventory.objects.filter(pk=self.inv_1.pk).update(current_stock=1000)
        MedicineBatch.objects.filter(batch_id='B99001').update(quantity_received=1000, quantity_remaining=1000)

        with self.assertRaises(ValidationError):
            convert_to_purchase_order(recommendation_id=rec.recommendation_id, actor=admin_user)
        self.assertTrue(
            ProcurementAuditLog.objects.filter(
                recommendation=rec,
                event_type=ProcurementAuditLog.EventType.REVALIDATION_WARNING,
            ).exists()
        )

    def test_permissions_and_csv_export(self):
        generate_recommendations(reference_date=self.ref_date)
        rec = ProcurementRecommendation.objects.get(facility=self.fac_1, medicine=self.med_a)
        action_url = reverse('procurement:action', args=[rec.recommendation_id, 'reject'])

        viewer = User.objects.create_user(username='proc_viewer', password='Password123!')
        self.client.force_login(viewer)
        self.assertEqual(self.client.post(action_url).status_code, 403)

        perm = Permission.objects.get(codename='change_procurementrecommendation')
        viewer.user_permissions.add(perm)
        UserFacilityAccess.objects.create(user=viewer, facility=self.fac_1)
        self.assertEqual(self.client.post(action_url).status_code, 302)
        rec.refresh_from_db()
        self.assertEqual(rec.status, 'rejected')

        csv_resp = self.client.get(reverse('procurement:export'), {'facility': 'F990'})
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('text/csv', csv_resp['Content-Type'])
        self.assertIn('F990', csv_resp.content.decode('utf-8'))

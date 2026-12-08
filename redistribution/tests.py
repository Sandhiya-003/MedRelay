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
from procurement.models import PurchaseOrder, Supplier
from redistribution.models import (
    RedistributionAuditLog,
    RedistributionProposal,
    TransportRoute,
)
from redistribution.services.redistribution_engine import (
    approve_proposal,
    dispatch_proposal,
    generate_proposals,
    receive_proposal,
    reject_proposal,
)


class RedistributionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ref_date = date(2026, 12, 7)

        cls.donor_fac = Facility.objects.create(
            facility_id='F980',
            facility_name='Donor Hub',
            facility_type='Medical College Hospital',
            city='Tiruchirappalli',
            district='Tiruchirappalli',
            state='Tamil Nadu',
            pincode='620001',
            latitude=Decimal('10.805000'),
            longitude=Decimal('78.685600'),
            contact_person='Dr. Donor',
            operational_status='operational',
        )
        cls.rec_fac_1 = Facility.objects.create(
            facility_id='F981',
            facility_name='Recipient Clinic 1',
            facility_type='Government Hospital',
            city='Madurai',
            district='Madurai',
            state='Tamil Nadu',
            pincode='625001',
            latitude=Decimal('9.925200'),
            longitude=Decimal('78.119800'),
            contact_person='Dr. Rec 1',
            operational_status='operational',
        )
        cls.rec_fac_2 = Facility.objects.create(
            facility_id='F982',
            facility_name='Recipient Clinic 2',
            facility_type='Community Health Centre',
            city='Salem',
            district='Salem',
            state='Tamil Nadu',
            pincode='636001',
            latitude=Decimal('11.664300'),
            longitude=Decimal('78.146000'),
            contact_person='Dr. Rec 2',
            operational_status='operational',
        )
        cls.rec_fac_suspended = Facility.objects.create(
            facility_id='F983',
            facility_name='Suspended Route Clinic',
            facility_type='Primary Health Centre',
            city='Erode',
            district='Erode',
            state='Tamil Nadu',
            pincode='638001',
            latitude=Decimal('11.341000'),
            longitude=Decimal('77.717200'),
            contact_person='Dr. Susp',
            operational_status='operational',
        )

        cls.med = Medicine.objects.create(
            medicine_id='M980',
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
        cls.supplier = Supplier.objects.create(
            supplier_id='S980',
            supplier_name='Test Supplier',
            city='Chennai',
            state='Tamil Nadu',
            average_lead_time_days=4,
            minimum_order_quantity=25,
            supplier_status='active',
        )
        cls.po = PurchaseOrder.objects.create(
            purchase_order_id='PO98001',
            facility=cls.donor_fac,
            supplier=cls.supplier,
            medicine=cls.med,
            order_date=date(2026, 10, 1),
            ordered_quantity=1000,
            received_quantity=1000,
            expected_delivery_date=date(2026, 10, 5),
            actual_delivery_date=date(2026, 10, 5),
            order_status='completed',
            unit_price=Decimal('3.00'),
            delay_days=0,
        )

        # Donor inventory: current 450, reserved 50 -> usable 400.
        # Donor forecast = 10/day -> 9-day window (1 prep + 1 transit + 7 prot) = 90.
        # Donor safety_stock = 110 -> Safe transferable surplus = 400 - 90 - 110 = 200!
        Inventory.objects.create(
            inventory_id='INV9800',
            facility=cls.donor_fac,
            medicine=cls.med,
            current_stock=450,
            reserved_stock=50,
            minimum_stock_level=150,
            safety_stock=110,
            reorder_level=220,
            last_updated=date(2026, 12, 6),
            quarantined_stock=40,
            expired_stock_pending_disposal=30,
        )
        # Batches at donor:
        # 1) Expired (30) -> excluded
        MedicineBatch.objects.create(
            batch_id='B98001',
            facility=cls.donor_fac,
            medicine=cls.med,
            batch_number='M980-EXP',
            quantity_received=30,
            quantity_remaining=30,
            manufacturing_date=date(2024, 1, 1),
            expiry_date=date(2026, 11, 1),
            received_date=date(2024, 6, 1),
            supplier=cls.supplier,
            unit_cost=Decimal('3.00'),
            batch_status='expired',
            purchase_order=cls.po,
        )
        # 2) Quarantined (40) -> excluded
        MedicineBatch.objects.create(
            batch_id='B98002',
            facility=cls.donor_fac,
            medicine=cls.med,
            batch_number='M980-QUAR',
            quantity_received=40,
            quantity_remaining=40,
            manufacturing_date=date(2025, 1, 1),
            expiry_date=date(2027, 8, 1),
            received_date=date(2026, 10, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('3.00'),
            batch_status='quarantined',
            quarantine_reason='Hold',
            purchase_order=cls.po,
        )
        # 3) Too close to expiry at arrival (<14 days shelf life) (60) -> rejected for expiry
        MedicineBatch.objects.create(
            batch_id='B98003',
            facility=cls.donor_fac,
            medicine=cls.med,
            batch_number='M980-SHORT',
            quantity_received=60,
            quantity_remaining=60,
            manufacturing_date=date(2025, 1, 1),
            expiry_date=cls.ref_date + timedelta(days=5),
            received_date=date(2026, 10, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('3.00'),
            batch_status='active',
            purchase_order=cls.po,
        )
        # 4) FEFO eligible batch 1: 120 units expiring in 40 days
        cls.batch_fefo_1 = MedicineBatch.objects.create(
            batch_id='B98004',
            facility=cls.donor_fac,
            medicine=cls.med,
            batch_number='M980-FEFO1',
            quantity_received=120,
            quantity_remaining=120,
            manufacturing_date=date(2025, 6, 1),
            expiry_date=cls.ref_date + timedelta(days=40),
            received_date=date(2026, 10, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('3.00'),
            batch_status='active',
            purchase_order=cls.po,
        )
        # 5) FEFO eligible batch 2: 270 units expiring in 120 days (total active = 60+120+270 = 450)
        cls.batch_fefo_2 = MedicineBatch.objects.create(
            batch_id='B98005',
            facility=cls.donor_fac,
            medicine=cls.med,
            batch_number='M980-FEFO2',
            quantity_received=270,
            quantity_remaining=270,
            manufacturing_date=date(2025, 9, 1),
            expiry_date=cls.ref_date + timedelta(days=120),
            received_date=date(2026, 10, 5),
            supplier=cls.supplier,
            unit_cost=Decimal('3.00'),
            batch_status='active',
            purchase_order=cls.po,
        )

        # Recipient 1: available 20, safety 60, 14d demand 140 -> target 200 -> shortage 180 (Critical)
        Inventory.objects.create(
            inventory_id='INV9801',
            facility=cls.rec_fac_1,
            medicine=cls.med,
            current_stock=20,
            reserved_stock=0,
            minimum_stock_level=90,
            safety_stock=60,
            reorder_level=130,
            last_updated=date(2026, 12, 6),
        )
        StockoutPrediction.objects.create(
            facility=cls.rec_fac_1,
            medicine=cls.med,
            reference_date=cls.ref_date,
            current_stock=20,
            reserved_stock=0,
            available_stock=20,
            safety_stock=60,
            reorder_level=130,
            avg_predicted_daily_demand=Decimal('10.00'),
            estimated_stockout_date=cls.ref_date + timedelta(days=2),
            days_until_stockout=2,
            safety_breach_date=cls.ref_date,
            projected_stock_7d=0,
            projected_stock_14d=0,
            projected_stock_30d=0,
            incoming_po_before_stockout=False,
            risk_level='Critical',
            recommended_attention='Immediate replenishment',
            explanation='Critical test',
        )

        # Recipient 2: competing for same donor surplus! available 30, safety 50, 14d demand 140 -> target 190 -> shortage 160 (High)
        Inventory.objects.create(
            inventory_id='INV9802',
            facility=cls.rec_fac_2,
            medicine=cls.med,
            current_stock=30,
            reserved_stock=0,
            minimum_stock_level=80,
            safety_stock=50,
            reorder_level=120,
            last_updated=date(2026, 12, 6),
        )
        StockoutPrediction.objects.create(
            facility=cls.rec_fac_2,
            medicine=cls.med,
            reference_date=cls.ref_date,
            current_stock=30,
            reserved_stock=0,
            available_stock=30,
            safety_stock=50,
            reorder_level=120,
            avg_predicted_daily_demand=Decimal('10.00'),
            estimated_stockout_date=cls.ref_date + timedelta(days=3),
            days_until_stockout=3,
            safety_breach_date=cls.ref_date,
            projected_stock_7d=0,
            projected_stock_14d=0,
            projected_stock_30d=0,
            incoming_po_before_stockout=False,
            risk_level='High',
            recommended_attention='Expedite',
            explanation='High test',
        )

        # Recipient 3: suspended route
        Inventory.objects.create(
            inventory_id='INV9803',
            facility=cls.rec_fac_suspended,
            medicine=cls.med,
            current_stock=10,
            reserved_stock=0,
            minimum_stock_level=60,
            safety_stock=40,
            reorder_level=90,
            last_updated=date(2026, 12, 6),
        )
        StockoutPrediction.objects.create(
            facility=cls.rec_fac_suspended,
            medicine=cls.med,
            reference_date=cls.ref_date,
            current_stock=10,
            reserved_stock=0,
            available_stock=10,
            safety_stock=40,
            reorder_level=90,
            avg_predicted_daily_demand=Decimal('10.00'),
            estimated_stockout_date=cls.ref_date + timedelta(days=1),
            days_until_stockout=1,
            safety_breach_date=cls.ref_date,
            projected_stock_7d=0,
            projected_stock_14d=0,
            projected_stock_30d=0,
            incoming_po_before_stockout=False,
            risk_level='Critical',
            recommended_attention='Immediate',
            explanation='Suspended route test',
        )

        # Forecasts (10/day for all 4 facilities for 30 days)
        fcsts = []
        for fac in (cls.donor_fac, cls.rec_fac_1, cls.rec_fac_2, cls.rec_fac_suspended):
            for d_idx in range(30):
                fcsts.append(
                    ForecastResult(
                        facility=fac,
                        medicine=cls.med,
                        forecast_date=cls.ref_date + timedelta(days=d_idx),
                        predicted_daily_consumption=Decimal('10.00'),
                        forecast_horizon=7 if d_idx < 7 else (14 if d_idx < 14 else 30),
                        model_name='Test',
                        model_version='v1',
                    )
                )
        ForecastResult.objects.bulk_create(fcsts)

        # Transport routes
        TransportRoute.objects.create(
            route_id='R980',
            source_facility=cls.donor_fac,
            destination_facility=cls.rec_fac_1,
            distance_km=Decimal('100.00'),
            estimated_transport_hours=Decimal('4.00'),
            transport_cost=Decimal('1500.00'),
            transport_mode='refrigerated_van',
            route_status='active',
        )
        TransportRoute.objects.create(
            route_id='R981',
            source_facility=cls.donor_fac,
            destination_facility=cls.rec_fac_2,
            distance_km=Decimal('150.00'),
            estimated_transport_hours=Decimal('6.00'),
            transport_cost=Decimal('2000.00'),
            transport_mode='refrigerated_van',
            route_status='active',
        )
        TransportRoute.objects.create(
            route_id='R982',
            source_facility=cls.donor_fac,
            destination_facility=cls.rec_fac_suspended,
            distance_km=Decimal('200.00'),
            estimated_transport_hours=Decimal('8.00'),
            transport_cost=Decimal('2500.00'),
            transport_mode='road_van',
            route_status='suspended',
        )

    def test_matching_fefo_no_double_allocation_and_route_filtering(self):
        summary = generate_proposals(reference_date=self.ref_date)
        # Donor safe transferable surplus = 200.
        # Suspended route (F983) is rejected (0 proposals to F983).
        # F981 (Critical, shortage 180) gets 180 units (FEFO: 120 from B98004 + 60 from B98005).
        # F982 (High, shortage 160) gets only the remaining 20 units from B98005! Total = 200 <= 200!
        self.assertEqual(summary['proposals_created'], 2)
        self.assertEqual(summary['total_quantity'], 200)
        self.assertFalse(
            RedistributionProposal.objects.filter(destination_facility=self.rec_fac_suspended).exists()
        )

        p1 = RedistributionProposal.objects.get(destination_facility=self.rec_fac_1)
        p2 = RedistributionProposal.objects.get(destination_facility=self.rec_fac_2)
        self.assertEqual(p1.proposed_quantity, 180)
        self.assertEqual(p2.proposed_quantity, 20)
        self.assertEqual(p1.donor_transferable_surplus, 200)

        # Verify FEFO batch allocation on p1 (short-expiry B98003 excluded; B98004 used first)
        p1_items = list(p1.items.order_by('expiry_date_snapshot'))
        self.assertEqual(len(p1_items), 2)
        self.assertEqual(p1_items[0].source_batch_id, 'B98004')
        self.assertEqual(p1_items[0].proposed_quantity, 120)
        self.assertEqual(p1_items[1].source_batch_id, 'B98005')
        self.assertEqual(p1_items[1].proposed_quantity, 60)

        # Idempotency check: re-running does not create duplicate proposals
        summary_2 = generate_proposals(reference_date=self.ref_date)
        self.assertEqual(RedistributionProposal.objects.count(), 2)
        self.assertEqual(summary_2['total_quantity'], 200)

    def test_lifecycle_approval_dispatch_receipt_and_duplicate_prevention(self):
        generate_proposals(reference_date=self.ref_date)
        p1 = RedistributionProposal.objects.get(destination_facility=self.rec_fac_1)
        admin_user = User.objects.create_user(username='ops_admin', password='Password123!')

        # Inventory unchanged before dispatch
        approve_proposal(proposal_id=p1.proposal_id, actor=admin_user)
        p1.refresh_from_db()
        self.assertEqual(p1.status, 'approved')
        self.assertEqual(Inventory.objects.get(facility=self.donor_fac, medicine=self.med).current_stock, 450)
        self.assertEqual(Inventory.objects.get(facility=self.rec_fac_1, medicine=self.med).current_stock, 20)

        # Dispatch deducts source inventory and batches atomically
        dispatch_proposal(proposal_id=p1.proposal_id, actor=admin_user)
        p1.refresh_from_db()
        self.assertEqual(p1.status, 'dispatched')
        self.assertEqual(Inventory.objects.get(facility=self.donor_fac, medicine=self.med).current_stock, 270)
        self.batch_fefo_1.refresh_from_db()
        self.batch_fefo_2.refresh_from_db()
        self.assertEqual(self.batch_fefo_1.quantity_remaining, 0)
        self.assertEqual(self.batch_fefo_1.batch_status, 'depleted')
        self.assertEqual(self.batch_fefo_2.quantity_remaining, 210)

        # Duplicate dispatch must fail
        with self.assertRaises(ValidationError):
            dispatch_proposal(proposal_id=p1.proposal_id, actor=admin_user)

        # Receipt updates destination inventory and creates destination batches
        receive_proposal(proposal_id=p1.proposal_id, actor=admin_user)
        p1.refresh_from_db()
        self.assertEqual(p1.status, 'received')
        self.assertEqual(Inventory.objects.get(facility=self.rec_fac_1, medicine=self.med).current_stock, 200)
        self.assertEqual(
            MedicineBatch.objects.filter(facility=self.rec_fac_1, medicine=self.med, batch_status='active').count(),
            2,
        )

        # Duplicate receipt must fail
        with self.assertRaises(ValidationError):
            receive_proposal(proposal_id=p1.proposal_id, actor=admin_user)

        # Audit log recorded all 4 events
        events = list(RedistributionAuditLog.objects.filter(proposal=p1).values_list('event_type', flat=True))
        self.assertEqual(events, ['received', 'dispatched', 'approved', 'generated'])

    def test_rejection_and_permission_protection(self):
        generate_proposals(reference_date=self.ref_date)
        p1 = RedistributionProposal.objects.get(destination_facility=self.rec_fac_1)
        action_url = reverse('redistribution:action', args=[p1.proposal_id, 'reject'])

        # Ordinary user without permission gets 403
        viewer = User.objects.create_user(username='viewer_user', password='Password123!')
        self.client.force_login(viewer)
        resp = self.client.post(action_url)
        self.assertEqual(resp.status_code, 403)

        # Authorized user with both model permission and facility access can reject; inventory remains unchanged
        perm = Permission.objects.get(codename='change_redistributionproposal')
        viewer.user_permissions.add(perm)
        UserFacilityAccess.objects.create(user=viewer, facility=self.donor_fac)
        resp = self.client.post(action_url)
        self.assertEqual(resp.status_code, 302)
        p1.refresh_from_db()
        self.assertEqual(p1.status, 'rejected')
        self.assertEqual(Inventory.objects.get(facility=self.donor_fac, medicine=self.med).current_stock, 450)

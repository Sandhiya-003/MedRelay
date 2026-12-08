from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from facilities.models import Facility
from inventory.models import Inventory, MedicineBatch
from medicines.models import Medicine
from procurement.models import PurchaseOrder, Supplier


class MedRelayDomainAndViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.facility = Facility.objects.create(
            facility_id='F901',
            facility_name='Test General Hospital',
            facility_type='Government Hospital',
            city='Chennai',
            district='Chennai',
            state='Tamil Nadu',
            pincode='600001',
            latitude=Decimal('13.082700'),
            longitude=Decimal('80.270700'),
            contact_person='Dr. Test',
            operational_status='operational',
        )
        cls.med_essential = Medicine.objects.create(
            medicine_id='M901',
            medicine_name='Amoxicillin 500 mg Capsule',
            generic_name='Amoxicillin',
            brand_name='',
            category='Antibiotics',
            dosage_form='capsule',
            strength='500 mg',
            unit_of_measure='capsule',
            storage_requirement='Store below 25°C',
            essential_medicine_flag=True,
        )
        cls.med_standard = Medicine.objects.create(
            medicine_id='M902',
            medicine_name='Vitamin C 500 mg Tablet',
            generic_name='Ascorbic Acid',
            brand_name='Celin',
            category='Vitamins & Supplements',
            dosage_form='tablet',
            strength='500 mg',
            unit_of_measure='tablet',
            storage_requirement='Cool dry place',
            essential_medicine_flag=False,
        )
        cls.supplier = Supplier.objects.create(
            supplier_id='S901',
            supplier_name='Test Pharma',
            city='Chennai',
            state='Tamil Nadu',
            average_lead_time_days=5,
            minimum_order_quantity=50,
            supplier_status='active',
        )
        cls.po = PurchaseOrder.objects.create(
            purchase_order_id='PO90001',
            facility=cls.facility,
            supplier=cls.supplier,
            medicine=cls.med_essential,
            order_date=date(2026, 11, 1),
            ordered_quantity=1000,
            received_quantity=1000,
            expected_delivery_date=date(2026, 11, 6),
            actual_delivery_date=date(2026, 11, 6),
            order_status='completed',
            unit_price=Decimal('2.50'),
            delay_days=0,
        )

        # Critical inventory (available = 40 < safety_stock = 100)
        cls.inv_critical = Inventory.objects.create(
            inventory_id='INV9001',
            facility=cls.facility,
            medicine=cls.med_essential,
            current_stock=50,
            reserved_stock=10,
            minimum_stock_level=150,
            safety_stock=100,
            reorder_level=250,
            last_updated=date(2026, 12, 7),
            quarantined_stock=20,
            expired_stock_pending_disposal=15,
        )
        # Surplus inventory (available = 800 > 2 * reorder_level = 400)
        cls.inv_surplus = Inventory.objects.create(
            inventory_id='INV9002',
            facility=cls.facility,
            medicine=cls.med_standard,
            current_stock=850,
            reserved_stock=50,
            minimum_stock_level=120,
            safety_stock=80,
            reorder_level=200,
            last_updated=date(2026, 12, 7),
        )

        cls.batch_active_30d = MedicineBatch.objects.create(
            batch_id='B90001',
            facility=cls.facility,
            medicine=cls.med_essential,
            batch_number='M901-2612-001',
            quantity_received=100,
            quantity_remaining=50,
            manufacturing_date=date(2025, 12, 1),
            expiry_date=date(2026, 12, 27),
            received_date=date(2026, 11, 6),
            supplier=cls.supplier,
            unit_cost=Decimal('2.50'),
            batch_status='active',
            purchase_order=cls.po,
        )
        cls.batch_quarantined = MedicineBatch.objects.create(
            batch_id='B90002',
            facility=cls.facility,
            medicine=cls.med_essential,
            batch_number='M901-2612-002',
            quantity_received=20,
            quantity_remaining=20,
            manufacturing_date=date(2025, 11, 1),
            expiry_date=date(2027, 6, 1),
            received_date=date(2026, 11, 6),
            supplier=cls.supplier,
            unit_cost=Decimal('2.50'),
            batch_status='quarantined',
            quarantine_reason='Packaging damage',
            purchase_order=cls.po,
        )
        cls.batch_expired = MedicineBatch.objects.create(
            batch_id='B90003',
            facility=cls.facility,
            medicine=cls.med_essential,
            batch_number='M901-2412-003',
            quantity_received=15,
            quantity_remaining=15,
            manufacturing_date=date(2024, 1, 1),
            expiry_date=date(2026, 11, 15),
            received_date=date(2024, 6, 1),
            supplier=cls.supplier,
            unit_cost=Decimal('2.50'),
            batch_status='expired',
            purchase_order=cls.po,
        )

    def test_inventory_available_stock_and_status(self):
        self.assertEqual(self.inv_critical.available_stock, 40)
        self.assertEqual(self.inv_critical.stock_status, 'Critical')
        self.assertEqual(self.inv_surplus.available_stock, 800)
        self.assertEqual(self.inv_surplus.stock_status, 'Surplus')

    def test_batch_expiry_classification_with_reference_date(self):
        ref = date(2026, 12, 7)
        self.assertEqual(self.batch_active_30d.get_expiry_classification(ref), 'Expiring within 30 days')
        self.assertEqual(self.batch_expired.get_expiry_classification(ref), 'Expired')

    def test_medicine_master_search_and_filters(self):
        resp = self.client.get(reverse('medicines:index'), {'q': 'Amoxicillin', 'essential': 'Y'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'M901')
        self.assertNotContains(resp, 'M902')

    def test_medicine_detail_view(self):
        resp = self.client.get(reverse('medicines:detail', args=['M901']))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Amoxicillin 500 mg Capsule')

    def test_add_medicine_requires_auth_and_permission(self):
        add_url = reverse('medicines:add')
        # Anonymous redirected to login
        resp = self.client.get(add_url)
        self.assertEqual(resp.status_code, 302)

        # User without permission gets 403
        basic_user = User.objects.create_user(username='viewer', password='Password123!')
        self.client.force_login(basic_user)
        resp = self.client.get(add_url)
        self.assertEqual(resp.status_code, 403)

        # User with add_medicine permission can create
        perm = Permission.objects.get(codename='add_medicine')
        basic_user.user_permissions.add(perm)
        resp = self.client.post(
            add_url,
            {
                'medicine_id': 'M903',
                'medicine_name': 'Paracetamol 500 mg Tablet',
                'generic_name': 'Paracetamol',
                'brand_name': '',
                'category': 'Analgesics',
                'dosage_form': 'tablet',
                'strength': '500 mg',
                'unit_of_measure': 'tablet',
                'storage_requirement': 'Store below 25°C',
                'essential_medicine_flag': True,
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(Medicine.objects.filter(medicine_id='M903').exists())

    def test_inventory_and_expiry_views(self):
        resp_inv = self.client.get(reverse('inventory:index'), {'status': 'Critical', 'sort': 'avail_asc'})
        self.assertEqual(resp_inv.status_code, 200)
        self.assertContains(resp_inv, 'M901')
        self.assertNotContains(resp_inv, 'M902')

        resp_exp = self.client.get(reverse('inventory:expiry_monitor'), {'expiry_window': '30d'})
        self.assertEqual(resp_exp.status_code, 200)
        self.assertContains(resp_exp, 'M901-2612-001')

    def test_dashboard_overview_renders_real_data(self):
        resp = self.client.get(reverse('core:overview'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Supply Overview')
        self.assertContains(resp, 'F901')
        self.assertContains(resp, 'M901-2612-001')
        self.assertContains(resp, 'Decision Intelligence Explanation')

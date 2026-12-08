from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse


class ReleaseCandidateSecurityAndHealthTests(TestCase):
    @override_settings(MEDRELAY_PRIVATE_DEPLOYMENT=False)
    def test_demo_mode_allows_overview_and_health(self):
        self.assertEqual(self.client.get(reverse('core:overview')).status_code, 200)
        health = self.client.get(reverse('core:health'))
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {'status': 'ok', 'database': 'connected'})

    @override_settings(MEDRELAY_PRIVATE_DEPLOYMENT=True)
    def test_private_deployment_requires_auth_for_all_operational_pages(self):
        protected_urls = [
            reverse('core:overview'),
            reverse('medicines:index'),
            reverse('inventory:index'),
            reverse('inventory:expiry_monitor'),
            reverse('forecasting:index'),
            reverse('redistribution:index'),
            reverse('procurement:index'),
            reverse('procurement:export'),
            reverse('core:assistant'),
        ]
        for url in protected_urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, f'Expected 302 redirect for {url}')
            self.assertIn('/admin/login/', resp['Location'])

        # Health check remains accessible for load balancers
        self.assertEqual(self.client.get(reverse('core:health')).status_code, 200)

        # Authenticated user can access operational pages
        user = User.objects.create_user(username='rc_user', password='Password123!')
        self.client.force_login(user)
        for url in protected_urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'Expected 200 for authenticated user on {url}')

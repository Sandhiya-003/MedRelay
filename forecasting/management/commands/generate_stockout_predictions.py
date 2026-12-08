from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from forecasting.services.stockout_engine import generate_stockout_predictions


class Command(BaseCommand):
    help = 'Compute deterministic day-by-day stockout predictions and risk classifications.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reference-date',
            type=str,
            default=None,
            help='Override snapshot reference date (YYYY-MM-DD). Defaults to MEDRELAY_REFERENCE_DATE.',
        )
        parser.add_argument('--horizon-days', type=int, default=30, help='Projection window in days (default: 30).')

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        self.stdout.write(self.style.NOTICE(f'Computing stockout predictions as of {ref_date}...'))
        try:
            summary = generate_stockout_predictions(ref_date, horizon_days=options['horizon_days'])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        rc = summary['risk_counts']
        self.stdout.write(
            self.style.SUCCESS(
                f"Evaluated {summary['pairs_evaluated']} facility-medicine pairs: "
                f"Critical={rc['Critical']}, High={rc['High']}, Medium={rc['Medium']}, Low={rc['Low']}."
            )
        )

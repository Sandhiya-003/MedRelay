from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from forecasting.services.forecasting_pipeline import generate_forecasts


class Command(BaseCommand):
    help = 'Generate 7-, 14-, and 30-day non-negative demand forecasts for all facility-medicine pairs.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reference-date',
            type=str,
            default=None,
            help='Override snapshot reference date (YYYY-MM-DD). Defaults to MEDRELAY_REFERENCE_DATE.',
        )
        parser.add_argument('--horizon-days', type=int, default=30, help='Forecast horizon in days (default: 30).')

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        self.stdout.write(self.style.NOTICE(f'Generating demand forecasts starting {ref_date}...'))
        try:
            summary = generate_forecasts(ref_date, horizon_days=options['horizon_days'])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Generated {summary['records_upserted']:,} ForecastResult records "
                f"({summary['pairs_forecasted']} pairs x {summary['horizon_days']} days) "
                f"using {summary['model_name']} ({summary['model_version']})."
            )
        )

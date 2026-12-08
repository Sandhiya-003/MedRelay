from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from procurement.services.procurement_workflow import generate_recommendations


class Command(BaseCommand):
    help = 'Generate idempotent procurement recommendations without auto-creating purchase orders.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reference-date',
            type=str,
            default=None,
            help='Override snapshot reference date (YYYY-MM-DD). Defaults to MEDRELAY_REFERENCE_DATE.',
        )
        parser.add_argument(
            '--coverage-days',
            type=int,
            default=30,
            help='Target coverage period in days (default: 30).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Evaluate requirements and print summary without modifying the database.',
        )

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        dry_run = options['dry_run']
        cov_days = max(1, options['coverage_days'])
        mode = 'DRY-RUN' if dry_run else 'LIVE'
        self.stdout.write(
            self.style.NOTICE(
                f'Generating procurement recommendations [{mode}] (ref={ref_date}, coverage={cov_days}d)...'
            )
        )

        result = generate_recommendations(
            reference_date=ref_date,
            target_coverage_days=cov_days,
            dry_run=dry_run,
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Recommendations {'that would be created' if dry_run else 'created'}: "
                f"{result['recommendations_created']} | Total recommended order qty: "
                f"{result['total_recommended_qty']:,}"
            )
        )

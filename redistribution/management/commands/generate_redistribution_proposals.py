from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from redistribution.services.redistribution_engine import generate_proposals


class Command(BaseCommand):
    help = 'Generate idempotent redistribution proposals without modifying inventory.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reference-date',
            type=str,
            default=None,
            help='Override snapshot reference date (YYYY-MM-DD). Defaults to MEDRELAY_REFERENCE_DATE.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Run matching engine and report summary without saving proposals.',
        )

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        dry_run = options['dry_run']
        mode = 'DRY-RUN' if dry_run else 'LIVE'
        self.stdout.write(self.style.NOTICE(f'Generating redistribution proposals [{mode}] (ref={ref_date})...'))

        summary = generate_proposals(reference_date=ref_date, dry_run=dry_run)
        res = summary['matching_result']
        self.stdout.write(
            self.style.SUCCESS(
                f"Proposals {'that would be created' if dry_run else 'created'}: "
                f"{summary['proposals_created']} | Total units: {summary['total_quantity']:,} | "
                f"Unresolved critical: {res.unresolved_critical_count}"
            )
        )

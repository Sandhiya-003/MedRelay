from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from procurement.services.procurement_workflow import analyse_requirements


class Command(BaseCommand):
    help = 'Analyse procurement requirements across all facility-medicine pairs after redistribution.'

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

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        cov_days = max(1, options['coverage_days'])
        self.stdout.write(
            self.style.NOTICE(f'Analysing procurement requirements (ref={ref_date}, coverage={cov_days}d)...')
        )
        summary = analyse_requirements(reference_date=ref_date, target_coverage_days=cov_days)

        self.stdout.write(self.style.SUCCESS('Procurement Requirement Analysis:'))
        self.stdout.write(f"  Total pairs evaluated:         {summary['total_evaluated']}")
        for cls_key, count in sorted(summary['by_classification'].items()):
            self.stdout.write(f'  - {cls_key:<30} {count}')
        self.stdout.write(f"  Actionable recommendations:    {len(summary['actionable'])}")
        self.stdout.write(f"  Total recommended order qty:   {summary['total_recommended_qty']:,}")
        self.stdout.write(f"  Total estimated cost (INR):    {summary['total_estimated_cost']:,.2f}")

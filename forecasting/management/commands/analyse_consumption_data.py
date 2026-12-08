from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from forecasting.services.data_analysis import analyse_consumption_history


class Command(BaseCommand):
    help = 'Analyse historical consumption data for quality, seasonality, spikes, and intermittency.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reference-date',
            type=str,
            default=None,
            help='Override snapshot reference date (YYYY-MM-DD). Defaults to MEDRELAY_REFERENCE_DATE.',
        )

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        self.stdout.write(self.style.NOTICE(f'Analysing consumption history prior to {ref_date}...'))
        report = analyse_consumption_history(ref_date)

        if report['total_records'] == 0:
            raise CommandError('No ConsumptionHistory records found prior to the reference date.')

        self.stdout.write(self.style.SUCCESS('Consumption Data Analysis Summary:'))
        self.stdout.write(f"  Total records:           {report['total_records']:,}")
        self.stdout.write(f"  Date range:              {report['min_date']} to {report['max_date']} ({report['calendar_days']} days)")
        self.stdout.write(f"  Facility-Medicine pairs: {report['pair_count']}")
        self.stdout.write(f"  Missing date slots:      {report['missing_date_slots']}")
        self.stdout.write(f"  Duplicate pair-dates:    {report['duplicate_pairs']}")
        self.stdout.write(f"  Negative/invalid values: {report['negative_or_invalid_count']}")
        self.stdout.write(
            f"  Zero-demand rows:        {report['zero_demand_rows']:,} ({report['zero_demand_share'] * 100:.2f}%)"
        )
        self.stdout.write(f"  Intermittent pairs (>25% zero): {report['intermittent_pairs']}")
        self.stdout.write(f"  Unusual spike rows (>mean+3std): {report['spike_rows']:,}")

        self.stdout.write('\n  Demand Category Breakdown:')
        for cat in report['demand_categories']:
            self.stdout.write(
                f"    - {cat['demand_category']:<20} rows={cat['rows']:<7} "
                f"mean={cat['mean_qty']:<7} zero_share={cat['zero_share'] * 100:.1f}%"
            )

        self.stdout.write('\n  Weekday Average Demand:')
        for wd in report['weekday_profile']:
            self.stdout.write(f"    - {wd['day_of_week']:<10} mean={wd['mean_qty']}")

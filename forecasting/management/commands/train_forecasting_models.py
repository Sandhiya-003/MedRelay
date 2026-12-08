from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from forecasting.services.forecasting_pipeline import train_and_evaluate_models


class Command(BaseCommand):
    help = 'Train forecasting models chronologically, evaluate on 30-day holdout, and select the best model.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reference-date',
            type=str,
            default=None,
            help='Override snapshot reference date (YYYY-MM-DD). Defaults to MEDRELAY_REFERENCE_DATE.',
        )
        parser.add_argument('--test-days', type=int, default=30, help='Chronological holdout test window in days.')
        parser.add_argument('--val-days', type=int, default=30, help='Chronological validation window in days.')

    def handle(self, *args, **options):
        ref_raw = options['reference_date']
        try:
            ref_date = date.fromisoformat(ref_raw) if ref_raw else get_reference_date()
        except ValueError as exc:
            raise CommandError(f'Invalid --reference-date "{ref_raw}" (expected YYYY-MM-DD).') from exc

        self.stdout.write(self.style.NOTICE(f'Training forecasting models (reference_date={ref_date})...'))
        try:
            summary = train_and_evaluate_models(
                ref_date,
                test_days=options['test_days'],
                val_days=options['val_days'],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            f"  Training period:   {summary['train_start']} to {summary['train_end']}\n"
            f"  Evaluation period: {summary['eval_start']} to {summary['eval_end']} "
            f"({summary['test_samples']:,} test rows)"
        )
        self.stdout.write('\n  Model Evaluation Comparison:')
        for row in summary['results']:
            marker = ' [BEST]' if row['model_name'] == summary['best_model'] else ''
            self.stdout.write(
                f"    - {row['model_name']:<24} MAE={row['mae']:.4f}  RMSE={row['rmse']:.4f}  "
                f"WAPE={row['wape'] * 100:.2f}%{marker}"
            )
        self.stdout.write(self.style.SUCCESS(f"\nSelected best model: {summary['best_model']}"))
        self.stdout.write(f"Saved model artifact: {summary['artifact_path']}")

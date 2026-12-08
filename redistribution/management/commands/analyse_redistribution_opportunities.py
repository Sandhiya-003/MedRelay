from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.utils import get_reference_date
from redistribution.services.redistribution_engine import analyse_opportunities


class Command(BaseCommand):
    help = 'Analyse feasible donor-recipient medicine redistribution opportunities.'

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

        self.stdout.write(self.style.NOTICE(f'Analysing redistribution opportunities as of {ref_date}...'))
        res = analyse_opportunities(ref_date)
        total_qty = sum(m.proposed_quantity for m in res.matches)

        self.stdout.write(self.style.SUCCESS('Redistribution Opportunity Analysis:'))
        self.stdout.write(f'  Donor facilities with surplus:          {res.donors_count}')
        self.stdout.write(f'  Recipient facilities with shortages:    {res.recipients_count}')
        self.stdout.write(f'  Medicine shortage opportunities:        {res.shortage_medicines_count}')
        self.stdout.write(f'  Feasible donor-recipient matches:       {len(res.matches)}')
        self.stdout.write(f'  Matches rejected (expiry/shelf-life):   {res.rejected_expiry}')
        self.stdout.write(f'  Matches rejected (insufficient surplus): {res.rejected_insufficient_surplus}')
        self.stdout.write(f'  Matches rejected (route constraints):   {res.rejected_route}')
        self.stdout.write(f'  Unresolved critical shortages:          {res.unresolved_critical_count}')
        self.stdout.write(f'  Total proposed transferable quantity:   {total_qty:,}')

import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from facilities.models import Facility
from forecasting.models import ConsumptionHistory
from inventory.models import Inventory, MedicineBatch
from medicines.models import Medicine
from procurement.models import PurchaseOrder, Supplier
from redistribution.models import TransportRoute


REQUIRED_FILES = {
    'facilities': (
        'facilities.csv',
        [
            'facility_id',
            'facility_name',
            'facility_type',
            'city',
            'district',
            'state',
            'pincode',
            'latitude',
            'longitude',
            'contact_person',
            'operational_status',
        ],
    ),
    'medicines': (
        'medicines.csv',
        [
            'medicine_id',
            'medicine_name',
            'generic_name',
            'brand_name',
            'category',
            'dosage_form',
            'strength',
            'unit_of_measure',
            'storage_requirement',
            'essential_medicine_flag',
        ],
    ),
    'suppliers': (
        'suppliers.csv',
        [
            'supplier_id',
            'supplier_name',
            'city',
            'state',
            'average_lead_time_days',
            'minimum_order_quantity',
            'supplier_status',
        ],
    ),
    'purchase_orders': (
        'purchase_orders.csv',
        [
            'purchase_order_id',
            'facility_id',
            'supplier_id',
            'medicine_id',
            'order_date',
            'ordered_quantity',
            'received_quantity',
            'expected_delivery_date',
            'actual_delivery_date',
            'order_status',
            'unit_price',
            'delay_days',
        ],
    ),
    'medicine_batches': (
        'medicine_batches.csv',
        [
            'batch_id',
            'facility_id',
            'medicine_id',
            'batch_number',
            'quantity_received',
            'quantity_remaining',
            'manufacturing_date',
            'expiry_date',
            'received_date',
            'supplier_id',
            'unit_cost',
            'batch_status',
            'quarantine_reason',
            'purchase_order_id',
        ],
    ),
    'inventory': (
        'inventory.csv',
        [
            'inventory_id',
            'facility_id',
            'medicine_id',
            'current_stock',
            'reserved_stock',
            'minimum_stock_level',
            'safety_stock',
            'reorder_level',
            'last_updated',
            'quarantined_stock',
            'expired_stock_pending_disposal',
        ],
    ),
    'consumption_history': (
        'consumption_history.csv',
        [
            'consumption_id',
            'facility_id',
            'medicine_id',
            'consumption_date',
            'quantity_consumed',
            'day_of_week',
            'demand_category',
        ],
    ),
    'transport_routes': (
        'transport_routes.csv',
        [
            'route_id',
            'source_facility_id',
            'destination_facility_id',
            'distance_km',
            'estimated_transport_hours',
            'transport_cost',
            'transport_mode',
            'route_status',
        ],
    ),
}


def parse_date(value: str, *, field: str, filename: str, row_num: int, allow_blank: bool = False):
    text = (value or '').strip()
    if not text:
        if allow_blank:
            return None
        raise CommandError(f'{filename} row {row_num}: missing required date for "{field}".')
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise CommandError(
            f'{filename} row {row_num}: invalid ISO date "{text}" for "{field}".'
        ) from exc


def parse_int(value: str, *, field: str, filename: str, row_num: int, min_val: int | None = 0) -> int:
    text = (value or '').strip()
    try:
        parsed = int(text)
    except ValueError as exc:
        raise CommandError(
            f'{filename} row {row_num}: invalid integer "{text}" for "{field}".'
        ) from exc
    if min_val is not None and parsed < min_val:
        raise CommandError(
            f'{filename} row {row_num}: "{field}" must be >= {min_val}, got {parsed}.'
        )
    return parsed


def parse_decimal(value: str, *, field: str, filename: str, row_num: int, min_val: Decimal | None = None) -> Decimal:
    text = (value or '').strip()
    try:
        parsed = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise CommandError(
            f'{filename} row {row_num}: invalid decimal "{text}" for "{field}".'
        ) from exc
    if min_val is not None and parsed < min_val:
        raise CommandError(
            f'{filename} row {row_num}: "{field}" must be >= {min_val}, got {parsed}.'
        )
    return parsed


class Command(BaseCommand):
    help = 'Import MedRelay synthetic supply-chain CSV datasets into the database idempotently.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--data-dir',
            type=str,
            default=str(Path(settings.BASE_DIR) / 'data' / 'seed'),
            help='Directory containing the 8 MedRelay seed CSV files.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Validate all CSV files and foreign keys without writing to the database.',
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=5000,
            help='Batch size for bulk_create operations (default: 5000).',
        )

    def handle(self, *args, **options):
        data_dir = Path(options['data_dir'])
        dry_run = options['dry_run']
        batch_size = max(100, options['batch_size'])

        if not data_dir.exists() or not data_dir.is_dir():
            raise CommandError(f'Data directory does not exist: {data_dir}')

        self.stdout.write(self.style.NOTICE(f'Validating CSV files in {data_dir}...'))
        self._validate_files_and_headers(data_dir)

        mode_label = 'DRY-RUN (no database changes)' if dry_run else 'LIVE IMPORT'
        self.stdout.write(self.style.NOTICE(f'Starting MedRelay data import [{mode_label}]...'))

        with transaction.atomic():
            summary = []
            facility_ids = self._import_facilities(data_dir, dry_run, summary)
            medicine_ids = self._import_medicines(data_dir, dry_run, summary)
            supplier_ids = self._import_suppliers(data_dir, dry_run, summary)
            po_ids = self._import_purchase_orders(
                data_dir, facility_ids, supplier_ids, medicine_ids, dry_run, batch_size, summary
            )
            self._import_medicine_batches(
                data_dir, facility_ids, medicine_ids, supplier_ids, po_ids, dry_run, batch_size, summary
            )
            self._import_inventory(
                data_dir, facility_ids, medicine_ids, dry_run, batch_size, summary
            )
            self._import_consumption_history(
                data_dir, facility_ids, medicine_ids, dry_run, batch_size, summary
            )
            self._import_transport_routes(
                data_dir, facility_ids, dry_run, batch_size, summary
            )

            if dry_run:
                transaction.set_rollback(True)

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('MedRelay Import Summary:'))
        for label, total, created, skipped in summary:
            action_word = 'would create' if dry_run else 'created'
            self.stdout.write(
                f'  - {label:<22} total={total:<7} {action_word}={created:<7} existing_skipped={skipped}'
            )

    def _validate_files_and_headers(self, data_dir: Path):
        for _, (filename, expected_cols) in REQUIRED_FILES.items():
            file_path = data_dir / filename
            if not file_path.is_file():
                raise CommandError(f'Required CSV file not found: {file_path}')
            with file_path.open('r', encoding='utf-8-sig', newline='') as fh:
                reader = csv.reader(fh)
                try:
                    header = next(reader)
                except StopIteration as exc:
                    raise CommandError(f'CSV file is empty: {filename}') from exc
                missing = [col for col in expected_cols if col not in header]
                if missing:
                    raise CommandError(
                        f'{filename}: missing required columns: {", ".join(missing)}'
                    )

    def _iter_rows(self, data_dir: Path, filename: str):
        file_path = data_dir / filename
        with file_path.open('r', encoding='utf-8-sig', newline='') as fh:
            reader = csv.DictReader(fh)
            for row_num, row in enumerate(reader, start=2):
                yield row_num, row

    def _import_facilities(self, data_dir: Path, dry_run: bool, summary: list) -> set[str]:
        filename = 'facilities.csv'
        existing_ids = set(Facility.objects.values_list('facility_id', flat=True))
        known_ids = set(existing_ids)
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            fid = row['facility_id'].strip()
            if not fid:
                raise CommandError(f'{filename} row {row_num}: blank facility_id.')
            known_ids.add(fid)
            if fid in existing_ids:
                continue
            to_create.append(
                Facility(
                    facility_id=fid,
                    facility_name=row['facility_name'].strip(),
                    facility_type=row['facility_type'].strip(),
                    city=row['city'].strip(),
                    district=row['district'].strip(),
                    state=row['state'].strip(),
                    pincode=row['pincode'].strip(),
                    latitude=parse_decimal(row['latitude'], field='latitude', filename=filename, row_num=row_num),
                    longitude=parse_decimal(row['longitude'], field='longitude', filename=filename, row_num=row_num),
                    contact_person=row['contact_person'].strip(),
                    operational_status=row['operational_status'].strip(),
                )
            )

        if not dry_run and to_create:
            Facility.objects.bulk_create(to_create)

        skipped = total - len(to_create)
        summary.append(('Facilities', total, len(to_create), skipped))
        self.stdout.write(f'  [1/8] Facilities: {total} rows ({len(to_create)} new, {skipped} existing)')
        return known_ids

    def _import_medicines(self, data_dir: Path, dry_run: bool, summary: list) -> set[str]:
        filename = 'medicines.csv'
        existing_ids = set(Medicine.objects.values_list('medicine_id', flat=True))
        known_ids = set(existing_ids)
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            mid = row['medicine_id'].strip()
            if not mid:
                raise CommandError(f'{filename} row {row_num}: blank medicine_id.')
            known_ids.add(mid)
            if mid in existing_ids:
                continue
            flag_raw = row['essential_medicine_flag'].strip().upper()
            if flag_raw not in ('Y', 'N'):
                raise CommandError(
                    f'{filename} row {row_num}: invalid essential_medicine_flag "{flag_raw}" (expected Y or N).'
                )
            to_create.append(
                Medicine(
                    medicine_id=mid,
                    medicine_name=row['medicine_name'].strip(),
                    generic_name=row['generic_name'].strip(),
                    brand_name=(row['brand_name'] or '').strip(),
                    category=row['category'].strip(),
                    dosage_form=row['dosage_form'].strip(),
                    strength=row['strength'].strip(),
                    unit_of_measure=row['unit_of_measure'].strip(),
                    storage_requirement=row['storage_requirement'].strip(),
                    essential_medicine_flag=(flag_raw == 'Y'),
                )
            )

        if not dry_run and to_create:
            Medicine.objects.bulk_create(to_create)

        skipped = total - len(to_create)
        summary.append(('Medicines', total, len(to_create), skipped))
        self.stdout.write(f'  [2/8] Medicines: {total} rows ({len(to_create)} new, {skipped} existing)')
        return known_ids

    def _import_suppliers(self, data_dir: Path, dry_run: bool, summary: list) -> set[str]:
        filename = 'suppliers.csv'
        existing_ids = set(Supplier.objects.values_list('supplier_id', flat=True))
        known_ids = set(existing_ids)
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            sid = row['supplier_id'].strip()
            if not sid:
                raise CommandError(f'{filename} row {row_num}: blank supplier_id.')
            known_ids.add(sid)
            if sid in existing_ids:
                continue
            to_create.append(
                Supplier(
                    supplier_id=sid,
                    supplier_name=row['supplier_name'].strip(),
                    city=row['city'].strip(),
                    state=row['state'].strip(),
                    average_lead_time_days=parse_int(
                        row['average_lead_time_days'],
                        field='average_lead_time_days',
                        filename=filename,
                        row_num=row_num,
                    ),
                    minimum_order_quantity=parse_int(
                        row['minimum_order_quantity'],
                        field='minimum_order_quantity',
                        filename=filename,
                        row_num=row_num,
                    ),
                    supplier_status=row['supplier_status'].strip(),
                )
            )

        if not dry_run and to_create:
            Supplier.objects.bulk_create(to_create)

        skipped = total - len(to_create)
        summary.append(('Suppliers', total, len(to_create), skipped))
        self.stdout.write(f'  [3/8] Suppliers: {total} rows ({len(to_create)} new, {skipped} existing)')
        return known_ids

    def _import_purchase_orders(
        self,
        data_dir: Path,
        facility_ids: set[str],
        supplier_ids: set[str],
        medicine_ids: set[str],
        dry_run: bool,
        batch_size: int,
        summary: list,
    ) -> set[str]:
        filename = 'purchase_orders.csv'
        existing_ids = set(PurchaseOrder.objects.values_list('purchase_order_id', flat=True))
        known_ids = set(existing_ids)
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            poid = row['purchase_order_id'].strip()
            fid = row['facility_id'].strip()
            sid = row['supplier_id'].strip()
            mid = row['medicine_id'].strip()

            if fid not in facility_ids:
                raise CommandError(f'{filename} row {row_num}: unknown facility_id "{fid}".')
            if sid not in supplier_ids:
                raise CommandError(f'{filename} row {row_num}: unknown supplier_id "{sid}".')
            if mid not in medicine_ids:
                raise CommandError(f'{filename} row {row_num}: unknown medicine_id "{mid}".')

            known_ids.add(poid)
            if poid in existing_ids:
                continue

            to_create.append(
                PurchaseOrder(
                    purchase_order_id=poid,
                    facility_id=fid,
                    supplier_id=sid,
                    medicine_id=mid,
                    order_date=parse_date(row['order_date'], field='order_date', filename=filename, row_num=row_num),
                    ordered_quantity=parse_int(
                        row['ordered_quantity'], field='ordered_quantity', filename=filename, row_num=row_num
                    ),
                    received_quantity=parse_int(
                        row['received_quantity'], field='received_quantity', filename=filename, row_num=row_num
                    ),
                    expected_delivery_date=parse_date(
                        row['expected_delivery_date'],
                        field='expected_delivery_date',
                        filename=filename,
                        row_num=row_num,
                    ),
                    actual_delivery_date=parse_date(
                        row['actual_delivery_date'],
                        field='actual_delivery_date',
                        filename=filename,
                        row_num=row_num,
                        allow_blank=True,
                    ),
                    order_status=row['order_status'].strip(),
                    unit_price=parse_decimal(
                        row['unit_price'],
                        field='unit_price',
                        filename=filename,
                        row_num=row_num,
                        min_val=Decimal('0'),
                    ),
                    delay_days=parse_int(
                        row['delay_days'], field='delay_days', filename=filename, row_num=row_num, min_val=None
                    ),
                )
            )

        if not dry_run and to_create:
            PurchaseOrder.objects.bulk_create(to_create, batch_size=batch_size)

        skipped = total - len(to_create)
        summary.append(('Purchase Orders', total, len(to_create), skipped))
        self.stdout.write(f'  [4/8] Purchase Orders: {total} rows ({len(to_create)} new, {skipped} existing)')
        return known_ids

    def _import_medicine_batches(
        self,
        data_dir: Path,
        facility_ids: set[str],
        medicine_ids: set[str],
        supplier_ids: set[str],
        po_ids: set[str],
        dry_run: bool,
        batch_size: int,
        summary: list,
    ):
        filename = 'medicine_batches.csv'
        existing_ids = set(MedicineBatch.objects.values_list('batch_id', flat=True))
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            bid = row['batch_id'].strip()
            fid = row['facility_id'].strip()
            mid = row['medicine_id'].strip()
            sid = row['supplier_id'].strip()
            poid = row['purchase_order_id'].strip()

            if fid not in facility_ids:
                raise CommandError(f'{filename} row {row_num}: unknown facility_id "{fid}".')
            if mid not in medicine_ids:
                raise CommandError(f'{filename} row {row_num}: unknown medicine_id "{mid}".')
            if sid not in supplier_ids:
                raise CommandError(f'{filename} row {row_num}: unknown supplier_id "{sid}".')
            if poid not in po_ids:
                raise CommandError(f'{filename} row {row_num}: unknown purchase_order_id "{poid}".')

            if bid in existing_ids:
                continue

            to_create.append(
                MedicineBatch(
                    batch_id=bid,
                    facility_id=fid,
                    medicine_id=mid,
                    batch_number=row['batch_number'].strip(),
                    quantity_received=parse_int(
                        row['quantity_received'], field='quantity_received', filename=filename, row_num=row_num
                    ),
                    quantity_remaining=parse_int(
                        row['quantity_remaining'], field='quantity_remaining', filename=filename, row_num=row_num
                    ),
                    manufacturing_date=parse_date(
                        row['manufacturing_date'], field='manufacturing_date', filename=filename, row_num=row_num
                    ),
                    expiry_date=parse_date(
                        row['expiry_date'], field='expiry_date', filename=filename, row_num=row_num
                    ),
                    received_date=parse_date(
                        row['received_date'], field='received_date', filename=filename, row_num=row_num
                    ),
                    supplier_id=sid,
                    unit_cost=parse_decimal(
                        row['unit_cost'],
                        field='unit_cost',
                        filename=filename,
                        row_num=row_num,
                        min_val=Decimal('0'),
                    ),
                    batch_status=row['batch_status'].strip(),
                    quarantine_reason=(row['quarantine_reason'] or '').strip(),
                    purchase_order_id=poid,
                )
            )

        if not dry_run and to_create:
            MedicineBatch.objects.bulk_create(to_create, batch_size=batch_size)

        skipped = total - len(to_create)
        summary.append(('Medicine Batches', total, len(to_create), skipped))
        self.stdout.write(f'  [5/8] Medicine Batches: {total} rows ({len(to_create)} new, {skipped} existing)')

    def _import_inventory(
        self,
        data_dir: Path,
        facility_ids: set[str],
        medicine_ids: set[str],
        dry_run: bool,
        batch_size: int,
        summary: list,
    ):
        filename = 'inventory.csv'
        existing_ids = set(Inventory.objects.values_list('inventory_id', flat=True))
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            inv_id = row['inventory_id'].strip()
            fid = row['facility_id'].strip()
            mid = row['medicine_id'].strip()

            if fid not in facility_ids:
                raise CommandError(f'{filename} row {row_num}: unknown facility_id "{fid}".')
            if mid not in medicine_ids:
                raise CommandError(f'{filename} row {row_num}: unknown medicine_id "{mid}".')

            if inv_id in existing_ids:
                continue

            to_create.append(
                Inventory(
                    inventory_id=inv_id,
                    facility_id=fid,
                    medicine_id=mid,
                    current_stock=parse_int(
                        row['current_stock'], field='current_stock', filename=filename, row_num=row_num
                    ),
                    reserved_stock=parse_int(
                        row['reserved_stock'], field='reserved_stock', filename=filename, row_num=row_num
                    ),
                    minimum_stock_level=parse_int(
                        row['minimum_stock_level'], field='minimum_stock_level', filename=filename, row_num=row_num
                    ),
                    safety_stock=parse_int(
                        row['safety_stock'], field='safety_stock', filename=filename, row_num=row_num
                    ),
                    reorder_level=parse_int(
                        row['reorder_level'], field='reorder_level', filename=filename, row_num=row_num
                    ),
                    last_updated=parse_date(
                        row['last_updated'], field='last_updated', filename=filename, row_num=row_num
                    ),
                    quarantined_stock=parse_int(
                        row['quarantined_stock'], field='quarantined_stock', filename=filename, row_num=row_num
                    ),
                    expired_stock_pending_disposal=parse_int(
                        row['expired_stock_pending_disposal'],
                        field='expired_stock_pending_disposal',
                        filename=filename,
                        row_num=row_num,
                    ),
                )
            )

        if not dry_run and to_create:
            Inventory.objects.bulk_create(to_create, batch_size=batch_size)

        skipped = total - len(to_create)
        summary.append(('Inventory', total, len(to_create), skipped))
        self.stdout.write(f'  [6/8] Inventory: {total} rows ({len(to_create)} new, {skipped} existing)')

    def _import_consumption_history(
        self,
        data_dir: Path,
        facility_ids: set[str],
        medicine_ids: set[str],
        dry_run: bool,
        batch_size: int,
        summary: list,
    ):
        filename = 'consumption_history.csv'
        existing_ids = set(ConsumptionHistory.objects.values_list('consumption_id', flat=True))
        buffer = []
        total = 0
        created = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            cid = row['consumption_id'].strip()
            fid = row['facility_id'].strip()
            mid = row['medicine_id'].strip()

            if fid not in facility_ids:
                raise CommandError(f'{filename} row {row_num}: unknown facility_id "{fid}".')
            if mid not in medicine_ids:
                raise CommandError(f'{filename} row {row_num}: unknown medicine_id "{mid}".')

            if cid in existing_ids:
                continue

            buffer.append(
                ConsumptionHistory(
                    consumption_id=cid,
                    facility_id=fid,
                    medicine_id=mid,
                    consumption_date=parse_date(
                        row['consumption_date'], field='consumption_date', filename=filename, row_num=row_num
                    ),
                    quantity_consumed=parse_int(
                        row['quantity_consumed'], field='quantity_consumed', filename=filename, row_num=row_num
                    ),
                    day_of_week=row['day_of_week'].strip(),
                    demand_category=row['demand_category'].strip(),
                )
            )
            created += 1

            if len(buffer) >= batch_size:
                if not dry_run:
                    ConsumptionHistory.objects.bulk_create(buffer, batch_size=batch_size)
                buffer.clear()
                if total % 50000 == 0:
                    self.stdout.write(f'    ...processed {total} consumption rows')

        if buffer:
            if not dry_run:
                ConsumptionHistory.objects.bulk_create(buffer, batch_size=batch_size)
            buffer.clear()

        skipped = total - created
        summary.append(('Consumption History', total, created, skipped))
        self.stdout.write(f'  [7/8] Consumption History: {total} rows ({created} new, {skipped} existing)')

    def _import_transport_routes(
        self,
        data_dir: Path,
        facility_ids: set[str],
        dry_run: bool,
        batch_size: int,
        summary: list,
    ):
        filename = 'transport_routes.csv'
        existing_ids = set(TransportRoute.objects.values_list('route_id', flat=True))
        to_create = []
        total = 0

        for row_num, row in self._iter_rows(data_dir, filename):
            total += 1
            rid = row['route_id'].strip()
            src = row['source_facility_id'].strip()
            dst = row['destination_facility_id'].strip()

            if src not in facility_ids:
                raise CommandError(f'{filename} row {row_num}: unknown source_facility_id "{src}".')
            if dst not in facility_ids:
                raise CommandError(f'{filename} row {row_num}: unknown destination_facility_id "{dst}".')

            if rid in existing_ids:
                continue

            to_create.append(
                TransportRoute(
                    route_id=rid,
                    source_facility_id=src,
                    destination_facility_id=dst,
                    distance_km=parse_decimal(
                        row['distance_km'], field='distance_km', filename=filename, row_num=row_num, min_val=Decimal('0')
                    ),
                    estimated_transport_hours=parse_decimal(
                        row['estimated_transport_hours'],
                        field='estimated_transport_hours',
                        filename=filename,
                        row_num=row_num,
                        min_val=Decimal('0'),
                    ),
                    transport_cost=parse_decimal(
                        row['transport_cost'],
                        field='transport_cost',
                        filename=filename,
                        row_num=row_num,
                        min_val=Decimal('0'),
                    ),
                    transport_mode=row['transport_mode'].strip(),
                    route_status=row['route_status'].strip(),
                )
            )

        if not dry_run and to_create:
            TransportRoute.objects.bulk_create(to_create, batch_size=batch_size)

        skipped = total - len(to_create)
        summary.append(('Transport Routes', total, len(to_create), skipped))
        self.stdout.write(f'  [8/8] Transport Routes: {total} rows ({len(to_create)} new, {skipped} existing)')

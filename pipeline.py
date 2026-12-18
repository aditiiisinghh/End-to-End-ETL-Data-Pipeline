"""CSV to SQLite batch pipeline with validation and idempotent upserts."""
import argparse
import json
import logging
import math
import sqlite3
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)
COLUMNS = ['order_id', 'date', 'product', 'quantity', 'unit_price']

def extract(path):
    return pd.read_csv(path, dtype={'order_id': 'string', 'product': 'string'})

def parse_order_dates(values):
    """Use the calendar date in each source timestamp's own offset."""
    try:
        parsed = pd.to_datetime(values, format='mixed', errors='coerce')
        if isinstance(parsed.dtype, pd.DatetimeTZDtype):
            return parsed.dt.tz_localize(None)
        if pd.api.types.is_datetime64_any_dtype(parsed.dtype):
            return parsed
    except ValueError:
        pass  # Mixed offsets require parsing each value independently.

    def local_timestamp(value):
        timestamp = pd.to_datetime(value, format='mixed', errors='coerce')
        if pd.isna(timestamp):
            return pd.NaT
        return timestamp.tz_localize(None) if timestamp.tzinfo else timestamp
    return pd.to_datetime(values.map(local_timestamp), errors='coerce')

def normalize(frame):
    missing = set(COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f'Missing columns: {sorted(missing)}')
    data = frame[COLUMNS].copy()
    for col in ['order_id', 'product']:
        data[col] = data[col].astype('string').str.strip()
    data['date'] = parse_order_dates(data['date']).dt.strftime('%Y-%m-%d')
    for col in ['quantity', 'unit_price']:
        data[col] = pd.to_numeric(data[col], errors='coerce').astype(float)
    return data


def quality_report(frame):
    """Describe invalid logical records without including their source values."""
    try:
        data = normalize(frame)
    except ValueError as exc:
        return {'valid': False, 'records': len(frame), 'schema_errors': [str(exc)], 'invalid_records': []}
    duplicates = data['order_id'].duplicated(keep=False)
    invalid = []
    for number, row in enumerate(data.itertuples(index=False), 1):
        reasons = []
        for field in ('order_id', 'product'):
            value = getattr(row, field)
            if pd.isna(value) or value == '':
                reasons.append(f'missing_{field}')
        if not pd.isna(row.order_id) and row.order_id != '' and duplicates.iloc[number - 1]:
            reasons.append('duplicate_order_id')
        if pd.isna(row.date):
            reasons.append('invalid_date')
        for field in ('quantity', 'unit_price'):
            value = getattr(row, field)
            if not math.isfinite(value):
                reasons.append(f'invalid_{field}')
            elif value < 0:
                reasons.append(f'negative_{field}')
        if (
            all(math.isfinite(v) and v >= 0 for v in (row.quantity, row.unit_price))
            and not math.isfinite(row.quantity * row.unit_price)
        ):
            reasons.append('revenue_out_of_range')
        if reasons:
            invalid.append({'record': number, 'reasons': reasons})
    return {'valid': not invalid, 'records': len(data), 'schema_errors': [], 'invalid_records': invalid}


def transform(frame):
    data = normalize(frame)
    if data.isna().any().any() or (data[['order_id', 'product']] == '').any().any():
        raise ValueError('Missing or invalid fields')
    if data.order_id.duplicated().any():
        raise ValueError('Duplicate order IDs in input')
    if (data[['quantity', 'unit_price']] < 0).any().any():
        raise ValueError('Negative quantity or price')
    if not all(math.isfinite(value) for col in ['quantity', 'unit_price'] for value in data[col]):
        raise ValueError('Quantity and price must be finite')
    data['revenue'] = data.quantity * data.unit_price
    if not all(math.isfinite(value) for value in data.revenue):
        raise ValueError('Revenue exceeds the supported numeric range')
    return data

def load(data, database):
    rows = list(data.itertuples(index=False, name=None))
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS orders (order_id TEXT PRIMARY KEY, date TEXT NOT NULL, product TEXT NOT NULL, quantity REAL NOT NULL, unit_price REAL NOT NULL, revenue REAL NOT NULL)')
        connection.executemany('INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(order_id) DO UPDATE SET date=excluded.date, product=excluded.product, quantity=excluded.quantity, unit_price=excluded.unit_price, revenue=excluded.revenue', rows)
    return len(rows)

def run(source, database):
    log.info('Extracting %s', source)
    data = transform(extract(source))
    count = load(data, database)
    log.info('Loaded %s orders into %s', count, database)
    return count

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='data/orders.csv')
    parser.add_argument('--database', default='orders.sqlite')
    parser.add_argument('--validate-only', action='store_true', help='Validate the source without opening or modifying the database')
    parser.add_argument('--quality-report', type=Path, help='Write a new JSON validation report before loading')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    try:
        if args.quality_report:
            frame = extract(args.source)
            report = quality_report(frame)
            with args.quality_report.open('x', encoding='utf-8') as output:
                json.dump(report, output, indent=2)
                output.write('\n')
            if not report['valid']:
                raise ValueError('Validation failed; see quality report')
        if args.validate_only:
            data = transform(frame if args.quality_report else extract(args.source))
            log.info('Validated %s orders; database unchanged', len(data))
        else:
            if args.quality_report:
                count = load(transform(frame), args.database)
                log.info('Loaded %s orders into %s', count, args.database)
            else:
                run(args.source, args.database)
    except (ValueError, OSError, sqlite3.Error, pd.errors.ParserError):
        log.exception('Pipeline failed')
        return 1
    return 0

if __name__ == '__main__':
    raise SystemExit(main())

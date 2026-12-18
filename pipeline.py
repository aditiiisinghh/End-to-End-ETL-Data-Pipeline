"""CSV to SQLite batch pipeline with validation and idempotent upserts."""
import argparse
import logging
import sqlite3
from pathlib import Path
import pandas as pd

log = logging.getLogger(__name__)
COLUMNS = ['order_id', 'date', 'product', 'quantity', 'unit_price']

def extract(path):
    return pd.read_csv(path, dtype={'order_id': 'string', 'product': 'string'})

def transform(frame):
    missing = set(COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f'Missing columns: {sorted(missing)}')
    data = frame[COLUMNS].copy()
    for col in ['order_id', 'product']:
        data[col] = data[col].astype('string').str.strip()
    data['date'] = pd.to_datetime(data['date'], errors='coerce').dt.strftime('%Y-%m-%d')
    for col in ['quantity', 'unit_price']:
        data[col] = pd.to_numeric(data[col], errors='coerce')
    if data.isna().any().any() or (data[['order_id', 'product']] == '').any().any():
        raise ValueError('Missing or invalid fields')
    if data.order_id.duplicated().any():
        raise ValueError('Duplicate order IDs in input')
    if (data[['quantity', 'unit_price']] < 0).any().any():
        raise ValueError('Negative quantity or price')
    data['revenue'] = data.quantity * data.unit_price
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
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    try:
        run(args.source, args.database)
    except (ValueError, OSError, sqlite3.Error, pd.errors.ParserError):
        log.exception('Pipeline failed')
        return 1
    return 0

if __name__ == '__main__':
    raise SystemExit(main())

import json
import sqlite3
import subprocess
import sys

import pandas as pd
import pytest

from pipeline import quality_report, run, transform


def test_load_is_idempotent(tmp_path):
    database = tmp_path / 'test.sqlite'
    assert run('data/orders.csv', database) == 3
    assert run('data/orders.csv', database) == 3
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT COUNT(*), SUM(revenue) FROM orders').fetchone() == (3, 255)

def test_rejects_duplicates_and_invalid_values():
    frame = pd.read_csv('data/orders.csv')
    with pytest.raises(ValueError):
        transform(pd.concat([frame, frame]))
    frame.loc[0, 'quantity'] = -2
    with pytest.raises(ValueError):
        transform(frame)


@pytest.mark.parametrize('value', [float('inf'), float('-inf'), float('nan')])
def test_rejects_nonfinite_values(value):
    frame = pd.read_csv('data/orders.csv')
    frame['unit_price'] = frame['unit_price'].astype(float)
    frame.loc[0, 'unit_price'] = value
    with pytest.raises(ValueError):
        transform(frame)


def test_validation_does_not_create_database(tmp_path):
    database = tmp_path / 'never-created.sqlite'
    result = subprocess.run(
        [sys.executable, 'pipeline.py', '--validate-only', '--database', str(database)],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert 'Validated 3 orders' in result.stderr
    assert not database.exists()


def test_validation_failure_returns_nonzero(tmp_path):
    source = tmp_path / 'invalid.csv'
    source.write_text('order_id,date,product,quantity,unit_price\n1,invalid,Milk,2,5\n', encoding='utf-8')
    database = tmp_path / 'never-created.sqlite'
    result = subprocess.run(
        [sys.executable, 'pipeline.py', '--validate-only', '--source', str(source), '--database', str(database)],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert not database.exists()


def test_quality_report_identifies_all_invalid_records():
    frame = pd.DataFrame([
        ['A', '2025-01-01', 'Milk', 2, 5],
        ['A', 'bad', ' ', -1, 5],
        ['B', '2025-01-02', 'Bread', 1, float('inf')],
    ], columns=['order_id', 'date', 'product', 'quantity', 'unit_price'])
    report = quality_report(frame)
    assert not report['valid']
    assert report['invalid_records'] == [
        {'record': 1, 'reasons': ['duplicate_order_id']},
        {'record': 2, 'reasons': ['missing_product', 'duplicate_order_id', 'invalid_date', 'negative_quantity']},
        {'record': 3, 'reasons': ['invalid_unit_price']},
    ]
    with pytest.raises(ValueError):
        transform(frame)


def test_quality_report_schema_and_valid_input():
    assert quality_report(pd.read_csv('data/orders.csv'))['valid']
    report = quality_report(pd.DataFrame({'date': []}))
    assert not report['valid'] and report['schema_errors']


def test_report_written_before_load_and_never_overwritten(tmp_path):
    source = tmp_path / 'bad.csv'
    source.write_text('order_id,date,product,quantity,unit_price\nA,bad,Milk,2,5\n', encoding='utf-8')
    report = tmp_path / 'report.json'
    database = tmp_path / 'orders.sqlite'
    command = [sys.executable, 'pipeline.py', '--source', str(source), '--database', str(database), '--quality-report', str(report)]
    assert subprocess.run(command, check=False, capture_output=True).returncode == 1
    assert json.loads(report.read_text(encoding='utf-8'))['invalid_records'][0]['reasons'] == ['invalid_date']
    assert not database.exists()
    report.write_text('keep existing report', encoding='utf-8')
    assert subprocess.run(command, check=False, capture_output=True).returncode == 1
    assert report.read_text(encoding='utf-8') == 'keep existing report'


def test_valid_report_allows_load(tmp_path):
    report = tmp_path / 'quality.json'
    database = tmp_path / 'orders.sqlite'
    result = subprocess.run(
        [sys.executable, 'pipeline.py', '--database', str(database), '--quality-report', str(report)],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert json.loads(report.read_text(encoding='utf-8')) == {
        'valid': True, 'records': 3, 'schema_errors': [], 'invalid_records': [],
    }
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT COUNT(*) FROM orders').fetchone() == (3,)


def test_mixed_iso_dates_and_timestamps_are_valid():
    frame = pd.DataFrame([
        ['A', '2025-01-01', 'Milk', 1, 2],
        ['B', '2025-01-02T12:30:00', 'Bread', 2, 3],
    ], columns=['order_id', 'date', 'product', 'quantity', 'unit_price'])
    assert quality_report(frame)['valid']
    assert transform(frame)['date'].tolist() == ['2025-01-01', '2025-01-02']


def test_mixed_timezone_offsets_preserve_source_dates():
    frame = pd.DataFrame([
        ['A', '2025-01-01T23:30:00-05:00', 'Milk', 1, 2],
        ['B', '2025-01-02T00:30:00+05:30', 'Bread', 2, 3],
        ['C', '2025-01-03', 'Eggs', 1, 4],
    ], columns=['order_id', 'date', 'product', 'quantity', 'unit_price'])
    assert quality_report(frame)['valid']
    assert transform(frame)['date'].tolist() == ['2025-01-01', '2025-01-02', '2025-01-03']

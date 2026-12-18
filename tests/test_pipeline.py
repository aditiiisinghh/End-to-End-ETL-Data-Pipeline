import sqlite3
import subprocess
import sys
import pandas as pd
import pytest
from pipeline import run, transform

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
        capture_output=True, text=True,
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
        capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert not database.exists()

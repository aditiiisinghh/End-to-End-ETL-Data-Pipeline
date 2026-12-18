import sqlite3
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

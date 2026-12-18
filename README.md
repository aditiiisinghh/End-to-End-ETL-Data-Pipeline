# End-to-End ETL Data Pipeline

Load validated order records from CSV into SQLite with repeatable upserts.

## Getting started

Prerequisites include Python 3.12 or newer. Run the following from the repository root.

```sh
python -m pip install -r requirements.txt
python pipeline.py --source data/orders.csv --database orders.sqlite
```

## Usage

The sample orders are synthetic and released under MIT. Order IDs are unique within a batch. Re-running a batch updates matching IDs. Invalid batches fail before loading.

To check a file without opening or changing the database, run the following command. Invalid input exits with status 1, so this also works in scheduled jobs.

```sh
python pipeline.py --source data/orders.csv --validate-only
```

Quantities, prices and computed revenue must be finite and nonnegative.
Dates are stored as the calendar day in each source timestamp's own offset, including when a batch contains mixed offsets.

To diagnose invalid records, request a new JSON report alongside validation.
Record numbers start at 1 after the CSV header and refer to logical records.
The report lists reason codes without source values. Existing report files are
never overwritten. Invalid batches do not load into the database.

```sh
python pipeline.py --source data/orders.csv --validate-only --quality-report quality.json
```

## Architecture

pipeline.py implements extraction, transformation, validation and transactional loading. data/ contains sample input. tests/ verifies validation and repeatable loads.

## Verification

```sh
python -m pytest
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for local checks and issue guidance.

## License and attribution

Code is available under the [MIT License](LICENSE). Dependencies retain their respective licenses. This is an independent educational implementation by Aditi Singh.

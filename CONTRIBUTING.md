# Contributing

Use `main` as the base for changes. Check the [project contract](CONTRACT.md) for ownership and the relevant [engineering record](README.md#development) for existing verification and qualification limits. In a pull request, describe the behavior change, the evidence used to verify it, and any remaining limitations. Keep prose paragraphs on one source line.

## Verification

Install the package in a Python 3.10+ virtual environment as described in the [operator manual](docs/run-one-slot.md). The matching suite compiles the two reference encoders with a C++20 compiler. For the reviewed baseline, use WsprryPi at `8457896d526714bf4eaed183977a16b02ae75a3b` and WsprryPico at `0db1e1b6c78f09853dbc08a732c5204d927c7259`. The paths can be supplied explicitly.

```sh
python -B tests/spot_matching/verify.py --pi ../WsprryPi --pico ../WsprryPico
```

The foundation tests read the pinned Pi fixture corpus from the sibling checkout. Set `HISTORY_PI_SOURCE` when using another pinned source directory. For the collector suite, point libpq at a disposable PostgreSQL server using `PGHOST`, `PGPORT`, `PGUSER`, and your test authentication settings. The test role needs permission to create databases. The suite creates and removes its own databases and supplies fixture responses for spot retrieval. Without `HISTORY_TEST_ADMIN_DSN`, the database tests are skipped.

```sh
HISTORY_TEST_ADMIN_DSN="dbname=postgres" python -B -m unittest discover -s tests -p 'test_*.py' -v
```

Supply a minimal software fixture for a regression. Review station identifiers, locations, captures, and connection details before sharing evidence. Keep private station exports and credentials outside the repository. Report sensitive issues through the [security policy](SECURITY.md).

## Build the operator manual

Keep operator documentation in `docs/`, implementation plans in `engineering/plans/`, and prompts in `engineering/prompts/`. Keep mockups and engineering evidence in `engineering/development/`. Add operator pages to the table of contents in [the manual](docs/index.md). To build the handbook from the repository root with the same Python version as Read the Docs, run the following commands.

```sh
python3.11 -m venv docs/.venv
. docs/.venv/bin/activate
python -m pip install -r docs/requirements.txt
make -C docs html SPHINXOPTS="-E -a -n -W --keep-going"
```

Open `docs/_build/html/index.html` to read the manual locally.

## Maintain the data dictionary

Review the [data dictionary](https://wsprrypi.github.io/Wsprry-Insights/dictionary.html) alongside the manual and engineering records when changing storage or data flow. The generator reads catalog metadata after running the collector initializer and builds the station stores in memory. Review the overview labels and paths in `engineering/dictionary/template.html` and the application steps in `engineering/dictionary/build.py` by hand. A catalog cannot establish the meaning of a matcher decision or a JSON field.

From the repository root, use the installed collector dependencies and a disposable PostgreSQL 17 server with the libpq settings described under Verification. The generator refuses an existing Insights schema and rolls back its temporary schema. The browser check uses Google Chrome. Set `CHROME` to the executable path if needed.

```sh
DICTIONARY_TEST_DSN="dbname=postgres" python -m engineering.dictionary.build
python engineering/dictionary/check.py
```

Open `build/pages/index.html` locally. Commit the source changes and leave generated output under `build/`. Handbook validation checks both the manual and dictionary on pull requests. Successful runs on the current `main` publish the landing page, the generated dictionary and the [reporting overview](engineering/dictionary/reporting.html) to GitHub Pages through GitHub Actions. The manual continues to use Read the Docs. If CI was skipped, run Handbook validation manually on `main` and check the commit link on the public dictionary page.

## Licensing

Original contributions use the [MIT license](LICENSE). For copied material, record its source, revision, applicable license, and notice in [third-party notices](THIRD_PARTY_NOTICES.md).

## Reproduce the reception capacity fixture

On a dedicated, idle disposable PostgreSQL 17 instance, create a new empty database. Set the same libpq test connection settings described above. The generator stops if the database already contains the `wsprry_history` schema. It supplies both provider responses locally and expires request tickets between fixture windows to simulate a day without sleeping. Keep other writers off the cluster because the WAL position is cluster-wide.

```sh
createdb history_capacity
HISTORY_SAMPLE_DSN='dbname=history_capacity' PYTHONPATH=. python -B tests/reception_sample.py
pg_dump -Fc history_capacity -f /tmp/history-capacity.dump
wc -c /tmp/history-capacity.dump
```

Open the dashboard against this database with the viewer grants in the [reception manual](docs/reception.md). Select January 1, 2025 UTC. The [acceptance report](engineering/development/slice-b-reception.md) gives the expected per-source counts, measurements, and dashboard states.

## Verify transmission collection

The standard suite covers the station wire format, durable queue, TLS, admission, recovery, and timeline queries. OpenSSL and a loopback socket are required for the TLS cases. CI also runs the packaged reader, forwarder, and central service under systemd on a disposable Ubuntu 24.04 VM. That job builds the pinned producer and exercises signed fixture packets, the receipt cap, the observation socket, loopback HTTPS, and verified SSH provisioning. The service fixture creates machine accounts and root-owned paths and is restricted to a fresh hosted runner.

To repeat the capacity sample, create an empty database on a dedicated disposable PostgreSQL cluster and use the documented fixture connections. The test builds three station queues in a temporary directory and drains the multi-executor case through central admission.

```sh
createdb transmission_capacity
HISTORY_SAMPLE_DSN='dbname=transmission_capacity' PYTHONPATH=. python -B tests/transmission_capacity.py
pg_dump -Fc --exclude-table-data=wsprry_history.ingestion_fence transmission_capacity -f /tmp/transmission-capacity.dump
```

The [Slice C acceptance report](engineering/development/slice-c-transmission.md) records the measured limits, recovery checks, and deployment gates.

## Verify the combined view

The PostgreSQL suite includes the populated version 3 upgrade, revision replay, concurrent late inputs, conflicting replicas, and signed receiver offsets. Run both verification commands above. For Grafana, use the [viewer grants](docs/combined.md#prepare-and-refresh-the-views) and compare the linked physical count and station report totals at desktop and phone widths. The [Slice D acceptance record](engineering/development/slice-d-combined-view.md) gives the fixture expectations.

## Verify advisory frequency analysis

Run the standard PostgreSQL and pinned encoder suites. The frequency fixtures include two-band source revisions, synthetic reference and execution bindings, positive and negative offsets, refusal boundaries, independent later observations, and archive replay. The [acceptance record](engineering/development/slice-e-frequency.md) distinguishes verified analytical behavior from operational RF qualification.

For changes to [RF correction evidence or period summaries](engineering/development/applied-rf-periods.md), use the pinned Pi `correction-examples.json` and run both station cutover checks from the [collector workflow](.github/workflows/ci.yml). The `--rf` case takes the Insights checkout immediately before the RF extension and uses the same disposable PostgreSQL settings and `HISTORY_PI_SOURCE` as the main suite. It exercises predecessor validators, outstanding deliveries, populated frame evidence, and reception links. The transmission tests execute both shipped period queries with the same selections.

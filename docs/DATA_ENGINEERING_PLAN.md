# NetCheck data engineering: implementation plan

Written 2026-12-05 for you to build yourself. It turns NetCheck's single SQLite file into a small local data
platform: versioned schemas, an append-only raw layer, a Parquet lake queried with DuckDB, tested
transformations into marts and ML feature tables, a job runner with backfills, and data-quality checks.
`MLOPS_PLAN.md` builds on phases 1–6 (see the order at the end of that file).

## Where NetCheck is today

One file, `data/netcheck.db` (about 1.8 MB, about 8 days of history). WAL mode, opened through `usage.open_db()`
by five objects that each create their own tables with `CREATE TABLE IF NOT EXISTS`:

| Table | Written by | Grain | Time column | Retention |
|---|---|---|---|---|
| `quality` | `history.py` sampler | one sample / 30 s (10 s during outages) | `ts` epoch | 90 days |
| `radio` | `server.radio_loop` | one reading / 15 s | `ts` epoch | 30 days |
| `router_health` | `server._record_health` | one row / 30 s | `ts` epoch | 30 days |
| `incidents` | `history.py` detector | one row per outage | `start`/`end` epoch | forever |
| `speedtests` | `history.py` | one per test | `ts` epoch | forever |
| `usage_hourly` | `usage.py` | device × hour (summed at ingest) | `hour` **local-time text** `YYYY-MM-DD HH` | forever |
| `dest_hourly` | `behavior.py` | device × hour × service × kind | `hour` local text | 35 days |
| `presence` | `behavior.py` | one row per online session | `start`/`last` epoch | 35 days |
| `seen`, `names`, `svc_seen`, `rdns` | `usage.py`, `behavior.py` | one row per entity | epoch | forever |
| `alerts`, `control_log`, `device_policy`, `settings`, … | `notify.py`, `control.py`, `history.py` | events / config | epoch | forever |

What makes this hard to build on:
- **No raw data for usage.** Router counters are turned into hourly sums the moment they arrive, so you can't
  recompute history after fixing a bug (e.g. the 90/10 download/upload split, or the multicast that
  `behavior.py` counted for a few minutes on 2026-11-30).
- **Mixed time representations.** Epoch seconds in most tables, local-time hour strings in `usage_hourly`
  and `dest_hourly`. A change of the PC's time zone (or DST, if you ever live somewhere with it) silently
  shifts or merges hours.
- **No schema versions or migrations.** Schemas change by editing `CREATE TABLE` strings. Existing databases
  keep the old shape.
- **Gaps are implicit.** When NetCheck isn't running nothing is written, and every consumer (uptime, ML,
  charts) rediscovers gaps on its own.
- **No data-quality checks, no lineage, no backups.**
- **Retention deletes history** that the ML models would want later (radio after 30 days).

## Target architecture

```
 collectors (router poll, sampler, radio, scanner, behavior)
        │ append-only
        ▼
 BRONZE  SQLite raw tables (hot, 14–30 days)        raw_wan_counters, raw_device_ticks, quality, radio, ...
        │ nightly job, per closed day (idempotent)
        ▼
 LAKE    data/lake/<table>/date=YYYY-MM-DD/*.parquet   (cold, forever, zstd)
        │ DuckDB SQL models
        ▼
 SILVER  cleaned: UTC, deduplicated, gap-flagged, units fixed
        │
        ▼
 GOLD    marts for the dashboard + feature tables for ML (point-in-time correct)
        │
        ├──► FastAPI endpoints / Analyst / CSV exports
        └──► MLOps datasets (MLOPS_PLAN phase 1)

 job runner (DAG, backfills, jobs table) + data-quality checks + catalog/lineage + backups
```

New dependency: `duckdb` (`pip install duckdb`). Already installed: `pyarrow`, `pandas`, `pytest`.

## Package layout to create

```
netcheck/data/
  store.py           # one place that opens connections; read-only connections for analytics
  migrations/        # 0001_baseline.sql, 0002_utc_hours.sql, ...
  migrate.py         # applies pending migrations, records them in schema_migrations
  catalog.yml        # every table and column: meaning, unit, grain, owner, retention, PII flag
  lake.py            # export closed days to Parquet, compaction, retention
  duck.py            # DuckDB connection with views over lake + attached SQLite
  models/            # SQL transformations: silver_*.sql, gold_*.sql, feat_*.sql
  checks.py          # data-quality checks
  jobs.py            # job runner: DAG, schedule, backfill CLI
  backup.py
tests/data/          # migration tests, model tests on the synthetic DB, check tests
```

---

## Phase 0: inventory and data contracts (1 day)

**Goal:** know exactly what you have before changing it.

- [ ] `catalog.yml`: for every table and column write the meaning, unit (bytes, ms, dB, %), allowed range,
      nullability, grain, primary key, time zone, writer module, retention and a **PII flag** (MACs, device
      names, hostnames, remote addresses and services are personal data).
- [ ] A script that compares `catalog.yml` with the live schema (`PRAGMA table_info`) and fails on
      undocumented columns. It becomes a test.
- [ ] Write down the **invariants** you'll check in phase 6, e.g. `0 ≤ loss ≤ 100`, `rtt > 0 or NULL`,
      SINR between −20 and 40 dB, `incidents.end ≥ start`, router byte counters only go up except at reboot,
      at most one open `presence` session per device.

**Done when:** every table has an entry and the comparison script passes.

## Phase 1: schema versions, migrations, one way in (2 days)

**Goal:** schemas change through migrations, and time is stored one way.

- [ ] `schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at REAL)`.
- [ ] `0001_baseline.sql`: today's schemas exactly (copied from the `CREATE TABLE IF NOT EXISTS` strings).
      On an existing DB, `migrate.py` marks 0001 as applied without running it.
- [ ] Replace the scattered `CREATE TABLE IF NOT EXISTS` blocks with one `migrate()` call at startup
      (in `lifespan`, before any thread starts).
- [ ] **`0002_utc_hours.sql` and a Python step:** add `hour_ts INTEGER` (UTC epoch of the hour start) to
      `usage_hourly` and `dest_hourly`, fill it from the local strings using the PC's zone at migration time,
      switch writers and readers to `hour_ts`, then drop the text column in a later migration. Local hours
      become a view or a display-time conversion.
- [ ] Each migration runs inside a transaction and takes a backup first (`backup.py`, phase 8, can start as
      `sqlite3.Connection.backup()`).
- [ ] Tests: apply all migrations to an empty DB and to a copy of a DB at version 0001. The results must match.

**Done when:** `python -m netcheck.data.migrate --status` lists versions, and no module creates tables any more.
**Pitfall:** five objects open the DB at import time in `server.py`. Run migrations before they're created,
or make their constructors call `migrate()` idempotently.

## Phase 2: bronze, a raw append-only layer (2–3 days)

**Goal:** keep observations before aggregation, so any figure can be recomputed.

- [ ] `raw_wan_counters(ts, rx_bytes, tx_bytes, iface, router_uptime_s)`: one row per router poll (5 s, about
      17,000 rows/day, tiny). This makes whole-network usage recomputable and exposes router reboots.
- [ ] `raw_device_ticks(ts, mac, ip, bytes, conns, source, window_s)`: one row per device per connection-table
      read, after `feed_conntrack` has attributed bytes, before the hourly sum. About 10 devices × one read every
      5–60 s: under 200,000 rows/day. Don't store every raw connection (around 3 M rows/day: too much for SQLite).
- [ ] `raw_flows_sampled(ts, mac, remote, port, proto, bytes_delta)`: optional, the per-connection growth for 1 read
      in 12 (about 1/minute), for re-analysing services later.
- [ ] `ingest_runs(id, started, collector, version)`: which NetCheck version wrote which rows (tag raw rows with it).
- [ ] Keep `usage_hourly` and `dest_hourly` for now, but rebuild them from bronze in phase 4 and compare.
- [ ] Hot retention of bronze: 14–30 days in SQLite. Older days live in the lake (phase 3).

**Done when:** for any hour of the last 14 days, summing `raw_device_ticks` reproduces `usage_hourly`
within 1 %.
**Pitfall:** writes come from the 5-s router loop. Batch inserts (`executemany` once per poll) and commit
once, or you'll add disk latency to every poll.

## Phase 3: the Parquet lake and DuckDB (2 days)

**Goal:** cheap, columnar, forever storage that you can query with SQL.

- [ ] `lake.py export --date D`: for each bronze/event table, write rows of the **closed** local day D
      (or UTC day, choose one and document it) to `data/lake/<table>/date=D/part-0.parquet` (zstd).
      Idempotent: rewriting a day replaces its folder atomically (write to a temp folder, then rename).
- [ ] Parquet schemas from `catalog.yml` (explicit pyarrow schemas, not inferred), with column comments.
- [ ] After a successful export **and** its quality checks (phase 6), SQLite retention may delete the day.
      Never delete a day that isn't in the lake.
- [ ] `duck.py`: a DuckDB connection with
  - `ATTACH 'data/netcheck.db' (TYPE sqlite, READ_ONLY)` for hot data,
  - views over the lake: `CREATE VIEW lake_quality AS SELECT * FROM read_parquet('data/lake/quality/*/*.parquet', hive_partitioning=true)`,
  - unified views (hot ∪ cold) per table.
- [ ] Monthly compaction: merge a month of daily files into one per table once the month is closed.
- [ ] Notebook-free exploration: `python -m netcheck.data.duck "SELECT …"` prints a table.

**Done when:** a DuckDB query over 30 days of `quality` returns in under a second, and deleting rows from
SQLite doesn't change the unified view's result.

## Phase 4: transformations (silver, gold, features) (3–4 days)

**Goal:** tested SQL models that every consumer reads, instead of ad-hoc queries spread over modules.

Write each model as a `.sql` file (`CREATE OR REPLACE TABLE … AS SELECT …` in DuckDB) plus a short YAML block
with its inputs, grain and tests. dbt with the `dbt-duckdb` adapter does exactly this if you want to learn dbt.
Plain SQL files run by `jobs.py` are fine too.

Silver (clean, one row per real observation):
- [ ] `silver_quality`: UTC, duplicates removed, `loss` clipped to 0–100, `rtt` NULL when 2000 ms means "no reply",
      plus a `gap_before_s` column.
- [ ] `silver_gaps`: one row per period NetCheck wasn't running or the PC was off the Wi-Fi (from sample spacing
      > 90 s and from `quality` rows with the router unreachable). **Every consumer uses this one table.**
- [ ] `silver_device_usage`: from `raw_device_ticks`, with the download/upload split as an explicit, versioned
      assumption column (`split_rule = 'conntrack_90_10_v1'`).
- [ ] `silver_wan_usage`: deltas of `raw_wan_counters` with counter resets (router reboots) handled.
- [ ] `silver_radio`: legs, grades, EN-DC state, cell changes (with the PCI-rotation quirk from ROADMAP handled once).

Gold (what the dashboard and the Analyst show):
- [ ] `gold_usage_hourly` / `gold_usage_daily` per device and whole network (replaces direct `usage_hourly` reads).
- [ ] `gold_quality_hourly`: p50/p95 latency, jitter, loss, samples, covered seconds per hour.
- [ ] `gold_outages`: incidents joined with the radio state at the start, duration, and whether a reboot followed.
- [ ] `gold_uptime_daily`: up/down/degraded/unobserved seconds per day (the Reliability page's numbers, from one place).
- [ ] `gold_radio_hourly`, `gold_service_usage_daily`, `gold_presence_daily` (online minutes, first/last seen per device and day).
- [ ] `gold_coverage_daily`: share of WAN traffic attributed to devices (today shown live as "coverage").

Feature tables (for MLOPS_PLAN):
- [ ] `feat_usage_hourly`: one row per hour with target and lags (1 h, 2 h, 24 h, 168 h), rolling means, hour, weekday,
      devices online, and a `gap` flag. **Point-in-time:** a row's features use only data from before its hour.
- [ ] `feat_quality_samples`: latency features for the anomaly model.
- [ ] `feat_device_daily`: per device and day, for clustering and anomalies.

Tests:
- [ ] Unit tests on the synthetic DB (the MLOps plan's `tests/fixtures/synth.py`): known inputs → known outputs,
      e.g. an injected 10-minute outage gives exactly 600 down seconds in `gold_uptime_daily`.
- [ ] Reconciliation tests: `gold_usage_daily` total = `silver_wan_usage` total ± coverage.

**Done when:** the Reliability and Insights pages read gold tables and show the same numbers as before (or you
can explain each difference as a bug fixed).
**Pitfall:** DuckDB holds a write lock on its own database file. Keep gold tables in a separate
`data/warehouse.duckdb` that only the job runner writes, and open it read-only from the server.

## Phase 5: orchestration (2 days)

**Goal:** jobs with dependencies, retries, history and backfills, without a heavy orchestrator.

- [ ] `jobs.py`: declare jobs as functions with `deps`, a schedule (cron-like string or "daily 03:30") and a
      partition key (usually the date):
  ```python
  @job(deps=[], schedule="daily 03:30", partition="date")
  def export_lake(date): ...
  @job(deps=["export_lake"], partition="date")
  def build_silver(date): ...
  @job(deps=["build_silver"], partition="date")
  def build_gold(date): ...
  @job(deps=["build_gold"], partition="date")
  def run_checks(date): ...
  @job(deps=["run_checks"], schedule="daily 04:00")
  def train_models(): ...            # MLOPS_PLAN phase 4
  ```
- [ ] `job_runs(id, job, partition, started, ended, status, rows_in, rows_out, error, code_version)`.
- [ ] Idempotency by partition: re-running a job for a date replaces that date's output, never appends twice.
- [ ] **Catch-up**: the PC is often off at 03:30. At startup, run every scheduled job whose last successful
      partition is behind.
- [ ] **Backfill CLI**: `python -m netcheck.data.jobs backfill build_gold --from 2026-11-27 --to 2026-12-05`.
- [ ] Jobs run in a worker thread or subprocess, one at a time, at low priority, and never during an outage
      (the sampler needs the CPU then).
- [ ] A **Data pipeline** card in Settings: last run per job, status, duration, rows, a "Run now" and a "Backfill" button.
- [ ] Stretch: re-declare the same DAG in **Dagster** (software-defined assets map well onto bronze/silver/gold)
      to compare with your own runner. Don't make it a requirement for running NetCheck.

**Done when:** the PC can be off for three days, and on the next start the lake and gold tables catch up by themselves.

## Phase 6: data quality (2 days)

**Goal:** bad data is caught before it reaches a chart or a model.

- [ ] `checks.py` with check types: freshness (newest row < N minutes old while NetCheck runs), volume (rows
      per day within the expected range given the gaps; e.g. `quality` ≈ covered seconds / 30), schema (matches
      `catalog.yml`), ranges and nulls from the phase 0 invariants, uniqueness of keys, referential integrity
      (every `mac` in usage exists in `seen`), and monotonic counters in `raw_wan_counters` except at reboots.
- [ ] `check_results(run_id, check, table, partition, status, observed, expected, severity)`.
- [ ] Severity: `error` blocks downstream jobs for that partition (no lake deletion, no training on it);
      `warn` is shown only.
- [ ] Anomaly-style checks on the pipeline itself: today's row count vs the median of the last 14 days.
- [ ] Optional: express table schemas with **Pandera** and validate DataFrames in Python jobs.
- [ ] A **Data health** panel: checks passed/failed per table for the last 7 days, and gaps.

**Done when:** you corrupt a value on purpose (e.g. set a `loss` to 250 on a copy) and the pipeline stops at
`run_checks` with a readable failure.

## Phase 7: catalog and lineage (1 day)

- [ ] Generate `docs/DATA_CATALOG.md` from `catalog.yml` + the models' YAML (tables, columns, units, owners,
      retention, PII) in a job or a script. Commit the generated file.
- [ ] Lineage graph from the job DAG and model inputs, rendered as a Mermaid diagram in the catalog
      (collector → bronze → lake → silver → gold → page/model).
- [ ] Link each dashboard figure's "i" tooltip to its gold table and column (helps the Analyst cite sources too).

## Phase 8: backups, retention and privacy (1 day)

- [ ] Nightly `sqlite3` online backup of `netcheck.db` to `data/backups/netcheck-YYYY-MM-DD.db`, keep 7 daily +
      4 weekly. A **restore test** in the test suite (back up, restore to a temp path, run `migrate --status`).
- [ ] Retention policy in `catalog.yml`, applied by one job (instead of the scattered `DELETE`s in
      `history.py` and `behavior.py`): hot SQLite 30 days, lake forever for aggregates, 90 days for
      per-device destinations (personal data), configurable in Settings.
- [ ] Privacy: a "Delete everything about this device" action (all tables and lake partitions), and an
      export option that replaces MACs with salted hashes for sharing data (e.g. with an ISP).
- [ ] The lake, `warehouse.duckdb`, MLflow files and backups all stay under `data/`, which `.gitignore` already excludes.
      Add `*.parquet` and `*.duckdb` to `.gitignore` anyway, in case one is ever written elsewhere.

## What not to build

A Postgres server, Kafka, Spark, Airflow, a cloud warehouse. Your data is megabytes a day. SQLite + Parquet + DuckDB
handles 100× that on one PC, and every piece runs in-process.

## Checklist summary

| Phase | Days | Output |
|---|---|---|
| 0 Inventory | 1 | `catalog.yml`, invariants, schema-diff test |
| 1 Migrations | 2 | `schema_migrations`, UTC `hour_ts`, one `migrate()` |
| 2 Bronze | 2–3 | `raw_wan_counters`, `raw_device_ticks`, reconciliation |
| 3 Lake | 2 | daily Parquet partitions, DuckDB views, compaction |
| 4 Transformations | 3–4 | silver/gold marts, feature tables, SQL tests |
| 5 Orchestration | 2 | job DAG, catch-up, backfill CLI, pipeline card |
| 6 Data quality | 2 | checks, blocking severities, Data health panel |
| 7 Catalog/lineage | 1 | generated catalog, Mermaid lineage |
| 8 Backups/privacy | 1 | nightly backups, restore test, retention job, device erase |

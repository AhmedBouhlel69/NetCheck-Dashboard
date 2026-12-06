# NetCheck MLOps pipeline: implementation plan

Written 2026-12-05 for you to build yourself. Each phase says what to build, where, and how you know it's done.
Do the phases in order: each one leans on the one before. Read `DATA_ENGINEERING_PLAN.md` alongside: its
phases 1–4 build the data this pipeline trains on (see "Order with the data plan" at the end).

## Where NetCheck is today

| Model | Where | Algorithm | How it's checked today |
|---|---|---|---|
| Usage forecaster | `ml.py` `Insights.forecast` | GradientBoosting, quantile 10/50/90 %, recursive 24 h | One backtest: WAPE of 1-h-ahead forecasts on the last 24 h (needs 96 h) |
| Latency anomaly detector | `ml.py` `Insights.latency` | IsolationForest, 3 % contamination | No labels, no score |
| Load → latency | `ml.py` `Insights.latency` | HuberRegressor | None |
| Best hours | `ml.py` `Insights.latency` | Per-hour quantiles | None (statistics) |
| Latency drivers | `ml.py` `Insights._drivers` | Boosting + SHAP | None |
| Device usage anomalies | `ml.py` `Insights.devices` | Robust z-score | None |
| Device behavior groups | `ml.py` `Insights.devices` | KMeans k = 2–3 | None |
| Analyst intent model | `analyst/nlu.py` | TF-IDF (word + char) + LogisticRegression | `python -m netcheck.analyst.eval` (held-out phrasings), run by hand |

How it runs: `insights_loop` in `server.py` calls `Insights.build()` every 5 minutes. Every model is retrained
from scratch on the full history, kept in memory only and thrown away at the next build. No model file, no
version, no record of which data or parameters produced a figure, no history of accuracy, and no check that a
new model is better than the last one. Model cards are a dict (`CARDS`) and SHAP explanations live in `explain.py`.

What's already installed and useful: `mlflow 3.11`, `lightgbm 4.6`, `shap 0.51`, `scikit-learn 1.8`,
`pyarrow 23`, `pytest 9`. Python 3.14.

## Ground rules (single PC, personal data)

- **Local first.** MLflow with a local SQLite backend and artifact folder under `data/`. No cloud, no
  Kubernetes, no feature-store server. Everything must work with the PC offline.
- **Personal data never leaves the PC.** CI and tests run on a synthetic database you generate (phase 0).
- **The dashboard must never wait for training.** Serving loads a saved model; training runs in the background.
- **Every model needs a baseline.** A model that can't beat a naive rule doesn't get promoted.
- **Small data.** You have about 8 days and 350 usage hours. Prefer evaluation that's honest on small data
  (rolling-origin backtests, bootstrap intervals) over fancy models.

## Target architecture

```
 SQLite (hot) + Parquet lake (DATA_ENGINEERING_PLAN)
        │
        ▼
 feature builders  ── as_of timestamp, point-in-time correct ──►  dataset snapshot (Parquet + fingerprint)
        │
        ▼
 training pipeline (daily / on drift)  ──►  MLflow run: params, metrics, data fingerprint, model, card, SHAP
        │
        ▼
 evaluation gate: backtest vs baseline vs current champion  ──►  registry alias "champion" (or rejected)
        │
        ▼
 serving (every 5 min): load champion, predict, log predictions  ──►  predictions table
        │
        ▼
 monitoring: realised accuracy, interval coverage, drift, freshness  ──►  Models page + "model" alerts → retrain
```

## Package layout to create

```
netcheck/mlops/
  __init__.py
  spec.py          # ModelSpec protocol: build_dataset / train / evaluate / predict / baseline
  datasets.py      # point-in-time dataset builders + fingerprint
  registry.py      # thin wrapper over MLflow: log_run, load_champion, promote, rollback
  train.py         # CLI + scheduled entry point: python -m netcheck.mlops.train [model] [--as-of]
  evaluate.py      # backtesting, metrics, promotion gate
  serve.py         # in-process model cache with hot swap, fallback to baseline
  monitor.py       # realised accuracy, drift (PSI), freshness, alerts
  models/
    forecast.py  anomaly.py  load_latency.py  drivers.py  device_anomaly.py  clusters.py  intent.py
tests/
  conftest.py      # synthetic DB fixture
  fixtures/synth.py
  test_datasets.py test_models.py test_gate.py test_serve.py
```

---

## Phase 0: groundwork (½–1 day)

**Goal:** reproducible environment and a test database without personal data.

- [ ] `pyproject.toml` (or `requirements.txt` + `requirements-dev.txt`) with pinned versions of everything
      imported today (fastapi, uvicorn, pandas, numpy, scikit-learn, shap, threadpoolctl, requests, urllib3)
      plus mlflow, lightgbm, pytest. Record the Python version.
- [ ] `tests/fixtures/synth.py`: builds a fresh `netcheck.db` with the same schemas, filled with N days of
      generated data: a daily usage curve with weekly seasonality and noise, latency with evening peaks,
      injected outages (also written to `incidents`), 6 fake devices with distinct patterns (phone, TV,
      camera, PC). Seeded, so the same seed gives the same DB.
- [ ] `tests/conftest.py`: fixture that points `usage.DB` at a temp file filled by `synth.py`.
- [ ] A **golden test**: run today's `Insights.build()` on the synthetic DB and save the output JSON. Every
      later refactor must reproduce it (within a tolerance), until you deliberately change a model.

**Done when:** `pytest` passes on a clean checkout with no `data/` folder.
**Pitfall:** `ml.py` reads from the live `UsageTracker`/`History` objects. Pass them in (it already does via
the constructor), so tests can hand it ones that point at the synthetic DB.

## Phase 1: separate training from serving (2–3 days)

**Goal:** each model becomes a self-contained unit with a fixed interface, trainable for any past moment.

- [ ] `spec.py`: a `ModelSpec` protocol:
  ```python
  class ModelSpec(Protocol):
      name: str                                             # "usage_forecaster"
      def build_dataset(self, store, as_of: datetime) -> Dataset: ...   # only data with ts < as_of
      def train(self, ds: Dataset, params: dict) -> Any: ...            # returns a fitted model object
      def evaluate(self, store, as_of: datetime, params: dict) -> dict: ...  # backtest metrics (phase 3)
      def baseline(self, ds: Dataset) -> Any: ...                       # naive model, same predict()
      def predict(self, model, store, now: datetime) -> dict: ...       # what the dashboard shows
      default_params: dict
  ```
- [ ] `datasets.py`: `Dataset` = DataFrame + metadata (`as_of`, row count, time range, fingerprint =
      SHA-256 of the sorted parquet bytes or of `(row count, min ts, max ts, sum of target)`).
      **Point-in-time rule:** a dataset for `as_of` uses only rows with `ts < as_of`. That's what makes
      backtests honest.
- [ ] Move each model out of `ml.py` into `mlops/models/*.py` behind the interface. Keep `Insights.build()`
      as the façade the dashboard calls, now calling `spec.predict()` with a model from `serve.py`.
- [ ] Seeds everywhere (`random_state`), and `threadpool_limits` stays.

**Done when:** the golden test still passes and `python -m netcheck.mlops.train usage_forecaster --as-of 2026-12-01T00:00`
trains on data before that moment only.
**Pitfall:** the forecaster's lag features and its "router average since boot" fallback read live state.
Make the fallback the `baseline()`, and give `predict()` the live router numbers explicitly.

## Phase 2: experiment tracking and model registry with MLflow (1–2 days)

**Goal:** every training run is recorded and every model the dashboard uses has a version.

- [ ] `registry.py`: `mlflow.set_tracking_uri("sqlite:///data/mlflow.db")`, artifacts in `data/mlartifacts/`.
      (Both are under `data/`, already git-ignored.)
- [ ] Each training run logs:
  - params (the model's hyperparameters, `as_of`, feature list), tags (git commit, NetCheck version, dataset fingerprint)
  - metrics from `evaluate()` (phase 3), and the same metrics for the baseline
  - artifacts: the model (`mlflow.sklearn.log_model`, or `mlflow.pyfunc` for the recursive forecaster),
    the model card as markdown generated from `CARDS`, a SHAP summary plot where it applies, and the
    dataset snapshot (Parquet) or at least its fingerprint and time range
  - the input example and signature
- [ ] Registered models, one per spec: `netcheck.usage_forecaster`, `netcheck.latency_anomaly`, … Use
      aliases rather than stages: `champion` (served) and `challenger` (newest candidate).
- [ ] `registry.load_champion(name)` returns `(model, version)` or `None`.
- [ ] Add `mlflow ui --backend-store-uri sqlite:///data/mlflow.db` to the README as the way to browse runs.

**Done when:** `mlflow ui` shows a run per model with metrics and artifacts, and each registered model has a `champion`.
**Pitfall:** MLflow import is slow (seconds). Import it lazily inside `registry.py` functions, never at
`server.py` import time.

## Phase 3: evaluation harness and baselines (3–4 days, the most valuable phase)

**Goal:** an honest number for every model, and a comparison with a naive alternative.

Forecaster (has real labels: the usage that actually happened):
- [ ] **Rolling-origin backtest:** for each of the last K days (K = 7 when you have the data), train with
      `as_of = that day 00:00`, forecast the next 24 h recursively, compare with what happened.
- [ ] Metrics: WAPE of the median, **pinball loss** for the 10 % and 90 % quantiles, **interval coverage**
      (share of actual hours inside 10–90 %, should be near 80 %), and error by horizon (1 h, 6 h, 24 h).
- [ ] Baselines: seasonal naive (same hour yesterday), same hour last week once you have 2+ weeks, and
      the current "router average since boot" rule.
- [ ] Challenger to try: LightGBM with `objective="quantile"` (installed). Optional: conformal prediction
      (calibrate the interval on backtest residuals) instead of two extra quantile models.

Latency anomaly detector (no labels, so make weak ones):
- [ ] Weak labels from the deterministic outage detector: samples inside `incidents` of kind `down`,
      `wifi` and `degraded` are positives. Report **precision/recall/PR-AUC against incidents**, plus
      the alert rate (flags per day). Both matter: a detector that flags everything has perfect recall.
- [ ] Baseline: a fixed threshold (latency > 3× median or loss > 5 %).

Load → latency regression:
- [ ] Holdout MAE on the last 20 % of time; **bootstrap 95 % interval of the slope** (ms per Mb/s). Report
      "not significant" when the interval contains 0. Baseline: predict the median latency.

Device usage anomalies and clusters:
- [ ] Anomalies: inject synthetic spikes into a copy of a device's history (on the synthetic DB, and on a
      copy of your real one locally) and measure the share found. Report the alert rate on real data.
- [ ] Clusters: silhouette score and **stability**: adjusted Rand index between assignments from two
      consecutive days. Unstable groups (ARI < 0.6) shouldn't be shown as facts.

Intent model:
- [ ] Move `analyst/eval.py` into the harness unchanged: accuracy on held-out phrasings, refusal rate on
      off-topic questions, per-intent confusion. Threshold: no regression below the current score.

Common:
- [ ] `evaluate.py` writes a JSON report per run (also logged to MLflow) and a one-line summary per model.
- [ ] **Promotion gate** (`evaluate.gate(challenger, champion, baseline)`):
  1. beats the baseline on the primary metric (forecaster: WAPE; anomaly: PR-AUC; intent: accuracy),
  2. isn't worse than the champion by more than a tolerance (e.g. 2 % relative),
  3. sanity checks pass: no NaN predictions, forecast ≥ 0, interval coverage between 60 % and 95 %,
     anomaly alert rate below 10 per day,
  4. was trained on at least the model's `needed` rows.

  Only then set the `champion` alias. Otherwise keep the old champion and log why.

**Done when:** `python -m netcheck.mlops.evaluate --all` prints a table of model vs baseline vs champion
for every model, and the gate's decision is visible in MLflow.
**Pitfall:** with 8 days of data some backtests can't run yet. The harness must say "not enough history
(have 3 of 7 days)" instead of reporting a number from 1 day.

## Phase 4: training pipeline and scheduling (1–2 days)

**Goal:** retrain on a sensible cadence, not every 5 minutes, and never block the dashboard.

- [ ] Split today's single loop in `server.py` into:
  - **scoring** every 5 minutes: `serve.py` predicts with the champion (milliseconds),
  - **retraining** once a day (e.g. 04:00, or at the first run after it) and on demand from the Models
    page ("Retrain now" already exists: point it here), plus when monitoring reports drift (phase 6).
- [ ] Training runs in a separate **process** (`multiprocessing` or a subprocess running
      `python -m netcheck.mlops.train --all`), so a crash or a long fit can't freeze the server. It reads
      the DB read-only.
- [ ] A `jobs` table (shared with the data plan's job runner): job name, start, end, status, error,
      MLflow run id. Show the last training run on the Models page.
- [ ] Idempotent: running training twice with the same `as_of` gives the same metrics.

**Done when:** the server process never imports scikit-learn's fitting code during normal operation, and
the Models page shows "trained 04:00 · champion v7 · gate passed".

## Phase 5: serving (1 day)

- [ ] `serve.py`: cache `{name: (model, version, loaded_at)}`. Check the registry every few minutes; when the
      `champion` version changes, load the new one and swap atomically.
- [ ] **Fallbacks:** no champion yet → baseline. Champion fails to load or predict → previous version, then
      baseline. Every figure on the page states its source ("model v7", "baseline: same hour yesterday").
- [ ] A **rollback** action on the Models page: point `champion` back to the previous version.
- [ ] **Prediction log** table `predictions(ts, model, version, target_ts, horizon_h, p10, p50, p90,
      features_hash)`. The forecaster logs every forecast hour, which lets phase 6 score forecasts once
      the hour has happened.

**Done when:** deleting `data/mlflow.db` leaves the dashboard working on baselines, and a promotion shows on
the page within 5 minutes without restarting NetCheck.

## Phase 6: monitoring (2 days)

**Goal:** know when a model has stopped being right, and act.

- [ ] **Realised accuracy:** join `predictions` with actual `usage_hourly` once the hour is complete:
      trailing-7-day WAPE and interval coverage per horizon. Same for the anomaly detector against new
      incidents.
- [ ] **Data drift:** Population Stability Index of each input feature (last 7 days vs the training window).
      Rule of thumb: PSI > 0.25 is drift. Typical real causes here: router moved (SINR and latency shift),
      new device (usage level), carrier changes, a new NetCheck version changing how a figure is measured.
- [ ] **Freshness:** age of the newest training row and of the champion; "stale" after 3 days without a
      successful run.
- [ ] **Training/serving skew:** recompute the features of a few served predictions through the training
      path and compare. They must be identical.
- [ ] Actions: drift or accuracy below threshold → schedule a retrain; still bad after retraining → an alert
      in a new notifier category `model` ("Usage forecast is off: 40 % error this week") and a "degraded"
      badge on the model card.
- [ ] A **Model health** panel on Insights > Models: champion version, trained when, gate result, realised
      accuracy sparkline, drift per feature.

**Done when:** you can move the router to another room for a day and watch drift appear on the Models page.

## Phase 7: CI/CD (1 day)

- [ ] `.github/workflows/ci.yml` on push and PR: install pinned deps, `pytest`, the evaluation harness on
      the synthetic DB, and the intent-model eval with its threshold. Fail the build on regressions.
- [ ] `pre-commit` with ruff (lint + format).
- [ ] A **model regression check** in CI: on the synthetic DB, the forecaster's backtest WAPE and the
      anomaly PR-AUC must stay within tolerance of stored reference values (`tests/reference_metrics.json`).
      Update the reference deliberately, in the same commit as the model change.
- [ ] Never upload `data/`, MLflow runs or real metrics to GitHub.

**Done when:** a PR that breaks the forecaster turns CI red.

## Phase 8: stretch goals (pick what interests you)

- Hyperparameter search with **Optuna**, every trial logged as a nested MLflow run, objective = backtest metric.
- **LightGBM global model** for device usage (one model across devices with a device-id feature) instead of z-scores.
- **Conformal prediction** for forecast intervals (guaranteed coverage on exchangeable data).
- **Changepoint detection** (e.g. `ruptures`) on SINR and latency, feeding "what changed" explanations to the Analyst.
- **Active learning for the intent model:** questions the Analyst answered with low confidence go to a review
  list. You label them and they join the training set (`analyst_learned.json` is a start).
- **Model cards generated from MLflow** (metrics, data window, gate decision) instead of the static `CARDS` dict.

## What not to build

Kubeflow, Airflow, Feast, a model-serving server (BentoML/Seldon), Docker for the app, a GPU. All are aimed at
teams and clusters. Here they'd add more moving parts than the models themselves.

## Order with the data plan

1. Data plan phase 0–1 (inventory, migrations, UTC timestamps): the ML datasets depend on stable schemas.
2. MLOps phase 0–1 (synthetic DB, golden test, ModelSpec).
3. Data plan phase 2–4 (raw layer, Parquet lake, gold marts and **feature tables**): `datasets.py` then reads
   feature tables instead of querying raw tables.
4. MLOps phase 2–3 (MLflow, evaluation).
5. Data plan phase 5–6 (job runner, data quality): training becomes a job in the same runner, and it refuses
   to train on a partition that failed its quality checks.
6. MLOps phase 4–7.

## Checklist summary

| Phase | Days | Output |
|---|---|---|
| 0 Groundwork | 0.5–1 | pinned deps, synthetic DB, golden test |
| 1 Train/serve split | 2–3 | `ModelSpec`, point-in-time datasets |
| 2 MLflow | 1–2 | runs, registry, champion alias |
| 3 Evaluation | 3–4 | backtests, baselines, promotion gate |
| 4 Pipeline | 1–2 | daily training in a subprocess, jobs table |
| 5 Serving | 1 | hot swap, fallbacks, rollback, prediction log |
| 6 Monitoring | 2 | realised accuracy, drift, Model health panel |
| 7 CI/CD | 1 | GitHub Actions, regression reference |

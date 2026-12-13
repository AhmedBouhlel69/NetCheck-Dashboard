"""Score investigations against reviewed incidents and planted simulations.

This is a development evaluation, not part of NetCheck's runtime or analyst.
It reads labels and the real history without modifying either one.

    python -m netcheck.agent.eval
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from . import label, sim
from .engine import Engine

REAL_TARGET = 24
SIM_TARGET = 14


def _labels(path: Path) -> dict[int, dict]:
    try:
        payload = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"could not read incident labels at {path}: {exc}") from exc
    rows = payload.get("incidents", {}) if isinstance(payload, dict) else {}
    out = {}
    for raw_id, value in rows.items():
        if not isinstance(value, dict) or value.get("by") not in ("you", "reviewer"):
            continue
        cause = value.get("label")
        if not cause or cause == "unknown":
            continue
        try:
            iid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if cause in label.CAUSES:
            out[iid] = value
    return out


def _incident_result(engine: Engine, incident_id: int) -> dict:
    result = engine.start(incident_id, persist=False)
    verdict = result.get("verdict") or {}
    return {"cause": verdict.get("cause", "not_explained"),
            "confidence": verdict.get("confidence", "undetermined"),
            "investigation_id": result.get("id")}


def _confusion(rows: list[tuple[str, str]]) -> Counter:
    return Counter(rows)


def _print_confusion(title: str, results: list[tuple[str, str]]) -> None:
    print(f"\n{title} confusion table (rows = reviewed, columns = engine):")
    if not results:
        print("  no scored incidents")
        return
    causes = sorted({cause for pair in results for cause in pair})
    counts = _confusion(results)
    width = max(15, max(len(name) for name in causes) + 1)
    print(f"{'reviewed':>{width}} " + " ".join(f"{name[:12]:>12}" for name in causes))
    for actual in causes:
        cells = [str(counts[(actual, predicted)]) for predicted in causes]
        print(f"{actual:>{width}} " + " ".join(f"{cell:>12}" for cell in cells))


def score_real(db_path: Path, labels_path: Path) -> tuple[int, int, int, list[tuple[str, str]]]:
    labels = _labels(labels_path)
    if not db_path.exists():
        return 0, 0, 0, []
    connection = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        rows = {int(row[0]): row[1] for row in connection.execute("SELECT id, start FROM incidents")}
    finally:
        connection.close()
    engine = Engine(db_path, state_path=None)
    scored: list[tuple[str, str]] = []
    wrong_high = 0
    for incident_id, item in sorted(labels.items()):
        if incident_id not in rows:
            continue
        result = _incident_result(engine, incident_id)
        actual, predicted = item["label"], result["cause"]
        scored.append((actual, predicted))
        wrong_high += predicted != actual and result["confidence"] == "high"
    correct = sum(actual == predicted for actual, predicted in scored)
    return correct, len(scored), wrong_high, scored


def score_simulation(seed: int = 7) -> tuple[int, int, int, list[tuple[str, str]]]:
    with TemporaryDirectory(prefix="netcheck-agent-eval-") as temp:
        db_path = Path(temp) / "netcheck.db"
        scenarios = sim.build(db_path, seed=seed)
        engine = Engine(db_path, state_path=None)
        scored: list[tuple[str, str]] = []
        wrong_high = 0
        for incident_id, scenario in enumerate(scenarios, start=1):
            expected = scenario[2]
            result = _incident_result(engine, incident_id)
            predicted = result["cause"]
            scored.append((expected, predicted))
            wrong_high += predicted != expected and result["confidence"] == "high"
    correct = sum(actual == predicted for actual, predicted in scored)
    return correct, len(scored), wrong_high, scored


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m netcheck.agent.eval", description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", type=Path, default=label.DB, help="read-only NetCheck history database")
    parser.add_argument("--labels", type=Path, default=label.LABELS, help="reviewed incident label JSON")
    parser.add_argument("--seed", type=int, default=7, help="simulation seed")
    parser.add_argument("--real-target", type=int, default=REAL_TARGET, help="minimum correct reviewed incidents")
    parser.add_argument("--sim-target", type=int, default=SIM_TARGET, help="minimum correct simulation scenarios")
    args = parser.parse_args(argv)

    try:
        real_correct, real_total, real_wrong_high, real_rows = score_real(args.db, args.labels)
    except (RuntimeError, sqlite3.Error, ValueError, OSError) as exc:
        print(f"Real incident evaluation failed: {exc}", file=sys.stderr)
        return 1
    try:
        sim_correct, sim_total, sim_wrong_high, sim_rows = score_simulation(args.seed)
    except (sqlite3.Error, ValueError, OSError) as exc:
        print(f"Simulation evaluation failed: {exc}", file=sys.stderr)
        return 1

    _print_confusion("Reviewed incidents", real_rows)
    _print_confusion("Simulation", sim_rows)
    print(f"\nReviewed incidents: {real_correct}/{real_total} correct (target: at least {args.real_target}/30)")
    print(f"Simulation:         {sim_correct}/{sim_total} correct (target: {args.sim_target}/{SIM_TARGET})")
    wrong_high = real_wrong_high + sim_wrong_high
    print(f"Wrong high-confidence verdicts: {wrong_high}")
    passed = real_correct >= args.real_target and sim_correct >= args.sim_target and wrong_high == 0
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

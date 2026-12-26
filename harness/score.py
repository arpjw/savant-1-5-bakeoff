#!/usr/bin/env python3
"""Score blind runs and update scores.csv.

The scorer never sees model names while judging. After scoring, the script
reveals the mapping and appends rows to scores.csv.

Usage:
    # Score a run directory interactively (asks you to pick A/B/T per criterion)
    python3 harness/score.py --run runs/autopsy-01/20260101T120000Z --scorer arya

    # Non-interactive:
    python3 harness/score.py --run runs/autopsy-01/... --scorer arya \
        --verdict A=win:good_root_cause B=loss:missed_cause
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIELDNAMES = [
    "timestamp",
    "task",
    "run",
    "scorer",
    "winner_label",
    "loser_label",
    "verdict",
    "winner_model",
    "loser_model",
    "model_a",
    "model_b",
    "notes",
]


def load_run(run_dir: Path) -> tuple[dict, dict]:
    blind_map = json.loads((run_dir / "blind_map.json").read_text())
    runs = json.loads((run_dir / "runs.json").read_text())
    return blind_map, {r["label"]: r for r in runs}


def parse_verdicts(spec: str) -> dict[str, str]:
    out = {}
    for part in spec.split():
        if "=" not in part:
            raise SystemExit(f"bad verdict {part!r}, expected A=win:notes")
        label, value = part.split("=", 1)
        out[label.strip().upper()] = value
    return out


def interactive(labels: list[str]) -> dict[str, str]:
    print("Blind scoring. You will only see labels, not model names.")
    print("Labels: " + ", ".join(labels))
    print("For each label enter: win|loss|tie followed by optional :notes")
    verdicts = {}
    for label in labels:
        while True:
            raw = input(f"  {label}: ").strip()
            head = raw.split(":", 1)[0].strip().lower()
            if head in {"win", "loss", "tie"}:
                verdicts[label] = raw
                break
            print("    enter win, loss, or tie (optionally :notes)")
    return verdicts


def append_row(path: Path, row: dict) -> None:
    exists = path.exists()
    with path.open("a", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


def score_run(
    run_dir: Path,
    scorer: str,
    verdicts: dict[str, str],
    scores_path: Path | None = None,
) -> dict:
    blind_map, metas = load_run(run_dir)
    labels = sorted(blind_map["labels"])
    for label in verdicts:
        if label not in labels:
            raise SystemExit(f"unknown label {label!r}; labels are {labels}")

    winners = [l for l, v in verdicts.items() if v.split(":", 1)[0].lower() == "win"]
    losers = [l for l, v in verdicts.items() if v.split(":", 1)[0].lower() == "loss"]

    if len(winners) == 1 and len(losers) == 1:
        winner_label, loser_label = winners[0], losers[0]
        verdict = "win"
    else:
        winner_label = loser_label = ""
        verdict = "tie"

    notes = "; ".join(f"{l}:{v}" for l, v in sorted(verdicts.items()))
    model_ids = [blind_map["labels"][l] for l in labels]
    row = {
        "timestamp": run_dir.name,
        "task": metas[labels[0]]["task"] if labels else "",
        "run": str(run_dir),
        "scorer": scorer,
        "winner_label": winner_label,
        "loser_label": loser_label,
        "verdict": verdict,
        "winner_model": blind_map["labels"].get(winner_label, "")
        if winner_label
        else "",
        "loser_model": blind_map["labels"].get(loser_label, "")
        if loser_label
        else "",
        "model_a": model_ids[0] if len(model_ids) > 0 else "",
        "model_b": model_ids[1] if len(model_ids) > 1 else "",
        "notes": notes,
    }
    path = scores_path or (REPO_ROOT / "scores.csv")
    append_row(path, row)

    print("\nReveal:")
    for label in labels:
        print(f"  {label} = {blind_map['labels'][label]}")
    print(f"Verdict: {verdict}  ({row['winner_model']} over {row['loser_model']})")
    return row


def tally(scores_path: Path) -> dict[str, dict[str, int]]:
    tally: dict[str, dict[str, int]] = {}
    if not scores_path.exists():
        return tally

    def ensure(model: str) -> dict[str, int]:
        return tally.setdefault(model, {"wins": 0, "losses": 0, "ties": 0})

    with scores_path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            participants = [m for m in (row.get("model_a"), row.get("model_b")) if m]
            for model in participants:
                ensure(model)
            if row["verdict"] == "win":
                ensure(row["winner_model"])["wins"] += 1
                ensure(row["loser_model"])["losses"] += 1
            else:
                for model in participants:
                    ensure(model)["ties"] += 1
    return tally


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--scorer", required=True)
    parser.add_argument(
        "--verdict",
        default=None,
        help="e.g. 'A=win:found_cause B=loss:missed_cause'",
    )
    parser.add_argument("--scores", type=Path, default=None)
    parser.add_argument("--tally", action="store_true")
    args = parser.parse_args(argv)

    blind_map, _ = load_run(args.run)
    labels = sorted(blind_map["labels"])
    verdicts = (
        parse_verdicts(args.verdict) if args.verdict else interactive(labels)
    )
    score_run(args.run, args.scorer, verdicts, args.scores)
    if args.tally:
        print(json.dumps(tally(args.scores or REPO_ROOT / "scores.csv"), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

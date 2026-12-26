#!/usr/bin/env python3
"""Score blind runs and update scores.csv.

The scorer never sees model names while judging. After scoring, the script
reveals the mapping and appends rows to scores.csv.

Usage:
    # Score a run directory interactively (prompts for each blind label)
    python3 harness/score.py --run runs/autopsy-01/20260101T120000Z --scorer arya

    # Non-interactive: every label must be given, exactly one win or all ties
    python3 harness/score.py --run runs/autopsy-01/... --scorer arya \
        --verdict "A=win:found_cause B=loss:missed_cause"

    # Just print the standings without scoring
    python3 harness/score.py --tally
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
VALID_VERDICTS = {"win", "loss", "tie"}


def load_run(run_dir: Path) -> tuple[dict, dict]:
    sealed = run_dir / "sealed"
    blind_map = json.loads((sealed / "blind_map.json").read_text(encoding="utf-8"))
    runs = json.loads((sealed / "runs.json").read_text(encoding="utf-8"))
    return blind_map, {r["label"]: r for r in runs}


def parse_verdicts(spec: str) -> dict[str, str]:
    out = {}
    for part in spec.split():
        if "=" not in part:
            raise SystemExit(f"bad verdict {part!r}, expected A=win:notes")
        label, value = part.split("=", 1)
        label = label.strip().upper()
        if label in out:
            raise SystemExit(f"duplicate label {label!r} in --verdict")
        head = value.split(":", 1)[0].strip().lower()
        if head not in VALID_VERDICTS:
            raise SystemExit(
                f"bad verdict {part!r}: must be win, loss, or tie (optionally :notes)"
            )
        out[label] = value
    return out


def validate_verdicts(labels: list[str], verdicts: dict[str, str]) -> None:
    missing = set(labels) - set(verdicts)
    extra = set(verdicts) - set(labels)
    if missing:
        raise SystemExit(f"missing verdict for label(s): {', '.join(sorted(missing))}")
    if extra:
        raise SystemExit(f"unknown label(s): {', '.join(sorted(extra))}")
    heads = [v.split(":", 1)[0].strip().lower() for v in verdicts.values()]
    wins = heads.count("win")
    losses = heads.count("loss")
    if not ((wins == 1 and losses == 1) or (wins == 0 and losses == 0)):
        raise SystemExit(
            f"verdicts must be exactly one win and one loss, or all ties (got {verdicts})"
        )


def interactive(labels: list[str], task: str) -> dict[str, str]:
    print(f"Blind scoring for task: {task}")
    print("You will only see labels, not model names.")
    print("Labels: " + ", ".join(labels))
    print("For each label enter: win|loss|tie followed by optional :notes")
    verdicts = {}
    for label in labels:
        while True:
            try:
                raw = input(f"  {label}: ").strip()
            except EOFError:
                raise SystemExit("no input available; pass --verdict in non-interactive mode")
            head = raw.split(":", 1)[0].strip().lower()
            if head in VALID_VERDICTS:
                verdicts[label] = raw
                break
            print("    enter win, loss, or tie (optionally :notes)")
    return verdicts


def append_row(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    empty = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        if empty:
            writer.writeheader()
        writer.writerow(row)


def existing_keys(path: Path) -> set[tuple[str, str]]:
    keys = set()
    if not path.exists():
        return keys
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            keys.add((row.get("run", ""), row.get("scorer", "")))
    return keys


def score_run(
    run_dir: Path,
    scorer: str,
    verdicts: dict[str, str],
    scores_path: Path | None = None,
    force: bool = False,
) -> dict:
    blind_map, metas = load_run(run_dir)
    labels = sorted(blind_map["labels"], key=lambda x: (len(x), x))
    validate_verdicts(labels, verdicts)

    path = scores_path or (REPO_ROOT / "scores.csv")
    try:
        display_run = str(run_dir.resolve().relative_to(REPO_ROOT))
    except ValueError:
        # Out-of-repo run (e.g. tests): avoid leaking absolute paths but keep
        # more than the bare timestamp to avoid collisions between tasks.
        display_run = f"{metas[labels[0]]['task']}/{run_dir.name}" if labels else run_dir.name
    if not force and (display_run, scorer) in existing_keys(path):
        raise SystemExit(
            f"{display_run} already scored by {scorer!r}; use --force to add another row"
        )

    winners = [l for l, v in verdicts.items() if v.split(":", 1)[0].lower() == "win"]
    losers = [l for l, v in verdicts.items() if v.split(":", 1)[0].lower() == "loss"]
    if winners and losers:
        winner_label, loser_label, verdict = winners[0], losers[0], "win"
    else:
        winner_label = loser_label = ""
        verdict = "tie"

    notes = "; ".join(f"{l}:{v}" for l, v in sorted(verdicts.items()))
    model_ids = [blind_map["labels"][l] for l in labels]
    row = {
        "timestamp": run_dir.name,
        "task": metas[labels[0]]["task"] if labels else "",
        "run": display_run,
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
    append_row(path, row)

    print("\nReveal:")
    for label in labels:
        print(f"  {label} = {blind_map['labels'][label]}")
    if verdict == "win":
        print(f"Verdict: win  ({row['winner_model']} over {row['loser_model']})")
    else:
        print("Verdict: tie")
    return row


def tally_rows(rows: list[dict]) -> dict[str, dict[str, int]]:
    """Standings math shared by score.py and report.py."""
    out: dict[str, dict[str, int]] = {}

    def ensure(model: str) -> dict[str, int]:
        if not model:
            return {"wins": 0, "losses": 0, "ties": 0}
        return out.setdefault(model, {"wins": 0, "losses": 0, "ties": 0})

    for row in rows:
        participants = [m for m in (row.get("model_a"), row.get("model_b")) if m]
        for model in participants:
            ensure(model)
        if row.get("verdict") == "win" and row.get("winner_model") and row.get("loser_model"):
            ensure(row.get("winner_model", ""))["wins"] += 1
            ensure(row.get("loser_model", ""))["losses"] += 1
        elif row.get("verdict") == "tie":
            for model in participants:
                ensure(model)["ties"] += 1
    return out


def tally(scores_path: Path) -> dict[str, dict[str, int]]:
    if not scores_path.exists():
        return {}
    with scores_path.open(newline="", encoding="utf-8") as fh:
        return tally_rows(list(csv.DictReader(fh)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=None)
    parser.add_argument("--scorer", default=None)
    parser.add_argument(
        "--verdict",
        default=None,
        help="e.g. 'A=win:found_cause B=loss:missed_cause' "
        "(all labels required; notes cannot contain spaces)",
    )
    parser.add_argument("--scores", type=Path, default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--tally", action="store_true")
    args = parser.parse_args(argv)

    if args.tally and not args.run:
        print(json.dumps(tally(args.scores or REPO_ROOT / "scores.csv"), indent=2))
        return 0
    if not args.run or not args.scorer:
        raise SystemExit("--run and --scorer are required (or use --tally alone)")
    blind_map, metas = load_run(args.run)
    labels = sorted(blind_map["labels"], key=lambda x: (len(x), x))
    task = metas[labels[0]]["task"] if labels else ""
    verdicts = (
        parse_verdicts(args.verdict) if args.verdict else interactive(labels, task)
    )
    score_run(args.run, args.scorer, verdicts, args.scores, force=args.force)
    if args.tally:
        print(json.dumps(tally(args.scores or REPO_ROOT / "scores.csv"), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

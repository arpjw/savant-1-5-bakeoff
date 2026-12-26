#!/usr/bin/env python3
"""Generate report.html from scores.csv and runs/.

Usage:
    python3 harness/report.py
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_scores(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def model_standings(rows: list[dict]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}

    def ensure(model: str) -> dict[str, int]:
        return out.setdefault(model, {"wins": 0, "losses": 0, "ties": 0})

    for row in rows:
        participants = [m for m in (row.get("model_a"), row.get("model_b")) if m]
        for model in participants:
            ensure(model)
        if row["verdict"] == "win":
            ensure(row["winner_model"])["wins"] += 1
            ensure(row["loser_model"])["losses"] += 1
        else:
            for model in participants:
                ensure(model)["ties"] += 1
    return out


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render(rows: list[dict]) -> str:
    standings = model_standings(rows)
    standings_rows = "\n".join(
        f"<tr><td>{esc(model)}</td><td>{s['wins']}</td>"
        f"<td>{s['losses']}</td><td>{s['ties']}</td></tr>"
        for model, s in sorted(standings.items())
    )
    score_rows = "\n".join(
        f"<tr><td>{esc(r['task'])}</td><td>{esc(r['scorer'])}</td>"
        f"<td>{esc(r['winner_model'] or '—')}</td>"
        f"<td>{esc(r['loser_model'] or '—')}</td>"
        f"<td>{esc(r['verdict'])}</td><td>{esc(r['notes'])}</td></tr>"
        for r in rows
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>savant-1-5-bakeoff</title>
<style>
  body {{ font-family: ui-sans-serif, system-ui, -apple-system, sans-serif;
         max-width: 880px; margin: 3rem auto; padding: 0 1.25rem; color: #111; }}
  h1 {{ letter-spacing: -0.02em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2.5rem; }}
  th, td {{ border-bottom: 1px solid #ddd; padding: 0.55rem 0.6rem;
            text-align: left; vertical-align: top; }}
  th {{ font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.06em;
       color: #555; }}
  .note {{ color: #555; }}
  code {{ background: #f4f4f4; padding: 0.1rem 0.3rem; border-radius: 4px; }}
</style>
</head>
<body>
<h1>savant-1-5-bakeoff</h1>
<p class="note">
  Friends submit tasks. Every model gets the same prompt, input, and budget.
  Scoring is blind. Losses are published. Raw transcripts live in
  <code>runs/</code>.
</p>

<h2>Standings</h2>
<table>
  <thead><tr><th>Model</th><th>Wins</th><th>Losses</th><th>Ties</th></tr></thead>
  <tbody>
{standings_rows or '<tr><td colspan="4" class="note">No scored runs yet.</td></tr>'}
  </tbody>
</table>

<h2>Every run</h2>
<table>
  <thead><tr><th>Task</th><th>Scorer</th><th>Winner</th><th>Loser</th><th>Verdict</th><th>Notes</th></tr></thead>
  <tbody>
{score_rows or '<tr><td colspan="6" class="note">No scored runs yet.</td></tr>'}
  </tbody>
</table>

<h2>How to submit a task</h2>
<p>
  Open a PR adding <code>tasks/&lt;slug&gt;/prompt.md</code> (plus
  <code>input/</code> if needed). The prompt is frozen before any model runs.
</p>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scores", type=Path, default=REPO_ROOT / "scores.csv")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "report.html")
    args = parser.parse_args(argv)
    rows = load_scores(args.scores)
    args.out.write_text(render(rows))
    print(f"wrote {args.out} ({len(rows)} scored run(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

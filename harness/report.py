#!/usr/bin/env python3
"""Generate report.html from scores.csv.

Usage:
    python3 harness/report.py
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score import tally_rows  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_scores(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render(rows: list[dict]) -> str:
    standings = tally_rows(rows)
    standings_rows = "\n".join(
        f"<tr><td>{esc(model)}</td><td>{s['wins']}</td>"
        f"<td>{s['losses']}</td><td>{s['ties']}</td></tr>"
        for model, s in sorted(standings.items())
    )
    def models_cell(r: dict) -> str:
        if r.get("verdict") == "win":
            return f"{esc(r.get('winner_model', ''))} vs {esc(r.get('loser_model', ''))}"
        names = [m for m in (r.get("model_a"), r.get("model_b")) if m]
        return " vs ".join(esc(n) for n in names) if names else "—"

    score_rows = "\n".join(
        f"<tr><td>{esc(r.get('task', ''))}</td><td>{esc(r.get('scorer', ''))}</td>"
        f"<td>{esc(r.get('verdict', ''))}</td>"
        f"<td>{models_cell(r)}</td>"
        f"<td>{esc(r.get('notes', ''))}</td></tr>"
        for r in rows
    )
    games = sum(s["wins"] + s["losses"] + s["ties"] for s in standings.values()) // 2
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
<p class="note">Scored runs: <strong>{games}</strong></p>

<h2>Standings</h2>
<table>
  <thead><tr><th>Model</th><th>Wins</th><th>Losses</th><th>Ties</th></tr></thead>
  <tbody>
{standings_rows or '<tr><td colspan="4" class="note">No scored runs yet.</td></tr>'}
  </tbody>
</table>

<h2>Every run</h2>
<table>
  <thead><tr><th>Task</th><th>Scorer</th><th>Verdict</th><th>Models</th><th>Notes</th></tr></thead>
  <tbody>
{score_rows or '<tr><td colspan="5" class="note">No scored runs yet.</td></tr>'}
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
    args.out.write_text(render(rows), encoding="utf-8")
    print(f"wrote {args.out} ({len(rows)} scored run(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

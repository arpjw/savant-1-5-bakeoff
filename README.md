# savant-1-5-bakeoff

**I asked my friends to try to stump SubQ Savant 1.5.**

Every task comes from a real person with a real problem. Every model gets the
same prompt, the same input, and the same tool budget. Scoring is blind.
Every result is published, losses included.

## Repo layout

```
tasks/              # one folder per task: prompt.md, optional input/, verify.sh
harness/            # run.py (run models), score.py (blind score), report.py
runs/               # untouched raw transcripts, one folder per task/timestamp
scores.csv         # blind verdicts + the reveal
report.html        # generated one-page report
WRITEUP.md         # the long-form post (aryasomu.com)
X_THREAD.md        # the thread draft
```

## Reproduce a run

```bash
# 1. Run one task on every configured model (after filling in commands in
#    harness/config.yaml)
python3 harness/run.py --task tasks/autopsy-01 --seed 7

# 2. Blind-score the run (only labels are shown; model names are revealed after)
python3 harness/score.py --run runs/autopsy-01/<timestamp> --scorer <name>

# 3. Regenerate the report
python3 harness/report.py
```

## Rules

1. Every task comes from a real person with a real problem.
2. The prompt is frozen before any model runs.
3. Same prompt, same input, same budget for every model.
4. Blind scoring; model names are revealed only after verdicts are saved.
5. Losses are published. No cosmetic editing of transcripts.

## Submit a task

Open a PR adding `tasks/<slug>/prompt.md` (and `input/` if needed). See
`tasks/_template/` for the format.

# savant-1-5-bakeoff

**I asked my friends to try to stump SubQ Savant 1.5.**

Every task comes from a real person with a real problem. Every model gets the
same prompt, the same input, and the same tool budget. Scoring is blind.
Every result is published, losses included.

The matchup: **SubQ Savant 1.5** vs **Gemini 4 Neon (High)**, both run
headlessly as coding agents with clean, isolated homes so neither model
auto-loads the operator's personal instructions, skills, plugins, or MCP
servers. API-key environment variables are stripped, and each model's scratch
workspace and home live in the OS temp directory, never in this repo.

**Not a security sandbox:** both agents run with normal user filesystem
permissions and permission-bypass flags (coding-agent CLIs need them to edit
files and run tests). Treat this as an equal-conditions benchmark, not as
containment. Before publishing a reveal, read the sealed output and scrub any
local path or secret.

## Repo layout

```
tasks/              # one folder per task: prompt.md, optional input/, verify.sh
harness/
  config.yaml      # models, commands, prompt template, tool budget
  run.py            # run a task against every model, blind labels, sealed identity
  isolate.py       # clean HOME/env recipes per CLI
  score.py         # blind scoring -> scores.csv
  report.py        # scores.csv -> report.html
  test_harness.py  # regression tests
runs/               # per-run outputs (see layout below)
scores.csv         # blind verdicts + the reveal
report.html        # generated one-page report
WRITEUP.md         # the long-form post (aryasomu.com)
X_THREAD.md        # the thread draft
```

## The models

| Model | CLI | Isolation |
| --- | --- | --- |
| SubQ Savant 1.5 | `opencode run --standalone --auto --archived --model vercel/subquadratic/subq-savant-1.5` | temp `HOME` + temp `XDG_CONFIG_HOME` + temp `XDG_DATA_HOME` seeded only with the Vercel AI Gateway credential |
| Gemini 4 Neon (High) | `agy -p ... --model gemini-4-neon-high --dangerously-skip-permissions` | temp `HOME` with minimal antigravity state (no conversations, no MCP, no skills); auth from macOS keychain |

Both run in a temp workspace outside the home tree so neither CLI walks up into
`~/.agents/skills` or a parent `AGENTS.md`. API-key environment variables are
stripped, and no secret ever appears in a command line (every run is recorded
in `runs/`).

### Seeding the opencode credential

`opencode` v2 stores credentials in a local database. The harness does not want
to flatten that database into an isolated dir, so it seeds the isolated data dir
by importing just the Vercel AI Gateway credential:

```bash
python3 harness/isolate.py seed
```

That runs `opencode auth export vercel` locally and writes
`~/.local/share/opencode/seed-vercel-auth.json` (mode 0600). The file is read
by `harness/isolate.py` and imported into each run's temp data dir; it is
never copied into the repo or into `runs/`.

## Run a task

```bash
# 0. Once per machine: seed the isolated opencode credential and set up the task
python3 harness/isolate.py seed
tasks/autopsy-01/setup.sh        # clones psf/requests @ 76dfda3 + test venv
                                   # at ~/.cache/savant-bakeoff/requests-venv

# 1. Run one task on every configured model
python3 harness/run.py --task tasks/autopsy-01 --seed 7

# 2. Blind-score the run (only A/B labels are shown; mapping is revealed after)
#    Notes cannot contain spaces; use underscores.
python3 harness/score.py --run runs/autopsy-01/<timestamp> --scorer <name>

# 3. Regenerate the report
python3 harness/report.py
```

Tasks with extra setup (like `autopsy-01`) keep it in `tasks/<slug>/setup.sh`
so both models get the exact same environment.

## Run layout

```
runs/<task>/<timestamp>/
  run_A/                 # scorer-visible, identity-redacted
    prompt.txt          # byte-identical for every model
    transcript.md       # what the scorer reads (no model identity)
    workdir/            # copy of the task input/ + model edits (gitignored)
  run_B/ ...
  sealed/                # untracked until after blind scoring (gitignored)
    blind_map.json      # label -> model id
    runs.json           # per-run summary
    run_A/
      meta.json         # command, model id, hashes, exit code, duration
      raw_stdout.txt    # untouched output
      raw_stderr.txt
    run_B/ ...
```

`sealed/` is untracked by default. After blind scoring, include it with:

```bash
git add -f runs/<task>/<timestamp>/sealed
```

The isolated homes are created in the OS temp directory, so there is nothing
credential-related inside `sealed/`. Still, read the sealed output before
publishing and scrub any local path or secret the model may have printed (the
agents are not sandboxed — see the note above).

`transcript.md` is what the blind scorer should read. It omits each model's
command line, redacts the model's id/label plus the strings in `redact:` from
`harness/config.yaml`, replaces the operator's home path with `~` and the
temporary workspace path with `<workspace>`, and warns if a workdir file
mentions a model identity. Raw output stays in `sealed/run_X/raw_*.txt`.

## Rules

1. Every task comes from a real person with a real problem.
2. The prompt is frozen before any model runs.
3. Same prompt, same input, same budget, same clean environment for every model.
4. Blind scoring; model names are revealed only after verdicts are saved.
5. Losses are published. No cosmetic editing of transcripts.

## Submit a task

Open a PR adding `tasks/<slug>/prompt.md` (and `input/` if needed). See
`tasks/_template/` for the format.

## Tests

```bash
python3 -m unittest discover -s harness -p 'test_*.py' -v
```

## Task input hygiene

`run.py` never copies `__pycache__`, `.pytest_cache`, `.mypy_cache` or
`.ruff_cache` from a task's `input/` into the model's workspace, since cached
bytecode embeds absolute paths from whoever prepared the task. Do not run tests
inside `tasks/<slug>/input/`; use a temp copy or the task's venv.

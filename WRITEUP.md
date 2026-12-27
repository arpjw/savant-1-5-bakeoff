# I asked my friends to try to stump SubQ Savant 1.5

*Draft for aryasomu.com.*

## The objection

Everyone says the same thing: "it can't compete with the big labs."

So I didn't argue. I took a real bug from the wild and ran it head-to-head:
SubQ Savant 1.5 against Gemini 4 Neon (High), both as coding agents with the
same isolated environment, the same prompt, and the same time budget. Every
transcript is in the repo.

## The protocol

- Every task comes from a real person with a real problem.
- Same prompt, same input, same budget, same clean environment for every model.
- Blind scoring: the transcripts are labeled A/B, model names are hidden until
  after the verdict is recorded.
- Losses are published.

## Task 1: `autopsy-01` — psf/requests#7657

The real upstream bug: `PreparedRequest.prepare_url` silently drops an explicit
port `0` (`http://example.com:0/x` becomes `http://example.com/x`, so the
request goes to port 80 instead of port 0).

Both models found the same root cause — `src/requests/models.py:541` used
`if port:` (which is falsy for `0`) instead of `if port is not None:` — and
both fixed it with the same one-line change.

| | SubQ Savant 1.5 | Gemini 4 Neon (High) |
| --- | --- | --- |
| Exit code | 0 | 0 |
| Duration | 260.7 s | 153.1 s |
| Regression test | 5 parametrized cases | 3 parametrized cases |
| Full suite | 624 passed, 15 skipped, 1 xfailed | 622 passed, 15 skipped, 1 xfailed |
| Fix | `if port is not None:` | `if port is not None:` |
| Verdict | **tie** | **tie** |

Independent verification (`tasks/autopsy-01/verify.sh`) passed for both
workdirs: port `:0` preserved, full requests suite green.

Raw transcripts: `runs/autopsy-01/20261227T003850Z/run_A/transcript.md` and
`run_B/transcript.md`. Identity mapping and raw output: `sealed/`.

## The losses

Nothing to report yet on this one — it was a tie. When a task produces a loss,
it goes here, with the transcript.

## Try it

Submit a task by opening a PR against
`arpjw/savant-1-5-bakeoff`: add `tasks/<slug>/prompt.md` (and `input/` if
needed).

# Task template

Copy this folder to `tasks/<your-task-slug>/` and fill in:

- `prompt.md` — the exact task, in the task-giver's own words.
- `input/` — any files the model should start with (optional).
- `verify.sh` — a command the scorer can run to check the answer (optional).

Rules:

1. Every task comes from a real person with a real problem.
2. The prompt is fixed before any model runs; do not edit it afterwards.
3. Every model gets the same prompt, the same input, and the same tool budget.
4. Every loss gets published.

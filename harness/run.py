#!/usr/bin/env python3
"""Run one task against every configured model and save blind transcripts.

Usage:
    python3 harness/run.py --task tasks/autopsy-01
    python3 harness/run.py --task tasks/autopsy-01 --models subq-savant-1.5,rival
    python3 harness/run.py --task tasks/autopsy-01 --seed 7

Output layout:
    runs/<task-slug>/<timestamp>/
        blind_map.json      # label -> model id (keep this closed while scoring)
        runs.json            # summary of every run
        run_A/
            prompt.txt
            transcript.md
            meta.json
            workdir/         # copy of the task's input/ if present, plus edits
        run_B/ ...
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "harness" / "config.yaml"


def load_config(path: Path) -> dict:
    with path.open() as fh:
        return yaml.safe_load(fh)


def render_prompt(template: str, task_prompt: str, work_dir: Path) -> str:
    return template.format(task_prompt=task_prompt.strip(), work_dir=str(work_dir))


def read_task_prompt(task_dir: Path) -> str:
    prompt_file = task_dir / "prompt.md"
    if not prompt_file.exists():
        raise FileNotFoundError(f"missing {prompt_file}")
    return prompt_file.read_text()


def slugify(text: str) -> str:
    return "".join(c.lower() if c.isalnum() else "-" for c in text).strip("-")


def label_for(index: int) -> str:
    """0 -> A, 1 -> B, ... 25 -> Z, 26 -> AA"""
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def build_command(
    command: list[str], prompt_file: Path, work_dir: Path
) -> list[str]:
    out = []
    for part in command:
        out.append(
            part.replace("{prompt_file}", str(prompt_file)).replace(
                "{work_dir}", str(work_dir)
            )
        )
    return out


def run_one(
    model: dict,
    label: str,
    task_dir: Path,
    run_dir: Path,
    prompt_template: str,
    timeout: int,
) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    work_dir = run_dir / "workdir"
    work_dir.mkdir(parents=True, exist_ok=True)

    task_input = task_dir / "input"
    if task_input.is_dir():
        shutil.copytree(task_input, work_dir / "input", dirs_exist_ok=True)

    task_prompt = read_task_prompt(task_dir)
    prompt = render_prompt(prompt_template, task_prompt, work_dir)
    prompt_file = run_dir / "prompt.txt"
    prompt_file.write_text(prompt)

    command = build_command(model["command"], prompt_file, work_dir)
    started = dt.datetime.now(dt.timezone.utc)
    t0 = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            command,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        exit_code = proc.returncode
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = 124
        stdout = exc.stdout or ""
        stderr = (exc.stderr or "") + f"\n[TIMEOUT after {timeout}s]"
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
    except FileNotFoundError as exc:
        exit_code = 127
        stdout = ""
        stderr = f"[COMMAND NOT FOUND] {exc}"
    duration = round(time.monotonic() - t0, 3)

    transcript = []
    transcript.append(f"# {label} — {task_dir.name}")
    transcript.append("")
    transcript.append(f"Started: {started.isoformat()}")
    transcript.append(f"Exit code: {exit_code} (timed out: {timed_out})")
    transcript.append(f"Duration: {duration}s")
    transcript.append(f"Command: `{' '.join(command)}`")
    transcript.append("")
    transcript.append("## stdout")
    transcript.append("")
    transcript.append(stdout.rstrip("\n") or "(empty)")
    transcript.append("")
    transcript.append("## stderr")
    transcript.append("")
    transcript.append(stderr.rstrip("\n") or "(empty)")
    transcript.append("")
    (run_dir / "transcript.md").write_text("\n".join(transcript))

    meta = {
        "label": label,
        "model_id": model["id"],
        "task": task_dir.name,
        "started": started.isoformat(),
        "duration_seconds": duration,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "command": command,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def run_task(
    task_dir: Path,
    config: dict,
    out_root: Path | None = None,
    model_ids: list[str] | None = None,
    seed: int | None = None,
    timeout: int | None = None,
) -> Path:
    models = config["models"]
    if model_ids:
        wanted = set(model_ids)
        models = [m for m in models if m["id"] in wanted]
        missing = wanted - {m["id"] for m in models}
        if missing:
            raise SystemExit(f"unknown model id(s): {', '.join(sorted(missing))}")
    if not models:
        raise SystemExit("no models to run")

    if seed is None:
        seed = int(time.time())
    rng = random.Random(seed)
    order = list(models)
    rng.shuffle(order)

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = out_root or (REPO_ROOT / "runs" / slugify(task_dir.name))
    run_root = base / stamp
    run_root.mkdir(parents=True, exist_ok=True)

    timeout_s = timeout or int(
        config.get("tool_budget", {}).get("timeout_seconds", 3600)
    )

    blind_map = {}
    metas = []
    for i, model in enumerate(order):
        label = label_for(i)
        blind_map[label] = model["id"]
        meta = run_one(
            model,
            label,
            task_dir,
            run_root / f"run_{label}",
            config["prompt_template"],
            timeout_s,
        )
        metas.append(meta)

    (run_root / "blind_map.json").write_text(
        json.dumps({"seed": seed, "labels": blind_map}, indent=2) + "\n"
    )
    (run_root / "runs.json").write_text(json.dumps(metas, indent=2) + "\n")
    return run_root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, type=Path)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--models", default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--timeout", type=int, default=None)
    args = parser.parse_args(argv)

    config = load_config(args.config)
    model_ids = (
        [m.strip() for m in args.models.split(",") if m.strip()]
        if args.models
        else None
    )
    run_root = run_task(
        args.task,
        config,
        out_root=args.out,
        model_ids=model_ids,
        seed=args.seed,
        timeout=args.timeout,
    )
    print(f"runs written to {run_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

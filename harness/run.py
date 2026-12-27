#!/usr/bin/env python3
"""Run one task against every configured model and save blind transcripts.

Usage:
    python3 harness/run.py --task tasks/autopsy-01
    python3 harness/run.py --task tasks/autopsy-01 --models subq-savant-1.5,gemini-4-neon --seed 7

Output layout:
    runs/<task-slug>/<timestamp>/
        run_A/                # scorer-visible, identity-redacted
            prompt.txt       # byte-identical for every model
            transcript.md    # what the scorer reads (no model identity)
            workdir/         # copy of the task's input/ if present, plus edits
        run_B/ ...
        sealed/               # DO NOT OPEN until blind scoring is done
            blind_map.json    # label -> model id
            runs.json         # summary of every run
            run_A/
                meta.json      # command, model id, hashes, exit code
                raw_stdout.txt
                raw_stderr.txt
            run_B/ ...
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "harness" / "config.yaml"
MAX_OUTPUT_BYTES = 10 * 1024 * 1024

# Never copy these from a task's input/ into the model's workspace: cached
# bytecode and pytest caches embed absolute paths from whoever prepared the task.
IGNORED_INPUT_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def copy_task_input(task_input: Path, dest: Path) -> None:
    def ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in IGNORED_INPUT_NAMES}

    # Preserve symlinks (validate_task has already checked they stay inside
    # input/) so the copy matches the original tree and git status is clean.
    shutil.copytree(
        task_input, dest, ignore=ignore, dirs_exist_ok=True, symlinks=True
    )


def load_config(path: Path) -> dict:
    with path.open() as fh:
        config = yaml.safe_load(fh)
    if not isinstance(config, dict):
        raise SystemExit(f"{path}: config must be a mapping")
    models = config.get("models")
    if not isinstance(models, list) or not models:
        raise SystemExit(f"{path}: 'models' must be a non-empty list")
    seen = set()
    for i, model in enumerate(models):
        if not isinstance(model, dict):
            raise SystemExit(f"{path}: models[{i}] must be a mapping")
        for key in ("id", "command"):
            if not model.get(key):
                raise SystemExit(f"{path}: models[{i}] missing required key {key!r}")
        if not isinstance(model["command"], list) or not all(
            isinstance(x, str) for x in model["command"]
        ):
            raise SystemExit(f"{path}: models[{i}].command must be a list of strings")
        if model["id"] in seen:
            raise SystemExit(f"{path}: duplicate model id {model['id']!r}")
        seen.add(model["id"])
    if "prompt_template" not in config:
        raise SystemExit(f"{path}: missing 'prompt_template'")
    return config


def render_prompt(template: str, task_prompt: str, work_dir: Path) -> str:
    out = template.replace("{task_prompt}", task_prompt.strip())
    out = out.replace("{work_dir}", str(work_dir))
    return out


def read_task_prompt(task_dir: Path) -> str:
    prompt_file = task_dir / "prompt.md"
    if not prompt_file.is_file():
        raise SystemExit(f"missing task prompt: {prompt_file}")
    return prompt_file.read_text(encoding="utf-8")


def validate_task(task_dir: Path) -> str:
    task_prompt = read_task_prompt(task_dir)
    input_dir = task_dir / "input"
    if input_dir.exists():
        if not input_dir.is_dir():
            raise SystemExit(f"{input_dir} must be a directory")
        input_root = input_dir.resolve()
        for path in input_dir.rglob("*"):
            if path.is_symlink():
                target = path.resolve()
                if not (target == input_root or input_root in target.parents):
                    raise SystemExit(
                        f"refusing task input symlink pointing outside input/: {path} -> {target}"
                    )
                if not target.exists():
                    raise SystemExit(
                        f"refusing dangling task input symlink: {path}"
                    )
                if not (target.is_file() or target.is_dir()):
                    raise SystemExit(
                        f"refusing task input symlink to non-regular file: {path}"
                    )
            elif not (path.is_dir() or path.is_file()):
                raise SystemExit(
                    f"refusing to copy non-regular task input: {path}"
                )
    return task_prompt


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_tree(root: Path) -> dict[str, str]:
    out = {}
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if path.is_file():
                out[str(path.relative_to(root))] = sha256_bytes(path.read_bytes())
    return out


def git_info() -> dict[str, object]:
    """HEAD commit plus whether the harness tree was dirty at run time."""
    info: dict[str, object] = {"commit": "unknown", "dirty": None}
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if head.returncode == 0:
            info["commit"] = head.stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if status.returncode == 0:
            info["dirty"] = bool(status.stdout.strip())
    except Exception:
        pass
    return info


def git_head() -> str:
    return str(git_info()["commit"])


def slugify(text: str) -> str:
    return "".join(c.lower() if c.isalnum() else "-" for c in text).strip("-")


def label_for(index: int) -> str:
    """0 -> A, 1 -> B, ... 25 -> Z, 26 -> AA"""
    index += 1
    letters = ""
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def build_command(command: list[str], mapping: dict[str, str]) -> list[str]:
    return [
        part.replace("{prompt_file}", mapping["prompt_file"])
        .replace("{work_dir}", mapping["work_dir"])
        .replace("{prompt}", mapping["prompt"])
        for part in command
    ]


def _decode(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def _truncate(text: str, limit: int = MAX_OUTPUT_BYTES) -> tuple[str, bool]:
    data = text.encode("utf-8", errors="replace")
    if len(data) <= limit:
        return text, False
    return data[:limit].decode("utf-8", errors="ignore"), True


def _read_limited(path: Path) -> str:
    """Read at most MAX_OUTPUT_BYTES from a file, always closing it."""
    with path.open("rb") as fh:
        data = fh.read(MAX_OUTPUT_BYTES + 1)
    truncated = len(data) > MAX_OUTPUT_BYTES
    text = data[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
    if truncated:
        text += f"\n[... output truncated at {MAX_OUTPUT_BYTES} bytes ...]\n"
    return text


def scan_workdir(work_dir: Path, patterns: list[str]) -> list[tuple[str, int]]:
    """Find text files in the model's workdir that mention a model identity.

    Files are not modified; the scorer is warned in transcript.md so blind
    scoring is not broken by a stray "generated by ..." comment.
    """
    hits = []
    if not work_dir.is_dir():
        return hits
    for path in sorted(work_dir.rglob("*")):
        if not path.is_file() or path.stat().st_size > MAX_OUTPUT_BYTES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        _, count = redact(text, patterns)
        if count:
            hits.append((str(path.relative_to(work_dir)), count))
    return hits


def redaction_patterns(model: dict, config: dict) -> list[str]:
    """Strings that would reveal the model's identity if they appear in output."""
    patterns = [model["id"], model.get("label", "")]
    if "/" in model["id"]:
        patterns.append(model["id"].split("/")[-1])
    patterns.extend(config.get("redact") or [])
    seen, out = set(), []
    for p in patterns:
        p = str(p).strip()
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out


def redact(text: str, patterns: list[str]) -> tuple[str, int]:
    import re

    count = 0
    for pattern in sorted(patterns, key=len, reverse=True):
        text, n = re.subn(
            re.escape(pattern), "[model]", text, flags=re.IGNORECASE
        )
        count += n
    return text, count


def redact_home(text: str) -> tuple[str, int]:
    """Replace the operator's home directory path with ~ in published text."""
    home = str(Path.home())
    if not home or home == "/":
        return text, 0
    return text.replace(home, "~"), text.count(home)


def redact_path(text: str, path: Path) -> tuple[str, int]:
    """Replace the temporary staging workspace path with <workspace>."""
    needle = str(path)
    if not needle:
        return text, 0
    return text.replace(needle, "<workspace>"), text.count(needle)


def run_one(
    model: dict,
    label: str,
    task_dir: Path,
    run_dir: Path,
    prompt_template: str,
    timeout: int,
    task_prompt: str,
    config: dict | None = None,
) -> dict:
    from isolate import make_env

    run_dir.mkdir(parents=True, exist_ok=True)
    final_work_dir = run_dir / "workdir"
    final_work_dir.mkdir(parents=True, exist_ok=True)

    # Run in a staging directory outside the user's home tree: the model CLIs
    # discover AGENTS.md/skills by walking up from the cwd, and running inside
    # ~/<project>/runs/... would let them pick up ~/.agents/skills even with a
    # clean HOME.
    staging = Path(tempfile.mkdtemp(prefix="bakeoff-"))
    work_dir = staging / "workdir"
    work_dir.mkdir(parents=True, exist_ok=True)

    task_input = task_dir / "input"
    if task_input.is_dir():
        copy_task_input(task_input, work_dir / "input")

    prompt = render_prompt(prompt_template, task_prompt, work_dir)
    prompt_file = run_dir / "prompt.txt"
    prompt_file.write_text(prompt, encoding="utf-8")

    model_env = model.get("env") or {}
    factory = model_env.get("factory")
    # Isolated HOME lives in the OS temp dir, never inside the repo or the
    # sealed/ directory, so it can never be published by a reveal commit.
    home = staging / "home"
    try:
        env = make_env(
            factory,
            home,
            extra_env=model_env.get("set"),
            unset=model_env.get("unset"),
        )
    except ValueError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise SystemExit(str(exc))

    command = build_command(
        model["command"],
        {
            "prompt_file": str(prompt_file),
            "work_dir": str(work_dir),
            "prompt": prompt,
        },
    )

    started = dt.datetime.now(dt.timezone.utc)
    t0 = time.monotonic()
    timed_out = False
    exit_code = None
    error = None

    # Output goes to files in the temp staging dir, not PIPE: a runaway model
    # printing gigabytes must not OOM the harness.
    stdout_file = staging / "stdout.bin"
    stderr_file = staging / "stderr.bin"
    try:
        with stdout_file.open("wb") as out_fh, stderr_file.open("wb") as err_fh:
            try:
                proc = subprocess.Popen(
                    command,
                    cwd=str(work_dir),
                    stdin=subprocess.DEVNULL,
                    stdout=out_fh,
                    stderr=err_fh,
                    env=env,
                    start_new_session=True,
                )
            except FileNotFoundError as exc:
                exit_code = 127
                error = f"command not found: {exc}"
            except OSError as exc:
                exit_code = 126
                error = f"could not execute command: {exc}"
            else:
                try:
                    exit_code = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        proc.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        error = "process did not exit after SIGKILL"
                    exit_code = 124

        stdout_raw = _read_limited(stdout_file)
        stderr_raw = _read_limited(stderr_file)
        if work_dir.is_dir():
            shutil.copytree(
                work_dir, final_work_dir, dirs_exist_ok=True, symlinks=True
            )
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    duration = round(time.monotonic() - t0, 3)

    # Keep the untouched output sealed until after blind scoring.
    sealed_dir = run_dir.parent / "sealed" / run_dir.name
    sealed_dir.mkdir(parents=True, exist_ok=True)
    (sealed_dir / "raw_stdout.txt").write_text(stdout_raw, encoding="utf-8")
    (sealed_dir / "raw_stderr.txt").write_text(stderr_raw, encoding="utf-8")

    patterns = redaction_patterns(model, config or {})
    stdout, n_out = redact(stdout_raw, patterns)
    stderr, n_err = redact(stderr_raw, patterns)
    stdout, n_home_out = redact_home(stdout)
    stderr, n_home_err = redact_home(stderr)
    n_home = n_home_out + n_home_err
    stdout, n_stage_out = redact_path(stdout, staging)
    stderr, n_stage_err = redact_path(stderr, staging)
    n_stage = n_stage_out + n_stage_err
    stdout, stdout_trunc = _truncate(stdout)
    stderr, stderr_trunc = _truncate(stderr)

    lines = [
        f"# {label} — {task_dir.name}",
        "",
        f"Started: {started.isoformat()}",
        f"Exit code: {exit_code} (timed out: {timed_out})",
        f"Duration: {duration}s",
        "",
        "## stdout",
        "",
        stdout.rstrip("\n") or "(empty)",
        "",
        "## stderr",
        "",
        stderr.rstrip("\n") or "(empty)",
        "",
    ]
    if stdout_trunc or stderr_trunc:
        lines.append(f"[output truncated at {MAX_OUTPUT_BYTES} bytes]")
        lines.append("")
    if n_out or n_err:
        lines.append(
            f"[{n_out + n_err} model-identifying string(s) redacted as [model]; "
            "raw output is in sealed/]"
        )
        lines.append("")
    if n_home:
        lines.append(
            f"[{n_home} operator home-path string(s) redacted as ~; "
            "raw output is in sealed/]"
        )
        lines.append("")
    if n_stage:
        lines.append(
            f"[{n_stage} temporary workspace path string(s) redacted as "
            "<workspace>; raw output is in sealed/]"
        )
        lines.append("")
    if error:
        lines.append(f"[harness error] {error}")
        lines.append("")
    workdir_hits = scan_workdir(final_work_dir, patterns)
    if workdir_hits:
        lines.append(
            f"[warning] {len(workdir_hits)} workdir file(s) contain model-identifying "
            "strings; see sealed note (files are not edited):"
        )
        for rel, n in workdir_hits[:20]:
            lines.append(f"  - {rel} ({n} match(es))")
        lines.append("")
    (run_dir / "transcript.md").write_text("\n".join(lines), encoding="utf-8")

    git = git_info()
    meta = {
        "label": label,
        "model_id": model["id"],
        "task": task_dir.name,
        "started": started.isoformat(),
        "duration_seconds": duration,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "error": error,
        "command": command,
        "env_factory": factory,
        "prompt_sha256": sha256_bytes(prompt.encode("utf-8")),
        "input_sha256": sha256_tree(task_input),
        "harness_commit": git["commit"],
        "harness_dirty": git["dirty"],
    }
    (sealed_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def run_task(
    task_dir: Path,
    config: dict,
    out_root: Path | None = None,
    model_ids: list[str] | None = None,
    seed: int | None = None,
    timeout: int | None = None,
) -> Path:
    task_prompt = validate_task(task_dir)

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
    if run_root.exists():
        raise SystemExit(f"run directory already exists: {run_root}")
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
            task_prompt,
            config=config,
        )
        metas.append(meta)

    sealed = run_root / "sealed"
    sealed.mkdir(parents=True, exist_ok=True)
    (sealed / "blind_map.json").write_text(
        json.dumps({"seed": seed, "labels": blind_map}, indent=2) + "\n"
    )
    (sealed / "runs.json").write_text(json.dumps(metas, indent=2) + "\n")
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

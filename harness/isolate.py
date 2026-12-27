#!/usr/bin/env python3
"""Build a clean, isolated HOME (and env) for a model CLI.

Why: every CLI (`opencode`, `agy`, `codex`) auto-loads the operator's global
instructions, skills, plugins and MCP config when run normally, which would
not be the same for both models in a bake-off. Each isolation recipe below
gives the CLI a fresh HOME that contains only what it needs to authenticate,
so both models start from the same clean slate.

Recipes are declared per model under `env.factory` in harness/config.yaml.
Isolated homes are temporary and never published.
"""

from __future__ import annotations

import os
import pathlib
import shutil
from pathlib import Path

HOME = pathlib.Path.home()

# Environment variables that could leak credentials into a model's shell.
# Both models run with these stripped; each CLI authenticates from its own
# stored credentials (opencode: seeded XDG data dir, codex: auth.json,
# agy: macOS keychain).
SECRET_ENV_MARKERS = (
    "_API_KEY",
    "API_KEY",
    "_SECRET",
    "SECRET_",
    "_TOKEN",
    "TOKEN_",
    "PASSWORD",
    "PRIVATE_KEY",
    "CREDENTIAL",
    "ACCESS_KEY",
)
ALWAYS_UNSET = (
    "OPENCODE",
    "OPENCODE_SESSION_ID",
    "OPENCODE_TERMINAL",
    "BAKEOFF_ISOLATED",
)


def _copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    elif src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _link(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.is_dir():
        shutil.rmtree(dst)
    os.symlink(src, dst)


def _rsync_excluding(src: Path, dst: Path, exclude: set[str]) -> None:
    """Copy a directory tree, skipping top-level names in `exclude`."""
    if not src.is_dir():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name in exclude:
            continue
        target = dst / item.name
        if item.is_dir() and not item.is_symlink():
            shutil.copytree(item, target, dirs_exist_ok=True)
        elif item.is_file():
            shutil.copy2(item, target)


def setup_opencode(home: Path, env: dict[str, str]) -> None:
    """Isolated HOME and XDG data dir for `opencode run`.

    The data dir is seeded with only the Vercel AI Gateway credential exported
    from the operator's opencode store, so the model does not see the real
    ~/.local/share/opencode (other providers' tokens or session history).
    """
    import subprocess

    home.mkdir(parents=True, exist_ok=True)
    config_dir = home / ".config"
    data_dir = home / ".local" / "share"
    config_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    env["HOME"] = str(home)
    env["XDG_CONFIG_HOME"] = str(config_dir)
    env["XDG_DATA_HOME"] = str(data_dir)

    seed = HOME / ".local" / "share" / "opencode" / "seed-vercel-auth.json"
    if not seed.is_file():
        raise RuntimeError(
            "missing opencode credential seed; run: python3 harness/isolate.py seed"
        )
    proc = subprocess.run(
        ["opencode", "--standalone", "auth", "import", str(seed)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"opencode credential import failed: {proc.stderr.strip()}"
        )


def setup_codex(home: Path, env: dict[str, str]) -> None:
    """Isolated HOME for `codex exec`.

    Copies only ~/.codex/auth.json into a fresh CODEX_HOME.
    """
    codex_home = home / ".codex"
    codex_home.mkdir(parents=True, exist_ok=True)
    auth = HOME / ".codex" / "auth.json"
    if auth.is_file():
        shutil.copy2(auth, codex_home / "auth.json")
    env["HOME"] = str(home)
    env["CODEX_HOME"] = str(codex_home)


AGY_SKIP_CLI = {
    "brain",
    "conversations",
    "log",
    "logs",
    "presence",
    "implicit",
    "crashes",
    "media_cas",
    "updater",
    "builtin",
}
AGY_SKIP_STATE = {"conversations", "brain", "crashes"}


def setup_agy(home: Path, env: dict[str, str]) -> None:
    """Isolated HOME for `agy -p`.

    Copies minimal antigravity state (no conversations/brain/logs, no MCP
    config), symlinks the keychain, and touches the unified-session marker
    file that makes the CLI read its token from the keychain.
    """
    home.mkdir(parents=True, exist_ok=True)
    gemini = HOME / ".gemini"
    fake_gemini = home / ".gemini"
    fake_gemini.mkdir(parents=True, exist_ok=True)

    # config: only the core config files, never projects or MCP servers
    cfg_dst = fake_gemini / "config"
    cfg_dst.mkdir(parents=True, exist_ok=True)
    for item in ("config.json", ".migrated"):
        src = gemini / "config" / item
        if src.exists():
            _copy(src, cfg_dst / item)

    # antigravity-cli: state files, onboarding cache, builtin assets
    cli_src = gemini / "antigravity-cli"
    cli_dst = fake_gemini / "antigravity-cli"
    _rsync_excluding(cli_src, cli_dst, AGY_SKIP_CLI)
    builtin = cli_src / "builtin"
    if builtin.is_dir():
        _link(builtin, cli_dst / "builtin")

    # other gemini state dirs (state files only, no conversations)
    _rsync_excluding(gemini / "antigravity", fake_gemini / "antigravity", AGY_SKIP_STATE)
    _rsync_excluding(gemini / "sandbox", fake_gemini / "sandbox", set())
    (fake_gemini / "antigravity-unified-session").touch()

    # keychain + credential scope
    _link(HOME / "Library" / "Keychains", home / "Library" / "Keychains")
    scope = (
        HOME
        / "Library"
        / "Application Support"
        / "Antigravity"
        / "credential-user-scope"
    )
    if scope.is_file():
        _copy(
            scope,
            home / "Library" / "Application Support" / "Antigravity" / "credential-user-scope",
        )

    env["HOME"] = str(home)


FACTORIES = {
    "opencode": setup_opencode,
    "codex": setup_codex,
    "agy": setup_agy,
}


def is_secret_env(key: str) -> bool:
    upper = key.upper()
    return any(marker in upper for marker in SECRET_ENV_MARKERS)


def make_env(
    factory: str | None,
    home: Path,
    extra_env: dict[str, str] | None = None,
    unset: list[str] | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if is_secret_env(key):
            env.pop(key, None)
    for key in ALWAYS_UNSET:
        env.pop(key, None)
    if unset:
        for key in unset:
            env.pop(key, None)
    if factory:
        if factory not in FACTORIES:
            raise ValueError(
                f"unknown env factory {factory!r}; known: {', '.join(sorted(FACTORIES))}"
            )
        env["BAKEOFF_ISOLATED"] = "1"
        FACTORIES[factory](home, env)
    elif home:
        home.mkdir(parents=True, exist_ok=True)
        env["HOME"] = str(home)
    # Let task-provided tools under ~/.cache/savant-bakeoff resolve inside the
    # isolated HOME (e.g. the requests test venv from tasks/autopsy-01/setup.sh).
    shared_cache = HOME / ".cache" / "savant-bakeoff"
    if factory and shared_cache.is_dir():
        link = home / ".cache" / "savant-bakeoff"
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists() and not link.is_symlink():
            os.symlink(shared_cache, link)
    if extra_env:
        env.update({k: str(v) for k, v in extra_env.items()})
    return env


def seed_opencode_credential(target: Path | None = None) -> Path:
    """Export the Vercel AI Gateway credential from the operator's opencode store.

    Writes JSON (readable only by the user) to `target`, defaulting to
    ~/.local/share/opencode/seed-vercel-auth.json. This file is read by
    setup_opencode and copied into each isolated data dir.
    """
    import subprocess

    dest = target or (HOME / ".local" / "share" / "opencode" / "seed-vercel-auth.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["opencode", "auth", "export", "vercel"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise SystemExit(
            f"could not export opencode Vercel gateway credential: {proc.stderr.strip()}"
        )
    dest.write_text(proc.stdout)
    try:
        dest.chmod(0o600)
    except OSError:
        pass
    return dest


def resolve_placeholders(value: str, mapping: dict[str, str]) -> str:
    out = value
    for key, val in mapping.items():
        out = out.replace("{" + key + "}", val)
    return out


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        path = seed_opencode_credential()
        print(f"seeded opencode Vercel AI Gateway credential at {path}")
    else:
        print("usage: python3 harness/isolate.py seed")

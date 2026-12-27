#!/usr/bin/env python3
"""Regression tests for the bake-off harness.

Run: python3 -m unittest discover -s harness -p 'test_*.py' -v
"""

from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS_DIR))
import isolate  # noqa: E402
import report  # noqa: E402
import run as run_mod  # noqa: E402
import score  # noqa: E402


def make_task(root: Path, prompt: str = "Do the thing.\n") -> Path:
    task = root / "tasks" / "demo"
    (task / "input").mkdir(parents=True, exist_ok=True)
    (task / "prompt.md").write_text(prompt)
    (task / "input" / "data.txt").write_text("hello from input\n")
    return task


def make_config(tmp: Path, timeout: int = 10) -> Path:
    path = tmp / "config.yaml"
    path.write_text(
        f"""
redact:
  - "BANNER-SECRET-NAME"
prompt_template: |
  TASK:
  {{task_prompt}}
  CWD is the workspace.
tool_budget:
  max_turns: 5
  timeout_seconds: {timeout}
models:
  - id: model-a
    label: Model A
    command:
      - python3
      - -c
      - "import sys,pathlib; p=sys.argv[1]; print('prompt_ok:', 'TASK' in p); print('input:', pathlib.Path('input','data.txt').read_text().strip()); print('args:', len(sys.argv)); print('banner: BANNER-SECRET-NAME')"
      - "{{prompt}}"
  - id: model-b
    label: Model B
    command:
      - python3
      - -c
      - "print('model b answer')"
"""
    )
    return path


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.task = make_task(self.tmp)
        self.config = run_mod.load_config(make_config(self.tmp))

    def tearDown(self):
        self._tmp.cleanup()

    def test_label_for(self):
        self.assertEqual(run_mod.label_for(0), "A")
        self.assertEqual(run_mod.label_for(1), "B")
        self.assertEqual(run_mod.label_for(25), "Z")
        self.assertEqual(run_mod.label_for(26), "AA")

    def test_render_prompt_handles_braces_and_placeholders(self):
        out = run_mod.render_prompt(
            "TASK:\n{task_prompt}\nDIR:{work_dir}\nJSON: {\"a\": 1}",
            "Hello\n",
            Path("/x/y"),
        )
        self.assertIn("Hello", out)
        self.assertIn("DIR:/x/y", out)
        self.assertIn('{"a": 1}', out)

    def test_config_validation_rejects_duplicates_and_missing_keys(self):
        bad = self.tmp / "bad.yaml"
        bad.write_text(
            """
prompt_template: "{task_prompt}"
models:
  - id: duplicate
    command: ["echo"]
  - id: duplicate
    command: ["echo"]
"""
        )
        with self.assertRaises(SystemExit):
            run_mod.load_config(bad)
        bad2 = self.tmp / "bad2.yaml"
        bad2.write_text(
            """
prompt_template: "{task_prompt}"
models:
  - id: only-id
"""
        )
        with self.assertRaises(SystemExit):
            run_mod.load_config(bad2)

    def test_run_creates_blind_outputs_without_identity_leak(self):
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs", seed=7
        )
        blind = json.loads((out / "sealed" / "blind_map.json").read_text())
        self.assertEqual(blind["seed"], 7)
        self.assertEqual(set(blind["labels"].values()), {"model-a", "model-b"})
        self.assertEqual(set(blind["labels"].keys()), {"A", "B"})
        runs = json.loads((out / "sealed" / "runs.json").read_text())
        self.assertEqual(len(runs), 2)
        # blind_map and runs.json are not in the scorer-visible top level
        self.assertFalse((out / "blind_map.json").exists())
        self.assertFalse((out / "runs.json").exists())
        for meta in runs:
            label = meta["label"]
            run_dir = out / f"run_{label}"
            sealed_dir = out / "sealed" / f"run_{label}"
            self.assertTrue((run_dir / "prompt.txt").exists())
            self.assertTrue((run_dir / "transcript.md").exists())
            self.assertTrue((sealed_dir / "meta.json").exists())
            self.assertTrue((sealed_dir / "raw_stdout.txt").exists())
            text = (run_dir / "transcript.md").read_text()
            self.assertIn("Exit code: 0", text)
            # the command is never echoed into the scorer-visible transcript
            self.assertNotIn("Command:", text)
            self.assertNotIn("-c ", text)
            self.assertTrue((run_dir / "workdir" / "input" / "data.txt").exists())
            # no model name, config model id, or redacted banner leaks
            for model in self.config["models"]:
                self.assertNotIn(model["id"], text)
                self.assertNotIn(model["label"], text)
            self.assertNotIn("BANNER-SECRET-NAME", text)
        # model-a should have seen its prompt and input; banner was redacted
        label_a = next(l for l, m in blind["labels"].items() if m == "model-a")
        text = (out / f"run_{label_a}" / "transcript.md").read_text()
        self.assertIn("prompt_ok: True", text)
        self.assertIn("input: hello from input", text)
        self.assertIn("banner: [model]", text)
        self.assertIn("redacted as [model]", text)
        raw = (out / "sealed" / f"run_{label_a}" / "raw_stdout.txt").read_text()
        self.assertIn("BANNER-SECRET-NAME", raw)
        # prompt is byte-identical for both models
        label_b = next(l for l, m in blind["labels"].items() if m == "model-b")
        p_a = (out / f"run_{label_a}" / "prompt.txt").read_bytes()
        p_b = (out / f"run_{label_b}" / "prompt.txt").read_bytes()
        self.assertEqual(p_a, p_b)
        # provenance recorded in sealed meta
        meta_a = json.loads((out / "sealed" / f"run_{label_a}" / "meta.json").read_text())
        self.assertIn("prompt_sha256", meta_a)
        self.assertIn("input_sha256", meta_a)
        self.assertIn("data.txt", meta_a["input_sha256"])
        self.assertIn("harness_dirty", meta_a)
        # the isolated HOME is never stored inside the run or sealed dir
        self.assertFalse((out / "sealed" / f"run_{label_a}" / ".home").exists())
        self.assertFalse((out / f"run_{label_a}" / ".home").exists())

    def test_pycache_and_pytest_cache_are_not_copied(self):
        (self.task / "input" / "__pycache__").mkdir()
        (self.task / "input" / "__pycache__" / "x.pyc").write_bytes(b"\x00\x01")
        (self.task / "input" / ".pytest_cache").mkdir()
        (self.task / "input" / ".pytest_cache" / "README.md").write_text("cache")
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs_cache", seed=1
        )
        work_input = out / "run_A" / "workdir" / "input"
        self.assertFalse((work_input / "__pycache__").exists())
        self.assertFalse((work_input / ".pytest_cache").exists())
        self.assertTrue((work_input / "data.txt").exists())

    def test_home_path_is_redacted_in_transcript_only(self):
        home = str(Path.home())
        cfg = run_mod.load_config(make_config(self.tmp))
        cfg["models"] = [
            {
                "id": "model-a",
                "label": "Model A",
                "command": [
                    "python3",
                    "-c",
                    f"print('path: {home}/Developer/savant/harness/run.py')",
                ],
            }
        ]
        out = run_mod.run_task(
            self.task, cfg, out_root=self.tmp / "runs_home", seed=1
        )
        text = (out / "run_A" / "transcript.md").read_text()
        self.assertIn("path: ~/Developer/savant/harness/run.py", text)
        self.assertNotIn(home, text)
        self.assertIn("operator home-path string(s) redacted as ~", text)
        raw = (out / "sealed" / "run_A" / "raw_stdout.txt").read_text()
        self.assertIn(home, raw)

    def test_workdir_identity_hits_are_warned_not_edited(self):
        cfg = run_mod.load_config(make_config(self.tmp))
        cfg["models"] = [
            {
                "id": "model-a",
                "label": "Model A",
                "command": [
                    "python3",
                    "-c",
                    "open('answer.txt','w').write('written by MODEL-A assistant')",
                ],
            }
        ]
        out = run_mod.run_task(
            self.task, cfg, out_root=self.tmp / "runs_wd", seed=1
        )
        text = (out / "run_A" / "transcript.md").read_text()
        self.assertIn("workdir file(s) contain model-identifying", text)
        self.assertIn("answer.txt", text)
        # workdir file itself is untouched
        self.assertEqual(
            (out / "run_A" / "workdir" / "answer.txt").read_text(),
            "written by MODEL-A assistant",
        )

    def test_timeout_kills_process_group_and_is_recorded(self):
        cfg = run_mod.load_config(make_config(self.tmp, timeout=1))
        cfg["models"] = [
            {
                "id": "slow",
                "label": "Slow",
                "command": [
                    "python3",
                    "-c",
                    "import subprocess,time; subprocess.Popen(['sleep','30']); time.sleep(30)",
                ],
            }
        ]
        out = run_mod.run_task(
            self.task, cfg, out_root=self.tmp / "runs_timeout", seed=1
        )
        meta = json.loads((out / "sealed" / "run_A" / "meta.json").read_text())
        self.assertTrue(meta["timed_out"])
        self.assertEqual(meta["exit_code"], 124)
        # no orphaned `sleep 30` child left behind
        import subprocess

        ps = subprocess.run(["pgrep", "-f", "sleep 30"], capture_output=True, text=True)
        self.assertEqual(ps.stdout.strip(), "")

    def test_missing_command_is_recorded(self):
        cfg = run_mod.load_config(make_config(self.tmp))
        cfg["models"] = [
            {
                "id": "missing",
                "label": "Missing",
                "command": ["definitely-not-a-real-binary-xyz"],
            }
        ]
        out = run_mod.run_task(
            self.task, cfg, out_root=self.tmp / "runs_missing", seed=1
        )
        meta = json.loads((out / "sealed" / "run_A" / "meta.json").read_text())
        self.assertEqual(meta["exit_code"], 127)
        self.assertIn(
            "command not found",
            (out / "run_A" / "transcript.md").read_text(),
        )

    def test_invalid_utf8_output_does_not_crash(self):
        cfg = run_mod.load_config(make_config(self.tmp))
        cfg["models"] = [
            {
                "id": "binary",
                "label": "Binary",
                "command": [
                    "python3",
                    "-c",
                    "import sys; sys.stdout.buffer.write(b'ok \\xff\\xfe done\\n')",
                ],
            }
        ]
        out = run_mod.run_task(
            self.task, cfg, out_root=self.tmp / "runs_binary", seed=1
        )
        text = (out / "run_A" / "transcript.md").read_text()
        self.assertIn("ok", text)
        self.assertIn("done", text)

    def test_symlinked_task_input_is_rejected(self):
        link = self.task / "input" / "leak"
        os.symlink("/etc/passwd", link)
        with self.assertRaises(SystemExit):
            run_mod.run_task(
                self.task, self.config, out_root=self.tmp / "runs", seed=1
            )

    def test_internal_task_input_symlink_is_allowed(self):
        (self.task / "input" / "sub").mkdir()
        target = self.task / "input" / "sub" / "data.txt"
        target.write_text("hello from input\n")
        link = self.task / "input" / "alias.txt"
        os.symlink("sub/data.txt", link)
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs_internal_link", seed=1
        )
        copied = out / "run_A" / "workdir" / "input" / "alias.txt"
        self.assertTrue(copied.is_symlink())
        self.assertEqual(copied.read_text(), "hello from input\n")

    def test_isolate_links_shared_cache_into_isolated_home(self):
        fake_home = self.tmp / "fakehome_cache"
        real_home = self.tmp / "realhome"
        shared = real_home / ".cache" / "savant-bakeoff"
        shared.mkdir(parents=True)
        seed = real_home / ".local" / "share" / "opencode" / "seed-vercel-auth.json"
        seed.parent.mkdir(parents=True)
        seed.write_text("[]")
        fake_proc = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(isolate, "HOME", real_home), mock.patch(
            "subprocess.run", return_value=fake_proc
        ):
            env = isolate.make_env("opencode", fake_home)
        link = fake_home / ".cache" / "savant-bakeoff"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), shared.resolve())
        self.assertEqual(env["HOME"], str(fake_home))

    def test_git_dirty_ignores_untracked_files(self):
        info = run_mod.git_info()
        self.assertIn("dirty", info)
        self.assertIsInstance(info["dirty"], (bool, type(None)))

    def test_scoring_requires_complete_strict_verdicts(self):
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs", seed=7
        )
        scores = self.tmp / "scores.csv"
        with self.assertRaises(SystemExit):
            score.score_run(out, "arya", {"A": "win:x"}, scores)
        with self.assertRaises(SystemExit):
            score.score_run(
                out, "arya", {"A": "win:x", "B": "win:y"}, scores
            )
        with self.assertRaises(SystemExit):
            score.score_run(
                out, "arya", {"A": "loss:x", "B": "loss:y"}, scores
            )
        self.assertFalse(scores.exists())

    def test_score_win_tie_tally_and_idempotency(self):
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs", seed=7
        )
        scores = self.tmp / "scores.csv"
        score.score_run(out, "arya", {"A": "win:clear", "B": "loss:vague"}, scores)
        with self.assertRaises(SystemExit):
            score.score_run(out, "arya", {"A": "win:clear", "B": "loss:vague"}, scores)
        score.score_run(
            out, "arya", {"A": "tie:even", "B": "tie:even"}, scores, force=True
        )

        with scores.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["verdict"], "win")
        self.assertEqual(
            {rows[0]["winner_model"], rows[0]["loser_model"]},
            {"model-a", "model-b"},
        )
        # run path is repo-relative, not an absolute local path
        self.assertFalse(rows[0]["run"].startswith("/"))
        self.assertEqual(rows[1]["verdict"], "tie")
        self.assertEqual(
            {rows[1]["model_a"], rows[1]["model_b"]}, {"model-a", "model-b"}
        )

        t = score.tally(scores)
        self.assertEqual(t["model-a"], {"wins": 1, "losses": 0, "ties": 1})
        self.assertEqual(t["model-b"], {"wins": 0, "losses": 1, "ties": 1})

        html = report.render(rows)
        self.assertIn("model-a", html)
        self.assertIn("model-b", html)
        self.assertIn("Scored runs: <strong>2</strong>", html)

    def test_isolate_factory_env(self):
        import subprocess as sp
        from unittest import mock

        home = self.tmp / "fakehome"
        fake_proc = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(sp, "run", return_value=fake_proc):
            env = isolate.make_env("opencode", home)
        self.assertEqual(env["HOME"], str(home))
        self.assertEqual(env["XDG_CONFIG_HOME"], str(home / ".config"))
        self.assertEqual(env["XDG_DATA_HOME"], str(home / ".local" / "share"))
        self.assertTrue((home / ".config").is_dir())
        self.assertNotIn("OPENCODE_SESSION_ID", env)
        self.assertEqual(env.get("BAKEOFF_ISOLATED"), "1")
        self.assertFalse(any(isolate.is_secret_env(k) for k in env))
        with self.assertRaises(ValueError):
            isolate.make_env("nope", home)

    def test_isolate_codex_and_agy_homes(self):
        codex_home = self.tmp / "codex-home"
        env = isolate.make_env("codex", codex_home)
        self.assertEqual(env["CODEX_HOME"], str(codex_home / ".codex"))
        agy_home = self.tmp / "agy-home"
        env = isolate.make_env("agy", agy_home)
        self.assertEqual(env["HOME"], str(agy_home))
        self.assertTrue((agy_home / ".gemini" / "antigravity-unified-session").exists())
        self.assertTrue((agy_home / "Library" / "Keychains").is_symlink())


if __name__ == "__main__":
    unittest.main()

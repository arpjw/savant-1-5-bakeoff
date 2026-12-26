#!/usr/bin/env python3
"""Regression tests for the bake-off harness.

Run: python3 -m unittest discover -s harness -p 'test_*.py' -v
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
prompt_template: |
  TASK:
  {{task_prompt}}
  WORKDIR: {{work_dir}}
tool_budget:
  max_turns: 5
  timeout_seconds: {timeout}
models:
  - id: model-a
    label: Model A
    command:
      - python3
      - -c
      - "import sys,pathlib; p=pathlib.Path(sys.argv[1]).read_text(); print('prompt_ok:', 'TASK' in p); print('input:', pathlib.Path(sys.argv[2],'input','data.txt').read_text().strip())"
      - "{{prompt_file}}"
      - "{{work_dir}}"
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

    def test_render_prompt(self):
        out = run_mod.render_prompt(
            "TASK:\n{task_prompt}\nDIR:{work_dir}",
            "Hello\n",
            Path("/x/y"),
        )
        self.assertIn("Hello", out)
        self.assertIn("DIR:/x/y", out)

    def test_run_creates_blind_outputs(self):
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs", seed=7
        )
        blind = json.loads((out / "blind_map.json").read_text())
        self.assertEqual(blind["seed"], 7)
        self.assertEqual(set(blind["labels"].values()), {"model-a", "model-b"})
        self.assertEqual(set(blind["labels"].keys()), {"A", "B"})
        runs = json.loads((out / "runs.json").read_text())
        self.assertEqual(len(runs), 2)
        for meta in runs:
            label = meta["label"]
            run_dir = out / f"run_{label}"
            self.assertTrue((run_dir / "prompt.txt").exists())
            self.assertTrue((run_dir / "transcript.md").exists())
            self.assertIn("Exit code: 0", (run_dir / "transcript.md").read_text())
            self.assertTrue((run_dir / "workdir" / "input" / "data.txt").exists())
        # model-a should have seen its prompt and input
        label_a = next(l for l, m in blind["labels"].items() if m == "model-a")
        text = (out / f"run_{label_a}" / "transcript.md").read_text()
        self.assertIn("prompt_ok: True", text)
        self.assertIn("input: hello from input", text)
        # model names must not leak into transcript
        label_b = next(l for l, m in blind["labels"].items() if m == "model-b")
        vet_b = (out / f"run_{label_b}" / "transcript.md").read_text()
        self.assertNotIn("model-a", vet_b)
        self.assertNotIn("Model A", vet_b)

    def test_timeout_is_recorded(self):
        cfg = run_mod.load_config(make_config(self.tmp, timeout=1))
        cfg["models"] = [
            {
                "id": "slow",
                "label": "Slow",
                "command": [
                    "python3",
                    "-c",
                    "import time; time.sleep(5); print('done')",
                ],
            }
        ]
        out = run_mod.run_task(
            self.task, cfg, out_root=self.tmp / "runs_timeout", seed=1
        )
        meta = json.loads((out / "run_A" / "meta.json").read_text())
        self.assertTrue(meta["timed_out"])
        self.assertEqual(meta["exit_code"], 124)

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
        meta = json.loads((out / "run_A" / "meta.json").read_text())
        self.assertEqual(meta["exit_code"], 127)
        self.assertIn(
            "COMMAND NOT FOUND",
            (out / "run_A" / "transcript.md").read_text(),
        )

    def test_score_win_and_tie(self):
        out = run_mod.run_task(
            self.task, self.config, out_root=self.tmp / "runs", seed=7
        )
        scores = self.tmp / "scores.csv"
        score.score_run(out, "arya", {"A": "win:clear", "B": "loss:vague"}, scores)
        score.score_run(out, "arya", {"A": "tie:even", "B": "tie:even"}, scores)

        with scores.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["verdict"], "win")
        self.assertEqual(
            {rows[0]["winner_model"], rows[0]["loser_model"]},
            {"model-a", "model-b"},
        )
        self.assertEqual(rows[1]["verdict"], "tie")
        self.assertEqual({rows[1]["model_a"], rows[1]["model_b"]}, {"model-a", "model-b"})

        t = score.tally(scores)
        # same seed -> same mapping: A=model-a won run 1, run 2 was a tie
        self.assertEqual(t["model-a"], {"wins": 1, "losses": 0, "ties": 1})
        self.assertEqual(t["model-b"], {"wins": 0, "losses": 1, "ties": 1})

        html = report.render(rows)
        self.assertIn("model-a", html)
        self.assertIn("model-b", html)


if __name__ == "__main__":
    unittest.main()

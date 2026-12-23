"""对编剧、导演的真实命令入口做离线测试。"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skills"
DIRECTOR = ROOT / "drama-director-design"
WRITER = ROOT / "novel-to-drama"


def run_check(script, *args):
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), *args], text=True,
                          capture_output=True, encoding="utf-8")


class SkillChecks(unittest.TestCase):
    def test_segment_example_and_duration(self):
        sample = (DIRECTOR / "references/segment-example.md").read_text(encoding="utf-8")
        text = re.search(r"````text\n(.+?)\n````", sample, re.S)[1]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.txt"
            path.write_text(text, encoding="utf-8")
            for total in ["6", "7", "8"]:
                structural = run_check(DIRECTOR / "scripts/check_segment_prompt.py",
                                       path, "--target", "15", "--total", total, "--json")
                timing = run_check(DIRECTOR / "scripts/review_timing.py", path, "--total", total)
                expected = 0 if total == "7" else 1
                self.assertEqual(structural.returncode, expected, structural.stdout + structural.stderr)
                self.assertEqual(timing.returncode, expected, timing.stdout + timing.stderr)
                self.assertEqual(json.loads(structural.stdout)["shots"], 3)

    def test_excerpt_checks_dialogue_but_is_not_a_complete_episode(self):
        script = WRITER / "scripts/check_script.py"
        first = """预估时长：约 8 秒｜1 场

1．内景　玄关　日

人物：周宁、林可

本场预估：约 8 秒

△ 门外响了两声。

周宁（隔门）：「今天不收件。」

林可（画外）：「你自己寄的。」

△ 周宁一怔，拉开门。"""
        second = first.replace("△ 门外响了两声。", "切镜头，周宁近景，门外响了两声。").replace(
            "△ 周宁一怔，拉开门。", "切镜头，周宁中景，周宁一怔，拉开门。")
        with tempfile.TemporaryDirectory() as td:
            plain = Path(td) / "plain.md"
            cut = Path(td) / "cut.md"
            plain.write_text(first, encoding="utf-8")
            cut.write_text(second, encoding="utf-8")
            self.assertEqual(run_check(script, plain, "--mode", "plain").returncode, 1)
            args = [cut, "--mode", "cut", "--compare", plain, "--excerpt"]
            for result in [run_check(script, plain, "--mode", "plain", "--excerpt"),
                           run_check(script, *args)]:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            cut.write_text(second.replace("今天不收件", "今天不寄件"), encoding="utf-8")
            result = run_check(script, *args)
            self.assertEqual(result.returncode, 1)
            self.assertIn("台词被改动", result.stdout)

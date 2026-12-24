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
    def test_script_directly_drives_design_with_split_os(self):
        example = (DIRECTOR / "references/segment-example.md").read_text(encoding="utf-8")
        plain = re.search(r"^```text\n(.+?)\n```$", example, re.S | re.M)[1]
        design = re.search(r"````text\n(.+?)\n````", example, re.S)[1]
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "script.md"
            draft = Path(td) / "design.txt"
            script.write_text(plain, encoding="utf-8")
            draft.write_text(design, encoding="utf-8")
            writer = run_check(WRITER / "scripts/check_script.py", script, "--mode", "plain", "--excerpt")
            self.assertEqual(writer.returncode, 0, writer.stdout + writer.stderr)
            args = [DIRECTOR / "scripts/check_segment_prompt.py", draft, "--script", script,
                    "--target", "15", "--total", "7", "--json"]
            ok = run_check(*args)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertEqual(json.loads(ok.stdout)["shots"], 3)
            # 已有的切镜头稿仍可直接读取，镜数无须与新分镜一一对应。
            legacy = plain.replace("△ 陈诚戴", "切镜头，陈诚中景，陈诚戴").replace(
                "△ 陈诚的脸", "切镜头，陈诚近景，陈诚的脸")
            script.write_text(legacy, encoding="utf-8")
            old = run_check(*args)
            self.assertEqual(old.returncode, 0, old.stdout + old.stderr)
            changes = [
                (plain.replace("傻子也该走了。", "傻子也该走了！"), "台词不符"),
                (plain.replace("陈诚（OS", "林可（OS"), "说话人"),
                (plain.replace("OS，", ""), "独白"),
                (plain + "\n\n陈诚：「等等。」", "发声未完成"),
                (plain.replace("傻子也该走了。", ""), "多出发声"),
                (plain + "\n\n（字幕·手机）傻子也该走了。", "屏幕文字"),
                ("", "未识别到场次"),
            ]
            for changed, message in changes:
                with self.subTest(message=message):
                    script.write_text(changed, encoding="utf-8")
                    result = run_check(*args)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn(message, " ".join(json.loads(result.stdout)["errors"]))

    def test_screen_text_must_be_visible_in_order_even_for_repeated_lines(self):
        example = (DIRECTOR / "references/segment-example.md").read_text(encoding="utf-8")
        design = re.search(r"````text\n(.+?)\n````", example, re.S)[1]
        design = design.replace(
            "最后一下落到底", "电脑屏幕上写着「保存中」「已保存」。最后一下落到底")
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "script.md"
            draft = Path(td) / "design.txt"
            draft.write_text(design, encoding="utf-8")
            args = [DIRECTOR / "scripts/check_segment_prompt.py", draft, "--script", script, "--json"]
            for words, code in [(("保存中", "已保存"), 0), (("已保存", "保存中"), 1), (("保存中", "保存中"), 1)]:
                with self.subTest(words=words):
                    script.write_text("1．内景　陈诚公寓客厅　日\n\n人物：陈诚\n\n△ 陈诚打字。\n\n"
                                      + "\n\n".join("（字幕·电脑）" + word for word in words)
                                      + "\n\n陈诚（OS）：「不可能。话都说那么难听了，傻子也该走了。」",
                                      encoding="utf-8")
                    result = run_check(*args)
                    self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                    if code:
                        self.assertIn("屏幕文字", result.stdout)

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

    def test_reference_outfit_notes_are_advisory_and_scoped_to_appearance(self):
        example = (DIRECTOR / "references/segment-example.md").read_text(encoding="utf-8")
        text = re.search(r"````text\n(.+?)\n````", example, re.S)[1]
        anchor = "【陈诚】外貌设定：{资产库：陈诚}"
        self.assertIn(anchor + "，声音设定：", text)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.txt"
            for note, warns in [
                ("", False), ("（左袖已淋湿）", False),
                ("（图仅取五官。本集穿宽松黑短裤、黑色人字拖）", True),
                ("(白色短袖，牛仔裤)", True),
            ]:
                with self.subTest(note=note):
                    sample = text.replace(anchor, anchor + note).replace("声音设定：", "声音设定：（短发）")
                    sample = sample.replace("主场景。", "主场景。衣架上挂着西装。")
                    path.write_text(sample, encoding="utf-8")
                    result = run_check(DIRECTOR / "scripts/check_segment_prompt.py", path, "--json")
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    notes = json.loads(result.stdout)["notes"]
                    self.assertEqual(sum("造型括注" in n for n in notes), int(warns))
                    self.assertEqual(path.read_text(encoding="utf-8"), sample)

    def test_grid_and_edit_handles_agree_in_both_director_commands(self):
        example = (DIRECTOR / "references/segment-example.md").read_text(encoding="utf-8")
        text = re.search(r"````text\n(.+?)\n````", example, re.S)[1]
        self.assertNotIn("剪辑余量", text)
        # 旧式标记仍能迁移，正式示例已只含模型提示词。
        text = text.replace("视线始终落在门口", "[6.5s-7s] 留作剪辑余量，视线始终落在门口")
        self.assertIn("[6.5s-7s]", text)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.txt"
            for sample, cut, expected in [
                (text, "6.5", None),
                (text, "7", "计划成片"),
                (text.replace("7s]", "7.5s]"), "6.5", "整数秒"),
                (text.replace("[4.5s-6s]", "[4.5s-6.3s]"), "6.5", "发声时窗"),
                (text.replace("2s-4.5s", "2s-4.3s"), "6.5", "0.5 秒"),
            ]:
                path.write_text(sample, encoding="utf-8")
                for script in ("check_segment_prompt.py", "review_timing.py"):
                    with self.subTest(script=script, expected=expected):
                        result = run_check(DIRECTOR / "scripts" / script, path, "--cut-total", cut)
                        self.assertEqual(result.returncode, int(bool(expected)), result.stdout + result.stderr)
                        self.assertIn(expected or "6.5", result.stdout)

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

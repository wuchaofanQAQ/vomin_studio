"""只检查文本和命令入口，不调用飞书或任何生成服务。"""
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cli
from vomin.segments import split_design
from vomin.voice import PROFILES, check_voices, load_profiles, parse_delivery, repetition_notes
from vomin.workspace import Workspace

PROFILE = {"周宁": {"voice": "青年女声，清亮。", "habit": "心虚时说得快。"}}
LOCK = "声音设定：【周宁】青年女声，清亮。"
LINE = "[1s-3s]，画外音，【周宁】（门内画左，惊得一顿）：「你怎么来了？」"
BASE = f"""【第01段｜[0s-7s]｜屋内】
【本段资产锁定】
{LOCK}
【本段现场生成】
无
【镜头01｜[0s-3s]｜门外】
门边一道光。
{LINE}
【镜头02｜[3s-7s]｜转身】
她没动。"""


class VoiceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ws = Workspace(folder.name)
        self.ws.save_json(PROFILES, PROFILE)
        self.ws.save_episodes([{"episode": 1, "分镜设计稿": BASE}])

    @staticmethod
    def problems(text):
        return "\n".join(check_voices(split_design(1, text), PROFILE)[0])

    def test_no_profile_needed_for_silence_or_old_project(self):
        self.assertEqual(self.problems(BASE), "")
        self.assertEqual(self.problems(BASE.replace(LOCK, "").replace(LINE, "")), "")
        self.assertIn("没有台词", self.problems(BASE.replace(LINE, "")))
        errors, notes = check_voices(split_design(1, BASE.replace(LOCK, "")))
        self.assertFalse(errors)
        self.assertIn("缺少本段声音设定", notes[0])

    def test_profiles_match_and_offscreen_needs_no_image(self):
        self.assertEqual(load_profiles(self.root), PROFILE)
        self.assertEqual(cli._preflight_shots(self.ws, self.ws.load_segments()), [])
        self.assertIn("声音设定与档案不一致", self.problems(BASE.replace("清亮", "沙哑")))
        self.assertIn("缺少本段声音", self.problems(BASE.replace(LOCK, "")))
        self.assertIn("缺少角色声音档案", self.problems(BASE.replace("周宁", "林安")))
        self.assertIn("重复", self.problems(BASE.replace(LOCK, LOCK + "\n" + LOCK)))
        misplaced = BASE.replace(LOCK, "").replace("【本段现场生成】", "【本段现场生成】\n" + LOCK)
        self.assertIn("位置错误", self.problems(misplaced))
        self.ws.save_json(PROFILES, {"周宁": {"voice": "女声", "habit": ""}})
        with self.assertRaisesRegex(ValueError, "habit"):
            load_profiles(self.root)

    def test_lost_profiles_block_generation(self):
        (self.root / PROFILES).unlink()
        args = SimpleNamespace(workspace=str(self.root), episode=1, target=None, tts_only=False)
        with patch.object(cli, "_generate_shot") as submit, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.cmd_generate(args)
            submit.assert_not_called()
            args.tts_only = True
            with self.assertRaises(SystemExit):
                cli.cmd_generate(args)
            submit.assert_not_called()

    def test_window_and_pauses(self):
        self.assertIn("超出本镜", self.problems(BASE.replace("1s-3s", "1s-4s")))
        self.assertIn("重叠", self.problems(BASE.replace(LINE, LINE + "\n" + LINE)))
        self.assertIn("发声时间不足", self.problems(BASE.replace("1s-3s", "2.5s-3s")))
        for pause in ("停半秒", "停顿0.5秒", "留白一秒"):
            test = BASE.replace("1s-3s", "2s-3s").replace("一顿", pause)
            with self.subTest(pause=pause):
                self.assertIn("发声时间不足", self.problems(test))
        self.assertNotIn("发声时间不足", self.problems(BASE.replace("一顿", "停半拍")))
        self.assertIn("发声行格式", self.problems(BASE.replace("【周宁】（门内", "（门内")))

    def test_repeated_delivery_across_segments_is_a_note(self):
        text = "\n".join(BASE.replace("第01段", f"第{i:02d}段").replace("惊得一顿", "压低声") for i in range(1, 4))
        errors, notes = check_voices(split_design(1, text), PROFILE)
        self.assertFalse(errors)
        self.assertTrue(any("ep01_p03" in n and "低声" in n for n in notes))
        self.assertTrue(any("相同读法" in n for n in notes))
        self.assertFalse(repetition_notes([("甲", "1", "轻声"), ("乙", "2", "轻声"), ("甲", "3", "轻声")]))
        self.assertFalse(check_voices(split_design(1, BASE) + split_design(2, BASE), PROFILE)[1])

    def test_optional_tts_separates_direction_and_spoken_text(self):
        cue = parse_delivery(LINE)
        self.assertEqual(cue.text, "你怎么来了？")
        self.assertEqual(cue.mode, "画外音")
        self.assertEqual(cli._dialogue_from_prompt(BASE), "周宁：你怎么来了？")
        self.assertEqual(cli._tts_prompts(self.ws.load_segments()[0], "甲", {}, PROFILE),
                         ['周宁（青年女声，清亮，画外音，门内画左，惊得一顿）说道："你怎么来了？"'])
        self.assertEqual(cli._tts_prompts({"dialogue": "甲：等一下。"}, "乙", {"甲":{"voice_desc":"男声"}}, {}),
                         ['甲（男声）说道："等一下。"'])
        self.assertEqual(parse_delivery(LINE.replace("画外音", "内心独白")).mode, "内心独白")

    def test_writer_and_director_cli_read_profiles(self):
        skills = Path(cli.__file__).parent / "skills"
        example = (skills / "drama-director-design/references/segment-example.md").read_text(encoding="utf-8")
        for skill, name, fence, options in [
            ("novel-to-drama", "check_script", "```", ["--mode", "plain", "--excerpt"]),
            ("drama-director-design", "check_segment_prompt", "````", ["--json"])]:
            with self.subTest(skill=skill):
                script = self.root / "test.md"
                script.write_text(example.split(fence + "text\n", 1)[1].split("\n" + fence, 1)[0], encoding="utf-8")
                result = subprocess.run([sys.executable, str(skills / skill / "scripts" / (name + ".py")),
                                         str(script), *options, "--workspace", str(self.root)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("缺少角色声音档案", result.stdout)

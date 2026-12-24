"""LibTV 视频提示词。使用临时项目、模拟提交，不写线上数据。"""
import io
import re
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.scene_review import SceneReview, LINKS
from vomin.segments import split_design, segment_problems
from vomin.video_prompt import VIDEO_SUFFIX, format_segment, merge_video_style, prompt_problems, split_suffix
from vomin.workspace import Workspace

SKILL = Path(__file__).resolve().parents[1] / "skills/drama-director-design"
OLD = """【第01段｜[0s-7s]｜客厅·抬头】
【本段资产锁定】
【参考图映射】图1=【甲】；图2=【客厅】；图3=【杯子】
角色：
图1 =【甲】  {资产库：甲}
场景：
图2 =【客厅】  {资产库：客厅}（主场景。窗在左。）
道具：
图3 =【杯子】  {资产库：杯子}
【本段现场生成】
无
【本段整体基准】
16:9，24fps。蝉鸣。
【本段初始空间】
【甲】坐在【客厅】窗前。
【镜头01｜[0s-7s]｜抬头】
【甲】抬眼，放下【杯子】，窗与参考图一致。手机屏幕显示「请看图1」。
【本段终态】【甲】的手还在桌上。"""


class VideoTemplate(unittest.TestCase):
    def test_each_segment_has_one_suffix_no_picture_index(self):
        formatter = runpy.run_path(str(SKILL / "scripts/format_segments.py"))["format_design"]
        result = formatter(OLD + "\n" + OLD.replace("第01段", "第02段").replace("16:9", "9:16"))
        self.assertEqual(result, formatter(result.replace("\n", "\r\n")))
        self.assertEqual(result.count(VIDEO_SUFFIX), 2)
        for segment in split_design(1, result):
            text = segment["prompt"]
            self.assertFalse(segment_problems(segment))
            self.assertTrue(text.endswith(VIDEO_SUFFIX))
            self.assertNotIn("参考图映射", text)
            self.assertNotRegex(text, r"图\d+\s*=")
            self.assertIn("【甲】外貌设定：{资产库：甲}", text)
            self.assertIn("【杯子】  {资产库：杯子}", text)
            self.assertIn("「请看图1」", text)

    def test_only_bgm_is_excluded_from_audio(self):
        for required in ("自然人声", "对白", "内心独白", "环境", "动作音效", "无对白时", "BGM", "背景音乐"):
            self.assertIn(required, VIDEO_SUFFIX)
        for banned in ("禁止人声", "额外声音", "仅保留", "横屏", "、文字、"):
            self.assertNotIn(banned, VIDEO_SUFFIX)
        valid = format_segment(OLD)
        self.assertTrue(prompt_problems(valid.replace("蝉鸣。", "禁止额外声音。")))
        self.assertFalse(prompt_problems(valid.replace("蝉鸣。", "这一拍有意静默。")))
        self.assertTrue(prompt_problems(valid.replace("蝉鸣。", "此处加入钢琴配乐。")))
        self.assertFalse(prompt_problems(valid.replace("蝉鸣。", "不添加BGM。蝉鸣与呼吸声。")))
        self.assertFalse(prompt_problems(valid.replace("蝉鸣。", "屏幕上写着「播放背景音乐」。")))

    def test_draft_guard_and_no_silent_overwrite(self):
        text = format_segment(OLD)
        body, suffix = split_suffix(text)
        self.assertEqual(suffix, VIDEO_SUFFIX)
        for bad in (body, text + "\n附加风格", text + "\n" + suffix, text.replace("BGM", ""),
                    text.replace("【甲】外貌设定：{资产库：甲}", "【甲】外貌设定：{资产库：乙}"),
                    text.replace("【甲】外貌设定：{资产库：甲}", "【甲】"),
                    text.replace("窗与参考图一致", "窗与图2一致"),
                    text.replace("窗与参考图一致", "参考第一张图")):
            with self.subTest(bad=bad[:45]):
                self.assertTrue(prompt_problems(bad))
                self.assertTrue(segment_problems(split_design(1, bad)[0]))
        with self.assertRaises(ValueError):
            format_segment(text + "\n自定义文字")
        with self.assertRaises(ValueError):
            format_segment(OLD.replace("窗与参考图一致", "看图3"))

    def test_skill_example_and_size_check_use_complete_suffix(self):
        checker = runpy.run_path(str(SKILL / "scripts/check_segment_prompt.py"))
        raw = (SKILL / "references/segment-example.md").read_text(encoding="utf-8")
        fence = chr(96) * 4
        text = raw.split(fence + "text\n")[1].split("\n" + fence)[0]
        parsed = checker["parse"](text)
        self.assertNotIn("制作要求", parsed[0]["final"])
        self.assertFalse(checker["check"](parsed, 15)[0])
        self.assertTrue(text.endswith(VIDEO_SUFFIX))
        no_suffix = split_suffix(text)[0]
        errors = checker["check"](checker["parse"](no_suffix), 15)[0]
        self.assertIn("缺少固定视频尾缀", str(errors))
        too_long = text.replace("【本段初始空间】", "【本段初始空间】" + "墙" * 12000)
        long_segment = checker["parse"](too_long)
        self.assertFalse(checker["check"](long_segment, 15)[0])
        self.assertIn("12000", str(checker["check"](long_segment, 15, max_chars=12000)[0]))
        exact = len("".join(text.split()))
        self.assertFalse(checker["check"](parsed, 15, max_chars=exact)[0])
        self.assertTrue(checker["check"](parsed, 15, max_chars=exact-1)[0])

    def test_reordering_wires_keeps_names_and_changed_asset_invalidates_review(self):
        with tempfile.TemporaryDirectory() as folder:
            ws = Workspace(folder)
            rows = []
            for name, kind in (("甲", "角色"), ("客厅", "场景"), ("杯子", "道具")):
                path = name + ".png"
                Path(ws.abs(path)).write_bytes(b"\x89PNG\r\n\x1a\n" + name.encode())
                rows.append(dict(name=name, file_path=path, kind=kind))
            ws.save_json("assets_lib.json", rows)
            ws.save_json(LINKS, {})
            shot = split_design(1, format_segment(OLD))[0]
            review = SceneReview(ws)
            review.check(shot, prepare=True)
            review.data["shots"]["ep01_p01"].update(result="通过", note="镜头01客厅朝窗。")
            review.save_pending()
            original = ws.expand_prompt

            def reverse(*args, **kwargs):
                expanded = original(*args, **kwargs)
                expanded[1].reverse()
                return expanded

            with patch.object(ws, "expand_prompt", side_effect=reverse):
                self.assertEqual(cli._preflight_shots(ws, [shot]), [])
            rows = ws.load_assets_lib()
            rows[0]["file_path"], rows[2]["file_path"] = rows[2]["file_path"], rows[0]["file_path"]
            self.assertIn("版本已变", str(SceneReview(ws).check(shot)))

    def test_preview_and_mock_submit_end_with_identical_suffix(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as out:
            ws = Workspace(folder)
            ws.config["tts"] = {"enabled": False}
            ws.save_settings([{"name": "画面风格", "global_prompt": "自然暖光"}])
            text = format_segment(OLD)
            text = re.sub(r"【本段资产锁定】.*?【本段现场生成】", "【本段资产锁定】\n无\n【本段现场生成】",
                          text, flags=re.S)
            ws.save_episodes([{"episode": 1, "分镜设计稿": text}])
            expected = merge_video_style(text, "自然暖光")
            self.assertTrue(expected.endswith(VIDEO_SUFFIX))
            self.assertEqual(expected.count("自然暖光"), 1)
            args = SimpleNamespace(workspace=folder, episode=1, shot=None, design=None)
            with patch.object(cli, "resolve_workspace", return_value=ws):
                cli.cmd_expand(args)
            self.assertIn("最终提示词: " + expected + "\n", out.getvalue())
            video = Mock()
            submit = video.VideoClient.return_value.create_and_download
            submit.return_value = {"id": "test"}
            with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.video": video,
                                          "vomin.tts.doubao": Mock()}):
                cli._generate_shot(ws, ws.load_segments()[0], video_cfg={"model": "test", "max_seconds": 15})
            self.assertEqual(submit.call_args.kwargs["content"][0]["text"], expected)
            self.assertTrue(submit.call_args.kwargs["generate_audio"])
            ws.save_settings([{"name": "风格", "global_prompt": "请添加背景音乐"}])
            self.assertIn("全局提示词", str(cli._preflight_shots(ws, ws.load_segments())))

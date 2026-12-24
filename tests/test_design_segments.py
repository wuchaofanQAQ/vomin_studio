"""离线回归测试。飞书和付费生成端均用替身。"""
import io
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.feishu.bitable import FeishuBitable
from vomin.segments import inspect_timing, segment_problems, split_design
from vomin.workspace import Workspace

FIRST = """【第01段｜[0s-8s]｜门口】
【镜头01｜[0s-1.5s]｜门铃】
门铃响。
【镜头02｜[1.5s-8s]｜开门】
[2s-3s]，画外音，【访客】（轻声）：「你好。」"""
SECOND = """【第02段｜[0s-7s]｜进屋】
【镜头01｜[0s-7s]｜玄关】
关门。"""
DESIGN = FIRST + "\n\n" + SECOND


class DesignTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.ws = Workspace(root.name)
        self.ws.save_episodes([{"episode": "1", "分镜设计稿": DESIGN}, {"episode": 2}])
        logs = redirect_stdout(io.StringIO())
        logs.__enter__()
        self.addCleanup(logs.__exit__, None, None, None)

    def test_parse_segments_and_voice(self):
        a, b = self.ws.load_segments()
        self.assertEqual(a["prompt"], FIRST)
        self.assertEqual(cli._dialogue_from_prompt(a["prompt"]), "访客：你好。")
        self.assertEqual(b["shot_id"], "ep01_p02")
        self.assertEqual(cli._shot_duration(b, 5), 7)
        self.assertEqual(cli._preflight_shots(self.ws, [a, b]), [])
        self.assertEqual(self.ws.load_segments(2), [])
        self.assertEqual(cli._segments(self.ws, shot_id="ep01_p02"), [b])
        crlf = DESIGN.replace("\n", "\r\n")
        self.assertEqual(split_design(1, crlf)[0]["prompt"], FIRST.replace("\n", "\r\n"))

    def test_malformed_or_duplicate_segments_do_not_merge(self):
        self.assertEqual(split_design(1, "  "), [])
        for text in [SECOND, FIRST + "\n" + FIRST, DESIGN.replace("[0s-7s]", "[1s-7s]"),
                     "无段头", FIRST.splitlines()[0]]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                split_design(1, text)
        self.ws.save_episodes([{"episode": 1, "分镜设计稿": FIRST}] * 2)
        with self.assertRaises(ValueError):
            self.ws.load_segments()

    def test_bad_times_and_missing_assets_are_blocked(self):
        for text in [FIRST.replace("1.5s-8s", "2s-8s"), FIRST.replace("8s", "5s"),
                     FIRST.replace("1.5s", "1.2s"), FIRST + "\n待补：【包】"]:
            self.assertTrue(segment_problems(split_design(1, text)[0]))
        self.assertEqual(len(self.ws.validate_asset_refs("{资产库：甲}{资产库：乙}")), 2)
        with self.assertRaises(SystemExit):
            cli._guard_segment_length(split_design(1, FIRST.replace("8s", "16s")),
                                      {"label": "Fast", "slug": "fast", "max_seconds": 15})

    def test_time_grid_is_checked_without_rounding_the_draft(self):
        valid = FIRST.replace("8s", "13s").replace("[2s-3s]", "[8.5s-12.5s]")
        valid += "\n[12.5s-13s] 留作剪辑余量，门外风声延续。"
        self.assertEqual(inspect_timing(valid), ([], 0.5))
        for bad, msg in (
            (valid.replace("13s", "13.5s"), "整数秒"),
            (valid.replace("1.5s", "1.3s"), "0.5 秒"),
            (valid.replace("[8.5s-12.5s]", "[8.3s-12s]"), "发声时窗 [8.3s-12s]"),
            (valid.replace("[8.5s-12.5s]", "[8.3s-12.3s]"), "0.5 秒"),
            (valid.replace("门铃响。", "[0s-1.2s] 门铃响。"), "正文时窗"),
            (valid.replace("[12.5s-13s]", "[12s-13s]"), "侵入"),
            (valid.replace("[12.5s-13s]", "[11s-12s]"), "持续到段尾"),
        ):
            with self.subTest(msg=msg):
                seg = split_design(1, bad)[0]
                self.assertEqual(seg["prompt"], bad)
                self.assertIn(msg, str(cli._preflight_shots(self.ws, [seg])))
        quoted = valid.replace("门铃响。", "[0.2s] 门铃响，屏幕写着「[2.1s-3s]」。")
        self.assertEqual(inspect_timing(quoted), ([], 0.5))

    def test_local_state_is_per_text_and_never_a_source(self):
        for shot in self.ws.load_segments():
            self.ws.save_segment_state({**shot, "status": "待审核", "task_id": "t"})
        saved = self.ws.load_json("generation_state.json")
        self.assertNotIn("prompt", saved["ep01_p01"])
        self.ws.save_episodes([{"episode": 1, "分镜设计稿": DESIGN.replace("门铃响", "敲门")}])
        a, b = self.ws.load_segments()
        self.assertEqual(a["status"], "待生成")
        self.assertNotIn("task_id", a)
        self.assertEqual(b["status"], "待审核")
        self.ws.save_episodes([])
        self.assertEqual(self.ws.load_segments(), [])

    def test_bound_workspace_does_not_generate_from_stale_cache(self):
        self.ws.feishu = Mock()
        self.ws.feishu.pull_episodes.side_effect = RuntimeError("断网")
        with self.assertRaisesRegex(RuntimeError, "断网"):
            self.ws.load_segments()
        self.ws.feishu.pull_episodes.side_effect = None
        self.ws.feishu.pull_episodes.return_value = [{"episode": "1", "分镜设计稿": ""}]
        self.assertEqual(self.ws.load_segments(), [])

    def test_incomplete_legacy_design_cannot_overwrite_current_episode(self):
        base = FeishuBitable(app_token="mock")
        self.ws.feishu = base
        self.ws.config["feishu"] = {"tables": {"剧本表": "tbl"}}
        base.list_records = Mock(return_value=[
            {"record_id": "a", "fields": {"集号": "01", "初版剧本": "手改"}},
            {"record_id": "b", "fields": {"集号": "2", "初版剧本": "另一集"}}])
        base.update_record = Mock()
        base.create_record = Mock()
        args = SimpleNamespace(workspace=self.ws.root, table="剧本表",
                               data=json.dumps({"episode": 1, "分镜设计稿": FIRST}))
        with patch.object(cli, "resolve_workspace", return_value=self.ws):
            with self.assertRaises(SystemExit):
                cli.cmd_write(args)
            base.update_record.assert_not_called()
        self.assertEqual(base.list_records.return_value[0]["fields"]["初版剧本"], "手改")
        with self.assertRaises(ValueError):
            base.push_episodes(self.ws, [{"episode": 9, "分镜设计稿": FIRST}])
        base.create_record.assert_not_called()

    def test_current_schema_does_not_move_scripts(self):
        base = FeishuBitable(app_token="mock")
        self.assertNotIn("剧本分镜表", base.EXPECTED_TABLES)
        base._headers = Mock(return_value={})
        base.discover_tables = Mock(return_value={n: n for n in base.EXPECTED_TABLES})
        base.list_records = Mock()
        fields = base.TABLE_SCHEMA["剧本表"]["fields"] + [{"field_name": "小说内容"}]
        with patch("vomin.feishu.bitable.requests.get") as get:
            get.return_value.json.return_value = {"code": 0, "data": {"items": fields}}
            plan = base.plan_schema_migration()
        self.assertEqual(plan["move_rows"], 0)
        self.assertFalse(plan["add_fields"])
        base.list_records.assert_not_called()

    def test_generation_uses_derived_segment_and_local_status_only(self):
        self.ws.config["tts"] = {"enabled": False}
        shot = self.ws.load_segments()[0]
        self.ws.feishu = Mock()
        self.ws.feishu.pull_assets_lib.return_value = []
        self.ws.feishu.pull_settings.return_value = []
        video = Mock()
        submit = video.VideoClient.return_value.create_and_download
        submit.return_value = {"id": "task"}
        with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.video": video,
                                      "vomin.tts.doubao": Mock()}):
            cli._generate_shot(self.ws, shot, video_cfg={"model": "test", "max_seconds": 15})
        self.assertEqual(submit.call_args.kwargs["duration"], 8)
        self.assertEqual(submit.call_args.kwargs["content"][0]["text"], FIRST)
        self.assertEqual(self.ws.load_json("generation_state.json")["ep01_p01"]["task_id"], "task")
        self.assertTrue(all(call[0].startswith("pull_") for call in self.ws.feishu.mock_calls))

    def test_asset_generation_passes_actual_image_size(self):
        image = Mock()
        generate = image.ImageClient.return_value.generate_to_dir
        generate.return_value = []
        with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.image": image}):
            for kind, expected in [("角色", "1152x2048"), ("场景", "2048x837"), ("道具", "2048x1152")]:
                cli._generate_asset_lib(self.ws, {"name": "样例", "kind": kind, "description": "样例"}, [])
                self.assertEqual(generate.call_args.kwargs["size"], expected)
                if kind == "角色":
                    self.assertIn("9:16 竖图", generate.call_args.kwargs["prompt"])

    def test_asset_check_prefers_unified_library(self):
        self.ws.save_json("characters.json", [{"name": "旧角色"}])
        self.ws.save_json("assets_lib.json", [{"name": "访客", "kind": "角色"}])
        checker = Path(cli.__file__).parent / "skills/drama-asset-extraction/scripts/check_assets.py"
        lib = runpy.run_path(str(checker))["load_library"](self.ws.root)
        self.assertEqual(lib["角色"], {"访客"})

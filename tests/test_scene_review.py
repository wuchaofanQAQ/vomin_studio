"""在临时剧名目录复现换图、反打、可见性和实际生成入口。"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.scene_review import LINKS, REVIEWS, SceneReview, scene_sources
from vomin.segments import split_design
from vomin.workspace import Workspace

DOOR = {"source": "走廊", "shared": "入户门", "views": {"走廊": "外把在右", "玄关": "内把在左"}}
ROOM = {"source": "客厅", "shared": "沙发与电视墙", "views": {"玄关": "电视在左", "客厅": "电视在右"}}
PROMPT = """【第01段｜[0s-8s]｜开门】
【本段资产锁定】
【参考图映射】图1=【走廊】；图2=【玄关】
场景：
图1 =【走廊】  {资产库：走廊}（主场景。外把在右。）
图2 =【玄关】  {资产库：玄关}（关联场景。内把在左。）
【本段现场生成】
无
【镜头01｜[0s-8s]｜开门】
从【走廊】望向【玄关】。"""
PNG = b"\x89PNG\r\n\x1a\n"


class SceneChecks(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.ws = Workspace(root.name)
        self.refs = Path(root.name) / "ref"
        self.refs.mkdir()
        self.rows = []
        for name in ("走廊", "玄关", "客厅", "卧室"):
            (self.refs / f"{name}.png").write_bytes(PNG + name.encode())
            self.rows.append({"name": name, "kind": "场景", "file_path": f"ref\\{name}.png"})
        self.ws.save_json("assets_lib.json", self.rows)
        self.ws.save_json(LINKS, {"门": DOOR, "反打": ROOM})
        self.ws.save_episodes([{"episode": 1, "分镜设计稿": PROMPT}])
        self.shot = self.ws.load_segments()[0]
        self.sid = self.shot["shot_id"]
        self.args = SimpleNamespace(workspace=root.name, episode=1, shot=None, design=None, link=None)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def check(self, shot=None):
        return "\n".join(cli._preflight_shots(self.ws, [shot or self.shot]))

    def approve(self, shot=None):
        review = SceneReview(self.ws)
        review.check(shot or self.shot, prepare=True)
        for item in review.data["links"].values():
            item.update(result="通过", note="两视角对应")
        review.data["shots"][self.sid].update(result="通过", note="镜头01只见门", offscreen={"反打": "柜边挡住客厅"})
        review.save_pending()

    def test_cli_only_prepares_and_never_approves(self):
        self.assertIn("尚无复核记录", self.check())
        self.assertFalse(Path(self.ws.abs(REVIEWS)).exists())
        cli.cmd_scene_review(self.args)
        data = self.ws.load_json(REVIEWS)
        item = data["shots"][self.sid]
        self.assertEqual([item[k] for k in ("main", "visible", "check_only")], ["走廊", ["玄关"], ["客厅"]])
        self.assertEqual(item["result"], "待核")
        self.assertIn("未通过", self.check())
        self.approve()
        cli.cmd_scene_review(self.args)
        self.assertEqual("", self.check())
        self.assertEqual(self.ws.expand_prompt(PROMPT)[3], ["走廊", "玄关"])
        self.assertEqual(len(self.ws.expand_prompt(PROMPT)[1]), 2)

    def test_same_path_changed_bytes_and_unrelated_change(self):
        self.approve()
        (self.refs / "卧室.png").write_bytes(PNG + b"other")
        self.assertEqual(self.check(), "")
        for name in ("客厅", "走廊"):
            with self.subTest(name=name):
                (self.refs / (name + ".png")).write_bytes(PNG + b"replace")
                self.assertIn("版本已变", self.check())
                cli.cmd_scene_review(self.args)
                item = self.ws.load_json(REVIEWS)["shots"][self.sid]
                self.assertEqual(item["result"], "待核")
                self.assertNotIn("offscreen", item)
                self.approve()

    def test_cross_platform_slashes_crlf_and_text_edit(self):
        self.approve()
        for row in self.ws.load_assets_lib():
            row["file_path"] = row["file_path"].replace("\\", "/")
        self.assertEqual(self.check(split_design(1, PROMPT.replace("\n", "\r\n"))[0]), "")
        self.assertIn("版本已变", self.check(split_design(1, PROMPT.replace("望向", "走向"))[0]))
        self.ws.save_json(LINKS, {"门": {**DOOR, "shared": "另一扇门"}, "反打": ROOM})
        self.assertIn("版本已变", self.check())

    def test_wrong_direction_missing_binding_and_fake_offscreen(self):
        wrong = split_design(1, PROMPT.replace("内把在左", "内把在右"))[0]
        self.approve(wrong)
        self.assertIn("方向不符", self.check(wrong))
        self.assertIn("缺少本段绑定", self.check(split_design(1, PROMPT + "窗外可见【客厅】。")[0]))
        self.approve()
        data = self.ws.load_json(REVIEWS)
        data["shots"][self.sid]["offscreen"]["门"] = "不可见"
        data["links"]["门"].update(result="冲突", note="两面五金在同侧")
        self.ws.save_json(REVIEWS, data)
        self.assertIn("不能按画外", self.check())
        self.assertIn("原图冲突", self.check())

    def test_missing_or_invalid_evidence(self):
        self.approve()
        (self.refs / "客厅.png").unlink()
        self.assertIn("找不到资产文件", self.check())
        self.ws.save_json(LINKS, {"门": {"views": {}}})
        self.assertIn(LINKS, self.check())
        os.remove(self.ws.abs(LINKS))
        self.assertIn("未登记", self.check())

    def test_global_images_cannot_silently_add_check_only_scene(self):
        self.approve()
        self.ws.config["global"] = {"ref_images": ["ref/客厅.png"]}
        self.assertIn("可见场景缺少本段绑定：客厅", self.check())

    def test_mapping_must_match_actual_image_order(self):
        wrong = split_design(1, PROMPT.replace("图2=【玄关】", "图3=【玄关】"))[0]
        self.approve(wrong)
        self.assertIn("上传顺序不一致", self.check(wrong))

    def test_unavailable_live_library_cannot_reuse_local_approval(self):
        self.approve()
        self.ws.feishu = Mock()
        self.ws.feishu.pull_assets_lib.side_effect = RuntimeError("离线")
        self.assertIn("不能用旧缓存", self.check())

    def test_prior_video_remains_available_but_is_not_silently_reapproved(self):
        self.approve()
        version = self.ws.load_json(REVIEWS)["shots"][self.sid]["version"]
        self.ws.save_segment_state({**self.shot, "video_path": "old.mp4",
                                    "scene_version": version, "status": "已通过"})
        self.assertEqual(self.ws.load_segments()[0]["status"], "已通过")
        (self.refs / "客厅.png").write_bytes(PNG + b"changed")
        self.assertEqual(self.ws.load_segments()[0]["status"], "待复核")
        self.approve()
        previous = self.ws.load_segments()[0]
        self.assertEqual(previous["status"], "待复核")
        self.assertEqual(previous["video_path"], "old.mp4")
        with patch.object(cli, "_generate_shot") as generate:
            cli.cmd_generate(SimpleNamespace(workspace=self.ws.root, episode=1, target=None, tts_only=False))
            generate.assert_not_called()

    def test_recorded_hidden_conflict_is_limited_to_one_side_and_current_evidence(self):
        self.approve()
        data = self.ws.load_json(REVIEWS)
        data["links"]["反打"].update(result="冲突", note="家具不符")
        self.ws.save_json(REVIEWS, data)
        self.assertEqual(self.check(), "")
        data["shots"][self.sid]["offscreen"]["反打"] = ""
        self.ws.save_json(REVIEWS, data)
        self.assertIn("原图冲突", self.check())
        data["shots"][self.sid]["offscreen"]["反打"] = "只有柜门"
        data["links"]["反打"]["result"] = "待核"
        self.ws.save_json(REVIEWS, data)
        self.assertIn("须对照原图", self.check())

    def test_only_one_direction_for_image_generation(self):
        self.assertEqual(scene_sources(self.ws, "走廊", self.rows), ([], []))
        paths, lines = scene_sources(self.ws, "玄关", self.rows)
        self.assertEqual([Path(p).stem for p in paths], ["走廊", "客厅"])
        self.assertIn("内把在左", lines[0])
        image = Mock()
        generate = image.ImageClient.return_value.generate_to_dir
        generate.return_value = []
        with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.image": image}):
            cli._generate_asset_lib(self.ws, {**self.rows[1], "description": "白柜旁的门"}, self.rows)
        self.assertEqual(generate.call_args.kwargs["ref_images"], paths)
        self.assertIn("内把在左", generate.call_args.kwargs["prompt"])

    def test_batch_and_single_block_before_paid_call(self):
        self.approve()
        data = self.ws.load_json(REVIEWS)
        data["links"]["门"].update(result="冲突", note="门把手反了")
        self.ws.save_json(REVIEWS, data)
        with patch.object(cli, "_generate_shot") as submit:
            for target in (None, "分镜段:ep01_p01"):
                args = SimpleNamespace(workspace=self.ws.root, target=target,
                                       episode=None if target else 1, tts_only=False)
                with self.assertRaises(SystemExit):
                    cli.cmd_generate(args)
                submit.assert_not_called()

    def test_draft_preflight_does_not_change_online_source(self):
        path = Path(self.ws.abs("draft.txt"))
        path.write_text(PROMPT.replace("内把在左", "内把在右"), encoding="utf-8")
        self.approve()
        self.args.design = str(path)
        with self.assertRaises(SystemExit):
            cli.cmd_preflight(self.args)
        self.assertEqual(cli._segments(self.ws, episode=1)[0], self.shot)
        self.assertEqual("", self.check())

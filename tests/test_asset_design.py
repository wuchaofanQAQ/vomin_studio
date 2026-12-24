"""资产依赖、提交前拦截和实图复核，全程使用临时工作区与模拟图片客户端。"""
import hashlib
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.asset_design import DESIGN, REVIEWS, asset_plan, inspect_asset, preview, shot_art_errors
from vomin.feishu.bitable import FeishuBitable
from vomin.workspace import Workspace


class AssetDesignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = Workspace(tmp.name)
        self.rows = []
        for n in ("起居室", "卧室", "过道"):
            path = self.root / "ref" / (n + ".png")
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"\x89PNG\r\n\x1a\n" + n.encode())
            self.rows.append(dict(kind="场景", name=n, description=n+"浅木地板。" * 40,
                                  file_path="ref\\"+n+".png"))
        self.room = self.rows[1]
        self.ws.save_json("assets_lib.json", self.rows)
        self.ws.save_settings([dict(name="画面风格", global_prompt="人像肤色"),
                               dict(name="人物风格", global_prompt="人像肤色"),
                               dict(name="场景风格", global_prompt="窗边实景")])
        self.design = dict(groups={"住宅": dict(source="起居室", style="暖白墙",
                           sha256=hashlib.sha256((self.root/"ref/起居室.png").read_bytes()).hexdigest())},
                           assets={"卧室": dict(kind="场景", group="住宅", requirements="留出床侧走道。",
                                   sources=[dict(relation="局部依赖", use="核对", name="过道",
                                                 purpose="只看踢脚线。")])}, episodes={"2": ["卧室"]})
        self.ws.save_json(DESIGN, self.design)
        self.ws.save_episodes([dict(episode="2", script="剧本", 涉及资产="场景：卧室")])
        (self.root/"drafts/ep02").mkdir(parents=True)
        self.ws.save_json("drafts/ep02/assets.json", dict(episode=2,
                          script_sha256=hashlib.sha256("剧本".encode()).hexdigest(),
                          scenes=[dict(name="卧室", description=self.room["description"],
                                       scene_numbers=[1], reason="过门。")]))
        self.args = SimpleNamespace(local=True, episode=2, name=None, require_images=False)
        self.image = Mock()
        self.generate = self.image.ImageClient.return_value.generate_to_dir
        self.generate.return_value = []
        self.shot = dict(episode=2, prompt="【卧室】{资产库：卧室}")

    def submit(self):
        with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.image": self.image}):
            cli._generate_asset_lib(self.ws, self.room, self.rows)

    def test_preview_matches_paid_input_and_excludes_check_only(self):
        result = preview(self.ws, self.args)
        self.assertTrue(result["ok"])
        plan, = result["assets"]
        self.assertEqual(plan["references"], ["ref/起居室.png"])
        self.assertEqual(plan["check_only"], ["过道"])
        self.assertNotIn("人像肤色", plan["prompt"])
        for term in ("暖白墙", "窗边实景", "留出床侧走道。", self.room["description"]):
            self.assertEqual(plan["prompt"].count(term), 1)
        self.submit()
        self.assertEqual(self.generate.call_args.kwargs["prompt"], plan["prompt"])
        self.assertEqual(self.generate.call_args.kwargs["ref_images"], [self.ws.abs("ref/起居室.png")])

    def test_pending_door_preserves_preview_but_no_generation(self):
        self.design["assets"]["卧室"]["pending"] = "入口待核"
        self.ws.save_json(DESIGN, self.design)
        self.assertFalse(preview(self.ws, self.args)["ok"])
        with self.assertRaisesRegex(ValueError, "入口待核"):
            self.submit()
        self.generate.assert_not_called()

    def test_changed_or_missing_master_prevents_submission(self):
        p = self.root/"ref/起居室.png"
        p.write_bytes(p.read_bytes()+b"X")
        with self.assertRaisesRegex(ValueError, "母图未核"):
            self.submit()
        p.unlink()
        with self.assertRaisesRegex(ValueError, "找不到资产文件"):
            self.submit()
        self.generate.assert_not_called()

    def test_changed_script_invalidates_generation(self):
        self.ws.save_episodes([dict(episode=2, script="改稿")])
        with self.assertRaisesRegex(ValueError, "剧本已变化"):
            self.submit()
        self.generate.assert_not_called()

    def test_cyclic_or_ambiguous_reference_rejected(self):
        self.ws.save_json("scene_links.json", {"反打":dict(source="卧室", shared="通道",
                            views={"卧室":"床边", "起居室":"墙边"})})
        with self.assertRaisesRegex(ValueError, "循环"):
            self.submit()
        self.ws.save_json("scene_links.json", {})
        self.rows.append(self.rows[0])
        with self.assertRaisesRegex(ValueError, "同名"):
            self.submit()
        self.generate.assert_not_called()

    def test_bad_room_dependency_does_not_block_an_independent_prop(self):
        self.rows.pop(0)
        prop = dict(name="衣袋", kind="道具", description="素布衣袋")
        plan = asset_plan(self.ws, prop, [*self.rows, prop])
        self.assertFalse(plan["blockers"])
        self.assertNotIn("人像肤色", plan["prompt"])
        self.assertNotIn("窗边实景", plan["prompt"])

    def test_replaced_check_only_cannot_turn_into_a_paid_reference(self):
        self.design["assets"]["卧室"]["sources"][0]["sha256"] = "旧版"
        self.ws.save_json(DESIGN, self.design)
        with self.assertRaisesRegex(ValueError, "核对图已更换"):
            self.submit()
        self.generate.assert_not_called()

    def test_check_only_leaking_into_image_list(self):
        self.room["description"] += "{资产库：过道}"
        with self.assertRaisesRegex(ValueError, "仅核对"):
            self.submit()
        self.generate.assert_not_called()

    def test_review_invalidated_when_check_image_changes_not_unrelated_episodes(self):
        first = inspect_asset(self.ws, self.room, self.rows)
        self.assertEqual(first["image"], "待核")
        self.ws.save_json(REVIEWS, {"卧室":dict(version=first["version"], result="通过", note="床侧能让路。")})
        self.args.require_images = True
        self.assertTrue(preview(self.ws, self.args)["ok"])
        self.assertFalse(shot_art_errors(self.ws, self.shot, {}))
        p = self.root/"ref/过道.png"
        p.write_bytes(p.read_bytes()+b"Y")
        self.assertFalse(preview(self.ws, self.args)["ok"])
        self.assertIn("待核", "".join(shot_art_errors(self.ws, self.shot, {})))
        self.assertFalse(shot_art_errors(self.ws, dict(self.shot, episode=1), {}))

    def test_missing_asset_and_missing_manifest_do_not_pass(self):
        self.room["file_path"] = ""
        plan = inspect_asset(self.ws, self.room, self.rows)
        self.assertEqual(plan["image"], "缺图")
        self.assertTrue(plan["references"])
        self.room["note"] = "【第02集美术依赖】装修"
        (self.root/DESIGN).unlink()
        with self.assertRaisesRegex(ValueError, "缺本地美术设计"):
            self.submit()
        self.generate.assert_not_called()

    def test_description_limits_optional_and_reuse_still_reviewed(self):
        check = runpy.run_path(str(Path(cli.__file__).parent /
                                "skills/drama-asset-extraction/scripts/check_assets.py"))["check"]
        item = dict(name="卧室", status="复用", reason="图已核", description="木地板。" * 50 + "\n白门。")
        doc, lib = {"scenes":[item]}, {"场景":{"卧室"}}
        self.assertFalse(check(doc, None, lib)[1])
        self.assertTrue(check(doc, 50, lib)[1])
        item.update(description="写实\n要求：模板")
        self.assertTrue(check(doc, None, lib)[1])

    def test_concurrent_note_edit_rejects_batch_before_any_update(self):
        base = FeishuBitable(app_token="mock")
        self.ws.config["feishu"] = {"tables":{"资产库":"table"}}
        base.list_records = Mock(return_value=[
            {"record_id":"a", "fields":{"名称":"客厅"}},
            {"record_id":"b", "fields":{"名称":"卧室", "备注":"新备注"}}])
        base.update_record = Mock()
        with self.assertRaisesRegex(ValueError, "备注已变化"):
            base.push_assets_lib(self.ws, [dict(name="客厅", description="新"),
                                           dict(name="卧室", note="精修", expected_note="旧")])
        base.update_record.assert_not_called()

"""道具视角、底色、提交文本和实际成图的验收分别测试。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from vomin.asset_design import DESIGN, REVIEWS, asset_plan, inspect_asset, preview, template
from vomin.workspace import Workspace


class PropLayoutTests(unittest.TestCase):
    def test_views_follow_the_object(self):
        ap = template()
        for name, desc, views in (
            ("黄壳旧手机", "透明软壳旧机", ("正面正视图", "背面正视图", "侧面正视图")),
            ("双肩书包", "侧袋里装有手机", ("前袋", "上下固定点", "侧袋")),
            ("行李箱", "酒红色", ("面板", "拉杆", "轮距")),
            ("玻璃杯", "无色透明", ("杯壁", "垂直俯视图")),
            ("黑拖鞋", "宽面", ("鞋底厚度", "垂直俯视图")),
            ("粉色床品", "浅粉色四件套", ("铺床全貌", "折叠状态", "面料近摄")),
        ):
            with self.subTest(name=name):
                prompt = ap.build("道具", desc, name=name)
                self.assertNotIn("绿幕", prompt)
                layout = prompt.split("要求：", 1)[1]
                offsets = [layout.index(v) for v in views]
                self.assertEqual(offsets, sorted(offsets))
                self.assertFalse(ap.check_row("道具", dict(name=name, description=desc, gen_prompt=prompt)))

    def test_chroma_requires_explicit_intent_and_non_green_subject(self):
        ap = template()
        self.assertEqual(ap.pick_background("透明壳旧手机"), "浅灰色背景")
        self.assertEqual(ap.pick_background("浅粉色四件套"), "米白色背景")
        self.assertEqual(ap.pick_background("透明玻璃杯"), "中性灰背景")
        self.assertEqual(ap.pick_background("黑拖鞋"), "纯白背景")
        self.assertIn("纯绿幕背景", ap.build("道具", "黑色杯子", prop={"purpose": "抠像"}))
        with self.assertRaises(ValueError):
            ap.prop_spec("布包", options={"background": "纯绿幕"})
        with self.assertRaises(ValueError):
            ap.prop_spec("布包", "墨绿背包", {"purpose": "抠像"})
        with self.assertRaises(ValueError):
            ap.prop_spec("旧机", "黄壳旧手机", {"category": "通用"})
        self.assertNotEqual(ap.prop_category("桌面手机支架"), "手机")

    def test_reject_old_template_green_prefix_and_contradictory_descriptions(self):
        ap = template()
        for desc, prefix in (
            ("手机", "两个视角均露出正面"),
            ("手机", "只用双视角"),
            ("手机", "纯绿色背景"),
            ("透明玻璃杯", "纯绿幕底"),
            ("四件套", "只展示折叠"),
        ):
            with self.subTest(prefix=prefix):
                row = dict(description=desc, gen_prompt=prefix + ap.build("道具", desc))
                self.assertTrue(ap.check_row("道具", row))
        row = dict(description="手机", gen_prompt=ap.build("道具", "手机").replace("背面正视图", "正面斜拍"))
        self.assertTrue(ap.check_row("道具", row))


class PropPreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ws = Workspace(temp.name)
        self.name = "黄壳旧手机"
        self.row = dict(name=self.name, kind="道具", description="透明壳旧手机", file_path="")
        self.art = dict(identity="陈诚上学时买的", story="接电话时辨识机主", details="雾灰后盖，单摄。")
        self.item = dict(kind="道具", requirements="屏幕保持干净。", prop_art=self.art)
        self.ws.save_json("assets_lib.json", [self.row])
        self.save_design()

    def save_design(self):
        self.ws.save_json(DESIGN, {"assets": {self.name: self.item}})

    def plan(self):
        return asset_plan(self.ws, self.row, [self.row])

    def test_design_context_stays_out_of_model_input(self):
        p = self.plan()
        self.assertFalse(p["blockers"])
        self.assertEqual(p["display"]["category"], "手机")
        for k in ("identity", "story"):
            self.assertEqual(p["art_review"][k], self.art[k])
            self.assertNotIn(self.art[k], p["prompt"])
        self.assertIn(self.art["details"], p["prompt"])
        del self.art["story"]
        self.save_design()
        self.assertIn("剧情用途", str(self.plan()["blockers"]))
        del self.item["prop_art"]
        self.save_design()
        self.assertIn("prop_art", str(self.plan()["blockers"]))

    def test_external_handoff_is_checked_after_all_edits(self):
        path = self.root / "prompt.txt"
        args = SimpleNamespace(name=self.name, episode=None, local=True, require_images=False,
                               prompt_file=str(path))
        prompt = self.plan()["prompt"]
        path.write_bytes(prompt.replace("\n", "\r\n").encode("utf-8-sig"))
        self.assertTrue(preview(self.ws, args)["ok"])
        for bad in ("使用绿幕。"+prompt, prompt.replace("后盖", "屏幕"), prompt+"再加手模"):
            path.write_text(bad, encoding="utf-8")
            self.assertIn("提交文本", str(preview(self.ws, args)["errors"]))
        args.name, args.episode = None, 2
        with self.assertRaisesRegex(ValueError, "--name"):
            preview(self.ws, args)

    def test_review_needs_current_photo_and_specific_evidence(self):
        def inspect():
            return inspect_asset(self.ws, self.row, [self.row])

        self.row["file_path"] = "phone.png"
        path = self.root / "phone.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\nfront-back-side")
        evidence = dict(views="左屏中背右侧键", background="浅灰，无偏色", story="背面单摄能与三摄区分")
        review = dict(version=inspect()["version"], result="通过", note="实图核过")
        for missing in evidence:
            review["prop_review"] = {k: v for k, v in evidence.items() if k != missing}
            self.ws.save_json(REVIEWS, {self.name: review})
            self.assertEqual(inspect()["image"], "待核")
        review["prop_review"] = evidence
        self.ws.save_json(REVIEWS, {self.name: review})
        self.assertEqual(inspect()["image"], "通过")
        path.write_bytes(b"\x89PNG\r\n\x1a\nanother-photo")
        self.assertEqual(inspect()["image"], "待核")


if __name__ == "__main__":
    unittest.main()

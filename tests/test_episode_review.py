"""整集交付流程的离线测试。飞书只替换读写接口，生成只替换模型提交。"""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cli
from vomin import episode_review as review
from vomin.design_metadata import FIELD, build_metadata
from vomin.episode_review import DESIGN
from vomin.feishu.bitable import FeishuBitable
from vomin.workspace import Workspace


def metadata(design, cut_at=6.5):
    return build_metadata(1, design, [{"id": "ep01_p01", "cut_at": cut_at,
                                       "director_intent": "嘴硬到不安", "performance_focus": [],
                                       "continuity": [], "review_focus": []}])


def example():
    sample = Path(__file__).resolve().parents[1] / "skills/drama-director-design/references/segment-example.md"
    source = sample.read_text(encoding="utf-8")
    scene = re.search(r"^\x60{3}text\n(.+?)\n\x60{3}$", source, re.S | re.M)[1]
    design = re.search(r"\x60{4}text\n(.+?)\n\x60{4}", source, re.S)[1]
    script = ("剧名：测试剧\n\n第1集　我这儿不是民宿\n\n对应原小说章节：1\n\n"
              "原文区间：第1章「开头」→ 第1章「结尾」\n\n预估时长：约 60 秒｜1 场\n\n"
              + scene.replace("约 7 秒", "约 60 秒") + "\n\n（本集完）")
    return {"episode": 1, "script": script, DESIGN: design, FIELD: metadata(design)}


class EpisodeReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Workspace(tmp.name)
        self.row = example()
        self.home = review.folder(self.ws, 1)
        self.path = self.home / "review.json"
        self.log = StringIO()
        for ctx in (redirect_stdout(self.log), patch.object(cli, "resolve_workspace", return_value=self.ws)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def save(self, doc):
        self.path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def answers(self):
        result = review.inspect(self.ws, self.row, prepare=True)
        self.assertEqual(result["errors"], [])
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        evidence = {
            "s01": ("手越来越重", "一边劝自己别管一边挂心门外"),
            "p01": ("门在画左以外", "玄关在左侧，与末镜看向一致"),
            "p01.m01": ("连续四次敲击", "单一重复动作，两秒能读出加重"),
            "p01.m02": ("一线冷光", "让指腹与键帽的空隙交代手停"),
            "p01.m02.v01": ("心声在", "他在逼自己相信她走了，语速转急"),
            "p01.m03": ("鼻翼随呼吸轻动", "余量内保留呼吸，不再开新动作"),
            "p01.m03.v01": ("嘴唇闭着", "气势泄下去，眼神先于头部出卖心思"),
            "warning": ("手指悬空", "测试只用了整剧中的一个跨镜独白片段"),
            "story": ("视线偏向玄关", "喊着不在乎，眼睛却等门口动静"),
            "pace": ("尾音落下", "闭嘴后给视线半秒再切出去"),
        }
        for key, item in doc["items"].items():
            quote, note = evidence[key.split("-")[0]]
            item.update(quote=quote, note=note)
        self.save(doc)
        self.assertTrue(review.require(self.ws, self.row)["passed"])
        return doc

    def connect(self):
        base = FeishuBitable(app_token="mock")
        self.ws.config["feishu"] = {"tables": {"剧本表": "tbl"}}
        self.ws.feishu = base
        fields = {"集号": "01", "初版剧本": self.row["script"], "状态": "草稿"}
        base.list_records = Mock(return_value=[{"record_id": "a", "fields": fields}])
        base.update_record = Mock(side_effect=lambda table, record, update: fields.update(update))
        base.create_record = Mock()
        return base, fields

    def write(self, *rows):
        cli.cmd_write(SimpleNamespace(workspace=self.ws.root, table="剧本表", data=json.dumps(rows)))

    def test_prepare_readonly_and_resume_from_new_workspace(self):
        self.home.mkdir(parents=True)
        for filename, text in [("script.md", self.row["script"]), ("design.txt", self.row[DESIGN]),
                               ("design.metadata.json", json.dumps(self.row[FIELD]))]:
            (self.home / filename).write_text(text, encoding="utf-8")
        args = SimpleNamespace(workspace=self.ws.root, episode=1, script_only=False, target=15,
                               design=None, metadata=None, script=None, prepare=False, json=True)
        with self.assertRaises(SystemExit):
            cli.cmd_review(args)
        self.assertFalse(self.path.exists())
        result = json.loads(self.log.getvalue())
        self.assertEqual((result["shots"], result["lines"], result["windows"]), (3, 1, 2))
        self.assertEqual(len(result["pending"]), result["total"])
        args.prepare = True
        with self.assertRaises(SystemExit):
            cli.cmd_review(args)
        self.assertTrue(all(not i["note"] for i in json.loads(self.path.read_text())["items"].values()))
        self.answers()
        saved = self.path.read_bytes()
        fresh = Workspace(self.ws.root)
        self.assertTrue(review.require(fresh, review.draft(fresh, 1))["passed"])
        cli.cmd_review(args)
        self.assertEqual(saved, self.path.read_bytes())

    def test_failed_answers_and_duplicated_judgments_block(self):
        doc = self.answers()
        items = doc["items"]
        key = "p01.m03.v01"
        good = items[key].copy()
        for change in ({"quote": "连续四次敲击"}, {"quote": ""}, {"note": "已经复核通过"},
                       {"note": "嘴唇闭着，下巴仍朝着屏幕"}, {"note": items["s01"]["note"]},
                       {"version": "stale"}, {"passed": True}):
            with self.subTest(change=change):
                items[key] = {**good, **change}
                self.save(doc)
                self.assertIn(key, review.inspect(self.ws, self.row)["pending"])
        del items[key]
        doc["passed"] = True
        self.save(doc)
        with self.assertRaisesRegex(ValueError, key):
            review.require(self.ws, self.row)

    def test_script_only_keeps_design_work_but_cannot_grant_it(self):
        row = {"episode": 1, "script": self.row["script"]}
        result = review.inspect(self.ws, row, script_only=True, prepare=True)
        self.assertEqual(set(result["pending"]), {"s01"})
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        doc["items"]["s01"].update(quote="手越来越重", note="他用键声掩盖对门外的担心")
        self.save(doc)
        self.assertTrue(review.require(self.ws, row, script_only=True)["passed"])
        self.assertIn("p01.m02.v01", review.inspect(self.ws, self.row)["pending"])
        self.answers()
        review.inspect(self.ws, row, script_only=True, prepare=True)
        self.assertTrue(review.require(self.ws, self.row)["passed"])

    def test_script_without_novel_requires_origin_review_and_valid_cue(self):
        script = re.sub(r"对应原小说章节：.*?\n\n原文区间：[^\n]+\n\n", "", self.row["script"])
        row = {"episode": 1, "script": script}
        result = review.inspect(self.ws, row, script_only=True)
        self.assertEqual(result["errors"], [])
        self.assertIn("独立成品剧本", str(result["pending"]))
        with self.assertRaisesRegex(ValueError, "对应原小说章节"):
            review.require(self.ws, {**row, "source_chapters": "1"}, script_only=True)
        flat = script.replace("嘴硬地劝自己别管，先咬重", "语速慢，咬重")
        with self.assertRaisesRegex(ValueError, "只写读法"):
            review.require(self.ws, {**row, "script": flat}, script_only=True)

    def test_normalize_newlines_without_changing_content(self):
        self.answers()
        win = {**self.row, **{key: self.row[key].replace("\n", "\r\n") for key in ("script", DESIGN)}}
        self.assertTrue(review.require(self.ws, win)["passed"])
        with self.assertRaisesRegex(ValueError, "稿件已变"):
            review.require(self.ws, {**win, "script": win["script"].replace("测试剧", "另一部剧")})

    def test_corrupt_review_never_overwritten(self):
        self.home.mkdir(parents=True)
        for raw in ("{}", '{"items":{},"items":{}}', '{"episode":2,"version":1,"items":{}}', "null"):
            self.path.write_text(raw)
            with self.assertRaises(ValueError):
                review.inspect(self.ws, self.row, prepare=True)
            self.assertEqual(raw, self.path.read_text())

    def test_modified_shot_resets_affected_records_only(self):
        doc = self.answers()
        design = self.row[DESIGN].replace("中指按住一个键", "中指轻碰一个键")
        changed = {**self.row, DESIGN: design, FIELD: metadata(design)}
        result = review.inspect(self.ws, changed, prepare=True)
        self.assertEqual(set(result["pending"]), {"p01", "p01.m02", "p01.m02.v01", "story", "pace",
                                                  next(k for k in doc["items"] if k.startswith("warning-"))})
        saved = json.loads(self.path.read_text(encoding="utf-8"))["items"]
        self.assertEqual(doc["items"]["p01.m03"], saved["p01.m03"])
        self.assertEqual(saved["p01.m02.v01"]["note"], "")

    def test_metadata_recut_and_script_only_do_not_authorize_design(self):
        self.answers()
        changed = {**self.row, FIELD: metadata(self.row[DESIGN], 7)}
        result = review.inspect(self.ws, changed)
        self.assertTrue({"p01", "p01.m03", "pace"}.issubset(result["pending"]))
        self.assertTrue(review.require(self.ws, changed, script_only=True)["passed"])
        script = self.row["script"].replace("最后两下", "最后三下")
        self.assertIn("s01", review.inspect(self.ws, {**self.row, "script": script}, script_only=True)["pending"])
        review.validate_change(self.ws, {}, {"episode": 1, "script": self.row["script"]})
        with self.assertRaises(ValueError):
            review.validate_change(self.ws, self.row, {DESIGN: None})
        with self.assertRaises(ValueError):
            review.validate_change(self.ws, self.row, {FIELD: changed[FIELD]})
        with self.assertRaises(ValueError):
            review.require(self.ws, {**self.row, "episode": 1.5})

    def test_mismatched_performance_speaker_and_line_are_hard_errors(self):
        self.answers()
        saved = self.path.read_bytes()
        for phrase, replacement, message in [
                ("越说越没底气，紧接前句", "突然很有底气，紧接前句", "未保留剧本演法"),
                ("【陈诚】（嘴硬", "【母亲】（嘴硬", "说话人"),
                ("傻子也该走了。", "她也该走了。", "台词不符")]:
            with self.subTest(replacement=replacement):
                design = self.row[DESIGN].replace(phrase, replacement)
                changed = {**self.row, DESIGN: design, FIELD: metadata(design)}
                result = review.inspect(self.ws, changed, prepare=True)
                self.assertIn(message, str(result["errors"]))
                self.assertFalse(result["passed"])
                self.assertEqual(saved, self.path.read_bytes())

    def test_write_checks_actual_merged_row_and_only_sends_two_fields(self):
        base, fields = self.connect()
        base.list_records.return_value.append({"record_id": "b", "fields": {"集号": "2", "初版剧本": "另一集"}})
        patch_data = {k: self.row[k] for k in ("episode", DESIGN, FIELD)}
        with self.assertRaisesRegex(SystemExit, "待核"):
            self.write(patch_data)
        self.answers()
        fields["初版剧本"] = self.row["script"].replace("最后两下", "最后三下")
        with self.assertRaisesRegex(SystemExit, "稿件已变"):
            self.write(patch_data)
        base.update_record.assert_not_called()
        fields["初版剧本"] = self.row["script"]
        self.write(patch_data)
        base.update_record.assert_called_once()
        self.assertEqual(base.update_record.call_args.args[:2], ("tbl", "a"))
        self.assertEqual(set(base.update_record.call_args.args[2]), {DESIGN, FIELD})
        self.assertEqual(self.ws.load_segments()[0]["cut_at"], 6.5)
        self.assertEqual(fields["初版剧本"], self.row["script"])
        self.assertEqual(fields["状态"], "草稿")
        base.update_record.reset_mock()
        self.write({"episode": 1, DESIGN: self.row[DESIGN]})
        base.update_record.assert_called_once_with("tbl", "a", {DESIGN: self.row[DESIGN]})
        self.assertNotIn("quote", fields[FIELD])

    def test_readback_rejects_concurrent_edit_of_retained_script(self):
        self.answers()
        base, fields = self.connect()

        def changed_while_writing(table, record, update):
            fields.update(update)
            fields["初版剧本"] = self.row["script"].replace("最后两下", "最后三下")

        base.update_record.side_effect = changed_while_writing
        with self.assertRaisesRegex(SystemExit, "初版剧本回读不符"):
            self.write({k: self.row[k] for k in ("episode", DESIGN, FIELD)})
        base.update_record.assert_called_once()

    def test_bulk_reads_actual_online_fields_after_submission(self):
        self.answers()
        self.ws.save_episodes([self.row])
        base, _ = self.connect()
        base.push_assets_lib = Mock()
        base.push_settings = Mock()
        base.pull_episodes = Mock(return_value=[{**self.row, DESIGN: "被改动"}])
        with self.assertRaisesRegex(SystemExit, "分镜设计稿回读不符"):
            cli.cmd_push(SimpleNamespace(workspace=self.ws.root))
        base.update_record.assert_called_once()
        base.pull_episodes.assert_called_once()

    def test_batch_and_bulk_validate_before_first_write(self):
        self.ws.save_episodes([self.row])
        before = self.ws.load_json("episodes.json")
        batch = [{"episode": 2, "title": "创作中"}, self.row]
        with self.assertRaisesRegex(SystemExit, "待核"):
            self.write(*batch)
        self.assertEqual(before, self.ws.load_json("episodes.json"))
        base, _ = self.connect()
        with self.assertRaisesRegex(ValueError, "待核"):
            base.push_episodes(self.ws, batch)
        base.push_assets_lib = Mock()
        base.push_settings = Mock()
        with self.assertRaisesRegex(SystemExit, "未提交任何表"):
            cli.cmd_push(SimpleNamespace(workspace=self.ws.root))
        for action in (base.create_record, base.update_record, base.push_assets_lib, base.push_settings):
            action.assert_not_called()

    def test_preflight_single_batch_and_tts_do_not_skip_a_voice_window(self):
        doc = self.answers()
        del doc["items"]["p01.m03.v01"]
        self.save(doc)
        self.ws.save_episodes([self.row])
        args = SimpleNamespace(workspace=self.ws.root, episode=1, shot="ep01_p01")
        with patch.object(cli, "_preflight_shots", side_effect=lambda *_: []), \
                patch.object(cli, "_generate_shot") as submit:
            with self.assertRaises(SystemExit):
                cli.cmd_preflight(args)
            self.assertIn("p01.m03.v01", self.log.getvalue())
            for target in (None, "分镜段:ep01_p01"):
                for tts in (True, False):
                    args = SimpleNamespace(workspace=self.ws.root, target=target,
                                           episode=None if target else 1, tts_only=tts)
                    with self.assertRaisesRegex(SystemExit, "p01.m03.v01"):
                        cli.cmd_generate(args)
            submit.assert_not_called()
            self.answers()
            cli.cmd_generate(args)
            submit.assert_called_once()

    def test_queue_rechecks_before_submission(self):
        self.answers()

        def change_queued_script(*args):
            self.ws.save_episodes([{**self.row, "script": self.row["script"].replace("耳机", "耳麦")}])
            return []
        with patch.object(cli, "_preflight_shots", side_effect=change_queued_script), \
                patch.object(cli, "_generate_shot") as submit:
            for target in (None, "分镜段:ep01_p01"):
                self.ws.save_episodes([self.row])
                args = SimpleNamespace(workspace=self.ws.root, target=target,
                                       episode=None if target else 1, tts_only=False)
                with self.assertRaisesRegex(SystemExit, "稿件已变"):
                    cli.cmd_generate(args)
            submit.assert_not_called()

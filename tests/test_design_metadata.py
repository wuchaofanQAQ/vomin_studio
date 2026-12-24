"""文本与制作数据分离。所有网络和模型入口使用离线替身。"""
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.design_metadata import (FIELD, bind_metadata, build_metadata, load_draft, model_text,
                                   require_valid)
from vomin.feishu.bitable import FeishuBitable
from vomin.segments import split_design
from vomin.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/drama-director-design/scripts"


def text(i):
    return f"""【第{i:02}段｜[0s-7s]｜雨夜】
【镜头01｜[0s-5s]｜推窗】
他推开窗。
【镜头02｜[5s-7s]｜听风】
[6s] 手悬在空中，风声持续。"""


def note(i):
    return {"id": f"ep01_p{i:02}", "cut_at": 6.5, "director_intent": "测试用幕后笔记",
            "performance_focus": ["试探"], "continuity": ["右手持伞"], "review_focus": ["检查遮挡"]}


class MetadataTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = Workspace(tmp.name)
        self.ws.config["tts"] = {"enabled": False}
        self.doc = build_metadata(1, text(1), [note(1)])
        self.base = FeishuBitable(app_token="mock")
        self.ws.config['feishu'] = {"tables": {"剧本表": "tbl"}}
        self.base._headers = Mock(return_value={})
        self.base.discover_tables = Mock(return_value={"剧本表": "tbl"})
        logs = redirect_stdout(io.StringIO())
        logs.__enter__()
        self.addCleanup(logs.__exit__, None, None, None)

    def test_narrow_schema_dry_run_create_readback_and_idempotence(self):
        self.assertIn({"field_name": FIELD, "type": 1}, self.base.TABLE_SCHEMA["剧本表"]["fields"])
        with patch("vomin.feishu.bitable.requests.get") as get, patch("vomin.feishu.bitable.requests.post") as post:
            post.return_value.json.return_value = {"code": 0}
            blank = {"code": 0, "data": {"items": []}}
            found = {"code": 0, "data": {"items": [{"field_name": FIELD, "type": 1}]}}
            get.return_value.json.side_effect = [blank, blank, found, found,
                                                  {"code": 0, "data": {"items": [{"field_name": FIELD, "type": 3}]}}]
            self.base.ensure_design_metadata(self.ws, dry_run=True)
            post.assert_not_called()
            self.base.ensure_design_metadata(self.ws, dry_run=False)
            self.base.ensure_design_metadata(self.ws, dry_run=False)
            with self.assertRaises(ValueError):
                self.base.ensure_design_metadata(self.ws, dry_run=False)
            post.assert_called_once()
            self.assertEqual(post.call_args.kwargs["json"], {"field_name": FIELD, "type": 1})
            self.assertEqual(get.call_count, 5)

    def test_metadata_alone_cannot_authorize_incomplete_design(self):
        record = {"record_id": "r", "fields": {"集号": 1, "初版剧本": "保留", "状态": "草稿"}}
        self.base.list_records = Mock(return_value=[record])
        self.base.update_record = Mock(side_effect=lambda _, __, patch: record["fields"].update(patch))
        self.ws.feishu = self.base
        data = [{"episode": 1, "分镜设计稿": text(1), FIELD: self.doc}]
        args = SimpleNamespace(workspace=self.ws.root, table="剧本表", data=json.dumps(data))
        with patch.object(cli, "resolve_workspace", return_value=self.ws):
            with self.assertRaises(SystemExit):
                cli.cmd_write(args)
            self.base.update_record.assert_not_called()
        record["fields"].update({"分镜设计稿": text(1), FIELD: json.dumps(self.doc)})
        self.assertEqual(self.ws.load_segments()[0]["cut_at"], 6.5)
        self.assertEqual(record["fields"]["初版剧本"], "保留")
        with self.assertRaisesRegex(ValueError, "指纹"):
            self.base.push_episodes(self.ws, [{"episode": 1, "分镜设计稿": text(1)+"新动作"}])
        self.base.update_record.assert_not_called()

    def test_first_formal_design_requires_metadata_before_write(self):
        self.base.list_records = Mock(return_value=[{"record_id": "r", "fields": {"集号": 1}}])
        self.base.update_record = Mock()
        data = [{"episode": 1, "分镜设计稿": text(1)+"\n【本段终态】风吹动窗帘。"}]
        with self.assertRaisesRegex(ValueError, "缺少配套数据"):
            self.base.push_episodes(self.ws, data)
        self.base.update_record.assert_not_called()

    def test_stale_segment_and_neighbors_only(self):
        raw = "\n\n".join(text(i) for i in range(1, 6))
        doc = build_metadata(1, raw, [note(i) for i in range(1, 6)])
        require_valid(split_design(1, raw.replace("\n", "\r\n")), doc)
        new = raw.replace(text(3), text(3).replace("推开窗", "关上窗"))
        self.ws.save_episodes([{"episode":1,"分镜设计稿":new,FIELD:json.dumps(doc)}])
        shots = self.ws.load_segments(1)
        self.assertEqual([s.get('cut_at') for s in shots], [6.5, None, None, None, 6.5])
        self.assertIn("指纹", str(shots[2]["metadata_issues"]))
        self.assertIn("接镜", str(cli._preflight_shots(self.ws, cli._segments(self.ws,shot_id="ep01_p02"))))
        self.assertFalse(cli._preflight_shots(self.ws, [shots[0]]))

    def test_invalid_doc_never_lends_a_cut(self):
        row = self.doc["segments"][0]
        for invalid in ["{", "null", '{"version":"1","version":"1"}', {**self.doc,"episode":2},
                        {**self.doc,"version":"99"}, {**self.doc,"segments":[row,row]},
                        {**self.doc,"design_hash":"stale"}, {**self.doc,"segments":[]}]:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    require_valid(split_design(1,text(1)), invalid)
        for value in (None, 0, True, 5, 6.3, 7.5, "6", float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "cut_at"):
                build_metadata(1,text(1),[{**note(1),"cut_at":value}])
        build_metadata(1,text(1),[{**note(1),"cut_at":7}])
        spoken = text(1)+'\n[5s-7s]，画外音，【甲】（低声）：「走吧。」'
        with self.assertRaisesRegex(ValueError,"发声到"):
            build_metadata(1,spoken,[note(1)])

    def test_legacy_prompt_can_migrate_but_never_sends_control_text(self):
        raw = text(1)+"[6.5s-7s] 留作剪辑余量，风声延续。"
        clean = cli._model_prompt(raw)
        self.assertIn("风声延续", clean)
        self.assertNotIn("剪辑余量", clean)
        with self.assertRaisesRegex(ValueError, "剪辑余量"):
            build_metadata(1,raw,[note(1)])
        self.assertEqual(model_text("屏幕写「剪辑余量」"), "屏幕写「剪辑余量」")
        for line in ("【导演意图】", '{"cut_at":6.5}', "建议切出 6 秒", "cut_at=6.5", "验收重点：遮挡"):
            with self.assertRaises(ValueError):
                cli._model_prompt(text(1), line)

    def test_cli_local_pair_and_timeline(self):
        design = self.root/"design.txt"
        design.write_text(text(1),encoding="utf-8")
        notes = self.root/"notes.json"
        notes.write_text(json.dumps([note(1)]),encoding="utf-8")
        subprocess.run([sys.executable,"-B",str(SCRIPTS/"build_metadata.py"),str(design),
                        "--episode","1","--notes",str(notes)],check=True,capture_output=True)
        self.assertEqual(load_draft(1,design)[0]["cut_at"],6.5)
        with self.assertRaises(OSError):
            load_draft(1,design,self.root/"missing.json")
        doc = self.root/"design.metadata.json"
        self.assertEqual(json.loads(doc.read_text(encoding="utf-8")),self.doc)
        result = subprocess.run([sys.executable,"-B",str(SCRIPTS/"review_timing.py"),str(design),
                                 "--cut-total","6.5","--timeline"],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("成片 5–6.5s", result.stdout)

    def test_preview_and_actual_submission_use_no_management_fields(self):
        self.ws.save_episodes([{"episode":1,"分镜设计稿":text(1),FIELD:json.dumps(self.doc)}])
        shots = self.ws.load_segments()
        self.assertNotIn("测试用幕后笔记", str(shots))
        args = SimpleNamespace(workspace=self.ws.root,episode=1,shot=None,design=None)
        with patch.object(cli,"resolve_workspace",return_value=self.ws), redirect_stdout(io.StringIO()) as log:
            cli.cmd_expand(args)
        self.assertIn("最终提示词: "+text(1),log.getvalue())
        self.assertNotIn("测试用幕后笔记",log.getvalue())
        video = Mock()
        submit = video.VideoClient.return_value.create_and_download
        submit.return_value = {"id":"test"}
        with patch.dict(sys.modules, {"vomin.ark.client":Mock(),"vomin.ark.video":video,"vomin.tts.doubao":Mock()}):
            cli._generate_shot(self.ws,shots[0],video_cfg={"model":"test","max_seconds":15})
            stale = copy.deepcopy(shots)
            bind_metadata(stale, "{")
            with self.assertRaises(SystemExit):
                cli._generate_shot(self.ws,stale[0],video_cfg={"model":"test","max_seconds":15})
        submit.assert_called_once()
        self.assertEqual(submit.call_args.kwargs["content"][0]["text"],text(1))
        self.assertEqual(submit.call_args.kwargs["duration"],7)
        changed = copy.deepcopy(self.doc)
        changed["segments"][0]["director_intent"] = "改变说明"
        self.ws.save_episodes([{"episode":1,"分镜设计稿":text(1),FIELD:json.dumps(changed)}])
        self.assertEqual(self.ws.load_segments()[0]["task_id"],"test")

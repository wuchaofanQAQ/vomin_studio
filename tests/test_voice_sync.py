"""只用内存表核对飞书音色库的文字同步。"""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.feishu.bitable import FeishuBitable
from vomin.timbre import VoiceLibrary
from vomin.workspace import Workspace


class VoiceSyncTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ws = Workspace(folder.name)
        self.ws.config["feishu"] = {"tables": {"音色库": "voice_table"}}
        self.ws.feishu = self.base = FeishuBitable(app_token="mock")
        self.records = []
        self.base.list_records = Mock(return_value=self.records)
        self.base.create_record = Mock(side_effect=lambda t, f: self.records.append(
            {"fields": f, "record_id": str(len(self.records))}))
        self.base.update_record = Mock(side_effect=AssertionError("不应改写已有记录"))
        self.data = {"甲": {"voice": "青年男声。", "habit": "短句。", "design_prompt": "平静，近讲，清亮。"},
                     "乙": {"voice_id": "b2", "voice": "青年女声。", "habit": "轻收。", "design_prompt": "自然柔和。"}}
        logs = redirect_stdout(io.StringIO())
        logs.__enter__()
        self.addCleanup(logs.__exit__, None, None, None)

    def test_write_readback_and_repeat_preserve_samples(self):
        self.ws.save_json("voice_profiles.json", self.data)
        args = SimpleNamespace(workspace=self.ws.root, table="音色库",
                               data="@" + self.ws.abs("voice_profiles.json"))
        with patch.object(cli, "resolve_workspace", return_value=self.ws):
            cli.cmd_write(args)
        self.assertEqual(self.records[0]["fields"], dict(音色ID="甲", 角色名="甲", 音色描述="平静，近讲，清亮。",
                                                        备注="声音底色：青年男声。\n说话习惯：短句。"))
        self.assertEqual(self.records[1]["fields"]["音色ID"], "b2")
        self.assertIsNone(VoiceLibrary.local(self.ws.root).preferred("甲", {}))
        self.records[0]["fields"].update(文件路径="ref/a.wav", 来源="手动上传")
        self.base.sync_voice_profiles(self.ws, self.data)
        self.assertEqual(self.base.create_record.call_count, 2)
        self.assertEqual(self.ws.load_json("voices.json")[0]["file_path"], "ref/a.wav")

    def test_conflict_aborts_before_any_creation(self):
        self.records.append(dict(record_id="1", fields={"音色ID": "b2", "角色名": "乙", "备注": "手改"}))
        with self.assertRaisesRegex(ValueError, "已有不同内容"):
            self.base.sync_voice_profiles(self.ws, self.data)
        self.base.create_record.assert_not_called()

    def test_checks_remote_not_just_cache(self):
        self.base.create_record.side_effect = None
        with self.assertRaisesRegex(ValueError, "回读不一致"):
            self.base.sync_voice_profiles(self.ws, self.data)

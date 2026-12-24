"""临时项目，模拟 Sound 返回、解码器和飞书，任何测试都不合成声音。"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

import cli
from vomin import voice_samples as sample
from vomin.feishu.bitable import FeishuBitable
from vomin.segments import split_design
from vomin.timbre import VoiceLibrary, audio_problems
from vomin.voice import PROFILES, check_voices
from vomin.workspace import Workspace


class VoiceSamplesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ws = Workspace(temp.name)
        self.ws.config.update(feishu={"tables": {"音色库": "voices"}}, tts={"enabled": False})
        self.profile = {"voice": "清亮，短句。", "habit": "语速略快。", "design_prompt": "少年男声，中音区，清亮。"}
        self.ws.save_json(PROFILES, {"甲": self.profile})
        self.fields = {"音色ID": "A01", "角色名": "甲", "音色描述": self.profile["design_prompt"],
                       "备注": "保留", "来源": "", "文件路径": ""}
        self.record = {"record_id": "recordA", "fields": self.fields}
        self.base = self.ws.feishu = FeishuBitable(app_token="demo")
        self.base.list_records = Mock(return_value=[self.record])
        self.base.update_record = Mock(side_effect=lambda t, r, values: self.fields.update(values))
        self.base.pull_assets_lib = Mock(return_value=[{"name": "甲", "kind": "角色", "file_path": "a.png"}])
        self.base.pull_settings = Mock(return_value=[])
        self.base.get_config_value = Mock(return_value="seedance-2.0-fast")
        (self.root / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nplaceholder")
        self.wav = self.root / "in.wav"
        self.wav.write_bytes(b"RIFFmockWAVEplaceholder-only")
        self.wav.with_suffix(".dat").write_bytes(b"private-test-placeholder")
        for target, value in [
            ("vomin.voice_samples._inspect_wav", {"seconds": 10.0, "sample_rate": 24000, "channels": 1}),
            ("vomin.timbre.sample_duration", 10.0),
            ("cli.resolve_workspace", self.ws),
        ]:
            mock = patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        for manager in (redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            manager.__enter__()
            self.addCleanup(manager.__exit__, None, None, None)

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out, patch.object(sys, "argv", ["cli", "voice", self.ws.root, *args]):
            cli.main()
        return json.loads(out.getvalue())

    def candidate(self):
        plan = self.command("prepare", "--role", "甲")
        take = plan["take"]
        payload = self.command("request", "--take", take, "--sound-voice-id", "private-test-id")
        self.assertEqual(payload["voice_id"], "private-test-id")
        self.assertNotIn(self.profile["design_prompt"], str(payload))
        self.assertEqual(plan["create_voice"]["description"], self.fields["音色描述"])
        self.assertNotEqual(payload["transcript"][0]["text"], plan["create_voice"]["script_hint"])
        self.command("receive", "--take", take, "--wav", str(self.wav))
        return take

    def accept(self):
        take = self.candidate()
        page = self.command("listen", "--take", take)
        fingerprint = page["samples"][0]["fingerprint"]
        self.command("review", "--take", take, "--fingerprint", fingerprint, "--accept")
        return take

    def test_full_cli_accept_publish_bind_and_mock_video(self):
        plan = self.command("prepare", "--role", "甲", "--dry-run")
        self.assertNotIn("take", plan)
        self.assertFalse(self.command("status"))
        take = self.accept()
        self.assertEqual(self.command("status")[0]["status"], "已选定")
        preview = self.command("publish", "--take", take)
        self.base.update_record.assert_not_called()
        self.assertFalse((self.root / preview["文件路径"]).exists())
        before = dict(self.fields)
        for _ in range(2):
            result = self.command("publish", "--take", take, "--confirm")
            self.assertEqual(result["status"], "已回填并回读一致")
        self.base.update_record.assert_called_once_with("voices", "recordA", {"文件路径": preview["文件路径"], "来源": "TTS合成"})
        self.assertEqual(self.fields, {**before, "文件路径": preview["文件路径"], "来源": "TTS合成"})
        target = self.root / preview["文件路径"]
        self.assertEqual(target.read_bytes(), self.wav.read_bytes())
        self.assertFalse(target.with_suffix(".dat").exists())
        self.assertTrue((self.root / ".voice-auditions" / take / "sample.dat").exists())
        source = self.root / "old.txt"
        draft = self.root / "new.txt"
        original = """【第01段｜[0s-7s]｜问话】
【本段资产锁定】
角色：
【甲】  {资产库：甲}
声音设定：【甲】清亮，短句。
【本段现场生成】
无
【本段整体基准】
16:9。
【本段初始空间】
【甲】在窗边。
【镜头01｜[0s-7s]｜问话】
【甲】抬眼。
[1s-3s]，【甲】（低声问）：「走吗？」
【本段终态】【甲】看向门外。"""
        source.write_text(original, encoding="utf-8")
        self.command("bind", "--design", str(source), "--output", str(draft))
        self.assertEqual(source.read_text(encoding="utf-8"), original)
        text = draft.read_text(encoding="utf-8")
        self.assertIn("【甲】外貌设定：{资产库：甲}，声音设定：{音色库：A01}", text)
        shot = split_design(1, text)[0]
        self.assertFalse(check_voices([shot], {"甲": self.profile}, VoiceLibrary.local(self.root))[0])
        self.assertFalse(cli._preflight_shots(self.ws, [shot]))
        video = Mock()
        submit = video.VideoClient.return_value.create_and_download
        submit.return_value = {"id": "test"}
        with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.video": video,
                                     "vomin.tts.doubao": Mock()}):
            cli._generate_shot(self.ws, shot)
        self.assertEqual(submit.call_args.kwargs["content"][-1]["role"], "reference_audio")
        self.base.pull_episodes = Mock(return_value=[{"episode": 1, "分镜设计稿": text}])
        self.assertEqual(self.ws.load_segments()[0]["status"], "待审核")
        self.fields["文件路径"] = "in.wav"
        self.ws.invalidate_cache("voices")
        self.wav.write_bytes(self.wav.read_bytes() + b"new version")
        self.assertEqual(self.ws.load_segments()[0]["status"], "待复核")
        self.fields["文件路径"] = preview["文件路径"]
        self.ws.invalidate_cache("voices")
        target.write_bytes(self.wav.read_bytes() + b"changed")
        self.assertIn("正式样音内容", str(cli._preflight_shots(self.ws, [shot])))

    def test_listen_reject_and_no_early_publication(self):
        a, b = self.candidate(), self.candidate()
        with self.assertRaises(ValueError):
            sample.review(self.ws, a, "unknown", True)
        page = sample.listen(self.ws, [a, b])
        markup = Path(page["page"]).read_text(encoding="utf-8")
        self.assertEqual(markup.count("<audio controls"), 2)
        self.assertNotIn("private-test-id", markup)
        self.assertNotIn(".dat", markup)
        with self.assertRaisesRegex(ValueError, "校验码"):
            sample.review(self.ws, a, "incorrect", True)
        sample.review(self.ws, a, page["samples"][0]["fingerprint"], False)
        for take in (a, b):
            with self.assertRaises(ValueError):
                sample.publish(self.ws, take, True)
        self.base.update_record.assert_not_called()
        row = dict(name="A01", character="甲", file_path=f".voice-auditions/{b}/sample.wav")
        with self.assertRaisesRegex(ValueError, "试听候选"):
            VoiceLibrary(self.root, [row]).resolve("A01", "甲")

    def test_edited_sample_and_replaced_row_cannot_publish(self):
        take = self.accept()
        self.fields["文件路径"] = "changed.wav"
        with self.assertRaisesRegex(ValueError, "已变化"):
            sample.publish(self.ws, take, True)
        self.fields["文件路径"] = ""
        (self.root / ".voice-auditions" / take / "sample.wav").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "已变"):
            sample.publish(self.ws, take, True)
        self.base.update_record.assert_not_called()

    def test_lost_ack_recovered_without_second_write(self):
        take = self.accept()
        def changed_but_no_ack(table, record_id, fields):
            self.fields.update(fields)
            raise RuntimeError("lost response")
        self.base.update_record.side_effect = changed_but_no_ack
        with self.assertRaisesRegex(RuntimeError, "lost response"):
            sample.publish(self.ws, take, True)
        self.assertIn("已回填", sample.publish(self.ws, take, True)["status"])
        self.base.update_record.assert_called_once()

    def test_stale_readback_never_reports_success(self):
        take = self.accept()
        self.base.update_record.side_effect = None
        with self.assertRaisesRegex(ValueError, "回读不一致"):
            sample.publish(self.ws, take, True)
        self.assertEqual(sample.status(self.ws)[0]["status"], "已选定")

    def test_duration_fast_and_standard(self):
        paths = [self.wav, self.wav]
        self.assertIn("超过 15 秒", str(audio_problems(paths, "seedance-2.0-fast", True)))
        self.assertFalse(audio_problems(paths, "seedance-2.5", False))
        self.assertIn("至少需要", str(audio_problems([self.wav], "seedance-2.0-fast", False)))
        with self.assertRaisesRegex(ValueError, "短版"):
            sample.prepare(self.ws, "甲", seconds=7)
        self.assertEqual(sample.prepare(self.ws, "甲", seconds=7, text="你在等谁？")["extend_audio"]["seconds"], 7)

    def test_shorter_take_reuses_cast_id_but_requires_own_approval(self):
        selected = self.accept()
        take = self.command("prepare", "--role", "甲", "--text", "等一等，你拿的什么？", "--seconds", "7")["take"]
        payload = self.command("request", "--take", take, "--reuse-take", selected)
        self.assertEqual(payload["voice_id"], "private-test-id")
        self.assertEqual(payload["seconds"], 7)
        with self.assertRaises(ValueError):
            sample.publish(self.ws, take, True)
        self.base.update_record.assert_not_called()

    def test_doubao_selection_publishes_prompt_and_sample_together(self):
        from vomin.video_prompt import format_segment
        self.fields["备注"] = "声音底色：清亮，短句。\n说话习惯：语速略快。\n手写备注"
        take = self.command("import-doubao", "--role", "甲", "--wav", str(self.wav),
                            "--text", "等一等。", "--voice", "低而微哑。", "--design-prompt", "松弛的微哑嗓。")["take"]
        page = self.command("listen", "--take", take)
        sample.review(self.ws, take, page["samples"][0]["fingerprint"], True)
        plan = sample.publish(self.ws, take)
        self.assertEqual(plan["音色描述"], "松弛的微哑嗓。")
        self.assertEqual(self.ws.load_json(PROFILES)["甲"], self.profile)
        self.base.update_record.assert_not_called()
        self.base.update_record.side_effect = None
        with self.assertRaisesRegex(ValueError, "回读不一致"):
            sample.publish(self.ws, take, True)
        self.assertEqual(self.ws.load_json(PROFILES)["甲"], self.profile)
        # 服务端已处理，回执迟到。恢复时只更新本地，不再写同一行。
        self.fields.update(self.base.update_record.call_args.args[2])
        sample.publish(self.ws, take, True)
        self.base.update_record.assert_called_once()
        self.assertEqual(self.fields["备注"], "声音底色：低而微哑。\n说话习惯：语速略快。\n手写备注")
        profiles = self.ws.load_json(PROFILES)
        self.assertEqual(profiles["甲"]["design_prompt"], self.fields["音色描述"])
        self.assertEqual(profiles["甲"]["voice"], "低而微哑。")
        self.assertEqual(profiles["甲"]["habit"], self.profile["habit"])
        old = """【本段资产锁定】
角色：
【甲】  {资产库：甲}
声音设定：【甲】清亮，短句。
【本段现场生成】
无
【镜头01｜[0s-7s]｜问话】
[1s-3s]，【甲】（低声问）：「走吗？」
【本段终态】【甲】看向门外。"""
        self.assertIn("声音设定：{音色库：A01}", format_segment(old, profiles, VoiceLibrary.local(self.root)))
        with self.assertRaisesRegex(ValueError, "不一致"):
            format_segment(old.replace("清亮，短句。", "自行修改。"), profiles)


class AudioInspection(unittest.TestCase):
    def test_non_audio_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "invalid.wav"
            path.write_bytes(b"not an audio file")
            with self.assertRaisesRegex(ValueError, "PCM WAV"):
                sample._inspect_wav(path)

    def test_no_audio_rendered_and_truncation_detected(self):
        with tempfile.TemporaryDirectory() as temp, patch("wave.open") as decoder:
            path = Path(temp) / "stub.wav"
            path.touch()
            reader = decoder.return_value.__enter__.return_value
            reader.getnframes.return_value = 20000
            reader.getframerate.return_value = 8000
            reader.getsampwidth.return_value = 2
            reader.getnchannels.return_value = 1
            reader.readframes.return_value = b"short"
            with self.assertRaisesRegex(ValueError, "截断"):
                sample._inspect_wav(path)

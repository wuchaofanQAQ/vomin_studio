"""音色绑定仅使用占位文件头和模拟提交，不合成音频或视频。"""
import io
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.segments import split_design
from vomin.timbre import VoiceLibrary
from vomin.video_prompt import format_segment, prompt_problems
from vomin.voice import PROFILES as PROFILE_FILE, check_voices
from vomin.workspace import Workspace

SKILLS = Path(cli.__file__).parent / "skills"
OLD = """【第01段｜[0s-7s]｜停笔】
【本段资产锁定】
角色：
图1 =【乙】  {资产库：乙}
图2 =【甲】  {资产库：甲}（穿白衣）。
声音设定：【甲】清亮，短句。
【本段现场生成】
无
【本段整体基准】
16:9，24fps。
【本段初始空间】
【乙】坐在【甲】对面。
【镜头01｜[0s-7s]｜停笔】
【甲】抬眼。
[1s-3s]，【甲】（轻声问）：「走吗？」
【本段终态】【甲】看向【乙】。"""
PROFILES = {"甲": {"voice": "清亮，短句。", "habit": "嘴硬。", "design_prompt": "青年男声，中音偏亮，收字快。"},
            "乙": {"voice": "偏低。", "habit": "起音慢。", "design_prompt": "中年女声，低而柔和。"}}
ROW = {"character": "甲", "name": "a_v2", "file_path": r"ref\voice.mp3"}


class TimbreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        # 占位文件只有容器头。实际解码与总时长限制由样音流程测试独立覆盖。
        duration = patch("vomin.timbre.sample_duration", return_value=5.0)
        duration.start()
        self.addCleanup(duration.stop)
        self.ws = Workspace(folder.name)
        self.ws.config["tts"] = {"enabled": False}
        self.ws.save_json(PROFILE_FILE, PROFILES)
        self.ws.save_json("voices.json", [ROW])
        self.library = VoiceLibrary.local(self.root)
        (self.root / "ref").mkdir()
        self.sample = self.root / "ref/voice.mp3"
        self.sample.write_bytes(b"ID3-placeholder-only")
        for name in PROFILES:
            (self.root / (name + ".png")).write_bytes(b"\x89PNG\r\n\x1a\n" + name.encode())
        self.ws.save_json("assets_lib.json", [dict(kind="角色", name=n, file_path=n+".png") for n in PROFILES])

    def test_named_id_and_text_fallback(self):
        draft = format_segment(OLD, PROFILES, self.library)
        self.assertIn("【甲】外貌设定：{资产库：甲}（穿白衣），声音设定：{音色库：a_v2}", draft)
        self.assertIn("【乙】外貌设定：{资产库：乙}\n", draft)
        self.assertNotIn("声音设定：【", draft)
        self.assertEqual(draft, format_segment(draft, PROFILES, self.library))
        self.assertFalse(check_voices(split_design(1, draft), PROFILES, self.library)[0])
        self.assertFalse(cli._preflight_shots(self.ws, split_design(1, draft)))
        self.sample.unlink()
        self.assertIn("文件", str(cli._preflight_shots(self.ws, split_design(1, draft))))
        fallback = format_segment(OLD.replace("声音设定：【甲】清亮，短句。", ""), PROFILES, self.library)
        self.assertIn("（穿白衣），声音设定：清亮，短句。", fallback)
        self.assertNotIn("{音色库", fallback)
        self.assertFalse(cli._preflight_shots(self.ws, split_design(1, fallback)))

    def test_mixed_speakers_and_offscreen_only(self):
        text = OLD.replace("【本段终态】", "[4s-6s]，画外音，【丙】（门后，咬字短）：「等等。」\n【本段终态】")
        profiles = dict(PROFILES, 丙=dict(voice="女声，清亮。", habit="平稳。"))
        draft = format_segment(text, profiles, self.library)
        self.assertIn("【丙】声音设定：女声，清亮。", draft)
        self.assertNotIn("{资产库：丙}", draft)
        self.assertEqual(draft, format_segment(draft, profiles, self.library))
        self.assertFalse(check_voices(split_design(1, draft), profiles, self.library)[0])
        for change, expected in [
            (draft.replace("，画外音，", "，"), "画内对白缺外貌"),
            (draft.replace("{资产库：乙}", "{资产库：乙}，声音设定：偏低。"), "没有台词"),
            (draft.replace("，声音设定：{音色库：a_v2}", ""), "缺少本段声音"),
            (draft.replace("女声，清亮。", "女声。"), "与档案不一致"),
            (draft.replace("a_v2", "甲"), "不存在"),
        ]:
            self.assertIn(expected, str(check_voices(split_design(1, change), profiles, self.library)[0]))
        self.assertTrue(prompt_problems(draft.replace("【丙】声音设定：", "声音设定：【丙】")))
        self.assertTrue(prompt_problems(draft.replace("女声，清亮。", "{资产库：丙}")))

    def test_mismatched_ambiguous_and_broken_audio(self):
        for change in (dict(character="乙"), dict(file_path="甲.png"), dict(file_path="../voice.mp3"),
                       dict(file_path=""), dict(file_path=r"D:\refs\voice.mp3")):
            broken = VoiceLibrary(self.root, [dict(ROW, **change)])
            self.assertIsNone(broken.preferred("甲", {}))
            with self.assertRaises(ValueError):
                broken.resolve("a_v2", "甲")
        duplicate = VoiceLibrary(self.root, [ROW, ROW])
        with self.assertRaisesRegex(ValueError, "重复"):
            duplicate.resolve("a_v2", "甲")
        multiple = VoiceLibrary(self.root, [ROW, dict(ROW, name="a_v1")])
        self.assertIsNone(multiple.preferred("甲", {}))
        self.assertEqual(multiple.preferred("甲", {"voice_id": "a_v1"}), "{音色库：a_v1}")
        self.assertIn("声音设定：清亮，短句。", format_segment(OLD, PROFILES, multiple))
        self.sample.write_bytes(b"not a valid audio file")
        self.assertIsNone(self.library.preferred("甲", {}))

    def test_live_lookup_does_not_use_stale_file(self):
        self.ws.feishu = Mock()
        self.ws.feishu.pull_voices.side_effect = ValueError("offline")
        with self.assertRaisesRegex(ValueError, "不能用旧缓存"):
            self.ws.load_voices()
        self.assertIn("音色库读取失败", str(self.ws.validate_asset_refs("【甲】声音设定：{音色库：a_v2}")))

    def test_manual_canvas_export_without_sample_or_live_cache(self):
        formatter = runpy.run_path(str(SKILLS/"drama-director-design/scripts/format_segments.py"))["format_design"]
        source = formatter(OLD, self.root)
        self.sample.unlink()
        with self.assertRaisesRegex(ValueError, "文件"):
            formatter(source, self.root)
        text = formatter(source, self.root, text_voices=True)
        self.assertNotIn("{音色库", text)
        self.assertIn("，声音设定：清亮，短句。", text)
        self.assertIn("【乙】外貌设定：{资产库：乙}\n", text)
        self.assertFalse(cli._preflight_shots(self.ws, split_design(1, text)))

    def test_literal_actor_id_only_when_real_and_unambiguous(self):
        voice = VoiceLibrary(self.root, [dict(ROW, name="甲", character="")])
        self.assertIn("声音设定：{音色库：甲}", format_segment(OLD, PROFILES, voice))
        wrong = VoiceLibrary(self.root, [dict(ROW, name="甲", character="乙")])
        self.assertIn("声音设定：清亮，短句。", format_segment(OLD, PROFILES, wrong))
        self.assertIn("不匹配", str(check_voices(split_design(1, format_segment(OLD, PROFILES, voice)),
                                              PROFILES, wrong)[0]))

    def test_extraction_checks_silent_reused_and_offscreen_characters(self):
        check = runpy.run_path(str(SKILLS/"drama-asset-extraction/scripts/check_assets.py"))["profile_errors"]
        doc = dict(characters=[{"name": "甲"}, {"name": "路人", "char_type": "群像"}],
                   reused=[{"type": "角色", "name": "乙"}])
        self.assertFalse(check(doc, self.root / PROFILE_FILE))
        self.ws.save_json(PROFILE_FILE, {"甲": dict(voice="清亮。", habit="少言。")})
        doc["voice_only"] = ["丙"]
        errors = check(doc, self.root / PROFILE_FILE)
        self.assertEqual(len(errors), 3)
        self.assertIn("design_prompt", str(errors))

    def test_cli_preview_matches_mock_video_with_two_samples(self):
        second = dict(name="b_v1", character="乙", file_path="ref/b.wav")
        (self.root / "ref/b.wav").write_bytes(b"RIFFmockWAVEplaceholder")
        self.ws.save_json("voices.json", [ROW, second])
        formatter = runpy.run_path(str(SKILLS/"drama-director-design/scripts/format_segments.py"))["format_design"]
        text = OLD.replace("【本段终态】", "[4s-6s]，【乙】（低声）：「等等。」\n【本段终态】")
        draft = formatter(text, self.root)
        self.ws.save_episodes([{"episode": 1, "分镜设计稿": draft}])
        video = Mock()
        submit = video.VideoClient.return_value.create_and_download
        submit.return_value = {"id": "test"}
        args = SimpleNamespace(workspace=str(self.root), episode=1, shot=None, design=None)
        with patch.object(cli, "resolve_workspace", return_value=self.ws), redirect_stdout(io.StringIO()) as out:
            cli.cmd_expand(args)
            preview = out.getvalue()
            with patch.dict(sys.modules, {"vomin.ark.client": Mock(), "vomin.ark.video": video,
                                          "vomin.tts.doubao": Mock()}):
                cli._generate_shot(self.ws, self.ws.load_segments()[0], video_cfg={"model": "test", "max_seconds": 15})
        content = submit.call_args.kwargs["content"]
        prompt = content[0]["text"]
        self.assertIn("最终提示词: " + prompt, preview)
        self.assertIn("参考音频: ref/b.wav, ref/voice.mp3", preview.replace("\\", "/"))
        self.assertIn("【乙】外貌设定：沿用【乙】的角色参考图，声音设定：沿用参考音频1的音色", prompt)
        self.assertIn("（穿白衣），声音设定：沿用参考音频2的音色", prompt)
        self.assertNotIn("{音色库", prompt)
        self.assertEqual([c["role"] for c in content[1:]], ["reference_image"]*2 + ["reference_audio"]*2)
        self.assertTrue(content[-2]["audio_url"]["url"].startswith("data:audio/wav;"))
        self.assertTrue(content[-1]["audio_url"]["url"].startswith("data:audio/mpeg;"))

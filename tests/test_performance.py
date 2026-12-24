"""声画与标点回归。只检查文字，不调用线上服务。"""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import cli
from vomin.performance import punctuation_notes
from vomin.segments import split_design
from vomin.voice import check_voices

ROOT = Path(__file__).resolve().parents[1]
PROFILE = {"周宁": {"voice": "年轻女声。", "habit": "紧张时说得快。"}}
BASE = """【第01段｜[0s-6s]｜门口】
【本段资产锁定】
声音设定：【周宁】年轻女声。
【本段现场生成】
无
【镜头01｜[0s-4s]｜有没有人】
{body}
[1s-3s]，{mode}【周宁】（{cue}）：「{text}」
【镜头02｜[4s-6s]｜反应】
【周宁】挑了挑眉。
【本段终态】她笑着站在门外。"""


def draft(body, mode="", text="你怎么来了？", cue="尾音上挑"):
    return BASE.format(body=body, mode=mode, cue=cue, text=text)


def notes(*args, **kwargs):
    errors, result = check_voices(split_design(1, draft(*args, **kwargs)), PROFILE)
    if errors:
        raise AssertionError(errors)
    return "\n".join(result)


class PerformanceTests(unittest.TestCase):
    def test_late_expression_and_early_answer_are_advisory(self):
        self.assertIn("台词结束才", notes("她整句说完了才挑起眉梢。"))
        self.assertIn("提前反应", notes("她还没开口，对方就回答了。她眨眼。"))
        self.assertFalse(notes("她抬眉问，尾音落下，目光才移开。"))

    def test_missing_performance_cannot_borrow_from_next_shot_or_screen(self):
        self.assertIn("缺少可见表演", notes("齐眼过肩特写，屏幕显示「挑眉！！！」。"))
        self.assertFalse(notes("屏幕显示「挑眉！！！」。", mode="画外音，"))
        self.assertFalse(notes("她缩了缩肩，指尖发白。"))

    def test_timed_stress_and_reaction(self):
        for t in ("0.9", "3", "3.8"):
            self.assertIn("时窗外", notes(f"[{t}s] 说到“来”时下巴一挑。"))
        self.assertIn("早于", notes("[0.5s] 他听见“来了”，瞪大了眼睛。"))
        self.assertFalse(notes("[1s] 她开口，[2.5s] 说到“来”时眉毛一挑。[3s] 她合上嘴。"))
        self.assertFalse(notes("[3.5s] 他听见“来了”才抬头。"))
        self.assertIn("不在本句", notes("她抬眼。", cue="重读“去”"))
        self.assertIn("未找到重读词", notes("她抬眼。", cue="重读“来”"))

    def test_inner_voice_mouth_and_other_speaker(self):
        self.assertIn("口型", notes("【周宁】嘴唇跟着心声一张一合。", mode="内心独白，"))
        for text in ("【周宁】闭唇，不对口型。", "她的嘴唇没有开合。", "【别人】张嘴跟读。"):
            self.assertFalse(notes(text, mode="内心独白，"))

    def test_punctuation_and_delivery(self):
        for text, cue, message in [
            ("等等～", "短促截断", "延音"), ("你来啦...", "一气呵成", "省略号"),
            ("不许走！！！", "提高音量", "堆叠"), ("走！", "平静陈述", "叹号"),
            ("怎，么，了？", "后两字连读", "单字逗号"), ("你来了？", "纯陈述", "问号"),
        ]:
            with self.subTest(text=text):
                self.assertIn(message, notes("眉毛上挑。", text=text, cue=cue))
        for text, cue in [("你来了？！", "尾音拔高"), ("等……等等！", "停半秒，后两字连读"),
                          ("不用。", "斩钉截铁"), ("等我～", "尾音拖长"), ("你先——", "突然截住")]:
            self.assertFalse(notes("眉毛一动。", text=text, cue=cue))

    def test_streak_only_per_speaker_and_same_ending(self):
        line = ("张三", "第1行", "让开！", "短促")
        other = ("李四", "第2行", "慢点！", "短促")
        self.assertFalse(punctuation_notes([line, other, line]))
        self.assertEqual(len(punctuation_notes([line, other, line, line, line])), 1)
        self.assertFalse(punctuation_notes([line, line, ("张三","第3行","等等～","尾音延长"), line]))

    def test_pause_budget_counts_annotated_pause_once(self):
        self.assertFalse(notes("她抬头，[1.3s] 停半秒。", text="你……真的要走吗？", cue="停半秒，尾音放轻"))
        self.assertIn("余量偏紧", notes("她抬头。", text="真的……一句也不想说了吗？"))
        text = draft("她抬头。", text="真的……一句也不想说了吗？", cue="停0.3s")
        self.assertIn("发声时间不足", str(check_voices(split_design(1, text), PROFILE)[0]))

    def test_preflight_reports_shot_without_blocking(self):
        with tempfile.TemporaryDirectory() as folder:
            ws = cli.resolve_workspace(folder)
            ws.save_json("voice_profiles.json", PROFILE)
            with redirect_stdout(io.StringIO()) as out:
                errors = cli._voice_preflight(ws, split_design(1, draft("整句说完了才抬眉。")))
            self.assertFalse(errors)
            self.assertIn("ep01_p01: 镜头01", out.getvalue())

    def test_both_skill_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "input.txt"
            p.write_text("1．内景　厨房　日\n\n人物：周宁\n\n本场预估：约 6 秒\n\n"
                         "△ 周宁说完才皱眉。\n\n周宁（短促截断）：「等等～」\n", encoding="utf-8")
            writer = ROOT / "skills/novel-to-drama/scripts/check_script.py"
            director = ROOT / "skills/drama-director-design/scripts/check_segment_prompt.py"
            result = subprocess.run([sys.executable, str(writer), str(p), "--mode", "plain", "--excerpt", "--strict"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("截断读法", result.stdout)
            self.assertIn("台词结束才", result.stdout)
            p.write_text(draft("周宁说完才皱眉。", text="等等～", cue="短促截断"), encoding="utf-8")
            result = subprocess.run([sys.executable, str(director), str(p), "--json"], capture_output=True, text=True)
            reminders = " ".join(json.loads(result.stdout)["notes"])
            self.assertIn("截断读法", reminders)
            self.assertIn("台词结束才", reminders)

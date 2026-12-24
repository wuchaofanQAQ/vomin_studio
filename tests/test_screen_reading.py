"""发件人配读、留白与观众实际能看到的时间。"""
import io
import runpy
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import cli
from vomin.design_metadata import model_text
from vomin.directing import review_direction
from vomin.screen_reading import reading_summary
from vomin.segments import split_design
from vomin.video_prompt import VIDEO_SUFFIX
from vomin.voice import check_voices
from vomin.workspace import Workspace


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/drama-director-design/scripts"
TWO = "[0s-5s] 顶栏发信人「舅舅」，时钟「12:21」。上条「你先走吧。」下条「我晚点到。」"
VOICE = """[0s-2.5s]，画外音，【顾远】（画外读信，正前近声，轻声）：「你先走吧。」
[2.5s-5s]，画外音，【顾远】（画外读信，正前近声，尾音轻落）：「我晚点到。」"""
FULL = TWO + "逐条照读，只给观众听。\n" + VOICE


def scene(text, number=1):
    return f"""【第{number:02d}段｜[0s-6s]｜站台】
【本段资产锁定】
角色：
【顾远】声音设定：中年男声，咬字松。
【本段现场生成】
1. 黑色旧机。
【本段整体基准】
侧窗光，远处有风声。
【本段初始空间】
机身置于台面。
【镜头01｜[0s-6s]｜谁来接】
85mm屏幕正面特写，固定机位垂直俯拍。{text}
【本段终态】机身仍在台面。

{VIDEO_SUFFIX}"""


def analyse(text, cut=6):
    shots = split_design(1, scene(text))
    shots[0]["cut_at"] = cut
    loads, errors = [], []
    notes = review_direction(shots, loads=loads, errors=errors)
    return loads[0].get("screen_reads", []), str(errors), str(notes)


class ScreenReadingTests(unittest.TestCase):
    def test_two_bubbles_count_once_not_headers_or_internal_point(self):
        reads, errors, notes = analyse(FULL.replace("逐条", "[1s] 逐条"))
        self.assertEqual((errors, notes), ("[]", "[]"))
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0]["fields"], ["舅舅", "12:21"])
        self.assertEqual(reads[0]["characters"], 8)
        self.assertEqual(reads[0]["usable"], 5)
        self.assertEqual([r["speaker"] for r in reads[0]["readers"]], ["顾远"]*2)

    def test_long_silent_and_short_reading_are_choices(self):
        self.assertIn("评估发件人", analyse(TWO)[2])
        self.assertNotIn("评估发件人", analyse(TWO + "无人代读，风声不断。")[2])
        self.assertNotIn("评估发件人", analyse("[0s-2s] 屏幕「再见。」")[2])
        self.assertIn("实速可读性", analyse(TWO + "不代读。", cut=1)[2])
        self.assertIn("稳定区间", analyse("屏幕上只有「回电。」")[2])

    def test_literal_markers_inside_text_are_never_directions(self):
        reads, errors, notes = analyse("[1s-5s] 消息「[3s] 逐条照读」")
        self.assertEqual(reads[0]["usable"], 4)
        self.assertEqual(errors, "[]")
        self.assertIn("评估发件人", notes)
        self.assertNotIn("照读", analyse("[0s-1s] 信上「来。」不要逐字照读。")[1])
        self.assertFalse(analyse("屏幕只露背面。\n" + VOICE)[0])

    def test_strict_read_rejects_missing_swapped_changed_and_extra_words(self):
        for change in (FULL.splitlines()[0], FULL.replace("我晚点到。", "我晚点到！", 1),
                       FULL.replace("你先走吧。", "舅舅", 1),
                       FULL.replace("上条「你先走吧。」下条「我晚点到。」", "上条「我晚点到。」下条「你先走吧。」")):
            self.assertIn("可见正文不符", analyse(change)[1])
        self.assertIn("缺少", analyse("逐条照读，只给观众听。\n" + VOICE)[1])
        self.assertIn("留白", analyse(FULL.replace("逐条照读", "无人代读"))[1])
        self.assertIn("声类", analyse(FULL.replace("，画外音，", "，"))[1])

    def test_real_speech_and_cross_shot_excerpt(self):
        self.assertNotIn("读屏", analyse("[0s-2s] 信上「回家。」\n[0s-1s]，【顾远】（当面读信，低声）：「回家。」")[1])
        _, errors, notes = analyse(FULL.replace("逐条照读", "节选").replace("我晚点到。", "我明天晚点到。", 1))
        self.assertEqual(errors, "[]")
        self.assertIn("节选", notes)
        self.assertIn("跨镜", analyse("他看向窗外。\n" + VOICE)[2])

    def test_audibility_and_timing_must_be_reviewed(self):
        self.assertIn("谁能听见", analyse(FULL.replace("只给观众听", ""))[2])
        self.assertIn("提前泄露", analyse(FULL.replace("[0s-5s]", "[1s-5s]"))[2])
        for action in ("手机里传出男声。", "她听见读信声。", "她张嘴跟读。"):
            self.assertIn("现场听见", analyse(action+FULL)[2])
        self.assertNotIn("现场听见", analyse("手机没有外放。她没听见读信声。"+FULL)[2])
        self.assertIn("整体基准", str(review_direction(split_design(1, scene(FULL).replace("侧窗光", "读屏五秒只留现场底声，侧窗光")))))

    def test_cut_aware_gap_and_sign(self):
        parts = split_design(1, "\n\n".join([
            scene("[3s-6s] 屏面「来了。」"),
            scene("[2s-4s] 屏面「回去。」", 2),
            scene("[2s-5s] 门牌「301」", 3).replace("屏幕正面", "门牌正面")]))
        parts[0]["cut_at"] = 5
        loads = []
        review_direction(parts, loads=loads)
        self.assertEqual(loads[2]["screen_reads"][0]["kind"], "实物标识")
        stats = reading_summary(loads)
        self.assertEqual((stats["seconds"],stats["shots"],stats["closest"]["seconds"]), (4,2,2))
        self.assertEqual(stats["spans"][1]["start"], 7)

    def test_script_only_read_must_stay_offscreen(self):
        checker = runpy.run_path(str(SCRIPTS/"check_segment_prompt.py"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"script.md"
            path.write_text("1．内景　车站　日\n\n人物：顾远\n\n△ 亮屏。\n\n"
                            "（字幕·手机）你先走吧。\n\n（字幕·手机）我晚点到。\n\n"
                            "顾远（画外读信，轻声）：「你先走吧。」\n\n顾远（画外读信，轻声）：「我晚点到。」", encoding="utf-8")
            def compare(draft):
                return checker["compare_script"](checker["parse"](scene(draft)),path)
            self.assertFalse(compare(FULL))
            self.assertIn("指定画外读信",str(compare(FULL.replace("，画外音，","，"))))
            self.assertIn("说话人",str(compare(FULL.replace("【顾远】","【小明】"))))

    def test_speech_speed_is_independent_of_visible_time_and_preflight_stops_misread(self):
        fast = FULL.replace("你先走吧。", "下雨了你赶紧先回家吧。").replace("[0s-2.5s]", "[0s-1s]")
        self.assertIn("发声时间不足", str(check_voices(split_design(1,scene(fast)))[0]))
        bad = scene(FULL.replace("我晚点到。","我晚点走。",1))
        with tempfile.TemporaryDirectory() as folder:
            ws = Workspace(folder)
            review = Mock()
            review.check.return_value = []
            with redirect_stdout(io.StringIO()) as log, patch.object(ws, "validate_asset_refs", return_value=[]):
                problems = cli._preflight_shots(ws, split_design(1,bad), review=review)
            self.assertIn("读屏 1 镜", log.getvalue())
            self.assertIn("ep01_p01: 镜头01 读屏",str(problems))
            timeline = runpy.run_path(str(SCRIPTS/"review_timing.py"))
            with redirect_stdout(io.StringIO()) as log:
                errors = timeline["review"](bad,timeline=True)
            self.assertIn("可见正文不符",str(errors))
            self.assertIn("读屏",log.getvalue())
        for field in ("reading_summary", "screen_reads"):
            with self.assertRaises(ValueError):
                model_text('{"'+field+'":[]}')

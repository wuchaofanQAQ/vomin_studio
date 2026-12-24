"""导演复核的风险定位、误报边界与提交前校验，全程离线。"""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock

import cli
from vomin.directing import review_direction
from vomin.segments import inspect_timing, split_design
from vomin.video_prompt import VIDEO_SUFFIX, merge_video_style, select_video_style
from vomin.workspace import Workspace


def segment(number=1, *, body="她停在窗口。", base="窗光勾肩，街上有雨声。",
            start="门关严。", end="门关严。"):
    return f"""【第{number:02d}段｜[0s-6s]｜雨夜】
【本段资产锁定】
无
【本段现场生成】
无
【本段整体基准】{base}
【本段初始空间】{start}
【镜头01｜[0s-6s]｜窗前】
50mm近景，机位齐眼。{body}
【本段终态】{end}

{VIDEO_SUFFIX}"""


def notes(*args, style=""):
    return "\n".join(review_direction(split_design(1, "\n\n".join(args)), style))


class DirectingTests(unittest.TestCase):
    def test_does_not_credit_model_instructions_from_suffix_screen_or_dialogue(self):
        text = segment(base="实速。", body='她的目光落到「窗光和蝉声，先松手再接住」。\n'
                       '[1s-2s]，画外音，【甲】（低声）：「听到心声。」')
        report = notes(text)
        self.assertIn("未见光源", report)
        self.assertIn("未见现场声", report)
        self.assertNotIn("动作因果", report)
        self.assertNotIn("非现场声", report)

    def test_gaze_window_excludes_cut_handle(self):
        crowded = segment(body="[5s] 她抬眼一瞟马上垂下，睫毛轻颤。[5.5s-6s] 留作剪辑余量，呼吸微动。")
        report = notes(crowded)
        self.assertIn("镜头01 微表演 [5s-5.5s]", report)
        self.assertNotIn("微表演", notes(crowded.replace("[5s] 她抬眼一瞟马上垂下", "[4.5s] 她抬眼一瞟。[5s] 垂下")))
        self.assertIn("余量出现", notes(crowded.replace("呼吸微动", "突然亮出一条新消息")))

    def test_grip_order_and_rapid_camera_move(self):
        body = "他先松手，她才接住杯子。[5s] 转身，弯腰，镜头跟拍并上摇。"
        self.assertIn("动作因果", notes(segment(body=body)))
        self.assertIn("执行时窗", notes(segment(body=body)))
        self.assertNotIn("动作因果", notes(segment(body="她先握实，他才松手。")))
        self.assertNotIn("动作因果", notes(segment(body="不要先松手再接住。")))

    def test_source_and_lens(self):
        self.assertIn("局部取景", notes(segment(body="固定机位只拍双手，能看清睫毛。")))
        self.assertNotIn("局部取景", notes(segment(body="起幅只拍双手，镜头上摇到睫毛。")))
        self.assertIn("非现场声", notes(segment(body="她听见他的心声后转头。")))
        self.assertIn("接触前", notes(segment(body="先传来落地声，箱子才落地。")))
        self.assertNotIn("非现场声", notes(segment(body="她没听到他的心声。只听见雨声。[2s] 心声起。")))

    def test_continuity_has_named_owner_and_respects_time_jumps_and_episode(self):
        a = segment(end="门关严。【客人】在门外，【热茶杯】已在他胸前由左手握把。")
        b = segment(2, start="门开着。【客人】在檐下，右手握住【热茶杯】。")
        self.assertIn("从左手变为右手", notes(a, b))
        self.assertIn("门态", notes(a, b))
        self.assertNotIn("换手", notes(a, b.replace("右手", "左手")))
        self.assertNotIn("换手", notes(a, b.replace("客人", "店主")))
        self.assertNotIn("换手", notes(a, b.replace("热茶杯", "雨伞")))
        self.assertFalse(notes(a, b.replace("门开着", "片刻后门开着")))
        parts = split_design(1, a+"\n\n"+b)
        parts[1]["episode"] = 2
        self.assertFalse(review_direction(parts))
        self.assertFalse(review_direction([parts[1]]))

    def test_both_hands_used_in_same_clause(self):
        a = segment(end="【甲】左手握住【钥匙】，右手扣住【箱子】横条。")
        b = segment(2, start="【甲】左手扣住【箱子】横条。")
        self.assertIn("【箱子】从右手变为左手", notes(a, b))
        self.assertFalse(notes(a, b.replace("左手", "右手")))

    def test_time_errors_keep_valid_independent_handle(self):
        text = segment(body="[0.2s] 停。屏上显示「[8s]」[5.5s-6s] 留作剪辑余量，继续呼吸。")
        self.assertEqual(inspect_timing(text), ([], .5))
        for invalid in (text.replace("[0.2s]", "[7s]"),
                        text.replace("窗光", "[0s-8s] 窗光"),
                        text.replace("窗光", "[0s-1.2s] 窗光")):
            errors, handle = inspect_timing(invalid)
            self.assertTrue(errors)
            self.assertEqual(handle, .5)
        self.assertEqual(inspect_timing(text.replace("5.5s", "5.4s"))[1], 0)
        self.assertIn("前后说明", notes(segment(base="前两秒是回忆，后三秒是现实。")))

    def test_explicit_local_camera_design_controls_only_matching_defaults(self):
        style = "电影感，柔和暖侧光，柔和均匀布光，浅景深，柔和自然光，窗边保留柔和暖侧光"
        text = segment(base="本段主光来自楼梯窗，硬光照到手背。")
        filtered, removed = select_video_style(text, style)
        self.assertEqual(filtered, "电影感，浅景深，窗边保留柔和暖侧光")
        self.assertEqual(len(removed), 3)
        self.assertIn("全局柔光", notes(text, style=style))
        text = segment(base="本段景深按接触位置调整。")
        self.assertEqual(select_video_style(text, style)[1], ["浅景深"])
        self.assertEqual(select_video_style(segment(body="写着「本段主光来自窗」。"), style), (style, []))
        self.assertEqual(select_video_style(text, "标牌写着「甲，浅景深，乙」")[1], [])
        self.assertEqual(select_video_style(text.split("制作要求")[0], style), (style, []))
        both = segment(base="本段主光来自窗。本段景深按构图调整。")
        merged = merge_video_style(both, "浅景深，柔和自然光，真实肤质")
        self.assertTrue(merged.endswith(VIDEO_SUFFIX))
        self.assertIn("真实肤质", merged)
        self.assertNotIn("浅景深", merged)
        self.assertNotIn("柔和自然光", merged)
        self.assertEqual(merge_video_style(both, "浅景深"), both)

    def test_preflight_surfaces_warnings_but_blocks_invalid_marks(self):
        with tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()) as logs:
            ws = Workspace(root)
            ws.save_settings([{"name": "画面", "global_prompt": "柔和均匀布光"}])
            review = Mock()
            review.check.return_value = []
            text = segment(base="窗边硬光，有雨声。", body="[5.5s] 她抬眼一瞟马上垂下。")
            shots = split_design(1, text)
            self.assertEqual(cli._preflight_shots(ws, shots, review=review), [])
            self.assertIn("全局柔光", logs.getvalue())
            self.assertIn("微表演", logs.getvalue())
            invalid = split_design(1, text.replace("5.5s", "7s"))
            self.assertIn("动作时点", str(cli._preflight_shots(ws, invalid, review=review)))

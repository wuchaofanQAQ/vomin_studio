"""5.2 表演、运镜和动作负荷。使用原创小样，无网络请求。"""
import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import cli
from vomin.design_metadata import model_text
from vomin.directing import review_direction
from vomin.segments import inspect_timing, segment_problems, split_design
from vomin.video_prompt import VIDEO_SUFFIX, prompt_problems
from vomin.voice import check_voices
from vomin.workspace import Workspace

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/drama-director-design/scripts"


def scene(body):
    return f"""【第01段｜[0s-9s]｜收伞】
【本段资产锁定】
角色：
【林青】外貌设定：{{资产库：林青}}，声音设定：青年女声，鼻音轻。
【本段现场生成】
1. 柜台边有一把收拢的雨伞。
【本段整体基准】
窗光斜入，听见雨声。
【本段初始空间】
柜台两边各一人。
【镜头01｜[0s-9s]｜等答】
50mm双人近景，南端齐眼向北平拍两人侧脸。【林青】{body}
【本段终态】伞在柜台上。

{VIDEO_SUFFIX}"""


def assess(body, cut=8.5):
    segments = split_design(1, scene(body))
    segments[0]["cut_at"] = cut
    loads = []
    notes = review_direction(segments, loads=loads)
    return "\n".join(notes), loads


WAIT = """[1s] 抬眼等他。[2s] 她闭嘴等，柜台对面的手没动，雨声清楚。[3.5s] 开口。
[1s-2s]，【林青】（气息稍虚，问尾上扬）：「还来吗？」
[3.5s-5s]，【林青】（尾音轻）：「明天有雨。」"""


class ShotLoadTests(unittest.TestCase):
    def test_pause_is_real_and_does_not_need_an_extra_cut(self):
        notes, rows = assess(WAIT)
        self.assertFalse(notes)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["speech_windows"], [[1,2], [3.5,5]])
        self.assertEqual(rows[0]["speech_gaps"], [[2,3.5]])
        self.assertEqual(rows[0]["usable"], 8.5)
        self.assertIn("无声反应", assess(WAIT.replace("她闭嘴等，柜台对面的手没动，雨声清楚", "沉默"))[0])
        self.assertIn("分窗表演", assess(WAIT.replace("问尾上扬", "问完停半秒"))[0])
        self.assertIn("分窗表演", assess(WAIT.replace("[3.5s-5s]", "[2s-5s]"))[0])
        one = "抬眼。\n[1s-5s]，【林青】（短问停半秒）：「还来吗？明天有雨。」"
        self.assertIn("分窗表演", assess(one)[0])
        self.assertNotIn("分窗表演", assess(one.replace("短问停半秒", "一口气连读"))[0])

    def test_double_booking_is_an_error_for_the_same_speaker_only(self):
        prompt = scene(WAIT.replace("[3.5s-5s]", "[1.5s-5s]"))
        self.assertIn("重叠", str(inspect_timing(prompt)[0]))
        self.assertFalse(inspect_timing(prompt.replace("【林青】（尾音", "【米娜】（尾音"))[0])
        self.assertFalse(inspect_timing(scene(WAIT))[0])

    def test_usable_end_trims_a_window_even_without_a_marker_at_cut(self):
        busy = "[8s] 弯腰，伸手接住。"
        notes, rows = assess(busy)
        self.assertIn("动作负荷 [8s-8.5s]", notes)
        self.assertEqual(rows[0]["events"][-1]["end"], 8.5)
        self.assertNotIn("动作负荷", assess("[8s] 伸手握住。", cut=9)[0])
        self.assertIn("动作负荷", assess("[8s] 伸手握住。")[0])
        self.assertNotIn("动作负荷", assess("[8.5s] 转身，俯身，接住。")[0])
        self.assertIn("余量出现", assess("[8.5s] 突然亮出新消息。")[0])

    def test_local_and_whole_shot_do_not_use_length_as_a_budget(self):
        self.assertFalse(assess("已经蹲下，维持蹲下时弯起的姿势。"+"窗外的雨声细而均匀。"*100)[0])
        self.assertIn("动作负荷", assess("[7s-7.5s] 卸力、离柄、缩回袖口，握拳又摊平。")[0])
        notes = assess("[7s-7.5s] 转身弯腰，放下雨伞。")[0]
        self.assertIn("镜头01 动作负荷 [7s-7.5s]", notes)
        # 单独看每半秒只有一次重心改变，连续做完整组仍然过密。
        sequence = ["转身", "弯腰", "蹲下", "起身"] * 4
        self.assertIn("全镜", assess("".join(f"[{i/2:g}s] {v}。" for i, v in enumerate(sequence)), cut=8)[0])
        parallel = "[8s] 他转身，同时她弯腰。镜头上摇，收稳在两人肩头。"
        self.assertNotIn("动作负荷", assess(parallel)[0])
        self.assertIn("动作负荷", assess(parallel.replace("同时","随后"))[0])
        self.assertFalse(assess("[8s] 不再转身，没有弯腰，仍握住伞。")[0])

    def test_ignores_printed_and_spoken_actions_and_sees_reading_conflict(self):
        printed = "[8s] 纸条写「转身，拾起钥匙，开门」。"
        self.assertFalse(assess(printed)[1][0]["events"])
        spoken = "[1s-5s]，【林青】（低声）：「转身，弯腰，开门，转身，摇头。」"
        self.assertFalse(assess("站在窗边。\n"+spoken)[1][0]["events"])
        self.assertIn("读屏", assess("[1s-3s] 字面清晰可读，手机翻转。")[0])
        self.assertNotIn("读屏", assess("[1s-3s] 字面清晰可读，手机没有翻转。")[0])

    def test_actual_camera_path_not_earlier_gaze_or_panning(self):
        path = "目光停在远处风扇上。[4s] 摄影机横移。"
        report = assess(path)[0]
        self.assertIn("运镜目的", report)
        self.assertIn("纵深视差", report)
        self.assertFalse(assess(path+"[5s] 近处伞面退出画左，露出柜台后的脸。")[0])
        self.assertNotIn("纵深视差", assess("镜头上摇到眼睛，落幅在眉梢。")[0])
        self.assertNotIn("运镜目的", assess("她摇头。")[0])

    def test_transfer_feedback_and_return_to_a_seated_pose(self):
        self.assertIn("动作反馈", assess("雨声很轻，伞尖撞在柜台。")[0])
        self.assertNotIn("动作反馈", assess("伞尖撞在柜台，伞骨一震。")[0])
        raw = "站起来。\n【镜头02｜[3s-6s]｜看】\n【林青】看向远处。\n【镜头03｜[6s-9s]｜离开】\n【林青】起身。"
        two = scene(raw).replace("[0s-9s]｜等答", "[0s-3s]｜等答")
        self.assertIn("姿态连续", str(review_direction(split_design(1,two))))
        self.assertNotIn("姿态连续", str(review_direction(split_design(1,two.replace("看向远处","坐回椅子")))))

    def test_bridge_is_a_continuous_breath_but_not_a_cross_boundary_delivery(self):
        raw = """看向门口。
[2s-4s]，画外音，【林青】（画左，声量低）：「今天这一趟，」
【镜头02｜[4s-9s]｜答话】
近景，眼看柜台。
[4s-5.5s]，【林青】（轻声）：「走不了了。」"""
        sample = scene(raw).replace("[0s-9s]｜等答", "[0s-4s]｜等答")
        self.assertIn("跨镜发声", str(review_direction(split_design(1,sample))))
        valid = sample.replace("眼看柜台。","嘴形接出“走”，仍是同一口气。")
        self.assertFalse(review_direction(split_design(1,valid)))
        self.assertIn("气口", str(review_direction(split_design(1,valid.replace("[4s-5.5s]","[4.5s-5.5s]")))))
        self.assertIn("超出范围",str(inspect_timing(valid.replace("[2s-4s]","[2s-4.5s]"))[0]))

    def test_draft_role_can_be_a_speaker_but_missing_image_blocks_production(self):
        raw = scene(WAIT).replace("【林青】外貌设定：{资产库：林青}", "待补：【林青】")
        self.assertFalse(prompt_problems(raw))
        shots = split_design(1,raw)
        self.assertFalse(check_voices(shots)[0])
        self.assertIn("尚未就绪",str(segment_problems(shots[0])))
        checker = runpy.run_path(str(SCRIPTS/"check_segment_prompt.py"))
        errors, notes = checker["check"](checker["parse"](raw), 15)
        self.assertFalse(errors)
        self.assertNotIn("缺发声方式", str(notes))

    def test_cli_offline_and_timeline_agree_but_never_send_reports(self):
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td)/"design.txt"
            body = WAIT.replace("[1s]", "[0s-0.5s] 先转身，再弯腰，再捡起雨伞。[1s]")
            doc.write_text(scene(body),encoding="utf-8")
            def run(name, *args):
                out = subprocess.run([sys.executable, "-B", str(SCRIPTS/name), str(doc), *args],
                                     capture_output=True,text=True)
                self.assertEqual(out.returncode, 0, out.stdout+out.stderr)
                return out.stdout
            summary = json.loads(run("check_segment_prompt.py","--json"))
            self.assertIn("动作负荷",str(summary["shot_loads"][0]["notes"]))
            self.assertIn("动作负荷",run("review_timing.py","--timeline"))
            self.assertEqual(cli._model_prompt(scene(body)),scene(body))
            with self.assertRaises(ValueError):
                model_text('{"shot_loads":[]}')
            review = Mock()
            review.check.return_value = []
            with redirect_stdout(io.StringIO()) as log:
                ws = Workspace(td)
                with patch.object(ws, "validate_asset_refs", return_value=[]):
                    cli._preflight_shots(ws, split_design(1,scene(body)), review=review)
            self.assertIn("动作负荷", log.getvalue())

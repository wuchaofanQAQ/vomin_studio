"""演法交接的回归测试，只使用本地文本。"""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import cli
from vomin.performance import compare_cues, cue_issues
from vomin.segments import split_design

SKILLS = Path(__file__).resolve().parents[1] / 'skills'
DIRECTOR = SKILLS / 'drama-director-design'
WRITER = SKILLS / 'novel-to-drama/scripts/check_script.py'


class DeliveryReview(unittest.TestCase):
    def test_technical_only_and_label_only_do_not_cover_acting(self):
        for cue in ('一句赶一句，重读最后的我', '画上方门内，重读爸，尾音短',
                    '短促催问，末字上挑', '“错”字轻挑，尾音一带而过', 'OS，停0.3秒，尾音上扬'):
            with self.subTest(cue=cue):
                self.assertIn('只写读法', str(cue_issues(cue)))
        self.assertIn('只列情绪', str(cue_issues('无奈又担心')))
        self.assertIn('缺少表演', str(cue_issues('画外读信，正前近声')))
        for cue in ('无奈又担心，回头轻问', '嘲讽地用腹语大笑', '装作没听懂，轻声再问一次',
                    '画外读信，正前近声，心虚地哄他，尾音放轻', '公事公办地报数'):
            self.assertFalse(cue_issues(cue), cue)

    def test_each_turn_stays_with_the_right_window(self):
        source = '画外，门内，装凶催她，短问。嘴硬地关心她，末字轻落'
        first = '画左门内，装凶催她，末字上挑'
        second = '嘴硬地关心她，声音放轻'
        self.assertFalse(compare_cues(source, [first, second]))
        self.assertFalse(compare_cues(source, [first + '。' + second]))
        self.assertTrue(compare_cues(source, [second, first]))
        self.assertIn('第2窗', str(compare_cues(source, [first + '。' + second, first])))
        self.assertFalse(compare_cues('装凶催她，短问', [first, '接着催她，软下来']))
        self.assertTrue(compare_cues('装凶催她，短问', [second, first]))
        self.assertTrue(compare_cues('OS，先嫌烦，越说越急', ['一句赶一句，重读最后的我']))

    def test_entire_command_tracks_both_windows_and_rejects_lost_turn(self):
        example = (DIRECTOR / 'references/segment-example.md').read_text(encoding='utf-8')
        script = re.search(r'^\x60{3}text\n(.+?)\n\x60{3}$', example, re.S | re.M)[1]
        design = re.search(r'\x60{4}text\n(.+?)\n\x60{4}', example, re.S)[1]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'design.txt'
            src = Path(folder) / 'script.md'
            src.write_text(script, encoding='utf-8')
            def check(text, *flags):
                path.write_text(text, encoding='utf-8')
                result = subprocess.run([sys.executable, str(DIRECTOR / 'scripts/check_segment_prompt.py'),
                                         str(path), '--script', str(src), '--json', *flags],
                                        capture_output=True, encoding='utf-8')
                return result.returncode, json.loads(result.stdout)
            code, report = check(design, '--strict-performance')
            self.assertEqual(code, 0, report['errors'])
            row, = report['performance_review']
            self.assertEqual(len(row['windows']), 2)
            self.assertEqual(''.join(w['text'] for w in row['windows']), row['text'])
            changed = design.replace('越说越没底气，紧接前句', '紧接前句')
            code, report = check(changed, '--strict-performance')
            self.assertEqual(code, 1)
            self.assertIn('第2窗未保留', str(report['errors']))
            paraphrase = design.replace('越说越没底气', '越来越心虚')
            code, report = check(paraphrase)
            self.assertEqual(code, 0)
            self.assertFalse(report['performance_review'][0]['issues'])
            self.assertFalse(any('未保留' in n for n in report['notes']))
            src.write_text(script.replace('嘴硬地劝自己别管，先咬重', '一句赶一句，重读最后的我'),
                           encoding='utf-8')
            writer = subprocess.run([sys.executable, str(WRITER), str(src), '--mode', 'plain',
                                     '--excerpt', '--strict'], capture_output=True, encoding='utf-8')
            self.assertEqual(writer.returncode, 1)
            self.assertIn('只写读法', writer.stdout)

    def test_preflight_locates_mechanical_cue_without_blocking_old_draft(self):
        draft = """【第01段｜[0s-6s]｜门后】
【本段资产锁定】
声音设定：【陈诚】年轻男声。
【镜头01｜[0s-6s]｜别管】
他闭嘴背靠门板，分明急着说服自己别管。
[0.5s-3.5s]，内心独白，【陈诚】（一句赶一句，重读最后的我）：「什么破事！我妈答应的，关我屁事！」"""
        with tempfile.TemporaryDirectory() as folder:
            ws = cli.resolve_workspace(folder)
            ws.save_json('voice_profiles.json', {'陈诚': {'voice': '年轻男声。', 'habit': '短问。'}})
            with redirect_stdout(io.StringIO()) as out:
                self.assertFalse(cli._voice_preflight(ws, split_design(1, draft)))
            self.assertIn('镜头01 [0.5s-3.5s]【陈诚】疑似只写读法', out.getvalue())

"""跨平台路径及飞书局部写入测试，全程离线。"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cli
from vomin.feishu.bitable import FeishuBitable
from vomin.workspace import Workspace


class AssetPathTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.ws = Workspace(root.name)
        self.path = self.root / 'ref/props/行李箱.png'
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'\x89PNG\r\n\x1a\n')
        self.old = r'ref\props\行李箱.png'
        self.new = 'ref/props/行李箱.png'
        self.url = 'https://my.feishu.cn/base/TestBase?table=test'

    def test_read_both_separators_without_rewriting(self):
        self.ws.save_json('assets_lib.json', [
            {'name': '行李箱', 'kind': '道具', 'file_path': self.old}])
        for path in (self.old, self.new, r'ref/props\行李箱.png'):
            with self.subTest(path=path):
                self.assertEqual(self.ws.abs(path), str(self.path))
                self.assertEqual(self.ws.asset_file_path(path), self.new)
        self.assertEqual(self.ws.rel(str(self.path)), self.new)
        self.assertEqual(self.ws.validate_asset_refs('{资产库：行李箱}'), [])
        self.assertEqual(self.ws.expand_prompt('{资产库：行李箱}')[1], [str(self.path)])
        self.assertEqual(self.ws.load_assets_lib()[0]['file_path'], self.old)

    def test_no_guessing_extension_or_accepting_wrong_format(self):
        for path in ['ref/props/行李箱.jpg', '../outside.png', r'C:\ref\img.png', '/ref/a.png']:
            with self.assertRaises(ValueError):
                self.ws.asset_file_path(path)
        self.path.write_bytes(b'\xff\xd8\xff')
        with self.assertRaisesRegex(ValueError, '格式与扩展名不符'):
            self.ws.asset_file_path(self.new)

    def bind_base(self):
        self.ws.config["feishu"] = {"tables": {"资产库": "table"}}
        base = FeishuBitable(app_token="mock")
        base.list_records = Mock(return_value=[
            {"record_id": "a", "fields": {"名称": "行李箱", "文件路径": "old.jpg", "备注": "保留"}},
            {"record_id": "b", "fields": {"名称": "背包", "文件路径": self.old}}])
        base.update_record = Mock()
        base.create_record = Mock()
        self.ws.feishu = base
        return base

    def test_write_cannot_touch_other_rows_or_columns(self):
        base = self.bind_base()
        data = [{"name": "行李箱", "_record_id": "a", "expected_file_path": "old.jpg",
                 "file_path": self.old}]
        args = SimpleNamespace(workspace=self.ws.root, table="资产库", data=json.dumps(data))
        with patch.object(cli, "resolve_workspace", return_value=self.ws):
            cli.cmd_write(args)
        base.update_record.assert_called_once_with("table", "a", {"文件路径": self.new})
        base.create_record.assert_not_called()

    def test_changed_source_stops_batch_before_first_write(self):
        base = self.bind_base()
        with self.assertRaisesRegex(ValueError, '路径已变化'):
            base.push_assets_lib(self.ws, rows=[
                {"name": "行李箱", "file_path": self.new},
                {"name": "背包", "file_path": self.new, "expected_file_path": "outdated.jpg"}])
        base.update_record.assert_not_called()
        base.create_record.assert_not_called()

    def test_find_by_base_even_if_other_device_has_another_root(self):
        with patch.object(cli, 'DEFAULT_WORKSPACE_ROOT', str(self.root)), \
                patch.object(FeishuBitable, 'get_config_value', return_value=r'D:\home\other') as lookup:
            for i in (1, 2):
                folder = self.root / f'drama{i}'
                folder.mkdir()
                (folder / 'workspace.yaml').write_text('feishu:\n  app_token: TestBase\n')
                if i == 1:
                    self.assertEqual(cli.resolve_workspace(self.url).root, str(folder))
                else:
                    with self.assertRaisesRegex(SystemExit, '多个目录'):
                        cli.resolve_workspace(self.url)
            lookup.assert_not_called()

    def test_external_root_is_checked_against_requested_base(self):
        (self.root / 'workspace.yaml').write_text('feishu:\n  app_token: Different\n')
        with patch.object(cli, 'DEFAULT_WORKSPACE_ROOT', str(self.root / 'empty')), \
                patch.object(FeishuBitable, 'get_config_value', return_value=str(self.root)):
            with self.assertRaisesRegex(SystemExit, '不匹配'):
                cli.resolve_workspace(self.url)

    def test_windows_root_and_mixed_separators(self):
        import ntpath
        import os

        windows = SimpleNamespace(path=ntpath, sep=ntpath.sep, fspath=os.fspath)
        self.ws.root = r'D:\工作\项目'
        with patch('vomin.workspace.os', windows):
            for path in (self.old, self.new, r'ref/props\行李箱.png'):
                absolute = self.ws.abs(path)
                self.assertEqual(absolute, r'D:\工作\项目\ref\props\行李箱.png')
                self.assertEqual(self.ws.rel(absolute), self.new)

    def test_sync_preserves_separators_of_unchanged_paths(self):
        base = self.bind_base()
        self.ws.save_json('assets_lib.json', [{'name': '背包', 'note': '保留', 'file_path': self.old}])
        base.push_assets_lib(self.ws)
        base.update_record.assert_called_once_with('table', 'b', {'备注': '保留'})

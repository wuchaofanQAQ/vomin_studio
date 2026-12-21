# -*- coding: utf-8 -*-
"""陈诚换脸定版落地：备份原图 → 覆盖 ref/characters/陈诚.jpg → 生成两处写入用 JSON。

1) 备份到 bak/
2) 覆盖资产图（文件名不变，资产库路径不用改）
3) assets_lib_patch.json：资产库备注补记
4) asset_record_cc.json：素材库登记这一版
真正写飞书走 `python cli.py write`。
"""
import json
import os
import shutil
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WS = os.path.join(ROOT, "workspace", "养妹失策，社恐妹妹占有欲爆棚")
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from gen_chencheng_face_swap import PROMPT  # noqa: E402

TARGET = os.path.join(WS, "ref", "characters", "陈诚.jpg")
NEW = os.path.join(WS, "ref", "workbench", "陈诚_换脸v1_20261029.jpg")
REL = "ref/characters/陈诚.jpg"
BAK_DIR = os.path.join(WS, "bak")

os.makedirs(BAK_DIR, exist_ok=True)
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
bak = os.path.join(BAK_DIR, f"陈诚_{ts}.jpg")
assert os.path.abspath(TARGET).startswith(os.path.abspath(WS)), TARGET
assert os.path.exists(TARGET) and os.path.exists(NEW)
shutil.copyfile(TARGET, bak)          # 备份原图
shutil.copyfile(NEW, TARGET)          # 覆盖为新图
print("备份:", os.path.relpath(bak, WS))
print("覆盖:", REL, round(os.path.getsize(TARGET) / 1024), "KB")

note = (f"2026-10-29 换脸+换发型：脸模取自用户提供的男棚拍参考图"
        f"（ref/workbench/男棚拍_脸模参考_20261029.png），四视角版式/白T恤/黑短裤/人字拖保留；"
        f"原图备份 bak/{os.path.basename(bak)}")

patch = [{"name": "陈诚", "file_path": REL, "note": note}]
with open(os.path.join(HERE, "assets_lib_patch.json"), "w", encoding="utf-8") as f:
    json.dump(patch, f, ensure_ascii=False, indent=2)

record = [{
    "name": "陈诚_换脸v1_20261029",
    "file_path": "ref/workbench/陈诚_换脸v1_20261029.jpg",
    "asset_type": "角色形象图",
    "model": "doubao-seedream-5-0-flash-260915",
    "prompt": PROMPT[:500],
    "source": "AIGC生成",
    "notes": (f"【陈诚】换脸定版图（脸/发型来自用户男棚拍参考图，服装版式沿用原资产）；"
              f"已覆盖 ref/characters/陈诚.jpg，原图备份 bak/{os.path.basename(bak)}"),
}]
with open(os.path.join(HERE, "asset_record_cc.json"), "w", encoding="utf-8") as f:
    json.dump(record, f, ensure_ascii=False, indent=2)
print("paylaod:", os.path.join(HERE, "assets_lib_patch.json"), os.path.join(HERE, "asset_record_cc.json"))

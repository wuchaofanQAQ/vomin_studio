# -*- coding: utf-8 -*-
"""把 v6 定版落地：备份当前 v2b → 覆盖 ref/characters/沈幼怡.jpg → 生成两处写入 JSON。"""
import json
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
WS = os.path.join(ROOT, "workspace", "养妹失策，社恐妹妹占有欲爆棚")
sys.path.insert(0, ROOT)

from tmp_swap_shenyouyi_v6 import PROMPT  # noqa: E402

TARGET = os.path.join(WS, "ref", "characters", "沈幼怡.jpg")
NEW = os.path.join(WS, "ref", "workbench", "沈幼怡_大众脸v6_20261125_221643.jpg")
REL = "ref/characters/沈幼怡.jpg"
BAK_DIR = os.path.join(WS, "bak")

assert os.path.abspath(TARGET).startswith(os.path.abspath(WS)), TARGET
assert os.path.exists(TARGET) and os.path.exists(NEW)

os.makedirs(BAK_DIR, exist_ok=True)
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
bak_name = f"沈幼怡_{ts}.jpg"
bak = os.path.join(BAK_DIR, bak_name)
shutil.copyfile(TARGET, bak)          # 备份当前 v2b
shutil.copyfile(NEW, TARGET)          # 覆盖为 v6
print("备份:", os.path.relpath(bak, WS))
print("覆盖:", REL, round(os.path.getsize(TARGET) / 1024), "KB")

note = (f"2026-11-25 换脸（v6 定版）：脸改为大众审美的邻家美女脸（干净淡妆、避开明星撞脸特征），"
        f"发型、浅蓝细发箍、蓝色小碎花连衣裙、白袜、黑玛丽珍、四格版式保留；"
        f"原图备份 bak/{bak_name}；源文件 ref/workbench/沈幼怡_大众脸v6_20261125_221643.jpg")

patch = [{"name": "沈幼怡", "file_path": REL, "note": note}]
with open(os.path.join(ROOT, "tmp_payload_assets_lib.json"), "w", encoding="utf-8") as f:
    json.dump(patch, f, ensure_ascii=False, indent=2)

record = [{
    "name": "沈幼怡_大众脸v6_20261125",
    "file_path": "ref/workbench/沈幼怡_大众脸v6_20261125_221643.jpg",
    "asset_type": "角色形象图",
    "model": "doubao-seedream-5-0-flash-260915",
    "prompt": PROMPT[:500],
    "source": "AIGC生成",
    "notes": (f"【沈幼怡】v6 定版：大众审美邻家美女脸（干净淡妆、避开明星撞脸），"
              f"浅蓝发箍、蓝色小碎花连衣裙、白袜、黑玛丽珍保留；"
              f"已覆盖 ref/characters/沈幼怡.jpg，原图备份 bak/{bak_name}"),
}]
with open(os.path.join(ROOT, "tmp_payload_asset_record.json"), "w", encoding="utf-8") as f:
    json.dump(record, f, ensure_ascii=False, indent=2)

print("payload:", "tmp_payload_assets_lib.json", "tmp_payload_asset_record.json")

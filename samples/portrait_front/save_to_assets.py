# -*- coding: utf-8 -*-
"""把白棚正视图登记进素材库：复制文件到 workspace + 生成 cli write 用的 JSON。

只生成 JSON，不写飞书；真正写入走 `python cli.py write ... --table 素材库`。
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from gen_front_portrait import PROMPT  # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", "..", "workspace", "养妹失策，社恐妹妹占有欲爆棚"))
SRC = os.path.join(HERE, "out", "人物正视图_白棚_2K.jpg")
REL = "ref/workbench/白棚正视图_换脸参考_2K.jpg"
NAME = "白棚正视图_换脸参考_2K"

os.makedirs(os.path.join(WS, "ref", "workbench"), exist_ok=True)
shutil.copyfile(SRC, os.path.join(WS, REL))

record = {
    "name": NAME,
    "file_path": REL,
    "asset_type": "角色形象图",
    "model": "doubao-seedream-5-0-flash-260915",
    "prompt": PROMPT[:500],
    "source": "AIGC生成",
    "notes": "由用户海边人像参考图图生图（1536x2048, 3:4）；白棚半身正面像；作为【沈幼怡】换脸/换发型的脸模参考",
}
out = os.path.join(HERE, "asset_record.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump([record], f, ensure_ascii=False, indent=2)
print("已复制:", os.path.join(WS, REL))
print("登记 JSON:", out)

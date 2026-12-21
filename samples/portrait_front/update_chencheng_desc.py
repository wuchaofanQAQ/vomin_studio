# -*- coding: utf-8 -*-
"""陈诚换脸后同步资产描述（脸/发型文案与新定版图对齐）。

只生成 JSON，写入走 `python cli.py write --table 资产库`。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

DESC = (
    "年轻东亚男生，18岁，安静文艺少年，清瘦；柔和长脸型，清秀内双、眼尾平缓，"
    "平直浓眉，秀气直鼻，薄唇，冷白干净皮肤；黑色短发，顶部蓬松有层次、"
    "额前细碎轻薄刘海、两侧鬓角修剪干净、后脑略长；服装沿用现有："
    "白色圆领短袖T恤、黑色宽松大裤衩、黑色人字拖。"
)

patch = [{"name": "陈诚", "description": DESC}]
out = os.path.join(HERE, "assets_lib_desc_cc.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(patch, f, ensure_ascii=False, indent=2)
print("payload:", out)
print(DESC)

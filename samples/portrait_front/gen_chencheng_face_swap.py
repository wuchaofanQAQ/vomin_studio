# -*- coding: utf-8 -*-
"""陈诚换脸：以男棚拍参考图的脸/发型，覆盖四视角设定图。

参考图顺序：第 1 张 = 脸与发型来源；第 2 张 = 版式/服装/体型来源。
一次调用 1 张，2K 16:9（2048x1152）。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WS = os.path.join(ROOT, "workspace", "养妹失策，社恐妹妹占有欲爆棚")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))
sys.path.insert(0, ROOT)

from vomin.ark.client import ArkClient  # noqa: E402
from vomin.ark.image import ImageClient  # noqa: E402

MODEL = "doubao-seedream-5-0-flash-260915"
SIZE = "2048x1152"
FACE_REF = os.path.join(WS, "ref", "workbench", "男棚拍_脸模参考_20261029.png")
BODY_REF = os.path.join(WS, "ref", "characters", "陈诚.jpg")
OUT = os.path.join(WS, "ref", "workbench")
DST = os.path.join(OUT, "陈诚_换脸v1_20261029.jpg")

PROMPT = """角色四视角设定图，同一位角色，四格布局：画面最左侧为大幅人物近景正视图（取景到胸口），其右侧依次排布同一角色的全身正视图、全身侧视图、全身背视图；四格底边对齐、比例一致，浅灰无缝影棚背景，画面内无任何文字、无 logo、无水印。
以第二张参考图为版式与服装的唯一基准，完全保留：四格布局与各视角取景大小、站姿与手位、白色圆领短袖T恤（同一版型与领口）、黑色宽松大短裤、黑色人字拖、清瘦体型与身高比例、浅灰无缝背景与柔和棚拍光。
只替换人物身份：四个视角的脸与发型统一换成第一张参考图中的同一位年轻男性——脸型与下颌线、眼型与瞳色、平直浓眉、鼻形、唇形与唇色、肤色与皮肤质感完全一致；发型改为他的黑色短发：顶部蓬松有层次、额前散布细碎轻薄刘海、两侧鬓角修剪干净、后脑略长，发丝有自然走向。
服装只取第二张参考图的白色圆领T恤、黑色短裤与黑色人字拖，不出现衬衫、针织背心或任何其它单品；四个视角为同一人，发型长度、发色、刘海碎度、五官、服装、体型完全一致；真人电影级写实质感，保留真实皮肤纹理与自然光影，细节清晰，无透视变形。"""


def main():
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    print("参考图1(脸/发型):", FACE_REF)
    print("参考图2(版式/服装):", BODY_REF)
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE,
                                ref_images=[FACE_REF, BODY_REF])
    if not paths:
        print("生成失败：接口未返回图片")
        return
    src = paths[0]
    with open(src, "rb") as f:
        head = f.read(4)
    dst = DST
    if head.startswith(b"\x89PNG"):
        dst = os.path.splitext(DST)[0] + ".png"
    elif not head.startswith(b"\xff\xd8\xff"):
        dst = os.path.splitext(DST)[0] + ".webp"
    os.replace(src, dst)
    print("已保存:", dst, round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

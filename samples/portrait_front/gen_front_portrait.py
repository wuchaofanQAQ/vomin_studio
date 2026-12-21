# -*- coding: utf-8 -*-
"""人物正视图（半身近景 · 白色棚拍）——按参考图做人物一致性图生图。

一次调用 1 张，2K 竖版 3:4（1536x2048）。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))
sys.path.insert(0, ROOT)

from vomin.ark.client import ArkClient  # noqa: E402
from vomin.ark.image import ImageClient  # noqa: E402

MODEL = "doubao-seedream-5-0-flash-260915"
SIZE = "1536x2048"
REF = os.path.join(HERE, "ref_source.jpg")
OUT = os.path.join(HERE, "out")

PROMPT = """人物正视图，同一位年轻亚洲女性，半身近景正面像：正对镜头、平视前方，肩线保持水平，双肩完整入画；构图从头顶上方留少量空隙、到胸口以下结束，头部与肩部均不裁切。
以参考图中的同一人物为唯一基准，完全一致：脸型与五官比例、眼型与瞳色、双眼皮形状、眉形、鼻形、唇形与唇色、肤色与皮肤质感；深棕近黑色长直发，中分碎刘海，发丝自然柔顺垂落过肩，边缘有少量自然碎发；身穿与参考图相同的浅灰色圆领长袖上衣，领口形状、松紧与颜色一致。
纯白无缝影棚背景，纯白墙面与地面自然过渡、无接缝线；柔和均匀的棚拍主光配两侧补光，面部高光柔和、下颌与颈部过渡自然、无硬阴影，发丝边缘有干净的通透高光；画面干净，无道具、无背景陈设、无其他人物，画面内无任何文字、logo、水印。
真人电影级写实质感，保留真实皮肤纹理与毛孔，影调通透，细节清晰，正面平视视角无透视变形。竖构图 3:4，人物居中。"""


def main():
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE,
                                ref_images=[REF])
    for p in paths:
        print("已保存:", p, round(os.path.getsize(p) / 1024), "KB")


if __name__ == "__main__":
    main()

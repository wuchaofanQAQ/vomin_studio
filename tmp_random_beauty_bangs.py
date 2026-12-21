# -*- coding: utf-8 -*-
"""随机生成一张 18 岁冷白皮小脸、齐刘海甜美女生的正面照片（纯文生图，不使用参考图）。"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
WS = os.path.join(ROOT, "workspace", "养妹失策，社恐妹妹占有欲爆棚")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))
sys.path.insert(0, ROOT)

from vomin.ark.client import ArkClient  # noqa: E402
from vomin.ark.image import ImageClient  # noqa: E402

MODEL = "doubao-seedream-5-0-flash-260915"
SIZE = "1536x2048"
OUT = os.path.join(WS, "ref", "workbench")

PROMPT = """正面人像照片，一位18岁的年轻亚洲女性，冷白皮，小脸，甜美系原创美女，正面平视镜头，头正、脸正、双肩水平；半身近景，从头顶上方留少量空隙到胸口，头顶与肩部不裁切。
发型：深色（自然黑或深棕）长直发，额前是整齐的齐刘海——刘海平直、齐眉、刚好盖住额头、不遮眼睛，发根自然蓬松、发丝根根分明、有轻薄空气感，不贴头皮、不油；两侧头发自然垂落过肩。
脸型：小巧的鹅蛋脸偏小圆脸，脸颊饱满有少女感，下颌线柔和，下巴小巧；冷白皮，白皙通透，皮肤细腻有真实质感；眼睛大而明亮、眼型偏圆、自然双眼皮、卧蚕明显，眼神清亮；眉毛自然平缓、被刘海遮住大半；鼻梁秀气、鼻头小巧圆润；唇形饱满、唇峰柔和、唇色淡粉；干净淡妆，甜美、清纯、上镜，表情放松自然、嘴角微微上扬，不夸张。
纯浅灰无缝影棚背景，柔和均匀的正面棚拍光，面部无硬阴影，发丝边缘干净；画面内只有这一位女性，无道具、无文字、无logo、无水印；真人电影级写实质感，正面证件照式构图，无透视变形；原创脸，不像任何明星或公众人物。"""


def main():
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1（无参考图）")
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE)
    if not paths:
        print("生成失败：接口未返回图片")
        return
    src = paths[0]
    with open(src, "rb") as f:
        head = f.read(4)
    ext = ".jpg" if head.startswith(b"\xff\xd8\xff") else (".png" if head.startswith(b"\x89PNG") else ".webp")
    dst = os.path.join(OUT, f"随机美女正面_18岁_冷白皮_齐刘海_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

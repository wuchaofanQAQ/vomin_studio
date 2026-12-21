# -*- coding: utf-8 -*-
"""基于当前「女主参考图」生成一张正面定妆照（单参考图图生图）。"""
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
REF = os.path.join(WS, "ref", "workbench", "女主参考图.jpg")
OUT = os.path.join(WS, "ref", "workbench")

PROMPT = """正面人像照片，以参考图中的同一位年轻女性为唯一身份基准，生成一张干净的角色正面定妆照。
正面平视镜头，头正、脸正、双肩水平；半身近景，从头顶上方留少量空隙到胸口，头顶与肩部不裁切。
严格保留参考图的脸型与五官比例：柔和鹅蛋脸、脸颊饱满、下颌线柔和、下巴圆润；眼睛大而略长、眼尾微微下垂、自然双眼皮、卧蚕明显、瞳色深棕近黑；眉毛自然平缓、浓淡自然；鼻梁自然、鼻头圆润小巧；唇形饱满、唇色自然淡粉；冷白皮，皮肤细腻通透，18岁少女感。
发型与参考图一致：深黑长直发，中分，发丝柔顺垂落过肩至胸口，两侧有修饰脸型的碎发；无刘海。
不戴耳环、不戴任何首饰；干净淡妆，表情放松自然、嘴角微微上扬，不夸张。
白色圆领上衣，纯浅灰无缝影棚背景，柔和均匀的正面棚拍光，面部无硬阴影，发丝边缘干净；画面内只有这一位女性，无道具、无文字、无logo、无水印；真人电影级写实质感，正面证件照式构图，无透视变形。"""


def main():
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    print("参考图:", REF)
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE,
                                ref_images=[REF])
    if not paths:
        print("生成失败：接口未返回图片")
        return
    src = paths[0]
    with open(src, "rb") as f:
        head = f.read(4)
    ext = ".jpg" if head.startswith(b"\xff\xd8\xff") else (".png" if head.startswith(b"\x89PNG") else ".webp")
    dst = os.path.join(OUT, f"女主正脸定妆照_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

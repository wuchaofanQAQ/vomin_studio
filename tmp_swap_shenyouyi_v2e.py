# -*- coding: utf-8 -*-
"""沈幼怡 v2e：以 v2b 为底图定点编辑——去发箍 + 头正/脸正 + 零表情。

单参考图输入（v2b），一次调用 1 张，2K 16:9（2048x1152）。
"""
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
SIZE = "2048x1152"
BASE_REF = os.path.join(WS, "ref", "workbench", "沈幼怡_换脸v2b_20261125_215330.jpg")
OUT = os.path.join(WS, "ref", "workbench")

PROMPT = """以参考图中的这张角色四视角设定图为唯一基准，只做三处修改，其余一切保持不变：
1) 去掉浅蓝色发箍：四个视角都不能出现发箍、发带或任何发饰；发箍原来的位置恢复成自然的头发——发顶自然中分、发根贴头皮，发丝从分缝向两侧自然垂落，不留发箍压痕、不留色带、不留断发。
2) 表情：把现在的微笑改成完全中性、无表情——嘴唇自然闭合、嘴角放平、不露齿、不抿嘴，眉眼放松，不皱眉、不挑眼；四个视角中所有可见的脸都改成同样的中性表情，侧视图也不笑。
3) 头部姿态：把近景正视图与全身正视图的头部摆正、脸转正——头部绝对正直，不歪不偏、不仰不俯，面部中轴线垂直，双眼在同一水平线上，双肩水平，左右脸完全对称；不要歪头、不要侧脸、不要倾斜、不要大小眼、不要歪嘴。
除此之外全部保持原样：人物的脸型、五官、肤色、深色长直发（中分、发尾自然微卷、发丝柔顺垂落过肩至胸口）、浅蓝色小碎花连衣裙（白色圆角彼得潘领、白包边、泡泡袖、收腰、及膝A字裙摆、白色网纱内衬）、白色中筒棉袜、黑色玛丽珍皮鞋、四格布局与各视角取景大小、站姿与手位、浅灰无缝背景、柔和棚拍光、画面比例；不要增加或删除任何元素，画面内无文字、logo、水印。"""


def main():
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    print("底图(v2b):", BASE_REF)
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE,
                                ref_images=[BASE_REF])
    if not paths:
        print("生成失败：接口未返回图片")
        return
    src = paths[0]
    with open(src, "rb") as f:
        head = f.read(4)
    ext = ".jpg" if head.startswith(b"\xff\xd8\xff") else (".png" if head.startswith(b"\x89PNG") else ".webp")
    dst = os.path.join(OUT, f"沈幼怡_换脸v2e_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""沈幼怡 v6：只换脸为「普通好看的邻家美女」，更普通、更耐看、低撞脸；其余保持 v2b。

单参考图输入（当前 ref/characters/沈幼怡.jpg = v2b），一次调用 1 张，2K 16:9。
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
BASE_REF = os.path.join(WS, "ref", "characters", "沈幼怡.jpg")
OUT = os.path.join(WS, "ref", "workbench")

PROMPT = """以参考图中的这张角色四视角设定图为唯一基准，只替换人物的脸，其余一切保持不变。
换成一张普通好看的邻家女生脸，干净、舒服、耐看，不像明星也不像典型网红：年轻东亚少女，约16-17岁；柔和鹅蛋脸偏小圆脸，脸颊自然饱满，下颌线柔和，下巴圆润；眼睛大小适中、自然双眼皮、眼型偏圆杏眼、卧蚕淡淡的；眉毛自然平缓、浓淡适中、眉形不刻意；鼻梁自然、鼻头圆润；唇形自然饱满、唇色淡豆沙；皮肤白净细腻但保留真实皮肤质感，淡妆或接近素颜，妆感干净；五官比例自然，保留轻微真实的不对称，不要像模板脸或蜡像脸；整体是生活中能遇到的漂亮女生，上镜后干净舒服，有一点点网红感但不强。
不要模仿任何明星或公众人物的脸；不要夸张尖下巴、不要过宽的欧式双眼皮、不要刻意高挺的鼻梁、不要浓妆艳抹；不要保留原图脸上的痣或明显标记。
其余全部保持原样：深色中分长直发、浅蓝色细发箍、浅蓝色小碎花连衣裙（白色圆角彼得潘领、白包边、泡泡袖、收腰、及膝A字裙摆、白色网纱内衬）、白色中筒棉袜、黑色玛丽珍皮鞋、四格布局与各视角取景大小、站姿与手位、浅灰无缝背景、柔和棚拍光、原图的微笑表情与嘴角弧度、画面比例；不要增加或删除任何元素，画面内无文字、logo、水印。"""


def main():
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    print("底图:", BASE_REF)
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
    dst = os.path.join(OUT, f"沈幼怡_大众脸v6_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

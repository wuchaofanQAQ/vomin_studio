# -*- coding: utf-8 -*-
"""沈幼怡 v5：只换脸为「大众美女 + 干净网红感」，明确避开明星撞脸；其余保持 v2b。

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
换成一张原创的、大众审美里的美女脸，带一点干净的上镜网红感，但不像任何明星或公众人物：年轻东亚少女，约16-17岁；柔和鹅蛋脸，脸颊有自然饱满度，下颌线柔和，下巴圆润不尖；眼睛大而明亮、眼型偏圆杏眼、双眼皮自然不夸张、卧蚕明显；眉毛自然平缓、浓淡适中；鼻梁自然、鼻头圆润小巧；唇形饱满、唇峰柔和、唇色自然豆沙粉；冷白皮，皮肤细腻通透，精致但干净的淡妆；整体是邻家漂亮女生上镜后的感觉，亲和、耐看、有记忆点但不撞脸任何明星；五官保留轻微真实的不对称，不要像蜡像或模板脸。
不要模仿任何明星或公众人物的脸；不要使用某位明星的标志性眼型、鼻型或唇形组合；不要夸张尖下巴、不要过宽的欧式双眼皮、不要浓妆艳抹；不要保留原图脸上的痣或明显标记。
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
    dst = os.path.join(OUT, f"沈幼怡_大众脸v5_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

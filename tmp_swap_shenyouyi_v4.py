# -*- coding: utf-8 -*-
"""沈幼怡 v4：只换脸为「大众审美美女脸 + 一点网红感」，其余保持 v2b 不变。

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
把四个视角的脸统一换成同一张“大众审美里的美女脸，带一点干净的上镜网红感”：年轻东亚少女，约16-17岁；脸型小巧上镜，柔和鹅蛋脸偏小V，脸颊饱满但不臃肿，下颌线流畅，下巴精致；眼睛大而明亮、眼型略长、双眼皮自然偏宽、卧蚕明显、瞳色深棕近黑；眉毛平直微弯、浓淡自然、眉形干净；鼻梁高挺、鼻头小巧圆润；唇形饱满、唇峰清晰、唇色自然豆沙粉、带一点水光感；冷白皮，皮肤细腻通透，精致淡妆，妆感干净不浓；整体是大众熟悉、讨喜的美女长相，有一点网红感但不过分夸张，仍然是16-17岁高中生的年轻感。
不要保留原图脸上的痣或明显标记；不要夸张的尖下巴、不要过宽的欧式双眼皮、不要浓妆艳抹；四个视角的脸完全一致，侧视图的脸型与发型衔接自然。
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
    dst = os.path.join(OUT, f"沈幼怡_大众脸v4_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

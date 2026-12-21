# -*- coding: utf-8 -*-
"""按 drama-asset-generation 标准上下四格版式生成女主：20261221 参考图 + 蓝裙细节 + 版式网格。"""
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
FACE_REF = os.path.join(WS, "ref", "workbench", "女主参考图_20261221.jpg")
BODY_REF = os.path.join(WS, "ref", "workbench", "沈幼怡_蓝裙_服装细节参考.jpg")
GRID_REF = os.path.join(WS, "tmp_review", "layout_grid.png")
OUT = os.path.join(WS, "ref", "workbench")

PROMPT = """角色四视角设定图，同一角色，四格布局：画面上三分之一，左侧为人物近景正视图，右侧为人物近景侧视图；画面下三分之二，左侧为人物全身正视图，右侧为人物全身背视图。浅净背景，画面内无任何文字。真人电影级写实质感，保留真实皮肤纹理与自然光影；四视角为同一人，五官、发型、服装、体型完全一致。
严格按第三张参考图的版式分区：上三分之一（约 1/3 高度）排两个近景——左侧近景正视图、右侧近景侧视图，取景到胸口；下三分之二排两个全身——左侧全身正视图、右侧全身背视图，头顶到脚底不裁切。第三张参考图只是版式示意，成图中不要出现任何网格线、边框、文字。
角色外观：18岁年轻东亚女生，冷白皮，小脸；脸型五官与眉眼唇严格按第一张参考图还原，表情平静自然、嘴唇自然闭合，不夸张微笑；浅棕/奶茶棕长直发，发丝柔顺垂落过肩至胸口，头顶自然蓬松，额前轻薄空气感碎刘海、略微露出额头不遮眼睛，两侧有修饰脸型的碎发；九头身比例，头小、肩窄、腰细、四肢修长，体态纤细苗条、轻盈挺拔；身穿浅蓝色小碎花连衣裙，白色圆角彼得潘领、白色包边、泡泡袖、收腰、及膝A字裙摆配白色网纱内衬（裙子款式与印花按第二张参考图），白色中筒棉袜，黑色玛丽珍小皮鞋；无发箍、无耳环、无项链。近景正视图与全身正视图头部正直、面部正对镜头。第二张参考图只提供蓝裙服装细节，不含版式；不要带入第二张参考图右下角的水印。画面内无任何文字、无logo、无水印。"""


def main():
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    print("参考图1(脸/发型):", FACE_REF)
    print("参考图2(蓝裙细节):", BODY_REF)
    print("参考图3(版式网格):", GRID_REF)
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE,
                                ref_images=[FACE_REF, BODY_REF, GRID_REF])
    if not paths:
        print("生成失败：接口未返回图片")
        return
    src = paths[0]
    with open(src, "rb") as f:
        head = f.read(4)
    ext = ".jpg" if head.startswith(b"\xff\xd8\xff") else (".png" if head.startswith(b"\x89PNG") else ".webp")
    dst = os.path.join(OUT, f"女主形象_标准四格版_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

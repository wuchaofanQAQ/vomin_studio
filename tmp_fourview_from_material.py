# -*- coding: utf-8 -*-
"""以素材库「沈幼怡」为蓝裙/版式基准，用女主正脸定妆照换脸+发型，去发箍。

参考图顺序：第 1 张 = 脸/发型；第 2 张 = 蓝裙/版式/姿态。
一次调用 1 张，2K 16:9（2048x1152）。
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
FACE_REF = os.path.join(WS, "ref", "workbench", "女主正脸定妆照_20261125_222940.jpg")
BODY_REF = os.path.join(WS, "ref", "workbench", "沈幼怡.jpg")
OUT = os.path.join(WS, "ref", "workbench")

PROMPT = """角色四视角设定图，同一位角色，四格布局：画面最左侧为大幅人物近景正视图（取景到胸口），其右侧依次排布同一角色的全身正视图、全身侧视图、全身背视图；四格底边对齐、比例一致，浅灰无缝影棚背景，画面内无任何文字、logo、水印。
近景正视图与全身正视图必须是绝对正面的证件照式构图：人物正对镜头，头部绝对正直、不歪不偏、不仰不俯，面部中轴线垂直，双眼在同一水平线上，双肩水平，左右脸完全对称；不要歪头、不要侧脸、不要倾斜、不要大小眼、不要歪嘴。
人物身份只以第一张参考图为准，严格复刻她的脸型与五官：年轻东亚女性，18岁，冷白皮，小脸；柔和鹅蛋脸、脸颊饱满、下颌线柔和、下巴圆润；眼睛大而略长、眼尾微微下垂、自然双眼皮、卧蚕明显、瞳色深棕近黑；眉毛平直自然、浓淡适中；鼻梁自然、鼻头圆润小巧；唇形饱满、唇色自然淡粉；干净淡妆，表情放松自然、嘴角微微上扬，与第一张参考图一致。
发型与第一张参考图一致：深黑长直发，中分，发丝柔顺垂落过肩至胸口，两侧有修饰脸型的碎发；无刘海、无发箍、不戴任何头饰、不戴耳环。
第二张参考图只提供版式、服装、姿态与背景：完全保留四格布局与各视角取景大小、人物站姿与手位、浅蓝色小碎花连衣裙（白色圆角彼得潘领、白色包边、泡泡袖、收腰、及膝A字裙摆、白色网纱内衬）、白色中筒棉袜、黑色玛丽珍皮鞋、浅灰色无缝背景与柔和棚拍光；连衣裙的印花大小、疏密、颜色必须与第二张图一致，不要改成更密更小的碎花；第二张图原人物的脸与发箍全部作废，四个视角都不得出现发箍；不要带入第二张图右下角的水印。
四个视角为同一人：发型长度、发色、分缝、五官、服装、体型、身高比例完全一致；真人电影级写实质感，保留真实皮肤纹理与自然光影，细节清晰，无透视变形。"""


def main():
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    img = ImageClient(ArkClient())
    print("模型:", MODEL, "尺寸:", SIZE, "张数: 1")
    print("参考图1(脸/发型):", FACE_REF)
    print("参考图2(素材库蓝裙):", BODY_REF)
    paths = img.generate_to_dir(model=MODEL, prompt=PROMPT,
                                save_dir=OUT, n=1, size=SIZE,
                                ref_images=[FACE_REF, BODY_REF])
    if not paths:
        print("生成失败：接口未返回图片")
        return
    src = paths[0]
    with open(src, "rb") as f:
        head = f.read(4)
    ext = ".jpg" if head.startswith(b"\xff\xd8\xff") else (".png" if head.startswith(b"\x89PNG") else ".webp")
    dst = os.path.join(OUT, f"沈幼怡_素材库蓝裙_新脸_{ts}{ext}")
    os.replace(src, dst)
    print("已保存:", os.path.relpath(dst, WS), round(os.path.getsize(dst) / 1024), "KB")


if __name__ == "__main__":
    main()

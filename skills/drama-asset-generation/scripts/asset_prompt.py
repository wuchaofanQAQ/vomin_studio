#!/usr/bin/env python3
"""资产生图 · 提示词构建与校验。

用法:
    python asset_prompt.py build --type 角色|场景|道具|特效 --desc "18岁清瘦男生..."
    python asset_prompt.py check --library <workspace 目录> [--json]

check 优先从 assets_lib.json 的描述试拼实际出图提示词。
只有旧工作区才读 characters.json / scenes.json / props.json 的 gen_prompt。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TEMPLATES = {
    "角色": (
        "角色外观：{desc}\n"
        "要求：角色四视角设定图，{ratio} 竖图，单图四格。画面上三分之一，左侧为人物近景正视图，"
        "右侧为人物近景侧视图，均取到胸口。画面下三分之二，左侧为人物全身正视图，"
        "右侧为人物全身背视图，头顶到脚底完整入画。浅净背景，画面内无任何文字。"
        "真人电影级写实质感，保留真实皮肤纹理与自然光影。四视角为同一人，年龄、五官、发型、服装和体型一致。"
    ),
    "场景": (
        "场景：{desc}\n"
        "要求：场景四视角资料图。画面左侧至中部为大幅场景正视图，占画面宽度超过 70%。"
        "右侧剩余约 30% 从上到下依次排布同一空间的前、后、左、右四个机位小图。"
        "各视角的空间布局与光源位置一致。主次清晰，电影级光影设计，真实细腻，画面干净，无人，画面内无任何文字。"
    ),
    "道具": "道具：{desc}\n{layout}",
    "特效": (
        "特效：{desc}\n"
        "要求：仙侠电影特效，纹路清晰，特效流动自然。单图呈现同一瞬间的完整形态，"
        "纹理走向与亮度渐变体现流动方向。纯色背景，主体边缘与背景清楚分离，画面内无任何文字。"
    ),
}

RATIO = {"角色": "9:16", "场景": "22:9", "道具": "16:9", "特效": "16:9"}
ALIAS = {"角色": "角色", "character": "角色", "R": "角色", "r": "角色",
         "场景": "场景", "scene": "场景", "S": "场景", "s": "场景",
         "道具": "道具", "prop": "道具", "P": "道具", "p": "道具",
         "特效": "特效", "FX": "特效", "fx": "特效", "effect": "特效"}

CHECKS = {
    "角色": {"key": "appearance", "markers": [RATIO["角色"], "近景正视图", "近景侧视图", "全身正视图", "全身背视图", "浅净背景", "无任何文字"]},
    "场景": {"key": "description", "markers": ["70%", "前、后、左、右", "无任何文字"]},
    "道具": {"key": "description", "markers": ["无任何文字"]},
    "特效": {"key": "description", "markers": ["仙侠电影特效", "纹路清晰", "流动自然", "纯色背景"]},
}

FILES = {"角色": "characters.json", "场景": "scenes.json", "道具": "props.json"}


# 自动分类优先看资产本名，避免把“装手机的双肩包”误当手机。
CATEGORIES = {
    "床品": r"床品|床单|四件套|被套|枕套",
    "行李箱": r"行李箱|拉杆箱|旅行箱",
    "背包": r"背包|书包|双肩包",
    "杯具": r"水杯|玻璃杯|咖啡杯|马克杯|茶杯|瓷杯|杯子",
    "鞋履": r"拖鞋|皮鞋|运动鞋|球鞋|凉鞋|布鞋",
    "手机": r"手机(?!壳|架|袋|包|贴膜|支架|充电|挂绳|贴纸)|智能电话",
}
BACKGROUNDS = ("浅灰色", "中性灰", "米白色", "纯白", "纯绿幕")
VIEWS = {
    "手机": (
        "正面正视图，屏幕平行于画面，边框、听筒和贴膜边缘完整可辨",
        "背面正视图，完整露出后盖、摄像头、闪光灯和壳体开孔",
        "侧面正视图，准确表现机身厚度、按键、壳沿和镜头凸起",
    ),
    "床品": (
        "铺床全貌，斜俯视铺开的床面与自然下垂的床单边缘，主体占画幅约六成，只用素净床面承托",
        "折叠状态，斜侧展示叠好的整套布料、布边和不同层次",
        "面料近摄，放大同一块布的织纹、压线、包边与图案细节",
    ),
    "行李箱": (
        "正面正视图，完整展示箱体面板与包角",
        "背面正视图，看清拉杆、握柄和箱轮",
        "侧面正视图，看清厚度、合缝与轮距",
    ),
    "背包": (
        "正面正视图，展示前袋与拉链",
        "背面正视图，露出两条肩带和上下固定点",
        "侧面正视图，展示侧袋与装填厚度",
    ),
    "杯具": (
        "正偏侧视图，略高于杯沿，完整展示杯壁、杯底和实际液面，有把时让握把轮廓与杯壁分开",
        "垂直俯视图，从杯口正上方看清口沿厚度和外部轮廓，保持杯体朝向一致",
    ),
    "鞋履": (
        "正偏侧视图，展示鞋面、鞋跟和鞋底厚度",
        "垂直俯视图，展示鞋口、鞋头和左右脚轮廓",
    ),
    "正反侧": ("正面正视图，看清正面结构", "背面正视图，完整展示背面结构", "侧面正视图，交代厚度与连接处"),
    "通用": ("正偏侧视图，看清体积和厚度", "垂直俯视图，看清顶部轮廓与结构"),
}


def prop_category(desc, name=""):
    if name.endswith("手机"):
        return "手机"
    for subject in (name, desc):
        for category, pattern in CATEGORIES.items():
            if re.search(pattern, subject):
                return category
    return "正反侧" if re.search("背面|正反面|后盖|双面", desc) else "通用"


def pick_background(desc: str, category=None) -> str:
    """摄影参考默认无彩色溢光。透明壳、镜头、浅色装饰都不触发抠像。"""
    category = category or prop_category(desc)
    if category == "手机":
        return "浅灰色背景"
    if category == "床品":
        return "中性灰背景" if re.search(r"(纯白|米白|奶白)(色)?(床品|床单|四件套)", desc) else "米白色背景"
    if category in ("行李箱", "背包"):
        return "浅灰色背景"
    if category == "杯具" or re.search(r"透明|半透|玻璃|水晶|银色|反光|发光", desc):
        return "中性灰背景"
    if re.search(r"白色|米白|浅色|浅灰|浅粉|淡粉|奶白|象牙白", desc):
        return "中性灰背景"
    return "纯白背景"


def prop_spec(desc, name="", options=None):
    options = {} if options is None else options
    if not isinstance(options, dict):
        raise ValueError("道具美术方案应为对象")
    category = options.get("category") or prop_category(desc, name)
    if not isinstance(category, str) or category not in VIEWS:
        raise ValueError(f"未知道具类别：{category}")
    if name.endswith("手机") and category != "手机":
        raise ValueError("手机须使用正面、背面和侧面三视图")
    purpose = options.get("purpose", "参考")
    if purpose not in ("参考", "抠像"):
        raise ValueError("道具用途仅支持参考或抠像")
    bg = options.get("background") or ("纯绿幕" if purpose == "抠像" else
                                        pick_background(desc, category).removesuffix("背景"))
    if bg not in BACKGROUNDS or (bg == "纯绿幕") != (purpose == "抠像"):
        raise ValueError("纯绿幕仅用于明确指定的抠像任务，摄影参考请选择单一中性背景")
    if bg == "纯绿幕" and re.search(r"绿色|草绿|墨绿|浅绿|翠绿|青绿|深绿|橄榄绿|绿壳|绿底",
                                  name + desc + str(options.get("details", ""))):
        raise ValueError("绿色主体不适合绿幕抠像，请换用中性背景")
    return {"category": category, "purpose": purpose, "background": bg + "背景",
            "views": list(VIEWS[category])}


def prop_layout(spec):
    views = spec["views"]
    if spec["category"] == "床品":
        positions = ("左侧", "右上", "右下")
        common = "同一套床品分状态展示，颜色、花纹尺度和包边连续。只见床品和必要承托面，无房间陈设。"
    else:
        positions = ("左侧", "中间", "右侧") if len(views) == 3 else ("左侧", "右侧")
        common = "各区展示同一件或同一套道具，保持真实比例，颜色与部件位置一致，轮廓互不遮挡。"
    layout = "。".join(pos + "为" + view for pos, view in zip(positions, views))
    return (f"要求：16:9 横幅，一张图内分{len(views)}区。{layout}。{common}"
            f"使用{spec['background']}，柔和中性棚光，轮廓清楚，真实摄影质感。"
            "无人物、人手、支架、标注、品牌标志或水印，画面内无任何文字。")


def build(kind: str, desc: str, *, name="", prop=None) -> str:
    desc = desc.strip()
    if kind == "道具":
        spec = prop_spec(desc, name, prop)
        if spec["category"] == "床品":
            desc = "整套规格以此为准，叠放说明只用于右上格。" + desc
        return TEMPLATES[kind].format(desc=desc, layout=prop_layout(spec))
    return TEMPLATES[kind].format(desc=desc, ratio=RATIO[kind])


def check_row(kind: str, row: dict) -> list[str]:
    name = row.get("name", "?")
    who = f"{kind}【{name}】"
    errs = []
    desc = (row.get(CHECKS[kind]["key"]) or row.get("description") or "").strip()
    prompt = (row.get("gen_prompt") or "").strip()
    if not desc:
        errs.append(f"{who} 缺描述（先跑 drama-asset-extraction）")
    if not prompt:
        errs.append(f"{who} 缺 gen_prompt（先跑 asset_prompt.py build）")
        return errs
    for m in CHECKS[kind]["markers"]:
        if m not in prompt:
            errs.append(f"{who} 提示词缺版式要素「{m}」")
    if kind == "道具":
        try:
            spec = prop_spec(desc, name, row.get("prop_art"))
        except ValueError as exc:
            return [f"{who} {exc}"]
        layout = prop_layout(spec)
        if not prompt.endswith(layout) or prompt.count("要求：") != 1:
            errs.append(f"{who} 版式与选定的{spec['category']}视角不符，请核对各展示面")
        bg = spec["background"]
        found = re.findall(r"纯绿幕(?:背景)?|绿幕(?:背景)?|绿底|绿色?背景|背景(?:为|用|使用)?纯?绿色|"
                           r"纯白背景|米白色背景|浅灰色背景|中性灰背景", prompt)
        if found != [bg]:
            errs.append(f"{who} 背景冲突或缺失，预期仅有{bg}")
        if len(spec["views"]) == 3 and re.search(r"双视角|仅两个(?:独立拍摄)?视角|只(?:有|画)两格", prompt):
            errs.append(f"{who} 旧双视角指令与三分区版式冲突")
        if spec["category"] == "手机" and re.search(r"均露出正面|只(?:拍|展示|露出)正面|不(?:展示|拍|出现)背面|两个视角均", prompt):
            errs.append(f"{who} 手机须完整提供正面、背面和侧面")
        if spec["category"] == "床品" and re.search(r"只(?:展示|拍|保留)折叠|不(?:能|可|要)?(?:铺开|展开|铺床)|保持同一摞", prompt):
            errs.append(f"{who} 床品条件与铺床展示冲突")
    if desc and desc not in prompt:
        errs.append(f"{who} 提示词没有带入资产描述（描述可能改了，重新 build）")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build")
    b.add_argument("--type", required=True)
    b.add_argument("--desc", required=True)
    b.add_argument("--category", choices=VIEWS, help="道具类别，省略时自动识别")
    b.add_argument("--background", choices=BACKGROUNDS)
    b.add_argument("--purpose", choices=("参考", "抠像"), default="参考")

    c = sub.add_parser("check")
    c.add_argument("--library", required=True)
    c.add_argument("--json", action="store_true")

    args = ap.parse_args()

    if args.cmd == "build":
        kind = ALIAS.get(args.type.strip())
        if not kind:
            print(f"未知类型: {args.type}（{'/'.join(TEMPLATES)}）", file=sys.stderr)
            return 1
        if not args.desc.strip():
            print("描述不能为空", file=sys.stderr)
            return 1
        opts = dict(category=args.category, background=args.background, purpose=args.purpose)
        try:
            prompt = build(kind, args.desc, prop=opts)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        problems = check_row(kind, {"description": args.desc, "gen_prompt": prompt, "prop_art": opts})
        if problems:
            print(*problems, sep="\n", file=sys.stderr)
            return 1
        print(prompt)
        return 0

    base = Path(args.library)
    errors: list[str] = []
    counts = dict.fromkeys(TEMPLATES, 0)
    unified = (base / "assets_lib.json").is_file()
    art_path = base / "asset_design.json"
    art = json.loads(art_path.read_text(encoding="utf-8-sig")).get("assets", {}) if art_path.is_file() else {}
    files = [("资产库", "assets_lib.json")] if unified else FILES.items()
    if not unified and not any((base / f).is_file() for f in FILES.values()):
        errors.append(f"{base} 未找到资产库文件")
    for source, fname in files:
        fp = base / fname
        if not fp.is_file():
            continue
        try:
            rows = json.loads(fp.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            errors.append(f"{fname} 读取失败：{e}")
            continue
        if not isinstance(rows, list):
            errors.append(f"{fname} 应为资产列表")
            continue
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                errors.append(f"{fname} 第 {index} 行不是资产记录")
                continue
            kind = row.get("kind") if unified else source
            if kind not in TEMPLATES:
                errors.append(f"{fname} 第 {index} 行资产类型无效：{kind}")
                continue
            counts[kind] += 1
            if row.get("status") == "复用":
                continue
            if unified:
                desc = (row.get("description") or "").strip()
                if not desc:
                    errors.append(f"{kind}【{row.get('name', '?')}】缺描述，无法拼出图提示词")
                    continue
                name = row.get("name", "")
                info = art.get(name, {})
                opts = info.get("prop_art")
                try:
                    prompt = build(kind, desc, name=name, prop=opts)
                    if kind == "道具":
                        prompt = "\n".join([info.get("requirements", ""), (opts or {}).get("details", ""), prompt])
                    row = {**row, "prop_art": opts, "gen_prompt": prompt}
                except ValueError as exc:
                    errors.append(f"【{name}】{exc}")
                    continue
            errors.extend(check_row(kind, row))

    ok = not errors
    if args.json:
        print(json.dumps({"ok": ok, "counts": counts, "errors": errors}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    print(f"库: {base}")
    for kind in TEMPLATES:
        print(f"  {kind}: {counts.get(kind, 0)} 行（复用行跳过）")
    if errors:
        print(f"\n✗ {len(errors)} 处：")
        for e in errors[:40]:
            print(f"  - {e}")
        if len(errors) > 40:
            print(f"  … 另有 {len(errors) - 40} 条")
        return 1
    print("\n✓ 本次检查的提示词都符合版式")
    return 0


if __name__ == "__main__":
    sys.exit(main())

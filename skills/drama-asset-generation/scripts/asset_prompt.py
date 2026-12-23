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
    "道具": (
        "道具：{desc}\n"
        "要求：道具双视角图。左侧为道具的正偏侧视角，看清体积与厚度。右侧为俯视图，"
        "从正上方垂直向下看清顶部轮廓与结构。两侧为同一件道具，形状、材质与细节一致。"
        "使用{bg}，仅展示道具，无人物、手或支架，画面内无任何文字。电影级写实质感，材质真实，{wear}。"
    ),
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
    "道具": {"key": "description", "markers": ["正偏侧", "右侧为俯视图", "无任何文字"]},
    "特效": {"key": "description", "markers": ["仙侠电影特效", "纹路清晰", "流动自然", "纯色背景"]},
}

FILES = {"角色": "characters.json", "场景": "scenes.json", "道具": "props.json"}


# 浅色道具词表：命中则用纯绿幕，否则纯白（白底会把浅色道具吃掉）
LIGHT_TOKENS = ("白色", "米白", "奶白", "乳白", "象牙", "浅色", "浅灰", "浅蓝", "浅粉",
                "浅黄", "浅绿", "银", "透明", "玻璃", "雪白", "淡", "发光")


WEAR_RE = re.compile(r"(?<!无)(?<!没有)(磨损|划痕|折痕|水垢|旧|破|锈|脏|陈旧|裂|掉漆|褪色)")


DARK_STRIP = ("深灰玻璃", "深灰", "深色", "深蓝", "黑色", "磨砂玻璃", "玻璃背板",
              "玻璃反光", "黑", "暗")


def pick_background(desc: str) -> str:
    """深色系道具即使提到「玻璃/灰」也用纯白；只有真正浅色/透明的才用绿幕。"""
    d = desc
    for w in DARK_STRIP:
        d = d.replace(w, "")
    return "纯绿幕背景" if any(tok in d for tok in LIGHT_TOKENS) else "纯白背景"


def pick_wear(desc: str) -> str:
    """描述里写了磨损/旧化才保留痕迹，否则默认光洁无划痕。"""
    if WEAR_RE.search(desc):
        return "保留描述中的使用痕迹与磨损"
    return "表面完好，无划痕、无破损，材质细节清晰"


def build(kind: str, desc: str) -> str:
    desc = desc.strip()
    if kind == "道具":
        return TEMPLATES["道具"].format(desc=desc, bg=pick_background(desc), wear=pick_wear(desc))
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
        has_green = "纯绿幕背景" in prompt
        has_white = "纯白背景" in prompt
        if has_green and has_white:
            errs.append(f"{who} 背景只能二选一，提示词里同时出现绿幕和白底")
        elif not has_green and not has_white:
            errs.append(f"{who} 道具提示词缺「纯绿幕背景」或「纯白背景」")
        else:
            want = pick_background(desc)
            if (want == "纯绿幕背景") != has_green:
                errs.append(f"{who} 背景选错：浅色道具必须纯绿幕，其余用纯白（当前应为{want}）")
    if desc and desc not in prompt:
        errs.append(f"{who} 提示词没有带入资产描述（描述可能改了，重新 build）")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build")
    b.add_argument("--type", required=True)
    b.add_argument("--desc", required=True)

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
        print(build(kind, args.desc))
        return 0

    base = Path(args.library)
    errors: list[str] = []
    counts = dict.fromkeys(TEMPLATES, 0)
    unified = (base / "assets_lib.json").is_file()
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
                row = {**row, "gen_prompt": build(kind, desc)}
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

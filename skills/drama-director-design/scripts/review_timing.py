"""Read-only companion to check_segment_prompt.py for a complete episode."""

import argparse
import math
import re
import runpy
from pathlib import Path


CHECKER = Path(__file__).with_name("check_segment_prompt.py")
MARK = re.compile(r"\[(\d+(?:\.\d+)?)s(?:-(\d+(?:\.\d+)?)s)?\]")


def review(text, total=None, timeline=False):
    project = runpy.run_path(str(CHECKER))
    segments = project["parse"](text)
    if not segments:
        return ["没有解析到生成段，请检查第 16 节的段头格式"]
    errors = []
    sizes = []
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if project["SEG_RE"].match(line):
            sizes.append(0)
        elif re.match(r"^(?:##\s*)?【第\d+段", line) or (
            line.startswith("【镜头") and not project["SHOT_RE"].match(line)
        ):
            errors.append(f"第 {line_no} 行 段标题或镜头标题未被识别")
        if sizes:
            sizes[-1] += len("".join(line.split()))

    offset = 0.0
    count = 0
    for n, (seg, size) in enumerate(zip(segments, sizes), 1):
        tag = f"第{seg['no']:02d}段"
        if seg["no"] != n:
            errors.append(f"{tag} 段号应为 {n:02d}")
        if seg["dur"] < 6:
            errors.append(f"{tag} 生成段短于项目下限 6 秒")
        if size > project["MAX_CHARS"]:
            errors.append(f"{tag} 共 {size} 个可见字符，超过 {project['MAX_CHARS']}")
        previous = 0.0
        for i, shot in enumerate(seg["shots"], 1):
            count += 1
            label = f"{tag}镜头{shot['no']:02d}"
            start, end = shot["start"], shot["end"]
            if shot["no"] != i:
                errors.append(f"{label} 镜号应为 {i:02d}")
            if not all((t * 2).is_integer() for t in (start, end)):
                errors.append(f"{label} 镜头边界未对齐 0.5 秒")
            if start != previous or end <= start:
                errors.append(f"{label} 起止时间与前镜不连续或时长无效")
            previous = end

            # Only cut boundaries use the half-second grid. Action cues may be finer.
            cues = []
            body = re.sub(r"「[^」]*」", "", shot["body"])
            for mark in MARK.finditer(body):
                a = float(mark[1])
                b = float(mark[2]) if mark[2] else None
                if not start <= a <= end or (b is not None and not a < b <= end):
                    errors.append(f"{label} 正文 {mark[0]} 不在本镜内或时窗无效")
                cues.append(f"{offset+a:g}" + (f"–{offset+b:g}" if b is not None else ""))
            if timeline:
                speech = [f"{offset+d['start']:g}–{offset+d['end']:g}" for d in shot["dlg"]]
                extras = "  正文时点 " + "、".join(cues) if cues else ""
                if speech:
                    extras += "  发声 " + "、".join(speech)
                print(f"{label}  {offset+start:g}–{offset+end:g}s  {end-start:g}秒  {shot['title']}{extras}")
        if previous != seg["dur"]:
            errors.append(f"{tag} 末镜终点 {previous:g}s 与段长 {seg['dur']:g}s 不符")
        offset += seg["dur"]

    if total is not None and not math.isclose(offset, total, rel_tol=0, abs_tol=1e-6):
        errors.append(f"全片 {offset:g} 秒与目标 {total:g} 秒不符")
    print(f"{len(segments)} 段，{count} 镜，{offset:g} 秒，共 {sum(sizes)} 个非空白字符，最长段 {max(sizes)} 字符")
    return errors


def main():
    parser = argparse.ArgumentParser(description="核对完整分镜稿的计时。请另跑项目结构检查。")
    parser.add_argument("path", type=Path)
    parser.add_argument("--total", type=float, help="已确定的全片秒数，省略时只统计")
    parser.add_argument("--timeline", action="store_true", help="逐镜显示全片秒数、镜长及镜内标记")
    args = parser.parse_args()
    try:
        errors = review(args.path.read_text(encoding="utf-8-sig"), args.total, args.timeline)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    for error in errors:
        print("! " + error)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only companion to check_segment_prompt.py for a complete episode."""

import argparse
import math
import re
import runpy
from pathlib import Path


CHECKER = Path(__file__).with_name("check_segment_prompt.py")
MARK = re.compile(r"\[(\d+(?:\.\d+)?)s(?:-(\d+(?:\.\d+)?)s)?\]")


def review(text, total=None, timeline=False, cut_total=None, max_chars=None, metadata=None, episode=None):
    project = runpy.run_path(str(CHECKER))
    segments = project["parse"](text, metadata, episode)
    if any(seg.get("metadata_invalid") for seg in segments):
        return [f"第{seg['no']:02d}段 {issue}" for seg in segments for issue in seg["timing_errors"]]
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

    loads = []
    project["review_shots"](segments, loads, errors)
    by_shot = {(r["segment"], r["shot"]): r for r in loads}
    offset = handles = 0.0
    count = 0
    for n, (seg, size) in enumerate(zip(segments, sizes), 1):
        tag = f"第{seg['no']:02d}段"
        if seg["no"] != n:
            errors.append(f"{tag} 段号应为 {n:02d}")
        errors.extend(f"{tag} {message}" for message in seg["timing_errors"])
        if max_chars is not None and size > max_chars:
            errors.append(f"{tag} 共 {size} 个可见字符，超过 {max_chars}")
        for shot in seg["shots"]:
            count += 1
            label = f"{tag}镜头{shot['no']:02d}"
            start, end = shot["start"], shot["end"]
            # 区间已由共用检查器校验，单点动作可以比切点更精细。
            cues = []
            body = re.sub(r"「[^」]*」", "", shot["body"])
            for mark in MARK.finditer(body):
                a = float(mark[1])
                b = float(mark[2]) if mark[2] else None
                cues.append(f"{offset+a:g}" + (f"–{offset+b:g}" if b is not None else ""))
            if timeline:
                speech = [f"{offset+d['start']:g}–{offset+d['end']:g}" for d in shot["dlg"]]
                extras = "  正文时点 " + "、".join(cues) if cues else ""
                if speech:
                    extras += "  发声 " + "、".join(speech)
                cut_end = min(end, seg["dur"] - seg["handle"])
                print(f"{label}  {offset+start:g}–{offset+end:g}s  {end-start:g}秒  {shot['title']}{extras}"
                      f"  成片 {offset-handles+start:g}–{offset-handles+cut_end:g}s")
                if row := by_shot.get((tag, shot["no"])):
                    for read in row.get("screen_reads", []):
                        speakers = "、".join(f"{d['speaker']} {d['start']:g}–{d['end']:g}s" for d in read["readers"])
                        print(f"  {label} {read['kind']} 段内 {read['start']:g}–{read['end']:g}s"
                              f"  可用 {read['usable']:g}s  正文 {read['characters']} 字  {read['mode']} {speakers}".rstrip())
                    gaps = "、".join(f"{a:g}–{b:g}s" for a, b in row["speech_gaps"])
                    if gaps:
                        print(f"  {label} 段内发声间隔 {gaps}")
                    for note in row["notes"]:
                        print(f"  {label} 复核 {note}")
        if timeline and seg["handle"]:
            print(f"  {tag} 段内建议切出 {seg['dur']-seg['handle']:g}s，余量 {seg['handle']:g}s")
        handles += seg["handle"]
        offset += seg["dur"]

    if timeline:
        reading = project["reading_summary"](loads)
        if reading["shots"]:
            print(project["reading_label"](reading))
    if total is not None and not math.isclose(offset, total, rel_tol=0, abs_tol=1e-6):
        errors.append(f"生成 {offset:g} 秒与目标 {total:g} 秒不符")
    cut = offset - handles
    if cut_total is not None and not math.isclose(cut, cut_total, rel_tol=0, abs_tol=1e-6):
        errors.append(f"计划成片 {cut:g} 秒与目标 {cut_total:g} 秒不符")
    print(f"{len(segments)} 段，{count} 镜，生成 {offset:g} 秒，剪辑余量 {handles:g} 秒，计划成片 {cut:g} 秒，"
          f"共 {sum(sizes)} 个非空白字符，最长段 {max(sizes)} 字符")
    return errors


def main():
    parser = argparse.ArgumentParser(description="核对完整分镜稿的计时。请另跑项目结构检查。")
    parser.add_argument("path", type=Path)
    parser.add_argument("--total", type=float, help="生成总秒数，含剪辑余量")
    parser.add_argument("--cut-total", type=float, help="扣除标明的剪辑余量后，目标成片秒数")
    parser.add_argument("--timeline", action="store_true", help="逐镜显示生成时间轴和各段建议切出点")
    parser.add_argument("--max-chars", type=int, help="有明确交付限制时指定单段原稿非空白字符上限")
    parser.add_argument("--metadata", type=Path, help="分镜元数据，默认读取同名 .metadata.json")
    parser.add_argument("--episode", type=int, help="核对集号")
    args = parser.parse_args()
    if args.max_chars is not None and args.max_chars <= 0:
        parser.error("--max-chars 应为正整数")
    try:
        companion = runpy.run_path(str(CHECKER))["companion"]
        errors = review(args.path.read_text(encoding="utf-8-sig"), args.total, args.timeline,
                        args.cut_total, args.max_chars, companion(args.path, args.metadata), args.episode)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    for error in errors:
        print("! " + error)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

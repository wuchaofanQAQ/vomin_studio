#!/usr/bin/env python3
"""把已复核的段级笔记和设计稿配成一份可校验的 JSON。只写本地新文件。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from vomin.design_metadata import FIELD, build_metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path)
    parser.add_argument("--episode", required=True, type=int)
    parser.add_argument("--notes", required=True, type=Path, help="按段排列的已复核笔记数组")
    parser.add_argument("--output", type=Path, help="默认在设计稿同目录另存同名 .metadata.json")
    parser.add_argument("--payload", type=Path, help="可选，另存只包含集号、正文和元数据的写入清单")
    args = parser.parse_args()
    if args.episode <= 0:
        parser.error("集号须为正数")
    output = args.output or args.design.with_suffix(".metadata.json")
    try:
        design = args.design.read_text(encoding="utf-8-sig").strip()
        notes = json.loads(args.notes.read_text(encoding="utf-8-sig"))
        doc = build_metadata(args.episode, design, notes)
        raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        files = [(output, json.dumps(doc, ensure_ascii=False, indent=2))]
        if args.payload:
            payload = [{"episode": args.episode, "分镜设计稿": design, FIELD: raw}]
            files.append((args.payload, json.dumps(payload, ensure_ascii=False, indent=2)))
        if len({p.resolve() for p, _ in files}) < len(files):
            parser.error("写入清单与元数据不能使用同一路径")
        for path, _ in files:
            if path.exists() or not path.parent.is_dir():
                parser.error(f"请使用已有目录中的新文件名，未覆盖 {path}")
        for path, text in files:
            with path.open("x", encoding="utf-8", newline="\n") as out:
                out.write(text + "\n")
            print(path)
        print(f"第 {args.episode} 集 · {len(notes)} 段 · {FIELD} {len(raw)} 字符 · 仅本地")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

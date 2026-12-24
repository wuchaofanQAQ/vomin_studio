#!/usr/bin/env python3
"""离线输出按名称引用、逐段带视频尾缀的分镜稿。输入文件不变。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from vomin.timbre import VoiceLibrary
from vomin.video_prompt import format_design as render_design
from vomin.voice import load_profiles


def format_design(text: str, workspace=None, *, text_voices=False) -> str:
    profiles = load_profiles(workspace) if workspace else None
    library = VoiceLibrary.local(workspace) if workspace and not text_voices else None
    return render_design(text, profiles, library, text_voices=text_voices)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--workspace", type=Path, help="读取项目声音档案和已刷新的音色库缓存")
    parser.add_argument("--text-voices", action="store_true", help="画布未接入样音时，统一用角色档案中的文字底色")
    parser.add_argument("--output", type=Path, help="另存到新文件，省略时打印")
    args = parser.parse_args()
    try:
        result = format_design(args.input.read_text(encoding="utf-8-sig"), args.workspace,
                               text_voices=args.text_voices)
        if args.output is None:
            sys.stdout.write(result)
        else:
            with args.output.open("x", encoding="utf-8", newline="\n") as out:
                out.write(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

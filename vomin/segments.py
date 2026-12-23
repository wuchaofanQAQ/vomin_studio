"""从剧本表的分镜设计稿派生生成段。段正文只在设计稿中维护。"""
from __future__ import annotations

import re

SEG_RE = re.compile(r"^(?:##\s*)?【第(\d+)段｜\[0s-(\d+(?:\.\d+)?)s\]｜(.+?)】\s*$")
SHOT_RE = re.compile(r"^【镜头(\d+)｜\[(\d+(?:\.\d+)?)s-(\d+(?:\.\d+)?)s\]｜(.+?)】\s*$")


def split_design(episode: int, design: str) -> list[dict]:
    """保留每段原文及图号，拒绝错序或损坏的段头，防止两个任务被拼到一起。"""
    lines = design.lstrip("\ufeff").strip().splitlines(keepends=True)
    if not lines:
        return []
    headers = []
    for i, line in enumerate(lines):
        text = line.strip()
        m = SEG_RE.fullmatch(text)
        if m:
            if int(m[1]) != len(headers) + 1:
                raise ValueError(f"第 {episode} 集第 {i+1} 行段号不连续，应为第 {len(headers)+1} 段")
            headers.append((i, m))
        elif re.match(r"^(?:##\s*)?【第[^】]*段", text):
            raise ValueError(f"第 {episode} 集第 {i+1} 行段头无效，请使用【第01段｜[0s-8s]｜标题】")
    if not headers or headers[0][0] != 0:
        raise ValueError(f"第 {episode} 集分镜设计稿缺少开头的【第01段｜[0s-结束秒数s]｜标题】")
    segments = []
    for index, (start, m) in enumerate(headers):
        end = headers[index+1][0] if index+1 < len(headers) else len(lines)
        prompt = "".join(lines[start:end]).strip()
        if not "".join(lines[start+1:end]).strip():
            raise ValueError(f"第 {episode} 集第 {m[1]} 段只有段头")
        segments.append({
            "episode": episode, "shot_id": f"ep{episode:02d}_p{int(m[1]):02d}",
            "title": m[3], "timeline": f"[0s-{m[2]}s]", "prompt": prompt,
            "status": "待生成",
        })
    return segments


def segment_problems(segment: dict) -> list[str]:
    """交付前核实该段能按设计时长提交，避免读错时码后按默认时长计费。"""
    errors = []
    lines = segment["prompt"].splitlines()
    duration = float(SEG_RE.fullmatch(lines[0])[2])
    if duration < 6:
        errors.append("生成段短于 6 秒")
    previous = 0.0
    count = 0
    for line in lines[1:]:
        text = line.strip()
        if re.match(r"^待补\s*[:：]", text):
            errors.append(f"资产尚未就绪，{text}")
        if not text.startswith("【镜头"):
            continue
        m = SHOT_RE.fullmatch(text)
        if not m:
            errors.append(f"无效镜头时间码 {text[:50]}")
            continue
        count += 1
        start, end = float(m[2]), float(m[3])
        if int(m[1]) != count or start != previous or end <= start:
            errors.append(f"镜头 {m[1]} 编号或时间不连续")
        if not all((t * 2).is_integer() for t in (start, end)):
            errors.append(f"镜头 {m[1]} 时间未对齐 0.5 秒")
        previous = end
    if not count or previous != duration:
        errors.append(f"末镜终点 {previous:g}s 与段长 {duration:g}s 不符")
    return errors

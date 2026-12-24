"""分镜元数据只供制作管理。模型只读各段 prompt，不接收本字段的文本。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .segments import SHOT_RE, WINDOW_RE, inspect_timing, split_design

FIELD = "分镜元数据"
VERSION = "1.0"
FOCUS = ("performance_focus", "continuity", "review_focus")
KEYS = {"id", "cut_at", "director_intent", *FOCUS}
LEGACY = re.compile(r"(\[\d+(?:\.\d+)?s-\d+(?:\.\d+)?s\])\s*留作剪辑余量(?:[，,。 ]\s*)?")
ADMIN = re.compile(r"剪辑余量|建议(?:剪辑点|切出)|(?:程序|生产)预检[：:]|"
                   r"【?(?:分镜元数据|复核记录|导演意图|人工验收|审核重点|验收重点|剪辑说明|切出点)\s*[】：:]|"
                   r'\b(?:cut_at|design_hash|prompt_hash|shot_loads|reading_summary|screen_reads|speech_gaps|speech_windows|director_intent|performance_focus|review_focus|continuity)\b"?\s*[:：=]')


def needs_metadata(shots):
    """已采用新版段格式的在线稿要有配对数据。旧稿可先读取，再迁移。"""
    return any("【本段终态】" in s["prompt"] and "留作剪辑余量" not in s["prompt"]
               and "【参考图映射】" not in s["prompt"] for s in shots)


def model_text(text: str) -> str:
    """兼容历史余量标注，保留动作时码和可拍内容。台词和画面原文不改动。"""
    parts = re.split(r"(「[^」\n]*」)", text)
    for i in range(0, len(parts), 2):
        parts[i] = LEGACY.sub(r"\1 ", parts[i])
        if match := ADMIN.search(parts[i]):
            raise ValueError(f"提示词含制作管理信息“{match[0]}”，请移入{FIELD}")
    return "".join(parts)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 键重复 {key}")
        result[key] = value
    return result


def decode(raw):
    data = json.loads(raw, object_pairs_hook=_unique) if isinstance(raw, str) else raw
    if not isinstance(data, dict):
        raise ValueError("须提供 JSON 对象")
    return data


def _hash(text):
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def design_hash(shots):
    return _hash("\n\n".join(s["prompt"] for s in shots))


def _entry_issues(entry, shot):
    prompt = shot["prompt"]
    if set(entry) != KEYS | {"prompt_hash"}:
        yield "条目字段与 1.0 版不符，请核对导演意图、表演重点、连续性和验收重点"
    intent = entry.get("director_intent")
    if not isinstance(intent, str) or not intent.strip():
        yield "director_intent 须为非空文字"
    for field in FOCUS:
        values = entry.get(field)
        if not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values):
            yield f"{field} 须为文字数组，无适用项写 []"
    try:
        if model_text(prompt) != prompt:
            yield "新版正文不要保留剪辑余量标签，切点仅存 cut_at"
    except ValueError as exc:
        yield str(exc)
    cut = entry.get("cut_at")
    if type(cut) not in (int, float) or not 0 < cut <= float(WINDOW_RE.fullmatch(shot["timeline"])[2]) or cut * 2 % 1:
        yield "cut_at 须为按 0.5 秒对齐的正数"
        return
    frames = [m for line in prompt.splitlines() if (m := SHOT_RE.fullmatch(line.strip()))]
    if not frames or not float(frames[-1][2]) < cut <= float(frames[-1][3]):
        yield "cut_at 必须落在末镜起点之后且不晚于段尾"
    for message in inspect_timing(prompt, cut_at=cut)[0]:
        yield message


def bind_metadata(shots, raw):
    """先按整集核对，再筛单段。只挂接可信的数值和诊断，不复制导演笔记。"""
    if not shots:
        raise ValueError("分镜元数据没有对应的设计稿")
    for shot in shots:
        shot.pop("cut_at", None)
        shot.pop("metadata_issues", None)

    def issue(shot, message):
        shot.setdefault("metadata_issues", []).append(f"{FIELD}：{message}")

    try:
        if isinstance(raw, str) and not raw.strip():
            raise ValueError("当前分镜缺少配套数据，请核对正文和分段切点后补齐")
        doc = decode(raw)
        if set(doc) != {"version", "episode", "design_hash", "segments"} or doc.get("version") != VERSION:
            raise ValueError("顶层字段或版本不符，需 version 1.0、episode、design_hash、segments")
        if type(doc["episode"]) is not int or doc["episode"] != shots[0]["episode"]:
            raise ValueError("集号与设计稿不符")
        rows = doc["segments"]
        if (not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows)
                or [r.get("id") for r in rows] != [s["shot_id"] for s in shots]):
            raise ValueError("段号须逐段对应，不能缺段、重复、错序或跨集")
        changed = {i for i, (shot, row) in enumerate(zip(shots, rows))
                   if row.get("prompt_hash") != _hash(shot["prompt"])}
        if not changed and doc["design_hash"] != design_hash(shots):
            raise ValueError("整集指纹不一致，请复核来源")
    except (ValueError, RecursionError) as exc:
        for shot in shots:
            issue(shot, str(exc))
        return

    for i, (shot, row) in enumerate(zip(shots, rows)):
        if i in changed:
            issue(shot, "该段正文指纹已变，原切点失效，请复核本段")
            continue
        for msg in _entry_issues(row, shot):
            issue(shot, msg)
        for neighbor in (i-1, i+1):
            if neighbor in changed:
                issue(shot, f"与 {shots[neighbor]['shot_id']} 的接镜待复核")
        if "metadata_issues" not in shot:
            shot["cut_at"] = row["cut_at"]


def require_valid(shots, raw):
    bind_metadata(shots, raw)
    issues = [f"{s['shot_id']} {m}" for s in shots for m in s.get("metadata_issues", [])]
    if issues:
        raise ValueError("\n".join(issues))


def build_metadata(episode, design, notes):
    """只给审核过的逐段笔记生成指纹。读取或预检绝不替过期数据重新签名。"""
    shots = split_design(episode, design)
    if not isinstance(notes, list) or len(notes) != len(shots):
        raise ValueError("逐段笔记数量与分镜不一致")
    entries = []
    for shot, row in zip(shots, notes):
        if not isinstance(row, dict) or set(row) != KEYS:
            raise ValueError(f"{shot['shot_id']} 需要以下笔记字段 {sorted(KEYS)}")
        entries.append({**row, "prompt_hash": _hash(shot["prompt"])})
    doc = {"version": VERSION, "episode": episode, "design_hash": design_hash(shots), "segments": entries}
    require_valid(shots, doc)
    return doc


def load_draft(episode, path, metadata=None):
    raw = companion(path, metadata)
    shots = split_design(episode, Path(path).read_text(encoding="utf-8-sig"))
    if raw is not None:
        bind_metadata(shots, raw)
    return shots


def companion(path, metadata=None):
    """design.txt 默认配对同目录 design.metadata.json。显式给出的路径不能回退。"""
    source = Path(metadata) if metadata is not None else Path(path).with_suffix(".metadata.json")
    if metadata is None and not source.exists():
        return None
    return source.read_text(encoding="utf-8-sig")

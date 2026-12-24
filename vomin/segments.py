"""从剧本表的分镜设计稿派生生成段。段正文只在设计稿中维护。"""
from __future__ import annotations

import re

SEG_RE = re.compile(r"^(?:##\s*)?【第(\d+)段｜\[0s-(\d+(?:\.\d+)?)s\]｜(.+?)】\s*$")
SHOT_RE = re.compile(r"^【镜头(\d+)｜\[(\d+(?:\.\d+)?)s-(\d+(?:\.\d+)?)s\]｜(.+?)】\s*$")
WINDOW_RE = re.compile(r"\[(\d+(?:\.\d+)?)s-(\d+(?:\.\d+)?)s\]")
POINT_RE = re.compile(r"\[(\d+(?:\.\d+)?)s\]")


def split_design(episode: int, design: str) -> list[dict]:
    """保留每段原文、资产锚点及视频尾缀，拒绝错序或损坏的段头，防止两个任务被拼到一起。"""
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
    prompt = segment["prompt"]
    from .design_metadata import model_text
    errors, _ = inspect_timing(prompt, cut_at=segment.get("cut_at"))
    errors.extend(segment.get("metadata_issues", []))
    try:
        model_text(prompt)
    except ValueError as exc:
        errors.append(str(exc))
    # 保持既有编号稿和旧版片段可读，正式新稿须逐段带齐视频尾缀。
    from .video_prompt import SUFFIX_START, prompt_problems
    if SUFFIX_START.search(prompt) or ("【本段终态】" in prompt and "【参考图映射】" not in prompt):
        errors.extend(prompt_problems(prompt))
    for text in prompt.splitlines():
        if re.match(r"^\s*待(?:补|出图)\s*[:：]", text):
            errors.append(f"资产尚未就绪，{text.strip()}")
    return errors


def inspect_timing(prompt: str, *, cut_at: float | None = None) -> tuple[list[str], float]:
    """校验单段生成时码，返回问题和显式标明的可剪秒数。旧稿可读，不自动取整。"""
    lines = prompt.strip().splitlines()
    header = SEG_RE.fullmatch(lines[0].strip()) if lines else None
    if not header:
        return ["段头时间码无效"], 0.0
    errors = []
    duration = float(header[2])
    if not duration.is_integer():
        errors.append(f"生成段总时长 {header[2]}s 必须是整数秒（含剪辑余量）")
    if duration < 6:
        errors.append("生成段短于 6 秒")
    previous = 0.0
    count = 0
    shot = tail = None
    speech_end = 0.0
    prior_voice = {}
    invalid_tail = False
    in_base = False
    for line in lines[1:]:
        text = line.strip()
        if text.startswith("【本段"):
            shot = None
            in_base = text.startswith("【本段整体基准】")
        if text.startswith("【镜头"):
            in_base = False
            shot = SHOT_RE.fullmatch(text)
            if not shot:
                errors.append(f"无效镜头时间码 {text[:50]}")
                continue
            count += 1
            start, end = float(shot[2]), float(shot[3])
            if int(shot[1]) != count or start != previous or end <= start:
                errors.append(f"镜头{shot[1]} 编号或时间不连续，或时长无效")
            if not all((t * 2).is_integer() for t in (start, end)):
                errors.append(f"镜头{shot[1]} 时窗 [{shot[2]}s-{shot[3]}s] 起止须对齐 0.5 秒")
            previous = end
            continue
        if not (shot or in_base):
            continue
        # 单点可细分，但不能跑出所属镜。原台词、屏幕字不是调度指令。
        body = re.sub(r"「[^」]*」", "", text)
        lo, hi = (start, end) if shot else (0.0, duration)
        scope = f"镜头{shot[1]}" if shot else "整体基准"
        for mark in POINT_RE.finditer(body):
            if not lo <= float(mark[1]) <= hi:
                errors.append(f"{scope} 动作时点 {mark[0]} 不在 {lo:g}–{hi:g}s 内")
        for mark in WINDOW_RE.finditer(body):
            a, b = float(mark[1]), float(mark[2])
            after = body[mark.end():].lstrip()
            speech = shot and mark.start() == 0 and after.startswith("，")
            kind = "发声" if speech else "正文"
            label = f"{scope} {kind}时窗 {mark[0]}"
            if not all((t * 2).is_integer() for t in (a, b)):
                errors.append(f"{label} 起止须对齐 0.5 秒")
            if not lo <= a < b <= hi:
                errors.append(f"{label} 超出范围 {lo:g}–{hi:g}s 或时窗无效")
            if speech:
                # 单镜可有多条发声行。逐人核对，不能挤占同一声部已用的时间。
                from .voice import parse_delivery
                delivery = parse_delivery(text)
                if delivery:
                    who = delivery.speaker
                    if a < prior_voice.get(who, 0):
                        errors.append(f"{scope}【{who}】同一说话人的发声时窗重叠或倒序 {mark[0]}")
                    prior_voice[who] = max(b, prior_voice.get(who, 0))
                speech_end = max(speech_end, b)
            elif shot and after.startswith("留作剪辑余量"):
                if tail is not None:
                    errors.append("同一段只能标一次剪辑余量")
                    invalid_tail = True
                if not lo <= a < b <= hi or not all((t * 2).is_integer() for t in (a, b)):
                    invalid_tail = True
                tail = (count, a, b)
    if not count or previous != duration:
        errors.append(f"末镜终点 {previous:g}s 与段长 {duration:g}s 不符")
    if cut_at is not None:
        if tail is not None:
            errors.append("切点来源重复，请移除镜头中的剪辑余量标签")
        if speech_end > cut_at:
            errors.append(f"发声到 {speech_end:g}s，侵入 {cut_at:g}s 起的剪辑余量")
        return errors, duration - cut_at if not errors else 0.0
    if tail is None:
        return errors, 0.0
    index, cut, stop = tail
    if index != count or stop != duration:
        errors.append("剪辑余量须在末镜并持续到段尾")
    if speech_end > cut:
        errors.append(f"发声到 {speech_end:g}s，侵入 {cut:g}s 起的剪辑余量")
    # 无关镜头的错误不改变独立标明的切点，避免再误报成片时长。
    valid = not invalid_tail and index == count and stop == duration and speech_end <= cut
    return errors, stop - cut if valid else 0.0

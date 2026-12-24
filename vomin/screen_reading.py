"""从镜内实物文字和发声行复核读信。提示读屏负担，不凭篇幅替角色开口。"""
from __future__ import annotations

import re

from .shot_load import MARK

QUOTED = re.compile(r"「([^」\n]+)」")
SIGN = re.compile(r"门牌|招牌|路牌|标牌|铭牌|金属牌|指示牌")
MEDIA = re.compile(r"屏|手机|微信|短信|会话|气泡|消息|邮件|便签|信纸|书信|遗嘱|纸条|信笺|信上|聊天记录")
HEADER = re.compile(r"(?:发[件信]人|联系人|昵称|时钟|时间戳|系统时间|顶栏|标题)(?:姓名|名|一栏)?(?:显示|写着)?[为是：:\s]*$")
READ = re.compile(r"读信|读消息|读短信|画外代读|画外朗读")
SILENT = re.compile(r"无人代读|不(?:要|作|做)?代读|不配读|只默读|(?:无|没有)读信声|不读出声|不出声地读")
AUDIENCE = re.compile(r"(?:只|仅)(?:给|供|让|有)?观众|观众独享|观众专属")
# 只有明确要求逐条照读时才把漏读、顺序和标点差异作为硬错误。节选和声桥另核。
FULL = re.compile(r"(?<!不)(?<!不要)(?<!无需)(?<!禁止)(?:逐条照读|逐字照读|照读全文)")
PLAYBACK = re.compile(r"(?:手机|扬声器|听筒)(?:里|中|正在|开始)?(?:外放|传出|播出|播放)|按下播放|点开语音")
HEARS = re.compile(r"(?<!观众)(?<!不)(?<!没)(?<!未)听(?:到|见|清)[^。，！？]{0,8}(?:读信声|代读声)|"
                   r"(?:张嘴|开口|对着口型)跟读|嘴唇跟着(?:读|动)")


def _groups(body, start, end, cut):
    """明确的区间优先于区间内的单点。引号内的时码和导演用语一律作为原文。"""
    clean = QUOTED.sub(lambda m: " " * len(m[0]), body)
    marks = list(MARK.finditer(clean))
    groups = {}
    index = 0
    for token in QUOTED.finditer(body):
        while index < len(marks) and marks[index].start() < token.start():
            index += 1
        mark = marks[index - 1] if index else None
        left = float(mark[1]) if mark else start
        timed = bool(mark and mark[2])
        right = float(mark[2]) if timed else (float(marks[index][1]) if index < len(marks) else end)
        key = left, min(end, right), timed
        before = clean[max(0, token.start()-20):token.start()]
        label = "栏位" if HEADER.search(before) else "正文"
        groups.setdefault(key, []).append((label, token[1]))
    for (a, b, explicit), items in groups.items():
        yield {"start": a, "end": b, "explicit": explicit, "usable": max(0, min(b, cut)-a),
               "fields": [t for k,t in items if k == "栏位"],
               "texts": [t for k,t in items if k == "正文"], "readers": []}


def review_screen(body, base, start, end, cut, lines):
    """返回各可读区间、可确定的矛盾及需原速核实的提醒。"""
    visible = QUOTED.sub("", body)
    reads, errors, notes = [], [], []
    declared = [d for d in lines if "画外读信" in d.cue or
                (d.mode == "画外音" and READ.search(d.cue + d.mode))]
    silent = bool(SILENT.search(visible))
    full = bool(FULL.search(visible))
    described = bool(READ.search(SILENT.sub("", visible)) or full)
    if not (MEDIA.search(visible) or SIGN.search(visible) or declared or described):
        return reads, errors, notes
    sign = bool(SIGN.search(visible) and not MEDIA.search(visible))
    reads = list(_groups(body, start, end, cut))
    if not reads:
        if full:
            errors.append("读屏 明示照读但镜内缺少用「」标出的可见原文")
        elif declared:
            notes.append("读屏 有读信行但本镜没有可见原文，核对是否为跨镜续读")
        return reads, errors, notes

    readers = []
    for d in lines:
        matches = [r for r in reads if d.text in r["texts"]]
        if d not in declared and not (d.mode == "画外音" and matches):
            continue
        readers.append(d)
        if d.mode != "画外音":
            errors.append(f"读屏 【{d.speaker}】画外读信须用画外音声类，核对现场对白与心声")
        if not matches:
            if not full:
                notes.append(f"读屏 【{d.speaker}】读信与本镜可见原文不完全一致，核对节选、改字或跨镜")
            continue
        group = next((r for r in matches if r["start"] <= d.start and d.end <= r["end"]), matches[0])
        group["readers"].append({"speaker": d.speaker, "start": d.start, "end": d.end})
        if d.start < group["start"] or d.end > group["end"]:
            notes.append(f"读屏 【{d.speaker}】发声未落在对应亮字区间，核对提前泄露或跨镜声桥")
    if full and [d.text for d in readers] != [t for r in reads for t in r["texts"]]:
        errors.append("读屏 明示照读的发声行与可见正文不符，核对漏读、顺序、标点及误读栏位")
    if described and not readers and not full:
        notes.append("读屏 镜内写了读信，未见对应画外音行，核对是否漏写发声")
    if readers:
        context = base + visible + "".join(d.cue for d in readers)
        if silent and (declared or full):
            errors.append("读屏 同镜明确不代读却有读信声，核对留白")
        elif silent:
            notes.append("读屏 声音与留白文字相同，确认是否有意重复")
        if not AUDIENCE.search(context):
            notes.append("读屏 标明读信谁能听见，区分观众听见与现场播放")
        elif PLAYBACK.search(visible) or HEARS.search(visible):
            notes.append("读屏 观众独享的读信疑似变为手机播放、口型跟读或现场听见")
        if re.search(r"读屏[^。；]{0,12}只留(?:现场|环境|底声)|全段无人声", base):
            notes.append("读屏 整体基准要求只留现场声，核对与读信声的矛盾")
    for r in reads:
        seconds = r["usable"]
        count = sum(len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", t)) for t in r["texts"])
        r["kind"] = "实物标识" if sign else "读屏"
        r["mode"] = ("画外读信" if r["readers"] else "明确留白" if silent else
                     "核对读法" if readers or described else "不代读")
        r["characters"] = count
        if sign:
            continue
        if not r["explicit"]:
            notes.append("读屏 稳定区间未明示，核对翻屏、遮挡和对焦后实际可读时间")
        if not seconds or count > 6 * seconds:
            notes.append(f"读屏 {count} 字仅有 {seconds:g} 秒，扣除余量后核对手机实速可读性")
        if not silent and not described and not r["readers"] and count and (
                seconds >= 4 or count >= 16 or len(r["texts"]) >= 2):
            notes.append(f"读屏 {seconds:g} 秒、{len(r['texts'])} 条、{count} 字，评估发件人画外读信或有意留白，保留现场声")
    return reads, errors, notes


def reading_summary(loads):
    """按本次所选镜头的剪后顺序计时。取明示区间的并集，不把单点估算作稳定阅读。"""
    spans, shots, voiced = [], 0, 0
    offset = 0.0
    for row in loads:
        reads = [r for r in row.get("screen_reads", []) if r["kind"] == "读屏"]
        shots += bool(reads)
        voiced += any(r["readers"] for r in reads)
        label = f"{row['segment']}镜头{row['shot']:02d}"
        for read in reads:
            if not read["explicit"] or not read["usable"]:
                continue
            a = offset + read["start"] - row["start"]
            b = a + read["usable"]
            if spans and spans[-1]["shot"] == label and a <= spans[-1]["end"]:
                spans[-1]["end"] = max(spans[-1]["end"], b)
            else:
                spans.append({"shot": label, "start": a, "end": b})
        offset += row["usable"]
    total = sum(s["end"]-s["start"] for s in spans)
    gaps = [{"from": a["shot"], "to": b["shot"], "seconds": b["start"]-a["end"]}
            for a, b in zip(spans, spans[1:]) if a["shot"] != b["shot"]]
    return {"shots": shots, "voiced_shots": voiced, "seconds": round(total, 3), "spans": spans,
            "closest": min(gaps, key=lambda p: p["seconds"], default=None)}


def reading_label(summary):
    msg = (f"读屏 {summary['shots']} 镜，含画外读信 {summary['voiced_shots']} 镜，"
           f"明示可读区间剪后合计 {summary['seconds']:g} 秒")
    gap = summary["closest"]
    if gap:
        msg += f"。最短间隔 {gap['seconds']:g} 秒（{gap['from']} → {gap['to']}），复核连续阅读负担"
    return msg

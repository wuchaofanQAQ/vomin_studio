"""声画表演文字检查。整集验收会拦截缺失或退化的演法，具体语境另行复核。"""
from __future__ import annotations

import re

# 只筛可读标点。普通句号、问号及“？！”等组合都可能是有意识的语气选择。
HOLD = re.compile(r"…+|\.{3,}|。{2,}|[～~]+|—{2,}")
MARK = re.compile(r"\[(\d+(?:\.\d+)?)s(?:-[\d.]+s)?\]")
WORD = re.compile(r"(?:说到|念到|问到|喊到|重读|咬重|重音落在|接上|接出)[了着]?\s*“([^”]+)”")
HEARD = re.compile(r"(?:听见|听到|听清)[了着]?\s*“([^”]+)”")
GESTURE = re.compile(r"眉|(?<!齐)眼(?!高|平)|眸|目光|视线|瞳|睫|唇|嘴|腮|下巴|下颌|喉|鼻翼|呼吸|"
                     r"(?<![过齐])肩|手指|指尖|攥|握紧|抬头|侧头|垂头|转身|后退|一缩|一颤|笑意")
LATE = re.compile(r"(?:说完|问完|喊完|骂完|台词结束|整句落完)(?:了|话|整句|之后|以后|后|，|\s){0,5}才(?:开始|露出|有了|做出|挑|皱|抬|瞪|睁|变脸|笑|哭|绷|收|动|张嘴)")
EARLY = re.compile(r"(?:还没开口|尚未开口|开口前|话还没出口|台词开始前)[^。]{0,14}(?:就|已)[^。]{0,6}(?:听见|听到|答话|回答|回应|听完|接话)")
LIP = re.compile(r"(?:对口[型形]|张嘴跟读|开口念|开口说|逐字跟读|(?:嘴唇|双唇|口型|嘴巴|唇形)[^。，]{0,10}(?:一张一合|跟读|开合|对词|同步|翕动|蠕动))")


# 只排除独立的声类和位置，避免把“门内故意装凶”等表演短语一并删去。
CHANNEL = re.compile(r"OS|内心独白|对白|旁白|画外(?:音|读信)?|电话(?:里|音)?|门[内外]|正前近声|"
                     r"画[左右上下](?:[上下]方|方)?(?:门[内外]|门板后|柜台后)?", re.I)
# 反向筛查已知的纯技术写法，不要求作者从情绪词表里挑词。
TECHNICAL = re.compile(
    r"(?:“[^”]+”字?|第[一二三]个.|最后(?:一?个|的).|[首末尾]字|[首尾]音|[前后]半句?|"
    r"[前后]句|字头|语速|音量|重音|语气|声量|声线|[\u4e00-\u9fff]字|"
    r"一句赶一句|一口气|连读|连着说|接上句|紧接前句|不换气|轻声|低声|气声|"
    r"短促|催问|反问|抢半拍|开口|问句|稍顿|短挑|轻挑|上挑|上扬|拔高|压低|"
    r"重读[\u4e00-\u9fff]?$|重读|落重|咬重|咬紧|放轻|轻落|落稳|落平|收住|截断|一带而过|"
    r"停顿?(?:半|一|\d+(?:\.\d+)?)(?:秒|拍|s)|[快慢轻重短高低先再稍很的地])"
)
LABEL = re.compile(r"愤怒|生气|担心|无奈|害怕|伤心|高兴|焦急|难过|不耐烦|紧张|悲伤|激动|情绪复杂|有情绪|有感情")


def cue_beats(cue):
    """常规剧本括号用句号分开转折。每拍首个非声源短语可直接带进分镜。"""
    beats = []
    for beat in re.split(r"[。；;]", cue):
        parts = [s for s in map(str.strip, re.split(r"[，,]", beat)) if s and not CHANNEL.fullmatch(s)]
        if parts:
            beats.append(parts)
    return beats


def cue_issues(cue):
    """仅提示有明确证据的退化，未命中不等于演法成立。"""
    beats = cue_beats(cue)
    if not beats:
        return ["缺少表演提示，补一句角色当下怎么对人说"]
    issues = []
    for parts in beats:
        if all(not TECHNICAL.sub("", p).strip() for p in parts):
            issues.append(f"疑似只写读法「{'，'.join(parts)}」，核对说给谁、想做什么")
        elif all(LABEL.fullmatch(word) for p in parts for word in re.split(r"[、又和]", p)):
            issues.append(f"疑似只列情绪「{'，'.join(parts)}」，补听得见的发声动作")
    return issues


def compare_cues(source, windows):
    """新稿按顺序保留每拍的核心演法。只在本句括号内比对，不借用镜头正文或别句。"""
    expected = [parts[0] for parts in cue_beats(source)]
    if not expected:
        return []  # cue_issues 已单报剧本缺演法
    actual = [[parts[0] for parts in cue_beats(cue)] for cue in windows]
    # 分窗与表演拍一一对应时，不能把转折全塞进第一窗。连续跨镜可只在起声处定调。
    if len(expected) == len(actual):
        return [f"第{i}窗未保留剧本演法「{phrase}」" for i, (phrase, beat) in
                enumerate(zip(expected, actual), 1) if not beat or phrase != beat[0]]
    if not actual or not actual[0] or expected[0] != actual[0][0]:
        return [f"第1窗未保留剧本演法「{expected[0]}」"]
    ordered = [part for beat in actual for part in beat]
    stream = iter(ordered[1:])
    for phrase in expected[1:]:
        if phrase not in stream:
            return [f"未按原顺序保留剧本演法「{phrase}」"]
    return []


def punctuation_notes(entries):
    """按角色记录连续三处同类强标点。输入不包括字幕和镜头正文。"""
    streaks = {}
    notes = []
    for speaker, at, text, cue in entries:
        prefix = f"{at}【{speaker}】"
        if re.search(r"\.{3,}|。{2,}|(?<!…)…(?!…)", text):
            notes.append(prefix + "省略号写法不统一，中文停顿可用「……」，保留指定原文")
        if re.search(r"([！!？?～~])\1|[!?？！]{3,}|…{3,}", text):
            notes.append(prefix + "标点堆叠，复核是否有意拉长或加重")
        if re.search(r"[～~…]$", text) and re.search(r"戛然而止|短促截断|干脆截断|不留尾音|立即收死", cue):
            notes.append(prefix + "句尾延音或省略与截断读法可能冲突")
        if re.search(r"[？?]$", text) and re.search(r"平铺直叙|纯陈述|毫无疑问的陈述", cue):
            notes.append(prefix + "问号与陈述读法可能冲突，确认是否刻意反问")
        if re.search(r"[！!]$", text) and re.search(r"全程平淡|平静陈述|毫无起伏", cue):
            notes.append(prefix + "叹号与平叙读法可能冲突，确认是否刻意克制")
        if re.search(r"…|\.{3,}", text) and re.search(r"全句不停|全程连读|一气呵成|中间不停", cue):
            notes.append(prefix + "省略号与全句不停的读法可能冲突")
        if re.search(r"[^，。？！…\s]，[^，。？！…\s]，[^，。？！…\s](?:[。？！]|$)", text) and re.search(
                r"连读|连说|连着|挨紧|后两字咬紧", cue):
            notes.append(prefix + "连续单字逗号与连读可能冲突，确认真正停在哪个字后")
        kind = next((label for label, pattern in (
            ("叹号", r"[！!]$"), ("拖音", r"[～~]$"), ("省略", r"…$|\.{3,}$")
        ) if re.search(pattern, text)), None)
        previous, count = streaks.get(speaker, (None, 0))
        count = count + 1 if kind == previous else 1
        if kind and count == 3:
            notes.append(prefix + f"连续三处以{kind}收尾，复核是否每句都需要同样的力度或停连")
        streaks[speaker] = kind, count
    return notes


def action_notes(body):
    """只匹配明确先后措辞，留给人区分有意延迟、抢话和错误抢拍。"""
    notes = []
    if LATE.search(body):
        notes.append("台词结束才出现表演，确认是刻意迟疑还是缺少开口前或句中的反应")
    if EARLY.search(body):
        notes.append("听者疑似提前反应，核对是否已有其他可见或可听的起因")
    return notes


def _lip_motion(body, speaker):
    # 同镜可能有旁人发言。带姓名时按最近的角色标记归属，排除否定描述。
    for clause in re.split(r"[。，、；\n]", body):
        for m in LIP.finditer(clause):
            names = re.findall(r"【([^】]+)】", clause[:m.start()])
            if names and names[-1] != speaker:
                continue
            if not re.search(r"不(?:再|要|用)?$|未$|没有$|避免$|禁止$|无需$|别$|无须$", clause[:m.start()]) and not re.search(
                    r"不|没有|未|避免|禁止|无需|无须", m[0]):
                return True
    return False


def shot_notes(at, body, lines):
    """用本镜正文与独立发声行交叉核对，不把镜头标题、屏幕文字、终态当作表演。"""
    body = re.sub(r"「[^」]*」", "", body)
    notes = [f"{at} {msg}" for msg in action_notes(body)]
    for line in lines:
        prefix = f"{at}【{line.speaker}】"
        if line.mode in ("OS", "内心独白") and _lip_motion(body, line.speaker):
            notes.append(prefix + "内心独白疑似出现说话口型，核对人物及发声时段")
        if line.mode == "对白" and not GESTURE.search(body):
            notes.append(prefix + "画内对白缺少可见表演线索，核对景别、表情或动作")
        for word in re.findall(r"“([^”]+)”", line.cue):
            if word not in line.text:
                notes.append(prefix + f"读法标出的“{word}”不在本句，核对重音落字")
            elif line.mode == "对白" and word not in body and re.search(r"重读|落重|咬重|重音", line.cue):
                notes.append(prefix + f"未找到重读词“{word}”相应的动作，核对是否由对手或画外反馈承接")
    # 按显式的字词或发声动作匹配，普通手势、收口和无声余韵允许落在时窗外。
    for match in MARK.finditer(body):
        time = float(match[1])
        clause = re.split(r"[。！？\n\[]", body[match.end():], maxsplit=1)[0].strip()
        heard = HEARD.search(clause)
        if heard:
            cues = [d for d in lines if heard[1] in d.text and d.mode not in ("OS", "内心独白")]
            if cues and time < min(d.start for d in cues):
                notes.append(f"{at} {match[0]} 听者反应早于“{heard[1]}”所在的发声时窗")
        word = WORD.search(clause)
        if word:
            candidates = [line for line in lines if word[1] in line.text]
        elif re.match(r"(?:【[^】]+】|他|她)?(?:才|开始|突然|随即|终于)?(?:开口|出声|发声|问话传来|心声响起)", clause):
            candidates = lines
        else:
            continue
        if candidates and not any(d.start <= time < d.end for d in candidates):
            notes.append(f"{at} {match[0]} 的发声动作在相应台词时窗外，核对起声和重音")
        elif not candidates and word:
            notes.append(f"{at} 正文提到“{word[1]}”的读法，本镜没有对应的发声文字")
    return notes

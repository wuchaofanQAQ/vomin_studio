"""导演实速复核。按镜头、镜内局部时窗给出文字证据，不用字数推算表演时间。"""
from __future__ import annotations

import re

MARK = re.compile(r"\[(\d+(?:\.\d+)?)s(?:-(\d+(?:\.\d+)?)s)?\]")
# 类别仅用于筛查。小动作、接触、重心转换依次占 1、2、3 个相对负荷单位。
WEIGHT = {"重心": 3, "操作": 2, "反应": 1, "机位": 2}
EVENT = re.compile(
    r"(?P<重心>站起(?:身|来)?|起身|坐下|蹲下|跪下|转过身|转身|弯腰|俯身|起跳|跳下|落地|踩实|跨进|跨出|跪倒|迈出|退开|扑向|"
    r"退后|后撤一步|后退|急退|退进|冲出|冲进|冲上|跑到|走到|转头回身|迈步|跨过|越过门槛|挥剑|踢出|扑倒|翻滚)"
    r"|(?P<操作>松开|松手|伸手|伸出|抽出|掏出|拔出|接住|接过|换手|握实|握住|扣住|攥紧|按下|捡起|拾起|"
    r"抛出|扔出|递出|递给|接稳|拔刀|挥刀|劈下|推开|拉开|关上|开门|关门|打开|合上|拉起|举起|放下|放回|翻开|翻转|翻向|弹开|甩一下|压下|抽回|卸力|离柄|缩回|握拳|摊平|点中|点进|转回|抽机|按住|松指|抬手|勾住|松脱|压住|抵上|扣紧|提起|摔门|缩手|甩开|抽走|转向|抓住|挥出|撒手|弹回|塞回|挪开|贴上|抡起|猛拉|捏住|轻点|敲击)"
    r"|(?P<反应>抬眼|垂眼|抬头|低头|回头|睁眼|闭眼|皱眉|挑眉|转头|点头|摇头|眨眼|肩头一缩|肩膀一缩|张嘴|抿回|眼睛.{0,2}睁开|下巴一收|一颤|合唇|吸气|呼气|下巴一挑|眉心一紧|抿嘴|合拢嘴唇)"
    r"|(?P<机位>环绕|横移|平移|侧移|绕拍|推近|推进|前推|缓推|后撤|拉远|后拉|跟拍|跟移|上摇|下摇|俯摇|移焦|转焦|升降|甩镜)")
STATIC = re.compile(r"(?:不再|不必|不用|不能|没有|禁止|避免|无需|未曾|从未|始终|仍然|一直|"
                    r"不要|无需再|尚未|还没|已经|看着|等着|省去|不|没|未|仍|已|还)(?:再|去|能|在|正|会|向前|向后)?$")
SIMULTANEOUS = re.compile(r"同时|同步|一边|并行|一面|一起|伴随")
SEQUENCE = re.compile(r"随后|接着|紧接|然后|最后|之后|接下来|才|再|继而|接连")
HOLD = re.compile(r"沉默|无言|静候|不动|停住|静止|没响起|没听见|没有回答|屏住|闭口|闭嘴|等她|等他|停半拍|不作声|没开口")
ENDPOINT = re.compile(r"露出|显出|看清|收进|纳入|落到|落在|落幅|定在|停在|收稳|到位|揭开|露出来|同框|入框|退出画|出画|入画|保持.{0,7}(?:画|位置|清晰)|跟住|对准")
TRANSLATE = re.compile(r"平移|缓推|横移|侧移|环绕|绕拍|跟移|后拉|后撤|拉远|推近|推进|前推")
DEPTH = re.compile(r"前景|近处|近侧|后景|远处|背景|掠过|遮挡|挡住|让出|遮住|视差|画边|从.{1,8}后面")
IMPACT = re.compile(r"(?:砸|碰|击|撞|摔|斩)(?:上|中|到|在|向|落|实|断|碎)|撞击|重重落地")
FEEDBACK = re.compile(r"响|声|震|颤|弹|晃|偏|退|压|凹|碎|裂|扬|抖|余|散|摇|倒下|停住|变形|弯|传到|传来|切在|切出|切断")
BRIDGE = re.compile(r"接上|接前|接着|接出|接续|紧接|连着|接得|同一句|同一口气|一口气|不换气|不断|不重起|不重新|不停顿|延续|续上|接住")
EYE = re.compile(r"眼|抬头|低头|目光|视线|脸|肩|眉|唇|嘴|手|呼吸|脚|轮|门|指|下巴|衣|风|声|光|背|屏")


def windows(start, end, body):
    """单点到下一标记，区间不挪用后面空白。时码前是起幅和未单独标时的动作。"""
    cursor, left, stop = 0, start, end
    for mark in MARK.finditer(body):
        right = float(mark[1])
        yield left, min(right, stop), body[cursor:mark.start()]
        cursor, left = mark.end(), right
        stop = float(mark[2]) if mark[2] else end
    yield left, min(end, stop), body[cursor:]


def _events(text):
    """同组并行动作取最重项。人物和机位各走一条时间线。"""
    groups = {"人物": [], "机位": []}
    previous = {}
    for m in EVENT.finditer(text):
        kind = m.lastgroup
        key = "机位" if kind == "机位" else "人物"
        before = text[max(0, m.start()-9):m.start()]
        if STATIC.search(before) or re.match(r"的(?:姿势|状态|位置)|声|时(?:弯|的)|过程", text[m.end():]):
            continue
        if m[0] in ("冲出", "压住", "抛出") and re.search(r"字|话|响|鸣|声", before[-6:]):
            continue
        if m[0] in ("转身", "起身", "低头", "垂眼") and re.search(r"因|随她|随他|随其|仍然|保持|已经|跟着", before[-5:]):
            continue
        if m[0] == "压下" and re.search(r"声|字|笑|语气|火气|音", before):
            continue
        if m[0] == "打开" and (re.search(r"会话|页面|界面", before) or re.match("的(?:会话|页面|界面)", text[m.end():])):
            continue
        if m[0] in ("松开", "合上") and re.search(r"眉心|嘴|唇|牙关|几个字", before):
            continue
        if kind == "机位" and re.search(r"人|她|他|眼|手|脚|肩|身|箱|灯|脸", before[-3:]) and not re.search(r"镜|机", before):
            continue
        prior = previous.get(key)
        between = text[prior.end():m.start()] if prior else ""
        parallel = SIMULTANEOUS.search(between) and not SEQUENCE.search(between)
        group = groups[key]
        if group and parallel and not re.search("[。！？]", between):
            if WEIGHT[kind] > WEIGHT[group[-1][0]]:
                group[-1] = (kind, m[0])
        else:
            group.append((kind, m[0]))
        previous[key] = m
    return groups


def _busy(events, seconds):
    # 4 单位/秒另给窗口 1 单位宽容。单个词永不判超载，允许短促动作和匹配剪辑。
    return len(events) > 1 and sum(WEIGHT[k] for k, _ in events) > 4 * seconds + 1


def _span(a, b):
    return f"[{a:g}s-{b:g}s]"


def assess_shot(sid, number, start, end, body, lines, cut_at=None):
    """计算本镜可用秒数、动作证据、同镜发声空隙和需人工核看的位置。"""
    body = re.sub(r"「[^」]*」|“[^”]*”", "", body)
    cut = min(end, cut_at) if cut_at is not None else end
    findings = []
    total = {"人物": [], "机位": []}
    evidence = []
    gaps = []
    moves = []

    def note(category, message):
        findings.append(f"{category} {message}")

    spans = list(windows(start, end, body))
    for a, stop, text in spans:
        b = min(stop, cut)
        if b <= a or not text.strip() or text.lstrip().startswith("留作剪辑余量"):
            continue
        lanes = _events(text)
        if lanes["机位"]:
            moves.extend((a, term, text[text.rindex(term):]) for _, term in lanes["机位"])
        for lane, events in lanes.items():
            total[lane].extend(events)
            if events:
                words = [word for _, word in events]
                evidence.append({"start": a, "end": b, "lane": lane, "actions": words,
                                 "units": sum(WEIGHT[k] for k, _ in events)})
                if _busy(events, b-a):
                    note("动作负荷", f"{_span(a,b)} {lane}连续出现{'、'.join(words[:7])}，核对能否并行或提前起势")
        if (b-a <= 1 and len(lanes["机位"]) >= 1 and len(lanes["人物"]) >= 2
                and not SIMULTANEOUS.search(text)):
            note("执行时窗", f"{_span(a,b)} 运镜叠加人物动作，核对关键接触是否留在焦内")
        if re.search(r"完整可读|清晰可读|稳定可读|读清", text) and any(
                not STATIC.search(text[max(0, m.start()-9):m.start()])
                for m in re.finditer(r"甩镜|失焦|移焦|翻转|划走|挡住字", text)):
            note("动作负荷", f"{_span(a,b)} 读屏与遮挡、翻转或移焦同窗，核对真正稳定的时间")
    for lane, events in total.items():
        if _busy(events, cut-start) and not any(f" {lane}连续出现" in f for f in findings):
            note("动作负荷", f"{_span(start,cut)} 全镜{lane}有{'、'.join(w for _,w in events[:8])}，核对动作是否排得下")
    if moves:
        # 落点可以在后一个时点。只看运镜起动之后，防止前文一处“目光停在”掩盖空泛运镜。
        a, term, after = moves[-1]
        trail = after + "".join(t for x, _, t in spans if a < x < cut)
        if not ENDPOINT.search(trail):
            note("运镜目的", f"[{a:g}s] {term}后核对新看见什么或跟住了谁，补足落幅依据")
        for x, move, after in moves:
            if TRANSLATE.fullmatch(move):
                travel = after + "".join(t for y, _, t in spans if x < y < cut)
                if not DEPTH.search(travel):
                    note("纵深视差", f"[{x:g}s] {move}时核对近物遮挡变化和远处固定参照，若是变焦需区分")
                    break
    if (hit := IMPACT.search(body)) and not FEEDBACK.search(body[hit.start():]):
        note("动作反馈", "核对接触后的受力结果或跨切承接，别让撞击无故消失")
    if not lines and HOLD.search(body) and not EYE.search(body.replace("镜头", "")):
        note("无声反应", "只见静止描述，核对观众能看见谁在等什么")
    if not lines and re.search(r"沉默|不动|静止|无言", body) and len(total["人物"]) >= 4 and cut-start <= 2:
        note("无声反应", "短暂停顿里另有多次动作，复核是否挤掉了接收时间")
    for line in lines:
        if re.search(r"[？?！!].+", line.text) and re.search(r"停半秒|等回应|等回答|停一秒|停顿|停半拍", line.cue):
            note("分窗表演", f"{_span(line.start,line.end)}【{line.speaker}】问喊后还有下一句，若确实等回应，可分两窗")
    for left, right in zip(lines, lines[1:]):
        if left.speaker != right.speaker:
            continue
        if right.start > left.end:
            gaps.append([left.end, right.start])
            inside = "".join(t for x, _, t in spans if left.end <= x < right.start)
            if re.fullmatch(r"\s*(?:她|他|两人)?(?:沉默|等待|静止|无言|不动|停顿)[。！ ，]*", inside):
                note("无声反应", f"{_span(left.end,right.start)} 只写了停顿，核对能看到或听到的回应")
            if re.search(r"句后停|末尾停|问完停|说完停|句间停|开头停", left.cue+right.cue):
                note("分窗表演", f"{_span(left.end,right.start)} 已有空隙，核对是否重复计算停顿")
        elif right.start == left.end and re.search(r"等他回答|等她回答|等回应|等回答|闭嘴等|闭口等", body):
            note("分窗表演", "两次发声相接，核对等待回应是否有实际空隙")
    return {"segment": sid, "shot": int(number), "start": start, "end": end, "cut": cut,
            "usable": round(max(0, cut-start), 3), "speech_windows": [[d.start, d.end] for d in lines],
            "speech_gaps": gaps, "events": evidence, "notes": findings}


def bridge_notes(previous, current, body):
    """跨镜是否同一句需由剧本核实，仅在有明确续句特征时提醒。"""
    if not previous or not current:
        return
    a, b = previous[-1], current[0]
    if a.speaker != b.speaker or not a.text.endswith(("，", "、", "：", "；")):
        return
    if a.end != b.start:
        yield f"跨镜发声 【{a.speaker}】前句至 {a.end:g}s，续句从 {b.start:g}s 起，核对气口"
    if not BRIDGE.search(b.cue + body):
        yield f"跨镜发声 【{a.speaker}】核对是否沿用上一镜气息、音量与起字，避免重新起腔"
    if a.mode != b.mode and b.mode == "对白" and not re.search(r"唇|嘴|口型|口形|张口", body):
        yield "跨镜发声 画外切回本人，核对入画首字与嘴形"

"""按实速查导演稿。只给有镜号、有文字依据的风险提示，绝不据此替代看图或看片。"""
from __future__ import annotations

import re

from .segments import SEG_RE, SHOT_RE, WINDOW_RE
from .video_prompt import select_video_style, split_suffix
from .voice import parse_delivery
from .shot_load import assess_shot, bridge_notes, windows as _windows
from .screen_reading import QUOTED, review_screen

SECTIONS = re.compile(r"【本段(资产锁定|现场生成|整体基准|初始空间|终态)】")
EYE = re.compile(r"抬眼|垂眼|垂下|一瞟|对视|睫毛.{0,4}颤|眼珠.{0,5}抬起")
MOVE = re.compile(r"环绕|绕行|横移|跟拍|推近|拉远|上摇|下摇|移焦|跟移")
# 只认带明确主语、手别和物品的持有状态。画左/画右和人体左右互不转换。
ACTOR = r"【([^】]+)】[^。！？；【】]{0,24}?"
GRIP = r"([左右])手(?:仍|还|正|已|垂)*(?:拿|持|握|提|扣|捏|攥|托)(?:着|住|实|稳)?"
ITEM = r"(?:【([^】]+)】|((?:黄壳)?旧机|手机|箱柄|门把|内把|横条))"
HOLD = re.compile(ACTOR + GRIP + ITEM)
OTHER_HAND = re.compile(r"[^，。！？；【】]{0,8}，" + GRIP + ITEM)
HELD_BY = re.compile(ACTOR + r"【([^】]+)】[^。！？；【】，]{0,12}由" + GRIP)
PAUSE = re.compile(r"闪回|回忆|跳切|片刻后|稍后|次日|隔天|转场|时间跳跃|数分钟后")
HANDOFF = re.compile(r"(?:先|刚|已经|已)?(?:松手|松开|放手|脱手|撒手)[^。！？]{0,30}?"
                     r"(?:才|然后|随后|再|接着)(?:由.{1,8})?(?:伸手|接住|接过|握实|握住|抓住|扣住)")
CUT_ACTION = re.compile(r"第一次|首次|这才|突然|终于|开始(?:转身|起身|说话|开门)|揭晓|亮出|新消息|"
                        r"锁舌入扣|松开把手|跨过门槛|转身离开|开口说")
SOUND = re.compile(r"声|响|鸣|回音|动静|静默|静音|无声|静场|收音|留静|混响|听见|听到")
LIGHT = re.compile(r"(?<!目)(?<!眼)(?<!时)(?<!风)光|照明|灯|阴影|投影|剪影|日照|全黑|黑场")
CN_NUM = {n: i for i, n in enumerate("零一二三四五六七八九十")}
CN_NUM["两"] = 2


def _sections(body):
    sections, shots = {}, []
    current = None
    for raw in body.splitlines():
        line = raw.strip()
        if match := SECTIONS.match(line):
            current = match[1]
            line = line[match.end():]
        elif match := SHOT_RE.fullmatch(line):
            current = None
            shots.append((match, [], []))
            continue
        if not line:
            continue
        if delivery := parse_delivery(line):
            if shots and not current:
                shots[-1][2].append(delivery)
            continue
        # 对白、读法、实物文字及尾缀不能冒充动作、现场声和光源。
        if current:
            sections[current] = sections.get(current, "") + QUOTED.sub("", line)
        elif shots:
            shots[-1][1].append(line)
    return sections, shots


def _held(text):
    held = {}
    for match in HOLD.finditer(text):
        name, hand, ref, noun = match.groups()
        held.setdefault((name, ref or noun), set()).add(hand)
        # 同一主语并列描述两只手时，第二个物件也要跨切核对。
        if other := OTHER_HAND.match(text, match.end()):
            hand, ref, noun = other.groups()
            held.setdefault((name, ref or noun), set()).add(hand)
    for name, ref, hand in HELD_BY.findall(text):
        held.setdefault((name, ref), set()).add(hand)
    return held


def _continuity(previous, start):
    if PAUSE.search(start):
        return
    before = _held(previous)
    for key, hands in _held(start).items():
        if len(hands) == len(before.get(key, ())) == 1 and hands != before[key]:
            actor, prop = key
            yield f"【{actor}】持【{prop}】从{next(iter(before[key]))}手变为{next(iter(hands))}手，核对换手"
    # 只比较切出与起幅明示的状态，绝不从反打的左右推断换边。
    closed = r"(?:黑门|房门|大门|门扇|门)(?:仍|已|还)?(?:合严|关严|紧闭|关闭)"
    opened = r"(?:黑门|房门|大门|门扇|门)(?:仍|已|还)?(?:向里)?(?:敞开|开着|大开|开[约了]?[一二三四五六七八九十\d]+厘米)"
    for a, b in ((closed, opened), (opened, closed)):
        old, new = re.search(a, previous), re.search(b, start)
        if old and new:
            yield f"门态从“{old[0]}”变为“{new[0]}”，核对同一扇门及时间省略"


def _shot_notes(start, end, body, cut_at=None):
    if handoff := HANDOFF.search(body):
        if not re.search(r"不要|禁止|避免|不能|尚未|没有", body[max(0, handoff.start()-4):handoff.start()]):
            yield "动作因果", "疑似先松手后接住，核对交接时的支撑点与承重，抛接另判"
    if re.search(r"(?<!观众)(?<!没)(?<!未)(?<!不)听(?:见|到|清)[^。，！？\[\]]{0,8}(?:内心独白|心声|仅供观众|只给观众)", body):
        yield "声画环境", "角色疑似听到非现场声，确认真正触发反应的声源或可见信息"
    if (re.search(r"(?:仅拍|只拍|只见|全程|固定机位).{0,8}(?:手部|双手|指尖|鞋尖|脚部)", body)
            and re.search(r"眼神|瞳孔|嘴角|挑眉|睫毛", body) and not MOVE.search(body)):
        yield "摄影布光", "局部取景可能看不到脸部表演，核对画框、反射或改用可见反馈"
    if re.search(r"先(?:传来|响起|听见).{0,8}(?:撞击声|碰撞声|碎裂声|落地声).{0,12}才(?:碰到|撞上|落地|接触)", body):
        yield "声画环境", "疑似物件接触前先出声，核对声桥和实际接触帧"
    for a, b, text in _windows(start, end, body):
        if cut_at is not None and a < cut_at:
            b = min(b, cut_at)
        if not text.strip() or b <= a:
            continue
        span = f"[{a:g}s-{b:g}s]"
        if text.lstrip().startswith("留作剪辑余量") or (cut_at is not None and a >= cut_at):
            if match := CUT_ACTION.search(text):
                yield "执行时窗", f"{span} 余量出现“{match[0]}”，确认切掉后信息仍完整"
            continue
        if b-a <= .5 and len(EYE.findall(text)) >= 3:
            yield "微表演", f"{span} 抬落眼、扫视或颤动过密，移早视线起点并给确认留时"



def review_direction(segments, global_style="", *, loads=None, errors=None):
    """只比对同集相邻段。可确定的照读矛盾单列，未分级的调用方仍能看到全部提示。"""
    previous = None
    notes = []
    for seg in segments:
        body, _ = split_suffix(seg["prompt"])
        header = SEG_RE.fullmatch(body.splitlines()[0].strip()) if body else None
        if not header:
            previous = None
            continue
        sid, ep, no = seg["shot_id"], seg.get("episode"), int(header[1])
        sections, shots = _sections(body)
        base = sections.get("整体基准", "")
        start = sections.get("初始空间", "")
        if previous and previous[:2] == (ep, no - 1):
            for note in _continuity(previous[3], start):
                notes.append(f"{sid}: 空间连续 {previous[2]}终态→本段初始空间，{note}")
        previous = ep, no, sid, sections.get("终态", "")
        visible = base + start + "".join(QUOTED.sub("", "".join(lines)) for _, lines, _ in shots)
        if base and not LIGHT.search(visible):
            notes.append(f"{sid}: 摄影布光 未见光源或明暗依据，核对主体可见性")
        if base and not SOUND.search(visible):
            notes.append(f"{sid}: 声画环境 未见现场声或有意留静，核对声场与动作反馈")
        style, _ = select_video_style(seg["prompt"], global_style)
        if re.search(r"硬光|硬边|硬白|直射", base) and re.search(r"均匀布光|柔和暖侧光|均匀柔光|柔和自然光|柔和布光", style):
            notes.append(f"{sid}: 摄影布光 全局柔光与本段硬光同时生效，核对是否分属不同光源")
        if "本段景深" in base and "浅景深" in style and re.search(r"同时清晰|都清晰|都在清晰景深内", visible):
            notes.append(f"{sid}: 摄影布光 全局浅景深可能影响多主体同时清晰，核对物距与焦面")
        pair = re.search(r"前([一二两三四五六七八九十]|\d+)秒.*?后([一二两三四五六七八九十]|\d+)秒", base)
        if pair:
            claimed = sum(int(n) if n.isdigit() else CN_NUM[n] for n in pair.groups())
            if claimed != float(header[2]):
                notes.append(f"{sid}: 执行时窗 前后说明合计{claimed}秒，段长{header[2]}秒，核对中间时段和余量")
        prior_lines = []
        standing = {}
        for match, lines, deliveries in shots:
            a, b = float(match[2]), float(match[3])
            raw = "".join(lines)
            text = QUOTED.sub("", raw)
            cut = seg.get("cut_at")
            if cut is None:
                cut = next((float(m[1]) for m in WINDOW_RE.finditer(text)
                            if text[m.end():].lstrip().startswith("留作剪辑余量")), None)
            row = assess_shot(sid, match[1], a, b, text, deliveries, cut)
            reads, conflicts, reminders = review_screen(raw, base, a, b, row["cut"], deliveries)
            if reads:
                row["screen_reads"] = reads
            for conflict in conflicts:
                target = notes if errors is None else errors
                target.append(f"{sid}: 镜头{match[1]} {conflict}")
            row["notes"].extend(reminders)
            row["notes"].extend(bridge_notes(prior_lines, deliveries, text))
            row["notes"].extend(f"{area} {why}" for area, why in _shot_notes(a, b, text, cut))
            if PAUSE.search(text):
                standing.clear()
            # 只追踪明确点名的起坐。反打不重置，省略时间或中间坐下则解除。
            for pose in re.finditer(r"【([^】]+)】[^。，【】]{0,10}?(站起身|站起来|起身|坐回|坐下|落座|蹲下|跪下)", text):
                name, action = pose.groups()
                if re.search(r"仍|已|不|没|未|保持|等他|等她", pose[0].split("】")[-1]):
                    continue
                if action in ("站起身", "站起来", "起身"):
                    if name in standing and standing[name] != match[1]:
                        row["notes"].append(f"姿态连续 【{name}】在镜头{standing[name]}已起身，核对中间是否坐下或只是承接动作")
                    standing[name] = match[1]
                else:
                    standing.pop(name, None)
            if loads is not None:
                loads.append(row)
            notes.extend(f"{sid}: 镜头{match[1]} {message}" for message in row["notes"])
            prior_lines = deliveries
    return notes

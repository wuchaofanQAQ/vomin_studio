"""分镜按名称绑定资产，每段附固定视频尾缀。仅用于视频文本。"""
from __future__ import annotations

import re
from pathlib import Path

from .segments import split_design
from .timbre import GROUP, PENDING_ROLE, REFERENCE, ROLE, SOUND, VOICE_ONLY
from .voice import LOCK, parse_delivery

SUFFIX_FILE = Path(__file__).resolve().parents[1] / "skills/drama-director-design/assets/video-suffix.txt"
PRODUCTION = "制作要求："
NEGATIVE = "【禁止出现："
SUFFIX_START = re.compile(r"(?m)^[ \t]*(?:制作要求[：:]|声音要求[：:]|【禁止出现[：:])")
NUMBER = r"(?:\d+|[一二三四五六七八九十]+|[Nn])"
NUMBERED = re.compile(
    rf"【参考图映射】|(?:参考)?图(?:片)?[ \t]*(?:\d+|[Nn](?![A-Za-z])|[一二三四五六七八九十]+(?=[\s，。、：:=＝【的中里上是为]|$))"
    rf"|第[ \t]*{NUMBER}[ \t]*张(?:参考)?图"
)
OLD_PREFIX = re.compile(rf"^[ \t]*(?:参考)?图[ \t]*{NUMBER}[ \t]*[=＝][ \t]*(?=【)")
ASSET_LOCK = re.compile(r"^【([^】\n]+)】[ \t]*(?:外貌设定[：:]\s*)?\{资产库[：:]([^}\n]+)\}")
VIDEO_SUFFIX = SUFFIX_FILE.read_text(encoding="utf-8-sig").strip()


def split_suffix(prompt: str) -> tuple[str, str]:
    match = SUFFIX_START.search(prompt)
    if not match:
        return prompt.rstrip(), ""
    return prompt[:match.start()].rstrip(), prompt[match.start():].strip()


def direction_problems(body: str) -> list[str]:
    """只查导演指令。对白及实物文字里的例句不作为生成要求。"""
    errors = []
    instructions = re.sub(r"「[^」\n]*」", "", body)
    if NUMBERED.search(instructions):
        errors.append("含参考图序号或映射，改用【名称】和同名资产锚点")
    if re.search(r"(?:禁止|禁用|不要|去掉)(?:所有|一切|全部)?(?:环境音|环境声|额外声音|人声|现场声)"
                 r"|(?:全片|全程|整段)静音", instructions):
        errors.append("声音方面只禁止 BGM，请保留人声和现场环境声")
    for phrase in re.split(r"[。！？，、；\n]", instructions):
        if re.search(r"不|禁|避免|去掉|取消|无需|无配乐", phrase):
            continue
        music = r"(?:BGM|背景音乐|配乐)"
        if re.search(rf"(?:加入|添加|播放|配上|响起|使用).{{0,8}}{music}|{music}(?:响起|渐入|淡入|开始|增强|渐强)", phrase, re.I):
            errors.append("分镜要求加入背景音乐，与固定尾缀的禁 BGM 约定冲突")
            break
    return errors


def prompt_problems(prompt: str) -> list[str]:
    """交付校验只读原稿，终态和视频尾缀独立检查。"""
    body, suffix = split_suffix(prompt)
    errors = direction_problems(body)
    lock = body.partition("【本段资产锁定】")[2].partition("【本段现场生成】")[0]
    in_roles = False
    sound_lines = 0
    for raw in lock.splitlines():
        line = raw.strip()
        if GROUP.fullmatch(line):
            in_roles = line.startswith("角色")
            continue
        pending = PENDING_ROLE.match(line)
        role = ROLE.match(line) or pending
        if (in_roles and line.startswith("【") and not role) or (role and not in_roles):
            errors.append(f"角色须在角色分组写外貌设定，纯画外声只写声音设定：{line[:44]}")
        if SOUND.search(line):
            parts = SOUND.split(line)
            if not role or len(parts) != 2 or not parts[-1].strip():
                errors.append("声音设定应跟在对应角色同一行且仅写一次")
            elif REFERENCE.fullmatch(parts[-1]):
                sound_lines += 1
            elif re.search(r"[{}]", parts[-1]):
                errors.append("声音设定只写完整的音色库引用或声线文字")
        if pending or VOICE_ONLY.match(line):
            continue
        if line.startswith("【") and not re.search(r"\{[^{}\n]+[：:][^{}\n]+\}", line):
            errors.append(f"资产缺少同名锚点，有待补项请另行标明：{line[:44]}")
        elif re.search(r"\{资产库[：:]", line):
            m = ASSET_LOCK.match(line)
            if not m or m[1] != m[2] or len(re.findall(r"\{资产库[：:]", line)) != 1:
                errors.append(f"资产名与锚点需一一同名：{line[:44]}")
        elif role:
            errors.append("外貌设定须引用同名资产库图片")
    if len(re.findall(r"\{\s*音色库\s*[：:]", body)) != sound_lines:
        errors.append("音色库只能在对应角色的声音设定中引用")
    if not suffix:
        errors.append("缺少固定视频尾缀，须放在【本段终态】之后")
    elif "【本段终态】" not in body or suffix.count(PRODUCTION) != 1 or suffix.count(NEGATIVE) != 1:
        errors.append("视频尾缀须在终态后完整出现一次，包含制作要求和禁止出现清单")
    elif suffix.replace("\r\n", "\n") != VIDEO_SUFFIX:
        errors.append("固定视频尾缀内容或位置不符，检查画幅、剧情文字、禁 BGM 清单及末尾多余内容")
    return errors


def _group_roles(lines, profiles, library, text_voices):
    """旧稿按说话人合并到角色行，保留造型备注。无图画外声不占图片。"""
    if "【本段资产锁定】" not in lines:
        return lines
    start = lines.index("【本段资产锁定】") + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("【本段")), len(lines))
    speakers = {}
    for raw in lines[end:]:
        delivery = parse_delivery(raw)
        if delivery:
            speakers.setdefault(delivery.speaker, set()).add(delivery.mode)
    voices, visible, block = {}, {}, []
    in_roles = False
    insert = None
    for raw in lines[start:end]:
        line = raw.strip()
        if GROUP.fullmatch(line):
            in_roles = line.startswith("角色")
            if in_roles:
                insert = len(block) + 1
        old = LOCK.fullmatch(line)
        if old or (in_roles and ROLE.match(line) and SOUND.search(line)):
            if old:
                name, value = old.groups()
            else:
                name = ROLE.match(line)[1]
                line, value = SOUND.split(line, maxsplit=1)
                line = line.rstrip(" ，,")
            if name in voices or not value.strip() or SOUND.search(value):
                raise ValueError(f"【{name}】声音设定重复或为空")
            voices[name] = value.strip()
            if old or VOICE_ONLY.match(raw.strip()):
                continue
        m = ASSET_LOCK.match(line) if in_roles else None
        if m:
            name = m[1]
            if name in visible:
                raise ValueError(f"【{name}】重复出现在角色分组")
            visible[name] = len(block)
            raw = f"【{name}】外貌设定：{{资产库：{m[2]}}}" + line[m.end():]
            insert = len(block) + 1
        block.append(raw)
    extras = []
    for name, modes in speakers.items():
        profile = (profiles or {}).get(name, {})
        voice = voices.pop(name, "") or profile.get("voice")
        if voice and (ref := REFERENCE.fullmatch(voice)):
            if text_voices:
                voice = profile.get("voice")
            elif profile.get("voice_id") and ref[1] != profile["voice_id"]:
                raise ValueError(f"【{name}】音色ID与档案不一致，请核对")
            elif library is not None:
                library.resolve(ref[1], name)
        else:
            if voice and re.search("[{}]", voice):
                raise ValueError(f"【{name}】声音设定的音色引用格式错误")
            if profile and voice == profile.get("previous_voice"):
                # 仅在另存新版时迁移已确认的上一版原句，不覆盖其他手写声线。
                voice = profile["voice"]
            if voice and profile and voice != profile["voice"]:
                raise ValueError(f"【{name}】声音设定与档案不一致，请核对")
            if library is not None and not text_voices:
                voice = library.preferred(name, profile) or voice
        if not voice:
            raise ValueError(f"请先为【{name}】设计声音底色，补入 voice_profiles.json 或角色行")
        if name in visible:
            i = visible[name]
            block[i] = block[i].rstrip("。 ，,") + "，声音设定：" + voice
        elif "对白" not in modes:
            extras.append(f"【{name}】声音设定：{voice}")
        else:
            raise ValueError(f"【{name}】画内对白缺少外貌设定")
    if voices:
        raise ValueError("未发现对应发声行，请核对声音设定：" + "、".join(voices))
    if extras:
        if insert is None:
            block[0:0] = ["角色：", *extras]
        else:
            block[insert:insert] = extras
    return lines[:start] + block + lines[end:]


def format_segment(prompt: str, profiles=None, library=None, *, text_voices=False) -> str:
    """离线整理一个段，原文中无法确定的引用交还作者，不根据连线猜测。"""
    body, suffix = split_suffix(prompt.replace("\r\n", "\n"))
    if "【本段终态】" not in body:
        raise ValueError("缺少【本段终态】，无法追加尾缀")
    if suffix and suffix != VIDEO_SUFFIX:
        raise ValueError("原稿有自定义、重复或错位的尾缀，先核对内容，避免覆盖")
    lines = []
    in_lock = False
    for line in body.splitlines():
        if line.strip().startswith("【本段"):
            in_lock = line.strip().startswith("【本段资产锁定】")
        if in_lock:
            if line.strip().startswith("【参考图映射】"):
                continue
            line = OLD_PREFIX.sub("", line)
        lines.append(line.rstrip())
    text = "\n".join(_group_roles(lines, profiles, library, text_voices)).rstrip()
    result = text + "\n\n" + VIDEO_SUFFIX
    errors = prompt_problems(result)
    if errors:
        raise ValueError("、".join(errors))
    return result


def format_design(text: str, profiles=None, library=None, *, text_voices=False) -> str:
    parts = []
    for item in split_design(1, text):
        try:
            parts.append(format_segment(item["prompt"], profiles, library, text_voices=text_voices))
        except ValueError as exc:
            raise ValueError(f"第{len(parts)+1:02d}段：{exc}") from exc
    if not parts:
        raise ValueError("没有可整理的分镜段")
    return "\n\n".join(parts) + "\n"


def select_video_style(prompt: str, global_style: str) -> tuple[str, list[str]]:
    """按整体基准明确指定的主光、景深分别覆盖同类默认标签，复合指令保留。"""
    body, suffix = split_suffix(prompt)
    base = body.partition("【本段整体基准】")[2]
    base = re.split(r"【(?:本段|镜头)", base, maxsplit=1)[0]
    base = re.sub(r"「[^」]*」", "", base)
    defaults = set()
    if re.search(r"本段主光(?:来自|取自|由|为|采用)\S", base):
        defaults.update(("柔和均匀布光", "柔和暖侧光", "均匀柔光", "柔和布光", "柔和自然光"))
    if re.search(r"本段景深(?:根据|按|随|为|采用)\S", base):
        defaults.update(("浅景深", "大景深", "深景深"))
    if not suffix or not defaults:
        return global_style, []
    parts = re.split(r"([,，、；;\n])", global_style)
    removed = []
    kept = ""
    for i in range(0, len(parts), 2):
        token = parts[i].strip()
        # 引文、括注内部即使有同名词也须保留。
        if token in defaults and not re.search(r"[「“（(【{][^」”）)】}]*$", "".join(parts[:i])):
            removed.append(token)
        elif token:
            kept += (parts[i-1] if kept else "") + parts[i]
    return (kept, list(dict.fromkeys(removed))) if removed else (global_style, [])


def merge_video_style(prompt: str, global_style: str) -> str:
    """展开预览和视频提交共用。已有尾缀永远最后，保留无尾缀旧稿的拼接方式。"""
    global_style, _ = select_video_style(prompt, global_style)
    if not global_style.strip():
        return prompt
    body, suffix = split_suffix(prompt)
    if not suffix:
        return f"{prompt}，{global_style}"
    marker = "【本段整体基准】"
    if marker in body:
        body = body.replace(marker, f"{marker}\n{global_style.strip()}", 1)
    else:
        body = f"{body}\n\n{global_style.strip()}"
    return f"{body}\n\n{suffix}"

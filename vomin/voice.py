"""剧本、分镜、预检和可选配音共用的发声信息。只检查文字，不能代替试听。"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .performance import HOLD, cue_issues, punctuation_notes, shot_notes
from .segments import SHOT_RE
from .timbre import GROUP, PENDING_ROLE, REFERENCE, ROLE, SOUND, VOICE_ONLY

PROFILES = "voice_profiles.json"
LOCK = re.compile(r"声音设定[：:]【([^】]+)】(.+)")
SPEECH = re.compile(
    r"\[(\d+(?:\.\d+)?)s-(\d+(?:\.\d+)?)s\]，([^【]*)【([^】]+)】"
    r"(?:（([^（）]*)）)?：「(.+)」"
)
LOW = re.compile(r"压低|压着|压住|往下压|下压|压火|低声|声音低|声线低|声量低|低下去|低语")
PAUSE = re.compile(r"(?:停顿?|顿|留白|换气|吸气|留空|间隔)\s*(半|一|两|二|\d+(?:\.\d+)?)\s*(?:秒|[sS])")
SECONDS = {"半": 0.5, "一": 1, "两": 2, "二": 2}


def load_profiles(root):
    """老项目尚未启用档案时返回 None。已存在的空表仍校验说话人。"""
    path = Path(root) / PROFILES
    if not path.exists():
        return None
    return read_profiles(path)


def read_profiles(path):
    return validate_profiles(json.loads(path.read_text(encoding="utf-8-sig")))


def validate_profiles(profiles):
    if not isinstance(profiles, dict):
        raise ValueError(f"{PROFILES} 应按说话人姓名保存")
    for name, profile in profiles.items():
        if not name.strip() or name != name.strip() or not isinstance(profile, dict):
            raise ValueError(f"{PROFILES} 角色名或档案无效：{name}")
        for field in ("voice", "habit", "design_prompt", "voice_id"):
            if field in ("design_prompt", "voice_id") and field not in profile:
                continue  # 旧项目仍可使用短声线与说话习惯
            value = profile.get(field)
            if not isinstance(value, str) or not value.strip() or re.search(r"[\r\n{}]", value):
                raise ValueError(f"{PROFILES} 【{name}】缺少有效的 {field} 单行描述")
            if field == "voice_id" and (value != value.strip() or re.search("[：:]", value)):
                raise ValueError(f"{PROFILES} 【{name}】voice_id 格式错误")
    return profiles


@dataclass(frozen=True)
class Delivery:
    speaker: str
    text: str
    cue: str
    mode: str
    start: float
    end: float
    at: str

    def tts_prompt(self, voice):
        direction = "，".join(x for x in (voice.rstrip("。，, "), self.mode, self.cue) if x)
        return f'{self.speaker}（{direction}）说道："{self.text}"'


def parse_delivery(line, at=""):
    m = SPEECH.fullmatch(line.strip())
    if not m:
        return None
    start, end, mode, name, cue, text = m.groups()
    return Delivery(name.strip(), text, cue or "", mode.strip("， ") or "对白",
                    float(start), float(end), at)


def repetition_notes(entries):
    """同角色跨镜、跨段查重复。重复可能是表演选择，故只提示复听。"""
    by_name = defaultdict(list)
    for name, at, cue in entries:
        by_name[name].append((at, cue))
    notes = []
    for name, cues in by_name.items():
        counts = defaultdict(int)
        for at, cue in cues:
            cue = re.sub(r"^(?:(?:OS|画外音?|内心独白|对白)[，、 ]*)+", "", cue)
            for key, label, active in (
                ("same", "相同读法", bool(cue) and cue == counts.get("last")),
                ("low", "低声或压声", bool(LOW.search(cue))),
            ):
                counts[key] = counts[key] + 1 if active else 0
                if counts[key] == (2 if key == "same" else 3):
                    notes.append(f"{at}【{name}】连续三处{label}，复听情绪是否随事件变化")
            counts["last"] = cue
        low = sum(bool(LOW.search(cue)) for _, cue in cues)
        if len(cues) >= 6 and low / len(cues) >= 0.6:
            notes.append(f"【{name}】{len(cues)} 处发声有 {low} 处低声或压声，核对整集起伏")
    return notes


def _performance_errors(line, shot, prior_end, errors, notes):
    if not shot or not float(shot[2]) <= line.start < line.end <= float(shot[3]):
        errors.append(f"{line.at} 发声时窗超出本镜或长度无效")
        return
    if line.start < prior_end:
        errors.append(f"{line.at}【{line.speaker}】同一说话人的发声时窗重叠")
    duration = line.end - line.start
    pauses = sum(float(SECONDS.get(n, n)) for n in PAUSE.findall(line.cue))
    usable = duration - pauses
    count = len(re.findall(r"[\u4e00-\u9fff]", line.text))
    if usable <= 0 or count > 5.3 * usable + 1e-6:
        errors.append(f"{line.at}【{line.speaker}】发声时间不足，{count} 字 / {duration:g} 秒，"
                      f"明确停顿 {pauses:g} 秒，超过 5.3 字/秒或没有余量")
    elif count > 4.5 * usable and HOLD.search(line.text):
        notes.append(f"{line.at}【{line.speaker}】标点停连或拖音余量偏紧，核对实际气口，已标明的停顿不重复扣时")
    elif count > 4.5 * usable and re.search(r"慢|拖|停|迟疑|换气|拉长|延音", line.cue):
        notes.append(f"{line.at}【{line.speaker}】语速偏紧，试读后确认停顿或拖音能否完成")
    if not line.cue.strip():
        notes.append(f"{line.at}【{line.speaker}】缺逐句读法")


def check_voices(segments, profiles=None, library=None, *, review_cues=False):
    """返回可确定的错误和需要试听的提示。不同集的表演不做连续统计。"""
    errors, notes = [], []
    deliveries = defaultdict(list)
    agreed = {}
    for seg in segments:
        sid = seg["shot_id"]
        locks, spoken, prior_end = {}, set(), {}
        shot = None
        in_lock = False
        in_roles = False
        roles = set()
        voice_only = set()
        # 按镜收齐正文再复核，既支持多句同镜，也不让相邻镜的表演替本镜过检。
        bodies, readings = defaultdict(list), defaultdict(list)
        for raw in seg["prompt"].splitlines():
            raw = raw.strip()
            if raw.startswith("【本段"):
                in_lock = raw.startswith("【本段资产锁定】")
                in_roles = False
                shot = None
            if raw.startswith("【镜头"):
                in_lock = False
                shot = SHOT_RE.fullmatch(raw)
                continue
            if in_lock and GROUP.fullmatch(raw):
                in_roles = raw.startswith("角色")
            role = ROLE.match(raw) or (in_lock and PENDING_ROLE.match(raw))
            if role:
                name = role[1]
                if not in_lock or not in_roles or name in roles:
                    errors.append(f"{sid}: 【{name}】角色行重复或位置错误")
                roles.add(name)
                if VOICE_ONLY.match(raw):
                    voice_only.add(name)
                parts = SOUND.split(raw)
                if len(parts) > 1:
                    if len(parts) != 2 or not parts[1] or name in locks:
                        errors.append(f"{sid}: 【{name}】声音设定缺失或重复")
                    else:
                        locks[name] = parts[1].strip()
                continue
            if raw.startswith(("声音设定：", "声音设定:")):
                m = LOCK.fullmatch(raw)
                if not m or not m[2].strip() or not in_lock or shot or m[1] in locks:
                    errors.append(f"{sid}: 声音设定缺失、重复或位置错误")
                else:
                    locks[m[1]] = m[2].strip()
                continue
            at = f"{sid}: 镜头{shot[1]}" if shot else f"{sid}: 镜头外"
            line = parse_delivery(raw, at)
            if line is None:
                if re.match(r"^\[[^\]]*s-[^\]]*s\]，", raw):
                    errors.append(f"{at} 发声行格式错误：{raw[:42]}")
                elif shot and raw:
                    bodies[at].append(raw)
                continue
            name = line.speaker
            if name in voice_only and line.mode == "对白":
                errors.append(f"{sid}: 【{name}】画内对白缺外貌设定")
            spoken.add(name)
            deliveries[seg.get("episode")].append(line)
            readings[at].append(line)
            if review_cues:
                for issue in cue_issues(line.cue):
                    notes.append(f"{at} [{line.start:g}s-{line.end:g}s]【{name}】{issue}")
            _performance_errors(line, shot, prior_end.get(name, 0), errors, notes)
            prior_end[name] = max(line.end, prior_end.get(name, 0))
        for at, lines in readings.items():
            notes.extend(shot_notes(at, "\n".join(bodies[at]), lines))
        for name in sorted(spoken):
            lock = locks.get(name)
            profile = (profiles or {}).get(name, {})
            if profiles is not None and name not in profiles:
                errors.append(f"{sid}: 【{name}】缺少角色声音档案 {PROFILES}")
            if not lock:
                target = errors if profiles is not None or locks or roles or "制作要求：" in seg["prompt"] else notes
                target.append(f"{sid}: 【{name}】缺少本段声音设定")
                continue
            ref = REFERENCE.fullmatch(lock)
            if ref:
                if profile.get("voice_id") and profile["voice_id"] != ref[1]:
                    errors.append(f"{sid}: 【{name}】音色ID与档案不一致")
                if library is not None:
                    try:
                        library.resolve(ref[1], name)
                    except (ValueError, OSError) as exc:
                        errors.append(f"{sid}: 【{name}】{exc}")
                else:
                    notes.append(f"{sid}: 【{name}】未核实音色ID与文件，请带项目校验")
            elif "{" in lock or "}" in lock:
                errors.append(f"{sid}: 【{name}】声音设定只接受音色库引用或纯文字")
            elif profile and lock != profile["voice"]:
                errors.append(f"{sid}: 【{name}】声音设定与档案不一致")
            if agreed.setdefault(name, lock) != lock:
                errors.append(f"{sid}: 【{name}】跨段声音设定不一致")
        for name in sorted(set(locks) - spoken):
            errors.append(f"{sid}: 【{name}】没有台词却绑定了声音设定")
    for lines in deliveries.values():
        notes.extend(repetition_notes((d.speaker, d.at, d.cue) for d in lines))
        notes.extend(punctuation_notes((d.speaker, d.at, d.text, d.cue) for d in lines))
    return errors, notes

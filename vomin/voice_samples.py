"""角色样音的本地工作流。Sound 由 Skill 调用，只有 publish 能更新音色库。"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path

from .timbre import AUDITIONS, VoiceLibrary, approved_path
from .voice import PROFILES, load_profiles, validate_profiles


DEFAULT_HINT = "刚才路过街角那家书店，我看见橱窗里摆着你上次提到的那本书，就进去帮你问了一下。"
DEFAULT_TEXT = "我刚到楼下，正好听见有人叫我。回头一看，原来是你啊。怎么站在这儿？走吧，咱们一起上去。"


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _folder(ws, take):
    if not re.fullmatch("[a-f0-9]{16}", take):
        raise ValueError("样音编号无效")
    path = Path(ws.root) / AUDITIONS / take
    if path.resolve() != Path(ws.root).resolve() / AUDITIONS / take:
        raise ValueError("试听目录不可重定向")
    return path


def _save(ws, state):
    path = _folder(ws, state["take"]) / "state.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _load(ws, take, *allowed):
    folder = _folder(ws, take)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    if state["take"] != take or (allowed and state["status"] not in allowed):
        raise ValueError(f"该样音当前状态为{state['status']}，无法执行此操作")
    return state


def _current(ws, actor, *, published_prompt=None):
    profile = (load_profiles(ws.root) or {}).get(actor)
    if not profile or not profile.get("design_prompt"):
        raise ValueError(f"【{actor}】缺少声音档案或音色设计提示词")
    records = ws.load_voices()
    key = profile.get("voice_id")
    if not key:
        candidates = [r["name"] for r in records if (r.get("character") or r["name"]) == actor]
        if len(candidates) != 1:
            raise ValueError(f"【{actor}】请先同步音色库，多版本须在档案中指定 voice_id")
        key = candidates[0]
    rows = [r for r in records if r["name"] == key]
    if len(rows) != 1 or (rows[0].get("character") or key) != actor:
        raise ValueError(f"音色ID「{key}」缺失、重复或与角色不符")
    if rows[0].get("description") not in (profile["design_prompt"], published_prompt or profile["design_prompt"]):
        raise ValueError(f"【{actor}】线上音色描述与本地设计提示词不一致，请核对")
    return profile, rows[0]


def _requests(profile, text, hint, seconds):
    if not (2 <= seconds <= 30 and round(seconds, 1) == seconds):
        raise ValueError("样音时长须为 2–30 秒，精确到 0.1 秒")
    if not text.strip() or not hint.strip() or hint.strip() == text.strip():
        raise ValueError("试声句和正式样句须各自完整且不同")
    if seconds < 8 and text == DEFAULT_TEXT:
        raise ValueError("短版样音请用 --text 提供读得完的样句")
    return {
        "create_voice": {"description": profile["design_prompt"], "script_hint": hint},
        "extend_audio": {
            "caption": {"description": "近距离清晰的单人干声，像跟眼前的人自然交谈，语气松弛，停连自然，尾字完整。",
                        "language": "zh"},
            "seconds": seconds,
            "transcript": [{"start": 0, "end": seconds, "text": text}],
        },
    }


def prepare(ws, actor, *, text=DEFAULT_TEXT, hint=DEFAULT_HINT, seconds=10.0, dry_run=False):
    """生成两份可传给 Sound 的参数。创建声音和使用现有声音是两个不同的授权范围。"""
    profile, row = _current(ws, actor)
    requests = _requests(profile, text, hint, seconds)
    plan = {"role": actor, "音色ID": row["name"], "previous": row.get("file_path", ""), **requests}
    if not dry_run:
        take = uuid.uuid4().hex[:16]
        folder = _folder(ws, take)
        folder.mkdir(mode=0o700, parents=True)
        state = {"take": take, "status": "待生成", "created": _timestamp(), "role": actor,
                 "row": row, "profile": profile, "requests": requests}
        _save(ws, state)
        plan["take"] = take
    return plan


def render_request(ws, take, sound_voice_id=None, reuse_take=None):
    """仅组装已选声音的实际渲染参数。不得将飞书音色ID当作 Sound voice_id。"""
    state = _load(ws, take, "待生成")
    if reuse_take:
        chosen = _load(ws, reuse_take, "已选定", "已回填")
        if not chosen.get("sound_voice_id"):
            raise ValueError("该样音没有 Sound 声音 ID，不能用于 Sound 重读")
        if chosen["role"] != state["role"] or chosen["profile"]["design_prompt"] != state["profile"]["design_prompt"]:
            raise ValueError("只能复用同一角色、同一音色设计下已确认的声音")
        sound_voice_id = chosen["sound_voice_id"]
    if not sound_voice_id or not sound_voice_id.strip() or sound_voice_id == state["row"]["name"]:
        raise ValueError("须使用 Sound 确认返回的声音 ID")
    if state.get("sound_voice_id") not in (None, sound_voice_id):
        raise ValueError("已选声音发生变化，请为新版本准备独立候选")
    state["sound_voice_id"] = sound_voice_id
    _save(ws, state)
    return {**state["requests"]["extend_audio"], "voice_id": sound_voice_id}


def _inspect_wav(path):
    """校验 PCM 候选的时长、数据完整性和数字静音。最终质量由听者判断。"""
    if path.stat().st_size > 15_000_000:
        raise ValueError("单条样音超过 15 MB")
    try:
        with wave.open(str(path), "rb") as reader:
            count, rate = reader.getnframes(), reader.getframerate()
            width, channels = reader.getsampwidth(), reader.getnchannels()
            if not rate or not 2 <= count / rate <= 30 or channels not in (1, 2) or width not in (2, 3, 4):
                raise ValueError("样音须为单声道或双声道、2–30 秒的 16/24/32 位 PCM WAV")
            if count * width * channels > 15_000_000:
                raise ValueError("WAV 标注的音频数据过大")
            data = reader.readframes(count)
            if len(data) != count * width * channels or not data.strip(b"\0"):
                raise ValueError("样音已截断或完全静音")
            return {"seconds": round(count / rate, 4), "sample_rate": rate, "channels": channels}
    except (wave.Error, EOFError) as exc:
        raise ValueError("文件不是完整的 PCM WAV") from exc


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def import_doubao(ws, actor, wav, text, voice, design_prompt):
    """登记已生成的豆包试音，候选档案在用户选定、回填成功前不生效。"""
    original, row = _current(ws, actor)
    if not text.strip() or wav.suffix.lower() != ".wav":
        raise ValueError("请提供豆包 WAV 和对应的试音原话")
    proposed = {**original, "voice": voice, "design_prompt": design_prompt}
    if original["voice"] != voice:
        proposed["previous_voice"] = original["voice"]
    validate_profiles({actor: proposed})
    info = _inspect_wav(wav)
    take = uuid.uuid4().hex[:16]
    folder = _folder(ws, take)
    folder.mkdir(mode=0o700, parents=True)
    target = folder / "sample.wav"
    target.write_bytes(wav.read_bytes())
    if _digest(target) != _digest(wav):
        raise ValueError("登记期间试音文件被修改")
    state = {"take": take, "role": actor, "row": row, "profile": proposed,
             "previous_profile": original, "provider": "豆包 TTS", "text": text,
             "created": _timestamp(), "status": "待试听", "info": info, "digest": _digest(target)}
    _save(ws, state)
    return {"take": take, "role": actor, "status": state["status"], **info, "wav": str(target)}


def receive(ws, take, wav):
    """只接收实际渲染的 WAV。配对的续生成文件留在私有目录，不写入飞书。"""
    state = _load(ws, take, "待生成")
    if not state.get("sound_voice_id"):
        raise ValueError("请先选定 Sound 声音并生成本次请求")
    wav = Path(wav)
    if wav.suffix.lower() != ".wav" or not wav.is_file():
        raise ValueError("请提供本次生成的 WAV 文件")
    folder = _folder(ws, take)
    target = folder / "sample.wav"
    info = _inspect_wav(wav)
    if abs(info["seconds"] - state["requests"]["extend_audio"]["seconds"]) > 0.15:
        raise ValueError("文件时长与本次请求不符，请核对是否选错文件")
    digest = _digest(wav)
    for source, dest in ((wav, target), (wav.with_suffix(".dat"), folder / "sample.dat")):
        if source.is_file() and source.resolve() != dest.resolve():
            if dest.exists():
                if _digest(dest) != _digest(source):
                    raise ValueError("同一编号下已保存不同文件，请核对")
            else:
                with dest.open("xb") as out:
                    out.write(source.read_bytes())
    if target.is_symlink() or _digest(target) != digest:
        raise ValueError("保存样音时文件发生变化")
    state.update(status="待试听", digest=digest, info=info)
    _save(ws, state)
    return {"take": take, "role": state["role"], "status": state["status"], **info, "wav": str(target)}


def _verified(ws, state):
    path = _folder(ws, state["take"]) / "sample.wav"
    if path.is_symlink() or not path.is_file() or _digest(path) != state["digest"]:
        raise ValueError("试听文件缺失或内容已变，原确认不能沿用")
    return path


def listen(ws, takes):
    """离线试听页使用相对路径，不联网、不自动播放、不自动通过。"""
    cards = []
    items = []
    for take in dict.fromkeys(takes):
        state = _load(ws, take, "待试听", "已提供试听", "已选定", "已回填")
        path = _verified(ws, state)
        text = state.get("text") or state["requests"]["extend_audio"]["transcript"][0]["text"]
        actor = state["role"]
        sec = state["info"]["seconds"]
        fingerprint = state["digest"][:12]
        cards.append(f'<article><h2>{html.escape(actor)} · {sec:g} 秒</h2>'
                     f'<p>{html.escape(state["profile"]["voice"])}</p><blockquote>{html.escape(text)}</blockquote>'
                     f'<audio controls preload="metadata" src="{take}/sample.wav"></audio>'
                     f'<footer>候选 {take} · 校验码 {fingerprint}</footer></article>')
        items.append({"take": take, "role": actor, "wav": str(path), "fingerprint": fingerprint})
    if not cards:
        raise ValueError("请指定待试听样音")
    page = Path(ws.root) / AUDITIONS / f"listen-{uuid.uuid4().hex[:12]}.html"
    page.write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>角色样音试听</title>
<style>body{margin:3em auto;max-width:720px;padding:0 1em;background:#f3f4ef;color:#193839;font:16px/1.65 system-ui}
h1,h2{line-height:1.3}article{background:white;margin:1.2em 0;padding:1.5em;border-radius:16px}
h2{margin:0;font-size:1.25em}blockquote{margin:1em 0;padding-left:1em;border-left:3px solid #e2a163}
audio{width:100%}footer{font:13px/1.6 monospace;color:#50706c;margin-top:1em;overflow-wrap:anywhere}</style>
<h1>角色样音试听</h1><p>比较年龄感、咬字和停连，听清首尾。请回复角色名和选中的候选编号，或说明需要调整的地方。</p>
""" + "\n".join(cards) + "</html>", encoding="utf-8")
    for take in dict.fromkeys(takes):
        state = _load(ws, take)
        if state["status"] == "待试听":
            state.update(status="已提供试听", offered=_timestamp())
            _save(ws, state)
    return {"page": str(page), "samples": items}


def review(ws, take, fingerprint, accept, note=""):
    state = _load(ws, take, "已提供试听")
    _verified(ws, state)
    if state["digest"][:12] != fingerprint:
        raise ValueError("校验码与用户试听版本不符")
    state.update(status="已选定" if accept else "已退回", reviewed=_timestamp(), note=note)
    _save(ws, state)
    return {"take": take, "role": state["role"], "status": state["status"]}


def status(ws, actor=None):
    results = []
    for path in sorted((Path(ws.root) / AUDITIONS).glob("*/state.json")):
        state = _load(ws, path.parent.name)
        if not actor or state["role"] == actor:
            results.append({k: state[k] for k in ("role", "take", "status", "created")})
    return sorted(results, key=lambda x: x["created"])


def publish(ws, take, confirm=False):
    """按试听时确定的角色、记录和文件发布。上次写入未获回执时只需复查现状。"""
    state = _load(ws, take, "已选定", "已回填")
    candidate = _verified(ws, state)
    if not ws.feishu:
        raise ValueError("回填需要连接已绑定的飞书项目")
    ws.invalidate_cache("voices")
    actor, before = state["role"], state["row"]
    selected = state["profile"]
    original = state.get("previous_profile", selected)
    profile, row = _current(ws, actor, published_prompt=selected["design_prompt"])
    key = before["name"]
    if profile not in (original, selected) or not before.get("_record_id") or row["_record_id"] != before["_record_id"]:
        raise ValueError("角色档案或目标记录已变化，请重新核对")
    relative = approved_path(actor, key, state["digest"])
    expected = {**before, "file_path": relative, "source": "TTS合成"}
    if selected != original:
        validate_profiles({actor: selected})
        lines = before["notes"].splitlines()
        indices = [i for i, line in enumerate(lines) if line.startswith("声音底色：")]
        if indices:
            if len(indices) != 1 or lines[indices[0]] != "声音底色：" + original["voice"]:
                raise ValueError("线上声音底色与原档案不一致，请核对")
            lines[indices[0]] = "声音底色：" + selected["voice"]
        else:
            lines.insert(0, "声音底色：" + selected["voice"])
        expected.update(description=selected["design_prompt"], notes="\n".join(lines))
    if row != before and row != expected:
        raise ValueError("音色库原记录已变化，不覆盖他人修改")
    result = {"role": actor, "take": take, "音色ID": key, "原路径": before["file_path"],
              "文件路径": relative, "来源": "TTS合成", "status": "待确认回填"}
    if selected != original:
        result.update(音色描述=expected["description"], 备注=expected["notes"])
    if not confirm:
        return result
    target = Path(ws.root) / relative
    if target.resolve() != Path(ws.root).resolve() / relative:
        raise ValueError("发布路径不可重定向")
    target.parent.mkdir(exist_ok=True, parents=True)
    if not target.exists():
        with target.open("xb") as out:
            out.write(candidate.read_bytes())
    if _digest(target) != state["digest"]:
        raise ValueError("正式样音校验失败，未回填")
    if row != expected:
        ws.feishu.publish_voice_sample(ws, before, expected)
    ws.invalidate_cache("voices")
    records = ws.load_voices()
    matches = [r for r in records if r["name"] == key]
    if matches != [expected]:
        raise ValueError("音色库回读不一致，请先核对线上记录")
    VoiceLibrary(ws.root, records).resolve(key, actor)
    if selected != original:
        profiles = load_profiles(ws.root)
        if not profiles or profiles.get(actor) not in (original, selected):
            raise ValueError("线上已回填，本地档案已变化，请核对")
        if profiles[actor] != selected:
            profiles[actor] = selected
            path = Path(ws.root) / PROFILES
            tmp = path.with_suffix(f".{take}.tmp")
            tmp.write_text(json.dumps(profiles, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
    state.update(status="已回填", published=_timestamp())
    _save(ws, state)
    return {**result, "status": "已回填并回读一致"}

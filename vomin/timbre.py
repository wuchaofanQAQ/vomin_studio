"""角色音色。文字档案与带文件的音色库分开，绑定键为音色 ID。"""
from __future__ import annotations

import hashlib
import json
import re
import wave
from pathlib import Path, PureWindowsPath

REFERENCE = re.compile(r"\{音色库[：:]([^{}：:\r\n]+)\}")
ROLE = re.compile(r"^【([^】]+)】\s*(?=外貌设定[：:]|声音设定[：:])")
SOUND = re.compile(r"声音设定[：:]\s*")
PENDING_ROLE = re.compile(r"^待(?:补|出图)[：:]【([^】]+)】[，,]\s*声音设定[：:]")
VOICE_ONLY = re.compile(r"^【([^】]+)】\s*声音设定[：:]")
GROUP = re.compile(r"^(角色|场景|道具|其他)[：:]$")
AUDITIONS = ".voice-auditions"


def approved_path(actor, key, digest):
    """可跨电脑校验角色、音色ID和内容的相对路径。"""
    owner = hashlib.sha256(f"{actor}\0{key}".encode()).hexdigest()[:16]
    return f"ref/voices/approved/{owner}/{digest}.wav"


def check_approved(root, path, actor, key, data=None):
    rel = Path(path).relative_to(root).as_posix()
    if rel.casefold().startswith("ref/voices/approved/"):
        digest = hashlib.sha256(data if data is not None else Path(path).read_bytes()).hexdigest()
        if rel != approved_path(actor, key, digest):
            raise ValueError(f"【{actor}】正式样音内容或角色发生变化，须重新试听确认")


def sample_duration(path):
    try:
        if Path(path).suffix.lower() == ".wav":
            with wave.open(str(path), "rb") as reader:
                return reader.getnframes() / reader.getframerate()
        from mutagen.mp3 import MP3
        return MP3(path).info.length
    except ImportError as exc:
        raise ValueError("校验 MP3 时长需要先安装 requirements.txt 中的 mutagen") from exc
    except Exception as exc:
        raise ValueError(f"参考音频无法读取时长：{Path(path).name}") from exc


def audio_problems(paths, slug, has_visual):
    """按实际上传的去重文件核对 Seedance 参考音频预算。"""
    if not paths:
        return []
    fast = slug == "seedance-2.0-fast"
    limit, count = (15, 3) if fast else (30, 10)
    errors = []
    if fast and not has_visual:
        errors.append("Seedance 2.0 Fast 使用样音时至少需要一张图或一段视频")
    if len(paths) > count:
        errors.append(f"参考音频超过 {count} 条")
    total = 0
    for path in paths:
        try:
            if Path(path).suffix.lower() not in (".wav", ".mp3") or Path(path).stat().st_size > 15_000_000:
                errors.append(f"参考音频须为不超过 15 MB 的 WAV 或 MP3：{Path(path).name}")
                continue
            seconds = sample_duration(path)
            if not 2 <= seconds <= limit:
                errors.append(f"单条参考音频须为 2–{limit} 秒：{Path(path).name}")
            total += seconds
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    if total > limit + 1e-6:
        errors.append(f"参考音频合计 {total:g} 秒超过 {limit} 秒，请选用已确认的短版样音或文字声线")
    return errors


class VoiceLibrary:
    def __init__(self, root, rows):
        self.root = Path(root)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("音色库格式错误")
        self.rows = rows

    @classmethod
    def local(cls, root):
        path = Path(root) / "voices.json"
        return cls(root, json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else [])

    def resolve(self, key, speaker=None):
        """已写进稿件的引用必须确切可用，不能在提交时悄悄换人或改用文字。"""
        rows = [r for r in self.rows if r.get("name") == key]
        if len(rows) != 1:
            raise ValueError(f"音色ID「{key}」{'重复' if rows else '不存在'}")
        row = rows[0]
        if speaker and (row.get("character") or key) != speaker:
            raise ValueError(f"音色ID「{key}」与角色【{speaker}】不匹配")
        raw = row.get("file_path")
        if not isinstance(raw, str) or not raw or PureWindowsPath(raw).anchor:
            raise ValueError(f"音色ID「{key}」缺少有效的项目内音频路径")
        path = self.root / raw.replace("\\", "/")
        if ".." in path.parts or not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError(f"音色文件必须在项目内：{raw}")
        if AUDITIONS in path.resolve().relative_to(self.root.resolve()).parts:
            raise ValueError("试听候选不能作为正式样音")
        if not path.is_file() or path.suffix.lower() not in (".mp3", ".wav"):
            raise ValueError(f"找不到可用的 MP3/WAV 音色文件：{raw}")
        with path.open("rb") as f:
            header = f.read(12)
        if path.suffix.lower() == ".wav":
            valid = header.startswith(b"RIFF") and header[8:12] == b"WAVE"
        else:
            valid = header.startswith(b"ID3") or (len(header) >= 2 and header[0] == 255 and header[1] & 224 == 224)
        if not valid or path.stat().st_size <= 12:
            raise ValueError(f"音色文件头或长度异常：{raw}")
        check_approved(self.root, path, speaker or row.get("character") or key, key)
        return str(path.absolute())

    def preferred(self, speaker, profile):
        """整理稿件时有且仅有一个可用样本才自动选用。缺失、损坏或歧义均用声线文字。"""
        selected = profile.get("voice_id")
        keys = [selected] if selected else [r.get("name") for r in self.rows
                                            if (r.get("character") or r.get("name")) == speaker]
        valid = []
        for key in keys:
            if not key or not REFERENCE.fullmatch(f"{{音色库：{key}}}"):
                continue
            try:
                self.resolve(key, speaker)
            except (ValueError, OSError):
                continue
            valid.append(key)
        return f"{{音色库：{valid[0]}}}" if len(valid) == 1 else None

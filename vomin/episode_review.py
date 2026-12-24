"""整集文字交付检查。按实际稿件重建检查项，磁盘只存可追溯的复核证据。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
from tempfile import NamedTemporaryFile

from .design_metadata import FIELD, decode, require_valid
from .performance import cue_issues
from .segments import split_design
from .video_models import max_segment_seconds
from .voice import check_voices

DESIGN = "分镜设计稿"
VERSION = 1
ROOT = Path(__file__).resolve().parents[1] / "skills"


@lru_cache(maxsize=2)
def _checker(skill, filename):
    # 用仓库中的同一实现。不能从外部 workspace 加载程序或执行稿件。
    return runpy.run_path(str(ROOT / skill / "scripts" / filename))


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _text(value):
    if not isinstance(value, str):
        raise ValueError("剧本和分镜必须是文本")
    return value.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip()


def folder(ws, episode):
    if type(episode) is not int or episode < 1:
        raise ValueError("请指定有效的正整数集号")
    return Path(ws.root) / "drafts" / f"ep{episode:02d}"


def episode_number(value):
    number = str(value).strip().removesuffix(".0")
    if not number.isdecimal() or int(number) < 1:
        raise ValueError(f"集号无效 {value!r}")
    return int(number)


def draft(ws, episode, *, script=None, design=None, metadata=None, script_only=False):
    home = folder(ws, episode)
    path = Path(design) if design else home / "design.txt"
    src = Path(script) if script else path.with_name("script.md")
    row = {"episode": episode, "script": src.read_text(encoding="utf-8-sig")}
    if not script_only:
        meta = Path(metadata) if metadata else path.with_suffix(".metadata.json")
        row.update({DESIGN: path.read_text(encoding="utf-8-sig"), FIELD: meta.read_text(encoding="utf-8-sig")})
    return row


@dataclass(frozen=True)
class Task:
    label: str
    version: str
    source: str

    def blank(self):
        return {"label": self.label, "version": self.version, "quote": "", "note": ""}


def _plan(episode, script, design, metadata, limit, source_chapters):
    """每项只依赖相关正文。改稿不会给旧结论重新签名。"""
    tasks = {}
    errors = []
    counts = {"scenes": 0, "segments": 0, "shots": 0, "lines": 0, "windows": 0}

    def add(key, label, source, *context):
        if key in tasks:
            raise ValueError(f"复核编号重复 {key}")
        tasks[key] = Task(label, _digest([VERSION, episode, key, label, source, context]), source)

    def risks(prefix, notes, source, prompts=None):
        for msg in dict.fromkeys(notes):
            ref = re.search(r"第(\d+)段|ep\d+_p(\d+)\b", msg)
            content = source
            if ref and prompts:
                content = prompts.get(int(ref[1] or ref[2]), source)
            add(prefix + _digest(msg)[:12], "说明处理依据 · " + msg, content)

    writer = _checker("novel-to-drama", "check_script.py")
    report = writer["parse_text"](script)
    writer["validate"](report, require_chapters=bool(source_chapters))
    if len(report.speech) != len(report.readings):
        errors.append("剧本发声与演法条目数量不符")
    if not report.episode.isdecimal() or int(report.episode) != episode:
        errors.append(f"剧本集号与第 {episode} 集不符")
    errors.extend(f"剧本第{i.line}行 {i.message}" for i in report.errors)
    for name, at, cue in report.readings:
        errors.extend(f"剧本{at}【{name}】{issue}" for issue in cue_issues(cue))
    counts.update(scenes=len(report.scenes), lines=len(report.speech))
    lines = script.splitlines()
    for i, scene in enumerate(report.scenes):
        end = report.scenes[i+1].line - 1 if i+1 < len(report.scenes) else len(lines)
        header = lines[:scene.line-1] if i == 0 else []
        add(f"s{i+1:02}", f"本场选择与因果 · {scene.location}",
            "\n".join(lines[scene.line-1:end]), *header)
    risks("script-warning-", [w.message for w in report.warnings], script)
    if design is None:
        return tasks, errors, counts

    shots = split_design(episode, design)
    if not shots:
        raise ValueError("缺分镜设计稿")
    if not metadata:
        raise ValueError("缺分镜元数据")
    doc = decode(metadata)
    require_valid(shots, doc)
    director = _checker("drama-director-design", "check_segment_prompt.py")
    segments = director["parse"](design, doc, episode)
    loads, reviews = [], []
    issues, notes = director["check"](segments, limit, loads=loads, strict_performance=True)
    errors.extend(issues)
    errors.extend(director["compare_report"](segments, report, reviews=reviews, strict_performance=True))
    for row in reviews:
        errors.extend(f"剧本{row['line']}【{row['speaker']}】{msg}" for msg in row["issues"])
    # 此处只检查文本。实际样音文件和库内身份由生成前的声音预检核对。
    voice_errors, voice_notes = check_voices(shots)
    errors.extend(voice_errors)
    notes.extend(n for n in voice_notes if "未核实音色ID与文件" not in n)
    total = sum(len(s["shots"]) for s in segments)
    windows = sum(len(m["dlg"]) for s in segments for m in s["shots"])
    counts.update(segments=len(segments), shots=total, windows=windows)
    if (len(segments) != len(shots) or len(loads) != total or len(reviews) != len(report.speech)
            or sum(len(row["windows"]) for row in reviews) != windows):
        errors.append("整集检查未覆盖全部段、镜头、剧本原话与发声窗")
    if errors:
        return tasks, list(dict.fromkeys(errors)), counts

    # 由解析出的实际发声顺序配对，重复的原话也分别算。不可拿上一镜代替本镜。
    deliveries = iter((row, w) for row in reviews for w in row["windows"])
    for i, seg in enumerate(segments):
        key = f"p{seg['no']:02}"
        prev = segments[i-1]["final"] if i else ""
        following = segments[i+1]["space"] if i+1 < len(segments) else ""
        add(key, f"空间、光声与接镜 · {seg['title']}", shots[i]["prompt"], doc["segments"][i],
            prev, following)
        for m in seg["shots"]:
            mk = f"{key}.m{m['no']:02}"
            add(mk, f"动作负荷与观众所得 · {m['title']}", m["body"], m, seg["style"],
                seg["space"], seg["cut_at"], seg["lock"])
            for j, line in enumerate(m["dlg"], 1):
                row, w = next(deliveries)
                label = f"声画与用意 · {row['speaker']} [{w['start']:g}s-{w['end']:g}s] {w['text']}"
                add(f"{mk}.v{j:02}", label, m["body"], tasks[mk].version, row["script_cue"], line)
    cut = sum(seg["cut_at"] for seg in segments)
    if report.duration and abs(report.duration - cut) > max(10, report.duration * .2):
        notes.append(f"剧本预计 {report.duration:g} 秒，按切点合计 {cut:g} 秒，核对是否漏场或漏段")
    risks("warning-", notes, design, {s["no"]: shot["prompt"] for s, shot in zip(segments, shots)})
    add("story", "开场、反转与结尾兑现", design, script, doc)
    add("pace", "最长等待、读屏与切点", design, script, doc)
    return tasks, [], counts


def _plain(value):
    return re.sub(r"[\W\d_]+", "", value).lower() if isinstance(value, str) else ""


EMPTY = re.compile(r"(?:已经|已|待|全部|均|都|确认|检查|复核|核对|完成|通过|无误|无问题|没问题|正常|"
                   r"符合要求|合理|无|同上|略|待定|无需|占位|todo|ok|pass|na)+$")


def _pending(task, item, notes):
    if not isinstance(item, dict) or item.get("version") != task.version:
        return "缺记录或稿件已变"
    if set(item) != set(task.blank()) or item["label"] != task.label:
        return "项目格式或标题不符"
    quote, note = item["quote"], item["note"]
    if not isinstance(quote, str) or len(_plain(quote)) < 2 or quote not in task.source:
        return "缺本项原文依据"
    plain = _plain(note)
    if len(plain) < 5 or EMPTY.fullmatch(plain) or plain in _plain(task.source):
        return "缺具体判断，不能只填通过或照抄原文"
    if notes[plain] > 1:
        return "多项判断完全重复，请分别说明"
    return ""


def inspect(ws, row, *, script_only=False, prepare=False, limit=None):
    """正常检查只读。prepare 只生成空白待核项，原样保留未失效的作答。"""
    ep = episode_number(row.get("episode"))
    path = folder(ws, ep) / "review.json"
    if limit is None:
        limit = max_segment_seconds((ws.config.get("ark") or {}).get("video_model"))
    design = None if script_only else _text(row.get(DESIGN, ""))
    tasks, errors, counts = _plan(ep, _text(row.get("script", "")), design, row.get(FIELD),
                                  limit, row.get("source_chapters"))
    old = {}
    if path.exists():
        doc = decode(path.read_text(encoding="utf-8-sig"))
        if (type(doc.get("version")) is not int or doc["version"] != VERSION
                or type(doc.get("episode")) is not int or doc["episode"] != ep
                or not isinstance(doc.get("items"), dict)):
            raise ValueError(f"{path} 复核版本、集号或条目无效，未覆盖")
        old = doc["items"]
    if prepare and not errors:
        items = {}
        for key, task in tasks.items():
            saved = old.get(key)
            if isinstance(saved, dict) and saved.get("version") == task.version:
                items[key] = saved
            else:
                items[key] = task.blank()
        if script_only:
            items.update((k, v) for k, v in old.items() if not re.fullmatch(r"s\d+|script-warning-.*", k))
        if items != old:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
                json.dump({"version": VERSION, "episode": ep, "items": items}, tmp, ensure_ascii=False, indent=2)
                tmp.write("\n")
            os.replace(tmp.name, path)
        old = items
    notes = Counter(_plain(old[k].get("note")) for k in tasks if isinstance(old.get(k), dict))
    pending = {k: f"{reason} · {t.label}" for k, t in tasks.items()
               if (reason := _pending(t, old.get(k), notes))}
    return {"episode": ep, "path": str(path), **counts, "total": len(tasks),
            "pending": pending, "errors": errors, "passed": not (errors or pending)}


def summary(result):
    left = len(result["pending"])
    return (f"第{result['episode']}集 文字复核 {result['total']-left}/{result['total']} 项，"
            f"{result['scenes']} 场、{result['segments']} 段、{result['shots']} 镜、"
            f"{result['lines']} 条原话、{result['windows']} 个发声窗，"
            f"{len(result['errors'])} 项错误，{left} 项待核")


def require(ws, row, *, script_only=False, limit=None):
    result = inspect(ws, row, script_only=script_only, limit=limit)
    if not result["passed"]:
        detail = result["errors"] + [f"{k} {v}" for k, v in result["pending"].items()]
        raise ValueError("\n".join([summary(result), *detail[:6],
                                   f"请核对 {result['path']}，用 cli.py review 查看完整清单"]))
    return result


def validate_change(ws, current, patch, *, limit=None):
    """仅校验本次改动。分镜、元数据局部写回必须与同一行的其余字段组成有效整集。"""
    if not any(k in patch for k in ("script", DESIGN, FIELD)):
        return
    row = {**current, **patch}
    if DESIGN in patch or FIELD in patch:
        require(ws, row, limit=limit)
    else:
        require(ws, row, script_only=True)


def verify_readback(expected, rows):
    """核对本次获准的文字和分镜所依赖的保留字段。绝不自动重写。"""
    index = {}
    for row in rows:
        index.setdefault(episode_number(row.get("episode")), []).append(row)
    for item in expected:
        number = episode_number(item["episode"])
        matches = index.get(number, [])
        if len(matches) != 1:
            raise ValueError(f"第 {number} 集回读记录缺失或重复")
        for key, label in (("script", "初版剧本"), (DESIGN, DESIGN), (FIELD, FIELD)):
            if key not in item:
                continue
            compare = decode if key == FIELD else _text
            if compare(matches[0].get(key)) != compare(item[key]):
                raise ValueError(f"第 {number} 集{label}回读不符")

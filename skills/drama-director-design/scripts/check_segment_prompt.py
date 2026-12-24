#!/usr/bin/env python3
"""分镜设计稿的结构、时长、资产、对白与镜头校验，格式见主文件第 16 节。

python3 check_segment_prompt.py design.txt --script script.md --target 15 --json
"""

from __future__ import annotations

import argparse
import json
import re
import runpy
import sys
from pathlib import Path

# 与实际生成入口共用段头与镜头格式。允许从任意工作目录直接执行。
ROOT = str(Path(__file__).resolve().parents[3])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from vomin.directing import review_direction
from vomin.performance import compare_cues, cue_issues
from vomin.screen_reading import reading_summary, reading_label
from vomin.design_metadata import bind_metadata, companion, decode, model_text
from vomin.segments import SEG_RE, SHOT_RE, inspect_timing, split_design
from vomin.video_prompt import SUFFIX_START, prompt_problems
from vomin.voice import check_voices, load_profiles
from vomin.timbre import ROLE, SOUND, VOICE_ONLY, VoiceLibrary

DLG_RE = re.compile(r"^\[([\d.]+)s-([\d.]+)s\]，(.+?)：(.+)$")
LOCK_RE = re.compile(r"^【([^】]+)】\s*(?:(?:外貌设定|画面参考)\s*[:：])?\s*[:：]?\s*\{([^：:}]+)[:：]([^}]+)\}")
VOICE_RE = re.compile(r"声音(?:设定|参考)\s*[:：]\s*\{(音色库)[:：]([^}]+)\}")
LOOK_NOTE = re.compile(r"[（(][^（）()\n]*(?:图仅取|只参考|仅参考|五官|脸型|发型|刘海|长发|短发|卷发|"
                       r"穿着|身穿|本[集段场]穿|穿[^，。；（）()\n]*[衣裤裙鞋袜衫]|连衣裙|短裤|牛仔裤|西装|人字拖)")
BODY_ASSET_RE = re.compile(r"【([^】]+)】")

SHOT_SIZE = ["大特写", "特写", "中近景", "近景", "中远景", "中景", "全景", "远景", "空镜", "广角"]
CAMERA = ["固定机位", "推进", "推近", "拉远", "后拉", "横移", "平移", "升降", "跟拍",
          "跟摇", "环绕", "焦点转移", "上摇", "下摇", "摇镜", "俯拍", "仰拍", "航拍", "手持",
          "机位", "过肩", "主观", "反打", "贴地", "低机位", "高机位",
          "门内", "门外", "室内", "窗外", "视角", "机位侧", "前推", "缓推", "后拉", "下压", "跟移",
          "眼平齐", "齐高", "平拍", "齐眼", "齐腰", "斜拍", "侧前方", "侧后方", "贴屏幕", "贴近", "平视"]
STOP = ["停", "落幅", "切", "收", "离画", "黑场", "压黑", "定住", "结束"]
BANNED = ["史诗", "震撼", "极致", "炸裂", "燃爆", "封神", "天花板"]
OMIT = ["同上", "接上段", "延续上一段", "保持之前", "如前述", "同前", "承接上段"]

# 运镜条件冲突与模糊写法（判据见 references/camera-movement-and-lens.md 第 5、10 节）
PUSH_WORDS = ["推近", "推进", "前推", "缓推", "轻推"]
SIZE_LOCK = ["大小不变", "大小保持", "保持人物大小", "主体大小不变", "保持景别", "景别不变",
             "维持景别", "取景范围不变", "构图不变"]
ORBIT_WORDS = ["环绕", "绕行", "绕弧"]
ORBIT_LOCK = ["朝向固定", "朝向不变", "朝向锁定", "机位朝向固定", "镜头朝向不变"]
FOCUS_WORDS = ["移焦", "焦点转移", "跟焦"]
FOCUS_LOCK = ["都清晰", "均清晰", "两者都清晰", "双方都清晰", "两人都清晰"]
TRACK_WORDS = ["跟拍", "跟摇", "跟随", "伴飞"]
TRACK_LOCK = ["越跟越近", "距离不断缩短", "持续逼近", "距离逐渐缩短", "越来越近"]
AMBIG_SIZE = ["近一点", "远一点", "大一点", "小一点", "放大一点", "再近些"]
# 台词括号里的内心状态：演不出来、听不出来，必须改成可听的气息/语速/音量
INNER_STATE = ["心里", "心想", "暗想", "脑海里", "琢磨", "暗自"]
# 镜头正文里的比喻/推断词：小说写法，不是可拍指令
SIMILE = ["像", "似的", "仿佛", "如同", "宛如"]
SIMILE_SAFE = ["影像", "图像", "画像", "像素", "镜像", "录像", "想象", "像样", "人像",
               "摄像头", "头像", "成像", "像差"]
# 画外方向词：只写"画外"等于没说方向
DIR_WORDS = ["画左", "画右", "画上", "画下", "上方", "下方", "左方", "右方",
             "身后", "面前", "头顶", "正前", "眼前"]
GAZE_WORDS = ["视线", "目光", "眼神", "看向", "望向", "盯着", "落向", "别开"]
# 发声证据词：参数式与自然语两种写法都认
VOICE_HINTS = ["气息", "加重", "上扬", "压低", "音量", "声量", "声音", "声线", "轻声", "低声", "压着声", "压到最低", "压低", "拔高",
               "语速", "逐字", "一句", "一顿", "停", "顿", "尾音", "尾字", "尾句", "末字",
               "落重", "落稳", "落平", "平落", "平直", "砸下", "收住", "收死", "拖", "上挑", "轻挑", "一声", "先升后砸", "短促", "甩出", "挤出", "火气", "牙缝",
               "往下压", "断掉", "切断", "短问", "抢快", "放轻", "落重", "发紧",
               "连读", "气声", "重读", "轻读", "轻落", "抢半拍", "泄气", "轻问", "追问", "逼问",
               "大笑", "冷笑", "哽咽", "哑声", "轻哼", "腹语", "低吼", "苦笑", "发颤", "脱口", "笑着说"]
IMG_TABLES = {"场景库", "角色库", "道具库", "素材库", "资产库"}
SEG_MAX = 30


def fmt(t: float) -> str:
    return f"{t:g}s" if t is not None else "待核"


def cn_len(s: str) -> int:
    return len(re.sub(r"[^\u4e00-\u9fff]", "", s))


def block_len(line: str) -> int:
    s = line.split("】", 1)[-1] if line.startswith("【") else line
    return len(re.sub(r"\s", "", s))


def parse(text: str, metadata=None, episode=None) -> list[dict]:
    segs: list[dict] = []
    cur = None
    shot = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if cur is not None:
                cur["lines"].append(raw)
            continue
        m = SEG_RE.match(line)
        if m:
            cur = {"no": int(m.group(1)), "dur": float(m.group(2)), "title": m.group(3),
                   "shots": [], "lock": [], "lines": [raw], "sections": set(), "block": "",
                   "live": "", "style": "", "space": "", "final": "", "in_lock": False,
                   "dlg_errors": [], "issues": []}
            segs.append(cur)
            shot = None
            continue
        if cur is None:
            continue
        cur["lines"].append(raw)
        if SUFFIX_START.match(line):
            cur["block"] = "suffix"
            shot = None
        if cur["block"] == "suffix":
            continue
        m = SHOT_RE.match(line)
        if m:
            shot = {"no": int(m.group(1)), "start": float(m.group(2)), "end": float(m.group(3)),
                    "title": m.group(4), "body": "", "dlg": []}
            cur["shots"].append(shot)
            cur["block"] = ""
            continue
        m = DLG_RE.match(line)
        if m and shot is not None:
            shot["dlg"].append({"start": float(m.group(1)), "end": float(m.group(2)),
                                 "who": m.group(3).strip(), "text": m.group(4).strip()})
            continue
        if line.startswith("【本段资产锁定】"):
            cur["in_lock"] = True
            cur["sections"].add("lock")
            cur["block"] = "lock"
            continue
        if line.startswith("【本段现场生成】"):
            cur["in_lock"] = False
            cur["sections"].add("live")
            cur["block"] = "live"
            cur["live"] = line
            continue
        if line.startswith("【本段整体基准】"):
            cur["in_lock"] = False
            cur["sections"].add("base")
            cur["block"] = "style"
            cur["style"] = line
            continue
        if line.startswith("【本段初始空间】"):
            cur["in_lock"] = False
            cur["sections"].add("space")
            cur["block"] = "space"
            cur["space"] = line
            continue
        if line.startswith("【本段终态】"):
            cur["in_lock"] = False
            cur["sections"].add("final")
            cur["block"] = "final"
            cur["final"] = line
            continue
        blk = cur.get("block")
        if blk == "lock":
            # 待补资产：没有参考图，但仍是本段合法资产名
            m = re.match(r"^待补：【([^】]+)】", line)
            if not m:
                m = re.match(r"^待出图：【([^】]+)】", line)
            if m:
                cur["lock"].append({"name": m.group(1), "table": "待补", "row": "", "voice": None})
                continue
            if line.strip().endswith("："):
                continue  # 类型分组标题（角色：/场景：/道具：）
            m = LOCK_RE.match(line)
            if m:
                name, table, row = (x.strip() for x in m.groups())
                voice = None
                vm = VOICE_RE.search(line)
                if vm:
                    voice = vm.group(2).strip()
                # 仅提示可能重复或覆盖参考图的造型。场景方向、声线和表演不在此范围。
                visual = SOUND.split(line[m.end():], maxsplit=1)[0]
                cur["lock"].append({"name": name, "table": table, "row": row, "voice": voice,
                                    "look_note": bool(ROLE.match(line) and LOOK_NOTE.search(visual))})
            continue
        if blk in ("live", "style", "space", "final"):
            cur[blk] = cur.get(blk, "") + "\n" + line
            continue
        if shot is not None:
            shot["body"] += line
    for seg in segs:
        seg["timing_errors"], seg["handle"] = inspect_timing("\n".join(seg["lines"]))
    if metadata is not None and segs:
        try:
            doc = decode(metadata)
            number = episode if episode is not None else doc.get("episode")
            if type(number) is not int or number < 1:
                raise ValueError("分镜元数据缺少有效集号")
            chunks = split_design(number, text)
            bind_metadata(chunks, doc)
            for s, chunk in zip(segs, chunks):
                s["timing_errors"].extend(e for e in chunk.get("metadata_issues", [])
                                          if e.removeprefix("分镜元数据：") not in s["timing_errors"])
                if "cut_at" in chunk:
                    s["cut_at"] = chunk["cut_at"]
                    s["handle"] = s["dur"] - chunk["cut_at"]
                else:
                    s["handle"] = 0
                    s["metadata_invalid"] = True
        except (ValueError, RecursionError) as exc:
            segs[0]["timing_errors"].append(f"分镜元数据无效：{exc}")
            segs[0]["metadata_invalid"] = True
    return segs


def review_shots(segs, loads, errors=None):
    drafts = [{"shot_id": f"第{s['no']:02d}段", "prompt": "\n".join(s["lines"]), "cut_at": s.get("cut_at")}
              for s in segs]
    return review_direction(drafts, loads=loads, errors=errors)


def check(segs: list[dict], target: float, expected_total: float | None = None,
          max_chars: int | None = None, *, loads=None, strict_performance=False) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    if not segs:
        return ["没有解析到任何段（段头应为 【第01段｜[0s-30s]｜标题】）"], notes

    total = 0.0
    look_notes: dict[str, list[str]] = {}
    for s in segs:
        tag = f"第{s['no']:02d}段"
        need = [("lock", "本段资产锁定"), ("live", "本段现场生成"), ("base", "本段整体基准"),
                ("space", "本段初始空间"), ("final", "本段终态")]
        for key, name in need:
            if key not in s["sections"]:
                errors.append(f"{tag} 缺【{name}】")
        if not s["lock"] and not any(VOICE_ONLY.match(line.strip()) for line in s["lines"]):
            errors.append(f"{tag} 资产锁定为空")
        if not s["shots"]:
            errors.append(f"{tag} 没有镜头")

        # 时间轴
        errors.extend(f"{tag} {message}" for message in s["timing_errors"])
        if s["dur"] > target + 1e-6:
            errors.append(f"{tag} 段长 {fmt(s['dur'])} > 上限 {fmt(target)}")
        total += s["dur"]

        # 资产
        for entry in s["lock"]:
            if entry.get("look_note"):
                look_notes.setdefault(entry["name"], []).append(f"{s['no']:02d}")
        names = [e["name"] for e in s["lock"]]
        if len(names) != len(set(names)):
            errors.append(f"{tag} 资产锁定有重名")
        img_locked = [e["name"] for e in s["lock"] if e["table"] in IMG_TABLES]
        prompt = "\n".join(s["lines"]).strip()
        if "cut_at" not in s and not s.get("metadata_invalid"):
            try:
                model_text(prompt)
            except ValueError as exc:
                errors.append(f"{tag} {exc}")
        errors.extend(f"{tag} {message}" for message in prompt_problems(prompt))
        count = len("".join(prompt.split()))
        if max_chars is not None and count > max_chars:
            errors.append(f"{tag} {count} 个非空白字符，超过指定上限 {max_chars}")

        lock_set = set(names)
        used = set()
        for nm in BODY_ASSET_RE.findall(s["style"] + s["space"] + s["final"] + s["live"]):
            if nm in lock_set:
                used.add(nm)
        for sh in s["shots"]:
            for nm in BODY_ASSET_RE.findall(sh["body"]):
                if nm in ("待补", "画外音", "待出图"):
                    continue
                if nm not in lock_set:
                    errors.append(f"{tag} 镜头{sh['no']:02d} 引用了锁定区没有的资产【{nm}】")
                else:
                    used.add(nm)
            for d in sh["dlg"]:
                if re.search(r"画外|内心独白|OS|旁白|电话|读信", d["who"]):
                    continue  # 画外声只有声音，不需要参考图
                who = d["who"].replace("画外音", "").strip()
                m2 = BODY_ASSET_RE.search(who)
                if m2:
                    if m2.group(1) not in lock_set:
                        errors.append(f"{tag} 台词说话人【{m2.group(1)}】不在锁定区")
                    else:
                        used.add(m2.group(1))
                else:
                    errors.append(f"{tag} 台词说话人未用【】括起：{who}")
        for nm in img_locked:
            if nm not in used:
                notes.append(f"{tag} 锁定资产【{nm}】在正文里没出现")
        for nm in names:
            if nm not in used:
                notes.append(f"{tag} 锁定了【{nm}】但正文没用")

        # 裸名检查（长名优先，避免 陈诚 / 陈诚公寓玄关 互相误报）
        masked = BODY_ASSET_RE.sub("§", s["style"] + s["live"] + s["space"] + s["final"]
                                  + "".join(sh["body"] for sh in s["shots"]))
        masked = re.sub(r"「[^」]*」", "§", masked)  # 引号内是台词/屏幕文字，不是资产引用
        masked = re.sub(r"（字幕[^）]*）[^\n]*", "§", masked)  # 字幕行同样是画面内容，不是资产引用
        for nm in sorted(names, key=len, reverse=True):
            if nm in masked:
                # 【】只用于「引用锁定的那张参考图」；泛指同类物件（自己的手机/桌上的杯子）不该加【】
                notes.append(f"{tag} 正文提到「{nm}」但没加【】（若指锁定资产应写【{nm}】）")
                masked = masked.replace(nm, "§")

        # 台词
        for sh in s["shots"]:
            for d in sh["dlg"]:
                dur = d["end"] - d["start"]
                if dur <= 0 or d["start"] < sh["start"] - 1e-6 or d["end"] > sh["end"] + 1e-6:
                    errors.append(f"{tag} 镜头{sh['no']:02d} 台词窗口 [{fmt(d['start'])}-{fmt(d['end'])}] 不在镜头内")
                txt = d["text"]
                if not (txt.startswith("「") and txt.endswith("」")):
                    errors.append(f"{tag} 台词未用「」括起：{txt[:14]}")
                rate = cn_len(txt) / dur if dur > 0 else 999
                if rate > 5.3:
                    errors.append(f"{tag} 台词语速 {rate:.1f} 字/秒 > 5.3：{txt[:14]}")
                for w in INNER_STATE:
                    if w in d["who"]:
                        errors.append(f"{tag} 镜头{sh['no']:02d} 台词括号写了内心状态「{w}」："
                                      f"改成可听的气息/语速/音量（如「倒吸一口气、语速发紧地说」），"
                                      f"或说话人在画内时可见的动作")
                        break
                if "画外" in d["who"] and not any(w in d["who"] for w in DIR_WORDS):
                    notes.append(f"{tag} 镜头{sh['no']:02d} 台词括号只写「画外」没给方向："
                                 f"补画左/画右/画外上/画外下（如「压向画左画外」）")
                # 只查读法，不能把角色名或声源标记当成表演。
                who = d["who"]
                pm = re.search(r"（([^（）]*)）", who)
                for issue in cue_issues(pm[1] if pm else ""):
                    target_list = errors if strict_performance else notes
                    target_list.append(f"{tag} 镜头{sh['no']:02d} [{fmt(d['start'])}-{fmt(d['end'])}] {issue}")
                hits = sum(1 for w in VOICE_HINTS if pm and w in pm[1])
                if hits < 1:
                    notes.append(f"{tag} 镜头{sh['no']:02d} 台词括号缺发声方式：先写状态/动作，"
                                 f"再写声音与语流（音量、语速、停顿、尾音至少落到一项）")
        # 时码格式：项目统一用 [X.Xs]，别混用 00:00.00
        for sh in s["shots"]:
            if re.search(r"\b0?0:\d{2}\.\d{2}", sh["body"]):
                notes.append(f"{tag} 镜头{sh['no']:02d} 用了 00:MM.SS 时码：改成 [X.Xs]，与镜头头统一")
                break

        # 丢台词防线：对白戏整段没有台词行，多半是漏了
        if not any(sh["dlg"] for sh in s["shots"]):
            notes.append(f"{tag} 本段没有任何台词行：确认不是漏了（脚本查不出「少台词」）")

        # 可见性：近景/特写里不得写画外资产（除非带位置词）
        LAYER = ["前景", "中景", "后景", "画左", "画右", "画面", "入画", "反射", "影子", "虚化", "画外"]
        for sh in s["shots"]:
            body_ = sh["body"]
            size = next((x for x in SHOT_SIZE if x in body_[:40]), "")
            if size not in ("近景", "中近景", "特写", "大特写"):
                continue
            found = BODY_ASSET_RE.findall(body_)
            if not found:
                continue
            subj = found[0]
            tbl = {e["name"]: e["table"] for e in s["lock"]}
            for nm in dict.fromkeys(found):
                if tbl.get(nm) != "角色库":
                    continue
                if nm == subj:
                    continue
                for m in re.finditer("【" + re.escape(nm) + "】", body_):
                    ctx = body_[max(0, m.start() - 18):m.end() + 12]
                    if not any(w in ctx for w in LAYER):
                        errors.append(f"{tag} 镜头{sh['no']:02d} {size}里写了画外资产【{nm}】，"
                                      f"应改写成画面方向（画左/画右/画外）或补位置词")

        # 镜头写法
        for sh in s["shots"]:
            body = sh["body"]
            head = body[:110]
            if not any(k in head for k in SHOT_SIZE):
                errors.append(f"{tag} 镜头{sh['no']:02d} 起笔 110 字内没写景别")
            if not any(k in head for k in CAMERA):
                errors.append(f"{tag} 镜头{sh['no']:02d} 起笔 110 字内没写机位/运镜（固定机位也算）")
            # 运镜落点按触发时点检查，统一由 review_direction 给出，避免把摇头当成摇镜。

        # 运镜条件冲突：同镜里两个要求互相抵消
        for sh in s["shots"]:
            vis = re.sub(r"「[^」]*」", "§", sh["body"])
            pairs = [
                (PUSH_WORDS, SIZE_LOCK, "推近/前推的同时要求主体大小或景别不变"),
                (ORBIT_WORDS, ORBIT_LOCK, "环绕的同时锁死机位朝向"),
                (FOCUS_WORDS, FOCUS_LOCK, "移焦的同时要求两个主体都清晰"),
                (TRACK_WORDS, TRACK_LOCK, "跟拍的同时要求距离不断缩短"),
            ]
            for words, locks, msg in pairs:
                if any(w in vis for w in words) and any(w in vis for w in locks):
                    errors.append(f"{tag} 镜头{sh['no']:02d} 运镜条件打架：{msg}"
                                  f"（改法见 camera-movement-and-lens.md 第 10 节）")
            for w in AMBIG_SIZE:
                if w in vis:
                    notes.append(f"{tag} 镜头{sh['no']:02d} 出现模糊景别词「{w}」，"
                                 f"改用画面边界（腰部以上/胸部以上/面部特写）")
            sim = vis
            for safe in SIMILE_SAFE:
                sim = sim.replace(safe, "")
            for w in SIMILE:
                if w in sim:
                    notes.append(f"{tag} 镜头{sh['no']:02d} 正文出现比喻/推断词「{w}」："
                                 f"改写成可拍的物理动作（如「脚步轻得像只猫」→「脚掌先落地、脚跟再慢慢压下」）")
                    break
            for m in re.finditer("画外", vis):
                ctx = vis[max(0, m.start() - 10):m.end() + 10]
                if any(g in ctx for g in GAZE_WORDS) and not any(w in ctx for w in DIR_WORDS):
                    notes.append(f"{tag} 镜头{sh['no']:02d} 视线指向「画外」却没给方向："
                                 f"补画左/画右/画外上/画外下，并与【本段初始空间】的轴线一致")
                    break

        # 核对必填信息，不以汉字数量推断质量。
        for label, text in (("整体基准", s["style"]), ("初始空间", s["space"]),
                            ("终态", s["final"]), ("现场生成", s["live"])):
            if text and not block_len(text):
                errors.append(f"{tag} 【本段{label}】内容为空")
        # 现场生成：只列要重建的条目，不写「取自参考图/不再重建」这类说明
        live_body = s["live"].split("】", 1)[-1]
        for w in ("不再重建", "取自参考图", "取用层", "重建层", "没有独立参考图"):
            if w in live_body:
                notes.append(f"{tag} 【本段现场生成】出现「{w}」：只列要重建的元素（1. 2. 3.），"
                             f"不写来源说明")
                break
        if live_body.strip() and live_body.strip() != "无" and not re.search(r"(?m)^\s*1[.、]", live_body):
            notes.append(f"{tag} 【本段现场生成】没有分条：用 1. / 2. / 3. 各占一行列出要重建的元素")
        for sh in s["shots"]:
            if not sh["body"].strip():
                errors.append(f"{tag} 镜头{sh['no']:02d} 正文为空")

        # 镜数声明
        cn = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10,
              "十一":11,"十二":12,"十三":13,"十四":14,"十五":15,"十六":16,"十七":17,"十八":18}
        mnum = re.search(r"([一二三四五六七八九十]+)镜按下列时码", s["style"])
        if mnum:
            claim = cn.get(mnum.group(1))
            if claim and claim != len(s["shots"]):
                errors.append(f"{tag} 声明「{mnum.group(1)}镜」但实际有 {len(s['shots'])} 个镜头")

        # 终态：只记切出瞬间的状态，不写动作、不写下段指令
        for w in ("下一段", "下一集", "下一镜", "接着拍"):
            if w in s["final"]:
                notes.append(f"{tag} 【本段终态】出现「{w}」：终态只记切出瞬间的状态（位置/朝向/持握/开门角度/道具），"
                             f"不写动作、不写下段指令——否则模型会把它当镜头再演一遍")
                break


        # 其它
        blob = s["style"] + s["space"] + "".join(sh["body"] for sh in s["shots"])
        for w in BANNED:
            if w in blob:
                errors.append(f"{tag} 出现抽象大词「{w}」")
        for w in OMIT:
            if w in blob:
                errors.append(f"{tag} 出现省略语「{w}」")

    notes.extend(review_shots(segs, loads, errors))
    for name, numbers in look_notes.items():
        notes.append(f"第{'、'.join(numbers)}段【{name}】请核对造型括注。衣着沿用实际参考图，"
                     "删去重复外貌描述，剧情所需的变化写进对应镜头。")
    if expected_total is not None and abs(total - expected_total) > 1e-6:
        errors.append(f"全片总时长 {fmt(total)} 与目标 {fmt(expected_total)} 不符")
    return errors, notes


def compare_script(segs: list[dict], path: Path, *, reviews=None, strict_performance=False) -> list[str]:
    """对照原剧本的发声和屏幕文字，动作与音效仍由导演按场复核。"""
    # 与编剧共用解析器，避免两处对同一行的说话人、注释或字幕有不同解释。
    writer = Path(__file__).resolve().parents[2] / "novel-to-drama/scripts/check_script.py"
    try:
        report = runpy.run_path(str(writer))["parse"](path)
    except (OSError, UnicodeError) as exc:
        return [f"无法读取剧本或编剧检查器：{exc}"]
    return compare_report(segs, report, reviews=reviews, strict_performance=strict_performance)


def compare_report(segs, report, *, reviews=None, strict_performance=False):
    """接受已解析的同集剧本，供写入与生成前的整集核对共用。"""
    if not report.scenes:
        return ["剧本未识别到场次，请提供对应集的常规剧本或旧切镜头稿"]
    if report.errors:
        return [f"剧本第 {i.line} 行：{i.message}" for i in report.errors]

    errors = []
    # 一句可拆到多镜。每镜必须接上原句余文，不能把甲的尾字挪给乙或吞并下一句。
    expected = iter(enumerate(report.speech, 1))
    current = next(expected, None)
    windows = []
    for seg in segs:
        for shot in seg["shots"]:
            for line in shot["dlg"]:
                at = f"第{seg['no']:02d}段镜头{shot['no']:02d}"
                if current is None:
                    errors.append(f"{at} 多出发声：{line['text']}")
                    continue
                index, (name, remaining, is_os) = current
                speaker = BODY_ASSET_RE.search(line["who"])
                text = line["text"].removeprefix("「").removesuffix("」")
                if not speaker or speaker[1] != name:
                    errors.append(f"{at} 第{index}句说话人应为【{name}】")
                delivery = BODY_ASSET_RE.sub("", line["who"])
                if "画外读信" in report.readings[index-1][2] and not delivery.startswith("画外音"):
                    errors.append(f"{at} 第{index}句剧本指定画外读信，须保持画外音")
                if is_os != ("内心独白" in delivery or bool(re.search(r"\bOS\b", delivery, re.I))):
                    errors.append(f"{at} 第{index}句内心独白标记与剧本不符")
                if not text or not remaining.startswith(text):
                    errors.append(f"{at} 第{index}句台词不符，应接「{remaining}」，实际「{text}」")
                    return errors  # 已失去对齐位置，避免后续连锁误报
                remaining = remaining[len(text):]
                if reviews is not None:
                    match = re.search(r"（([^（）]*)）", line["who"])
                    windows.append({"at": at, "start": line["start"], "end": line["end"],
                                    "text": text, "cue": match[1] if match else ""})
                    if not remaining:
                        _, source_line, cue = report.readings[index - 1]
                        issues = cue_issues(cue)
                        if strict_performance:
                            issues.extend(compare_cues(cue, [w["cue"] for w in windows]))
                        reviews.append({"index": index, "speaker": name, "line": source_line,
                                        "text": report.speech[index - 1][1], "script_cue": cue,
                                        "windows": windows, "issues": issues})
                        windows = []
                current = (index, (name, remaining, is_os)) if remaining else next(expected, None)
    if current:
        index, (name, remaining, _) = current
        errors.append(f"剧本第{index}句发声未完成：【{name}】「{remaining}」")

    # 只查画面正文，不能让同字的读信声、标题、资产说明代替实际亮屏。
    # 一次性迭代，后续字幕只能使用前一条之后出现的文字。
    visible = (text for seg in segs for shot in seg["shots"]
               for text in re.findall(r"「([^」]*)」", shot["body"]))
    for index, text in enumerate(report.screen_texts, 1):
        if text not in visible:
            errors.append(f"第{index}条屏幕文字缺失、改字或顺序不符：「{text}」")
            break
    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--script", type=Path, help="直接核对同集剧本的台词、说话人、OS 和屏幕文字")
    ap.add_argument("--strict-performance", action="store_true",
                    help="联合制稿时核对逐句演法原短语，缺失、错序或疑似只写读法返回非零")
    ap.add_argument("--workspace", type=Path, help="核对本地声音档案与逐段声音设定")
    ap.add_argument("--metadata", type=Path, help="可选，默认查找同名 .metadata.json")
    ap.add_argument("--episode", type=int, help="与元数据核对集号")
    ap.add_argument("--target", type=float, default=SEG_MAX)
    ap.add_argument("--total", type=float, help="生成总秒数，含剪辑余量")
    ap.add_argument("--cut-total", type=float, help="扣除标明的剪辑余量后，目标成片秒数")
    ap.add_argument("--max-chars", type=int, help="仅有明确交付限制时指定单段原稿非空白字符上限")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.strict_performance and not args.script:
        ap.error("--strict-performance 需要 --script 对照常规剧本")

    text = Path(args.path).read_text(encoding="utf-8-sig")
    try:
        metadata = companion(args.path, args.metadata)
    except OSError as exc:
        ap.error(str(exc))
    segs = parse(text, metadata, args.episode)
    if args.max_chars is not None and args.max_chars <= 0:
        ap.error("--max-chars 应为正整数")
    loads = []
    errors, notes = check(segs, args.target, args.total, args.max_chars, loads=loads,
                          strict_performance=args.strict_performance)
    counts = [len("".join("".join(s["lines"]).split())) for s in segs]
    try:
        profiles = (load_profiles(args.workspace) or {}) if args.workspace else None
        # 独立校验可复用非第一集的文本，诊断位置只显示段号。
        chunks = split_design(1, text)
        for seg in chunks:
            seg["shot_id"] = f"第{seg['shot_id'].split('_p')[1]}段"
        library = VoiceLibrary.local(args.workspace) if args.workspace else None
        problems, reminders = check_voices(chunks, profiles, library)
        errors.extend(problems)
        notes.extend(reminders)
    except (ValueError, OSError) as exc:
        errors.append(f"声音检查失败：{exc}")
    reviews = []
    if args.script:
        errors.extend(compare_script(segs, args.script, reviews=reviews, strict_performance=args.strict_performance))
        for row in reviews:
            for issue in row["issues"]:
                where = row["windows"][0]["at"]
                message = f"{where} 剧本{row['line']} 第{row['index']}句【{row['speaker']}】{issue}"
                (errors if args.strict_performance else notes).append(message)

    total = sum(s["dur"] for s in segs)
    handles = sum(s["handle"] for s in segs)
    cut = total - handles
    if any(s.get("metadata_invalid") for s in segs):
        handles = cut = None
    if cut is not None and args.cut_total is not None and abs(cut - args.cut_total) > 1e-6:
        errors.append(f"计划成片 {fmt(cut)} 与目标 {fmt(args.cut_total)} 不符")
    shots = sum(len(s["shots"]) for s in segs)
    refs = [sum(e["table"] in IMG_TABLES for e in s["lock"]) for s in segs]

    reading = reading_summary(loads) if cut is not None else None
    if args.json:
        print(json.dumps({"segments": len(segs), "shots": shots, "total": total,
                          "reading_summary": reading, "performance_review": reviews,
                          "metadata": metadata is not None,
                          "cut_points": [s.get("cut_at") for s in segs],
                          "handles": handles, "cut_total": cut, "segment_chars": counts,
                          "errors": errors, "notes": notes, "shot_loads": loads}, ensure_ascii=False, indent=2))
        return 0 if not errors else 1

    print(f"文件: {Path(args.path).name}  段数 {len(segs)}  镜头数 {shots}  生成 {fmt(total)}"
          f"  剪辑余量 {fmt(handles)}  计划成片 {fmt(cut)}")
    if args.script:
        print(f"  表演对照 {len(reviews)} 条原话 / {sum(len(r['windows']) for r in reviews)} 个发声窗")
    if reading and reading["shots"]:
        print("  " + reading_label(reading))
    ok = not errors
    print(f"  {'✓' if ok else '✗'} 结构/时间/资产/台词/调度/视频尾缀  ({len(errors)} 处)")
    if errors:
        for e in errors[:40]:
            print(f"    ! {e}")
        if len(errors) > 40:
            print(f"    … 另有 {len(errors) - 40} 处")
    if notes:
        for n in notes[:10]:
            print(f"    · {n}")
    print(f"  · 单段上限 {fmt(args.target)}" +
          (f"，全片目标 {fmt(args.total)}" if args.total is not None else ""))
    print(f"  · 各段参考图数量 {refs}")
    print("  · 人工项仍需逐条过：可见性三分 / 轴线一致 / 机位反算 / 过肩虚实 / 景别精度 / 起幅落幅 / 一镜一动作 / 台词只出现一次 / 运镜成立（起止景别、路径各自成立、推拉非平面缩放、接镜轴线）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

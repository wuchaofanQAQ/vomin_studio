"""本地空间复核。人或看过原图的导演核画面，程序核绑定、版本和结论。"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

LINKS = "scene_links.json"
REVIEWS = "scene_reviews.json"


def _object(ws, filename):
    path = Path(ws.abs(filename))
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{filename} 须为 JSON 对象")
    return data


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def read_links(ws):
    links = _object(ws, LINKS)
    for key, link in links.items():
        views = link.get("views") if isinstance(link, dict) else None
        if (not _text(key) or not isinstance(views, dict) or len(views) != 2
                or not all(_text(n) and _text(line) for n, line in views.items())
                or not _text(link.get("shared")) or not _text(link.get("source"))
                or link["source"] not in views):
            raise ValueError(f"{LINKS} 的「{key}」需指定 shared、两个视角 views 和其中的 source")
    return links


def scene_sources(ws, name, library, existing=()):
    """只把显式指定为母图的直接相邻场景用于补图，不把反向边递归传给模型。"""
    refs, notes = list(existing), []
    for key, link in read_links(ws).items():
        source = link["source"]
        if name not in link["views"] or name == source:
            continue
        row = _scene(library, source)
        path = ws.asset_file_path(row.get("file_path", ""))
        if not path:
            raise ValueError(f"「{key}」先补母图【{source}】")
        absolute = ws.abs(path)
        if absolute not in refs:
            refs.append(absolute)
        index = refs.index(absolute) + 1
        notes.append(f"参考图{index}【{source}】用于核对{link['shared']}。目标视角：{link['views'][name]}。")
    return refs, notes


def _scene(rows, name):
    found = [r for r in rows if r.get("name") == name]
    if len(found) != 1 or found[0].get("kind") != "场景":
        raise ValueError(f"场景【{name}】缺失、重名或类型不符")
    return found[0]


def _digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _clean(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _record(bucket, name, snapshot, prepare):
    """仅建立待核项。证据变化后不能沿用旧结论，幂等运行保留未变化项。"""
    old = bucket.get(name, {})
    if not isinstance(old, dict):
        raise ValueError(f"{REVIEWS} 中 {name} 的记录格式无效")
    if all(old.get(k) == v for k, v in snapshot.items()):
        return old, ""
    if prepare:
        bucket[name] = {**snapshot, "result": "待核", "note": ""}
        return bucket[name], "已建立待核记录"
    return {}, "版本已变，须重新看图" if old else "尚无复核记录"


class SceneReview:
    def __init__(self, ws):
        self.ws = ws
        ws.require_review_sources()
        self.links = read_links(ws)
        self.data = _object(ws, REVIEWS)
        for key in ("links", "shots"):
            if not isinstance(self.data.setdefault(key, {}), dict):
                raise ValueError(f"{REVIEWS} 的 {key} 须为对象")
        self.hashes = {}

    def save_pending(self):
        self.ws.save_json(REVIEWS + ".tmp", self.data)
        os.replace(self.ws.abs(REVIEWS + ".tmp"), self.ws.abs(REVIEWS))

    def _image(self, path):
        if path not in self.hashes:
            problem = self.ws._image_problem(path)
            if problem:
                raise ValueError(problem)
            with open(path, "rb") as fh:
                digest = hashlib.sha256()
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
                self.hashes[path] = digest.hexdigest()
        return self.hashes[path]

    def _link(self, key, prepare):
        link = self.links[key]
        images = {}
        for name in link["views"]:
            row = _scene(self.ws.load_assets_lib(), name)
            path = self.ws.asset_file_path(row.get("file_path", ""))
            if not path:
                raise ValueError(f"关联场景【{name}】缺图")
            images[name] = self._image(self.ws.abs(path))
        version = _digest([link, images])
        review, error = _record(self.data["links"], key, {"version": version}, prepare)
        if not error and (review.get("result") not in ("通过", "冲突") or not _text(review.get("note"))):
            error = "须对照原图填写通过或冲突及依据"
        return version, review, error

    def prepare_link(self, key):
        if key not in self.links:
            raise ValueError(f"{LINKS} 找不到「{key}」")
        self._link(key, True)

    def check(self, shot, *, prepare=False):
        from .asset_design import shot_art_errors
        ws, prompt, sid = self.ws, shot["prompt"], shot["shot_id"]
        art_errors = shot_art_errors(ws, shot, self.hashes)
        _, images, _, scenes, _ = ws.expand_prompt(prompt)
        local_images = images.copy()
        global_prompt = ws.get_global_prompt()
        _, extra, _, global_scenes, _ = ws.expand_prompt(global_prompt)
        for path in extra + ws.get_global_ref_images():
            if path not in images:
                images.append(path)
        rows = ws.load_assets_lib()
        known = {r["name"] for r in rows if r.get("kind") == "场景"}
        marked = set(re.findall(r"【([^】\n]+)】", prompt)) & known
        errors = art_errors
        if global_prompt:
            from .video_prompt import SUFFIX_START, direction_problems
            if SUFFIX_START.search(prompt):
                errors.extend("全局提示词：" + issue for issue in direction_problems(global_prompt))
                if SUFFIX_START.search(global_prompt):
                    errors.append("全局提示词中重复声明视频尾缀，请只保留分镜段尾的一份")
        # 另一张表或全局参考图也可能指向一张原本应只核对的场景图。
        paths = {os.path.normcase(os.path.realpath(p)) for p in images}
        supplied = {r["name"] for r in rows if r.get("kind") == "场景" and r.get("file_path")
                    and os.path.normcase(os.path.realpath(ws.abs(r["file_path"]))) in paths}
        missing = (marked | set(global_scenes) | supplied) - set(scenes)
        if missing:
            errors.append("可见场景缺少本段绑定：" + "、".join(sorted(missing)))
        if not scenes:
            if sid in self.data["shots"] or re.search(r"(?m)^场景[：:]\s*^(?:图\d+|【[^\n】]+】\s*\{资产库)", prompt):
                errors.append("原场景绑定已丢失，须核对资产类型和镜头")
            return errors
        if not Path(ws.abs(LINKS)).exists():
            raise ValueError(f"场景依赖未登记，请先核对并建立 {LINKS}")
        # 只检查本段直接相邻关系。画外资产用于比对，不加入视频参考图。
        locks = prompt.partition("【本段资产锁定】")[2].partition("【本段现场生成】")[0]
        # 新稿按名称和本段实际文件绑定。只有已存的旧稿需要核对原声明。
        legacy = re.search(r"(?m)^【参考图映射】(.*)$", locks)
        mapping = re.findall(r"图(\d+)\s*=\s*【([^】]+)】", legacy[1]) if legacy else []
        lines = {}
        for name in scenes:
            row = _scene(rows, name)
            escaped = re.escape(name)
            matches = re.findall(rf"(?m)^[ \t]*(?:图(\d+)[ \t]*=[ \t]*)?【{escaped}】[ \t]*"
                                 rf"\{{资产库[：:][ \t]*{escaped}[ \t]*\}}(.*)$", locks)
            if len(matches) != 1:
                errors.append(f"【{name}】须在锁定区绑定一次，图名与资产锚点一致")
                lines[name] = ""
                continue
            number, lines[name] = matches[0]
            path = ws.abs(row["file_path"])
            if number or legacy:
                index = int(number or 0) - 1
                if (not 0 <= index < min(len(mapping), len(local_images))
                        or mapping[index] != (number, name) or local_images[index] != path):
                    errors.append(f"【{name}】旧稿的声明与实际上传顺序不一致")
            elif path not in local_images:
                errors.append(f"【{name}】未绑定本段同名场景的实际文件")
        main = [n for n, line in lines.items() if line.strip().startswith("（主场景。")]
        visible = [n for n, line in lines.items() if line.strip().startswith("（关联场景。")]
        if len(main) != 1 or sorted(main + visible) != sorted(scenes):
            errors.append("逐图标明一个主场景。其余可见场景标明关联场景。")

        related = {k: link for k, link in self.links.items() if set(scenes).intersection(link["views"])}
        check_only = sorted({n for link in related.values() for n in link["views"]} - set(scenes))
        pairs = {k: self._link(k, prepare) for k in related}
        # 无序的画布连线不改变复核结论。按名称记录内容，仍能发现两项资产互换文件。
        if legacy:
            image_version = [self._image(p) for p in images]
        else:
            by_path = {p: self._image(p) for p in images}
            bindings = sorted((row["name"], by_path[ws.abs(row["file_path"])]) for row in rows
                              if row.get("file_path") and ws.abs(row["file_path"]) in by_path)
            image_version = [bindings, sorted(by_path.values())]
        version = _digest([sid, _clean(prompt), _clean(global_prompt), image_version,
                           {k: v[0] for k, v in pairs.items()}])
        snapshot = {"version": version, "main": main[0] if main else "", "visible": visible,
                    "check_only": check_only, "links": sorted(related)}
        record, stale = _record(self.data["shots"], sid, snapshot, prepare)
        if stale:
            errors.append(stale)
        elif record.get("result") != "通过" or not _text(record.get("note")):
            errors.append("本段空间调度未通过复核：" + (record.get("note") if _text(record.get("note"))
                          else "需填写镜号和可见性依据"))
        hidden = record.get("offscreen", {})
        if not isinstance(hidden, dict) or set(hidden) - set(related):
            errors.append("画外说明必须按本段关系名填写")
            hidden = {}
        for key, (_, verdict, problem) in pairs.items():
            views = related[key]["views"]
            used = set(views).intersection(scenes)
            if problem:
                errors.append(f"「{key}」{problem}")
            if key in hidden:
                if len(used) == 1 and _text(hidden[key]):
                    continue
                errors.append(f"「{key}」两端同时入画或缺少遮挡依据，不能按画外处理")
            # 改稿后单侧入画的遮挡依据需要重核，不能据此断言另一空间方向写错。
            if len(used) == 1 and (stale or record.get("result") != "通过"):
                continue
            if verdict.get("result") == "冲突":
                errors.append(f"「{key}」原图冲突：{verdict.get('note', '')}")
            for name in sorted(used):
                if views[name] not in lines[name]:
                    errors.append(f"「{key}」【{name}】锁定缺失或方向不符，应为「{views[name]}」")
        return errors

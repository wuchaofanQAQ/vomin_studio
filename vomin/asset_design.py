"""资产美术方案。预览和实际生图共用拼装逻辑，图片验收独立于文案。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from functools import lru_cache
from pathlib import Path

from .scene_review import read_links, scene_sources

DESIGN = "asset_design.json"
REVIEWS = "asset_reviews.json"
TYPES = {"风格继承", "空间连接", "正反打", "时间变体", "状态变体", "局部依赖"}
KINDS = {"角色": "characters", "场景": "scenes", "道具": "props"}


@lru_cache(maxsize=1)
def template():
    script = Path(__file__).resolve().parents[1] / "skills/drama-asset-generation/scripts/asset_prompt.py"
    spec = importlib.util.spec_from_file_location("asset_prompt", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _obj(ws, path):
    p = Path(ws.abs(path))
    data = json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} 须为对象")
    return data


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _one(rows, name):
    found = [r for r in rows if r.get("name") == name]
    if len(found) != 1 or not name:
        raise ValueError(f"资产【{name}】缺失或同名")
    return found[0]


def _style(ws, kind):
    # 只选同类或通用条目。避免人脸、景深和环境光破坏道具的纯底展示。
    settings = [s for s in ws.load_settings() if (s.get("global_prompt") or "").strip()]
    if not settings:
        return ws.get_global_prompt().strip()
    specific = {"人物风格": "角色", "角色风格": "角色", "道具风格": "道具",
                "场景风格": "场景", "剧本风格": "场景"}
    # 有的项目同时把人物画风复制到“画面风格”。先按内容去重，再按明确的类型筛选。
    assigned = {s["global_prompt"].strip() for s in settings if s.get("name") in specific}
    styles = []
    for s in settings:
        value = s["global_prompt"].strip()
        purpose = specific.get(s.get("name"))
        if purpose == kind or (purpose is None and value not in assigned):
            styles.append(value)
    return "，".join(dict.fromkeys(styles))


def _edges(name, info, groups):
    group = info.get("group")
    edges = info.get("sources", [])
    if not isinstance(edges, list):
        raise ValueError(f"【{name}】sources 须为数组")
    if group:
        g = groups.get(group)
        if (not isinstance(g, dict) or not _text(g.get("source")) or not _text(g.get("style"))
                or info.get("kind") != "场景"):
            raise ValueError(f"【{name}】缺少有效的装修母图或统一风格")
        if g["source"] != name:
            edges = [dict(name=g["source"], relation="风格继承", use="参考",
                          purpose=g["style"], sha256=g.get("sha256")), *edges]
    for edge in edges:
        if (not isinstance(edge, dict) or not _text(edge.get("name"))
                or edge.get("relation") not in TYPES or edge.get("use") not in ("参考", "核对")
                or not _text(edge.get("purpose")) or edge["name"] == name):
            raise ValueError(f"【{name}】依赖项须含不同名来源、关系类型、用途和具体依据")
    return edges


def _validate_graph(design, links, library, target_name):
    assets, groups = design.get("assets", {}), design.get("groups", {})
    if not isinstance(assets, dict) or not isinstance(groups, dict):
        raise ValueError("美术资产与风格组须为对象")
    graph = {}
    for link in links.values():
        source = link["source"]
        target, = set(link["views"]) - {source}
        graph.setdefault(target, set()).add(source)
    def register(name):
        if name not in assets:
            return
        info = assets[name]
        if not isinstance(info, dict) or info.get("kind") not in KINDS:
            raise ValueError(f"【{name}】美术资产类型无效")
        if info["kind"] == "场景" and not info.get("group") and not _text(info.get("independent")):
            raise ValueError(f"【{name}】须登记所属空间或独立场景依据")
        for edge in _edges(name, info, groups):
            source = edge["name"]
            row = _one(library, source)
            if edge["relation"] in ("空间连接", "风格继承", "正反打", "时间变体") and (
                    row["kind"] != "场景" or info["kind"] != "场景"):
                raise ValueError(f"【{name}】{edge['relation']}须关联场景")
            if edge["use"] == "参考":
                graph.setdefault(name, set()).add(source)
    done = set()

    def visit(node, trail):
        if node in trail:
            raise ValueError("母图循环依赖：" + " → ".join([*trail, node]))
        if node not in done:
            register(node)
            for parent in graph.get(node, ()):
                visit(parent, [*trail, node])
            done.add(node)

    # 仅检查本次目标可达的母图，独立道具不受另一房间缺图影响。
    visit(target_name, [])


def _image(ws, row, cache):
    rel = ws.asset_file_path(row.get("file_path", ""))
    if not rel:
        raise ValueError(f"【{row['name']}】缺参考图")
    path = ws.abs(rel)
    if path not in cache:
        cache[path] = _hash(Path(path).read_bytes())
    return rel, cache[path]


def asset_plan(ws, row, library, *, cache=None):
    """只读预览。返回的 prompt 和 references 是实际调用输入，阻断项不允许提交。"""
    name, kind = row["name"], row["kind"]
    if library:
        _one(library, name)
    desc = (row.get("description") or "").strip()
    if kind not in KINDS or not desc:
        raise ValueError(f"【{name}】缺少类型或可见描述")
    design = _obj(ws, DESIGN)
    links = read_links(ws)
    _validate_graph(design, links, library, name)
    info = design.get("assets", {}).get(name)
    if not info and (("美术依赖】" in (row.get("note") or "")) or
                     any(name in names for names in design.get("episodes", {}).values()) or
                     (design and kind == "场景" and not row.get("file_path"))):
        raise ValueError(f"【{name}】缺本地美术设计，先核对 {DESIGN}")
    groups = design.get("groups", {})
    refs, checks, blockers, notes, fingerprints = [], [], [], [], {}
    cache = {} if cache is None else cache
    if info:
        if info["kind"] != kind or not _text(info.get("requirements")):
            raise ValueError(f"【{name}】类型不符或缺少动作所需的可见条件")
        if info.get("description_sha256") and _hash(desc.encode()) != info["description_sha256"]:
            raise ValueError(f"【{name}】可见描述已变化，须重核美术方案")
        if info.get("pending"):
            blockers.append(f"【{name}】待定：" + str(info["pending"]))
        notes.append("造型与动作条件：" + info["requirements"])
        if info.get("group"):
            notes.append("统一装修：" + groups[info["group"]]["style"])
        edges = _edges(name, info, groups)
        for edge in edges:
            source = edge["name"]
            other = _one(library, source)
            rel, digest = _image(ws, other, cache)
            fingerprints[source] = digest
            if edge["use"] == "核对":
                if edge.get("sha256") and edge["sha256"] != digest:
                    blockers.append(f"【{source}】核对图已更换，须重新对照原图")
                checks.append(source)
                continue
            if not _text(edge.get("sha256")) or edge["sha256"] != digest:
                blockers.append(f"【{source}】母图未核或已更换，须对照原图复核")
            if rel not in refs:
                refs.append(rel)
            if edge["relation"] == "风格继承":
                if any(e["name"] == source and e["relation"] in ("正反打", "时间变体", "状态变体")
                       for e in edges):
                    continue
                notes.append(f"参考【{source}】的装修材质与色彩，不复制房型和家具。")
            else:
                notes.append(f"{edge['relation']}参考【{source}】。{edge['purpose']}")
    ap = template()
    art = (info or {}).get("prop_art")
    display = {}
    if kind == "道具":
        spec = ap.prop_spec(desc, name, art)
        display["display"] = spec
        if info and art is None and not row.get("file_path"):
            blockers.append(f"【{name}】出图前须登记 prop_art 美术依据")
        if art is not None:
            for field, label in (("identity", "人物身份"), ("story", "剧情用途"), ("details", "可见设计")):
                if not _text(art.get(field)):
                    blockers.append(f"【{name}】道具美术缺少{label}")
            if _text(art.get("details")):
                notes.append("美术细节：" + art["details"])
            display["art_review"] = {k: art.get(k, "") for k in ("identity", "story")}
    prompt = ap.build(kind, desc, name=name, prop=art)
    style = _style(ws, kind)
    if style and style not in prompt:
        notes.append("画风：" + style)
    prompt = "\n".join([*notes, prompt])
    if re.search(r"\{音色库[：:]", prompt):
        raise ValueError("图片提示词不接受音色引用")
    text, images, _, _, videos = ws.expand_prompt(prompt, skip_self=("资产库", name))
    if videos:
        raise ValueError("图片提示词不能携带视频")
    for image in images:
        rel = ws.asset_file_path(ws.rel(image))
        if rel not in refs:
            refs.append(rel)
    if kind == "场景":
        paths, directions = scene_sources(ws, name, library, [ws.abs(r) for r in refs])
        refs = [ws.rel(p) for p in paths]
        text = "\n".join([*directions, text])
    for source in checks:
        if ws.asset_file_path(_one(library, source)["file_path"]) in refs:
            raise ValueError(f"仅核对的【{source}】被上传，请核实依赖用途")
    for rel in refs:
        _, digest = _image(ws, {"name": rel, "file_path": rel}, cache)
        fingerprints[rel] = digest
    expanded, *_ = ws.expand_prompt(desc, skip_self=("资产库", name))
    blockers.extend(ap.check_row(kind, {"name": name, "description": expanded.strip(),
                                        "prop_art": art, "gen_prompt": text}))
    return dict(name=name, kind=kind, prompt=text, references=refs, check_only=checks,
                ratio=ap.RATIO[kind], blockers=blockers, fingerprints=fingerprints, **display)

def inspect_asset(ws, row, library, *, cache=None):
    """给图像版本和视觉证据单独留状态。缺成图不妨碍查看待生成请求。"""
    cache = {} if cache is None else cache
    plan = asset_plan(ws, row, library, cache=cache)
    name = row["name"]
    plan["image"] = "缺图"
    plan["version"] = ""
    if row.get("file_path"):
        _, digest = _image(ws, row, cache)
        meta = _obj(ws, DESIGN).get("assets", {}).get(name)
        evidence = [digest, plan["prompt"], plan["fingerprints"], meta]
        version = _hash(json.dumps(evidence, ensure_ascii=False, sort_keys=True).encode())
        plan["version"] = version
        review = _obj(ws, REVIEWS).get(name, {})
        if (isinstance(review, dict) and review.get("version") == version
                and review.get("result") in ("通过", "冲突") and _text(review.get("note"))):
            if "art_review" in plan and review["result"] == "通过":
                evidence = review.get("prop_review", {})
                if not isinstance(evidence, dict) or not all(
                        _text(evidence.get(k)) for k in ("views", "background", "story")):
                    plan.update(image="待核", evidence="缺道具视角、底色或剧情美术验收依据")
                    return plan
            plan.update(image=review["result"], evidence=review["note"])
        else:
            plan["image"] = "待核"
    return plan


def episode_assets(ws, episode, library, episodes):
    doc = _obj(ws, f"drafts/ep{episode:02d}/assets.json")
    rows = [e for e in episodes if str(e.get("episode")) == str(episode)]
    if len(rows) != 1 or doc.get("episode") != episode:
        raise ValueError(f"第 {episode} 集剧本或逐集资产清单缺失、重复")
    script = rows[0].get("script", "")
    if not script or doc.get("script_sha256") != _hash(script.replace("\r\n", "\n").encode()):
        raise ValueError("剧本版本与资产清单不符，请重查场次与动作")
    design = _obj(ws, DESIGN)
    names = []
    for kind, key in KINDS.items():
        for item in doc.get(key, []):
            name = item["name"]
            row = _one(library, name)
            info = design.get("assets", {}).get(name)
            if not info or row.get("kind") != kind or name in names:
                raise ValueError(f"【{name}】美术设计缺失、同名或类型不符")
            if row.get("description") != (item.get("appearance") or item.get("description")):
                raise ValueError(f"【{name}】库中描述与本集提取稿不一致")
            if not item.get("scene_numbers") or not _text(item.get("reason")):
                raise ValueError(f"【{name}】须回查相关场次和表演需求")
            names.append(name)
    if not names or set(names) != set(design.get("episodes", {}).get(str(episode), [])):
        raise ValueError("逐集资产与美术依赖名单不一致")
    involved = rows[0].get("涉及资产", "")
    if involved:
        expected = {kind: {r["name"] for r in doc.get(key, [])} for kind, key in KINDS.items()}
        actual = {k: set(re.split("[、，,]", v.strip())) for k, v in
                  re.findall(r"(?m)^(角色|场景|道具)[：:](.*)$", involved)}
        if {k: v for k, v in expected.items() if v} != actual:
            raise ValueError("剧本表涉及资产与提取稿不符")
    return names


def check_target_source(ws, name, *, offline=False):
    """请求生成前再比对使用该图的剧本，防止预览以后场次改动。"""
    design = _obj(ws, DESIGN)
    relevant = [key for key, names in design.get("episodes", {}).items() if name in names]
    if not relevant:
        return
    rows = ws.load_json("episodes.json") if offline else ws.current_episodes()
    for number in relevant:
        draft = _obj(ws, f"drafts/ep{int(number):02d}/assets.json")
        approved = [e["script"] for e in rows if str(e.get("episode")) == number and e.get("script")]
        if len(approved) != 1 or draft.get("script_sha256") != _hash(approved[0].replace("\r\n", "\n").encode()):
            raise ValueError(f"第 {number} 集剧本已变化或缺失，须重核【{name}】动作需求")
        items = [i for k in KINDS.values() for i in draft.get(k, []) if i.get("name") == name]
        if len(items) != 1 or not items[0].get("scene_numbers") or not _text(items[0].get("reason")):
            raise ValueError(f"第 {number} 集【{name}】缺逐场依据")


def shot_art_errors(ws, shot, cache):
    """只有启用美术流程的集和实际引用项才参与，不把相邻空间强塞给视频。"""
    episode = str(shot.get("episode", ""))
    names = set(re.findall(r"\{资产库[：:]\s*([^{}]+?)\s*\}", shot["prompt"]))
    if not names:
        return []
    design = _obj(ws, DESIGN)
    managed = design.get("episodes", {}).get(episode)
    library = ws.load_assets_lib()
    if managed is None:
        marker = f"【第{episode.zfill(2)}集美术依赖】"
        if any(marker in (r.get("note") or "") for r in library if r["name"] in names):
            return [f"第 {episode} 集缺本地美术依赖文件或集号登记"]
        return []
    errors = []
    for name in sorted(names):
        if name not in managed or name not in design.get("assets", {}):
            errors.append(f"【{name}】未纳入本集美术核对")
            continue
        plan = inspect_asset(ws, _one(library, name), library, cache=cache)
        errors.extend(plan["blockers"])
        if plan["image"] != "通过":
            # 既有物理关系的局部冲突交给 scene_review 逐段核实画外证据。
            relation = _obj(ws, REVIEWS).get(name, {}).get("physical_link")
            if (plan["image"] == "冲突" and relation and name in
                    read_links(ws).get(relation, {}).get("views", {})):
                continue
            errors.append(f"【{name}】原图美术验收{plan['image']}，须复核当前版本")
    return errors


def preview(ws, args):
    submitted = getattr(args, "prompt_file", None)
    if submitted and not args.name:
        raise ValueError("--prompt-file 须配合单个 --name")
    if args.local:
        ws.feishu = None
        episodes = ws.load_json("episodes.json") if args.episode else []
    else:
        ws.require_review_sources()
        episodes = ws.current_episodes() if args.episode else []
    library = ws.load_assets_lib()
    if args.name:
        check_target_source(ws, args.name, offline=args.local)
    names = episode_assets(ws, args.episode, library, episodes) if args.episode else [args.name]
    plans, cache, errors = [], {}, []
    for name in names:
        try:
            p = inspect_asset(ws, _one(library, name), library, cache=cache)
            if submitted:
                actual = Path(submitted).read_text(encoding="utf-8-sig").strip()
                if actual != p["prompt"].strip():
                    p["blockers"].append(f"【{name}】提交文本与预检稿不同，请核对视角、背景和美术要求，不得二次套模板")
            plans.append(p)
            errors.extend(p["blockers"])
            if args.require_images and p["image"] != "通过":
                errors.append(f"【{name}】原图{p['image']}")
        except (ValueError, OSError) as exc:
            errors.append(f"【{name}】{exc}")
    return {"ok": not errors, "local": args.local, "assets": plans, "errors": errors}

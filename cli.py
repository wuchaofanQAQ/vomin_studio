#!/usr/bin/env python3
"""Vomin Studio CLI — AI 短剧制作流水线"""
import argparse
import os
import re
import sys
from datetime import datetime

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# 所有剧本 workspace 的默认根目录：项目根/workspace，一个剧本一个文件夹
DEFAULT_WORKSPACE_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workspace")


def sanitize_dirname(name: str) -> str:
    """把剧名清洗成合法的 Windows 文件夹名。"""
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", (name or "").strip()).rstrip(". ")
    return cleaned or "未命名剧本"


def resolve_init_path(workspace: str | None, drama_name: str) -> str:
    """workspace 未显式指定时，默认落到 <项目根>/workspace/{剧名}。"""
    if workspace:
        return os.path.abspath(workspace)
    path = os.path.join(DEFAULT_WORKSPACE_ROOT, sanitize_dirname(drama_name))
    print(f"未指定路径，使用默认项目目录: {path}")
    return os.path.abspath(path)


def write_system_config(feishu, tables: dict, ws_root: str, drama_name: str):
    """初始化后把项目级引导配置写入飞书「系统设置」表。"""
    from vomin.video_models import CONFIG_KEY, DEFAULT_VIDEO_MODEL, choices_line

    table_id = (tables or {}).get("系统设置", "")
    items = [
        ("项目路径", os.path.abspath(ws_root),
         "当前剧本项目 workspace 的本地绝对路径；仓库内项目按本机 workspace.yaml 匹配"),
        ("剧名", drama_name, "剧本名称；workspace 根目录下一个剧本一个文件夹"),
        ("创建时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "项目初始化时间"),
        (CONFIG_KEY, DEFAULT_VIDEO_MODEL,
         f"视频生成模型档位（二选一枚举）：{choices_line()}；分镜分段按所选档位的单段最长时长控制"),
    ]
    for key, value, desc in items:
        feishu.upsert_config_value(key, value, description=desc, table_id=table_id)
    print("  系统设置已写入: 项目路径 / 剧名 / 创建时间 / 视频生成模型")


def resolve_workspace(target: str):
    """本地路径直接使用。飞书链接优先匹配本机项目，跨系统时不改共享路径。"""
    from pathlib import Path
    import yaml
    from vomin.workspace import Workspace
    from vomin.feishu.bitable import FeishuBitable

    if not (target.startswith("http://") or target.startswith("https://")):
        return Workspace(target)

    try:
        app_token = FeishuBitable.parse_app_token(target)
    except ValueError as e:
        print(e)
        sys.exit(1)

    # 以绑定的 Base 标识定位，不靠剧名猜测，也不要求两台机器目录一致。
    matches = []
    for config in Path(DEFAULT_WORKSPACE_ROOT).glob("*/workspace.yaml"):
        try:
            data = yaml.safe_load(config.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        binding = data.get("feishu") if isinstance(data, dict) else None
        if isinstance(binding, dict) and binding.get("app_token") == app_token:
            matches.append(config.parent)
    if len(matches) > 1:
        sys.exit("本机有多个目录绑定同一飞书项目，请指定本地 workspace 路径：" +
                 "、".join(map(str, matches)))
    if matches:
        return Workspace(str(matches[0]))

    # 仓库外的旧项目仍支持系统设置，但先核实本地目录确实绑定了目标表格。
    feishu = FeishuBitable(app_token=app_token)
    try:
        root = feishu.get_config_value("项目路径")
    except Exception as exc:
        sys.exit(f"读取飞书「系统设置」失败: {exc}")
    if root and os.path.isabs(root) and os.path.isfile(os.path.join(root, "workspace.yaml")):
        ws = Workspace(root)
        if ws.config.get("feishu", {}).get("app_token") == app_token:
            return ws
        sys.exit("系统设置指向的目录与飞书项目不匹配，请指定正确的本地 workspace")
    sys.exit("本机找不到该飞书项目。请指定本机 workspace 目录，或同步项目到仓库 workspace/ 下。")


def cmd_set_path(args):
    """把当前本地 workspace 的绝对路径写回飞书「系统设置」（换目录后执行一次）。"""
    from vomin.workspace import Workspace

    ws_path = os.path.abspath(args.workspace)
    if not os.path.exists(os.path.join(ws_path, "workspace.yaml")):
        print(f"该目录不是有效的 workspace（缺少 workspace.yaml）: {ws_path}")
        sys.exit(1)

    ws = Workspace(ws_path)
    if not ws.feishu:
        print("未配置飞书（缺少 app_token 或 FEISHU_APP_ID/SECRET 凭据），无法更新")
        sys.exit(1)

    table_id = ws.config.get("feishu", {}).get("tables", {}).get("系统设置", "")
    try:
        ws.feishu.upsert_config_value(
            "项目路径",
            ws.root,
            description="当前剧本项目 workspace 的本地绝对路径；本机 workspace.yaml 优先",
            table_id=table_id,
        )
    except Exception as e:
        print(f"写入飞书失败: {e}")
        sys.exit(1)
    print(f"已将项目路径写入飞书「系统设置」: {ws.root}")


def cmd_config(args):
    """读取/写入飞书「系统设置」；「视频生成模型」为二选一枚举（2.5 / 2.0 fast）。"""
    import json as _json
    from vomin.video_models import (
        CONFIG_KEY, VIDEO_MODEL_PRESETS, choices_line, normalize_video_model,
        resolve_video_model,
    )

    ws = resolve_workspace(args.workspace)
    table_id = ws.config.get("feishu", {}).get("tables", {}).get("系统设置", "")

    # --- 写入：只接受两个枚举值 ---
    if args.set_model is not None:
        if not ws.feishu:
            print("未配置飞书（缺少 app_token 或 FEISHU_APP_ID/SECRET 凭据），无法写入系统设置")
            sys.exit(1)
        slug = normalize_video_model(args.set_model)
        if not slug:
            print(f"「{CONFIG_KEY}」只接受两种枚举值：{choices_line()}")
            print(f"收到: {args.set_model!r}")
            sys.exit(1)
        preset = VIDEO_MODEL_PRESETS[slug]
        try:
            ws.feishu.upsert_config_value(
                CONFIG_KEY, slug,
                description=("视频生成模型档位（二选一枚举）："
                             f"{choices_line()}；分镜分段按所选档位的单段最长时长控制"),
                table_id=table_id,
            )
            got = ws.feishu.get_config_value(CONFIG_KEY, table_id=table_id)
        except Exception as e:
            print(f"写入飞书「系统设置」失败: {e}")
            sys.exit(1)
        if normalize_video_model(got) != slug:
            print(f"回读不一致: 线上是 {got!r}，期望 {slug}")
            sys.exit(1)
        print(f"「{CONFIG_KEY}」已写入飞书系统设置并回读一致: {slug}"
              f"（{preset['label']} · 单段最长 {preset['max_seconds']} 秒）")
        return

    # --- 读取：飞书优先，不可用时退回 workspace.yaml ---
    cfg, source = {}, "飞书系统设置"
    if ws.feishu:
        try:
            cfg = {x["key"]: x["value"] for x in ws.feishu.get_all_config(table_id=table_id)}
        except Exception as e:
            print(f"读取飞书「系统设置」失败: {e}", file=sys.stderr)
    if not cfg:
        source = "workspace.yaml（飞书系统设置不可用，本地兜底）"
        cfg = {
            "项目路径": ws.root,
            "剧名": ws.config.get("drama_name", ""),
            CONFIG_KEY: (ws.config.get("ark", {}) or {}).get("video_model", ""),
        }

    raw = cfg.get(CONFIG_KEY, "")
    model_source = source
    if not raw:
        raw = (ws.config.get("ark", {}) or {}).get("video_model", "")
        model_source = "workspace.yaml ark.video_model（系统设置里还没写「视频生成模型」）"
    slug = resolve_video_model(raw)
    preset = VIDEO_MODEL_PRESETS[slug]
    if args.json:
        print(_json.dumps({
            "source": source,
            "model_source": model_source,
            CONFIG_KEY: slug,
            "raw": raw,
            "label": preset["label"],
            "model_id": preset["model"],
            "max_segment_seconds": preset["max_seconds"],
            "config": cfg,
        }, ensure_ascii=False, indent=2))
        return

    print(f"=== 系统设置（{source}）===")
    print(f"{CONFIG_KEY}: {slug}  （{preset['label']} · 单段最长 {preset['max_seconds']} 秒）")
    print(f"  档位来源: {model_source}")
    print(f"  Ark model: {preset['model']}")
    print(f"  → 分镜单段上限: {preset['max_seconds']} 秒（段头结束时码不得超过它）")
    if raw and normalize_video_model(raw) is None:
        print(f"  ⚠ 配置值 {raw!r} 不在枚举内，已按默认档位 {slug} 处理")
    print(f"  可选值: {choices_line()}")
    others = [k for k in cfg if k != CONFIG_KEY]
    if others:
        print()
        for k in others:
            print(f"{k}: {cfg[k]}")


def cmd_init(args):
    from vomin.workspace import Workspace
    from vomin.feishu.bitable import FeishuBitable

    ws_path = resolve_init_path(args.workspace, args.name)
    if os.path.exists(os.path.join(ws_path, "workspace.yaml")):
        print(f"workspace 已存在: {ws_path}")
        print("如需重新初始化，请先删除该目录或使用新路径")
        sys.exit(1)

    print(f"初始化项目: {args.name}")
    print()

    # 1. 创建飞书多维表格
    print("[飞书]")
    feishu = FeishuBitable()
    project = feishu.create_project(args.name)
    print()

    # 2. 创建本地 workspace
    print("[本地]")
    ws = Workspace.init_workspace(
        ws_path,
        drama_name=args.name,
        feishu_app_token=project["app_token"],
        feishu_tables=project["tables"],
        feishu_url=project["url"],
    )
    print(f"  workspace 已创建: {ws.root}")

    # 3. 写入飞书「系统设置」表
    try:
        write_system_config(feishu, project["tables"], ws.root, args.name)
    except Exception as e:
        print(f"  警告: 写入系统设置失败（不影响本地初始化）: {e}")
    print()
    print(f"飞书表格: {project['url']}")
    print(f"本地目录: {ws.root}")
    print()
    print("下一步（drama-initializer 产出确认后）:")
    print(f"  1. python cli.py write {ws.root} --table 剧本设定 --data @settings.json")
    print(f"  2. python cli.py write {ws.root} --table 资产库 --data @assets.json")
    print("  3. 逐集：novel-to-drama 转剧本后 write --table 剧本表（见 harness B0a）")


def _segments(ws, *, episode=None, shot_id=None):
    if shot_id is not None:
        match = re.fullmatch(r"ep(\d+)_p\d+", shot_id)
        if not match:
            sys.exit("分镜段编号应为 ep01_p01 格式")
        episode = int(match[1])
    try:
        shots = ws.load_segments(episode)
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(f"分镜设计稿读取失败：{exc}")
    if shot_id is not None:
        shots = [s for s in shots if s["shot_id"] == shot_id]
        if not shots:
            sys.exit(f"分镜设计稿中找不到段 {shot_id}")
    return shots


def _print_edit_plan(shots):
    from vomin.segments import WINDOW_RE
    if any(s.get("metadata_issues") for s in shots):
        print("分镜元数据有误或接镜待核，暂不计算成片时长")
        return
    if shots and all("cut_at" in s for s in shots):
        duration = sum(float(WINDOW_RE.fullmatch(s["timeline"])[2]) for s in shots)
        cut = sum(s["cut_at"] for s in shots)
        print(f"元数据核对通过 · 生成 {duration:g}s · 剪辑余量 {duration-cut:g}s · 计划成片 {cut:g}s")
        print("段内切出点：" + "、".join(f"{s['shot_id']} {s['cut_at']:g}s" for s in shots))


def cmd_status(args):
    from vomin.workspace import Workspace
    ws = resolve_workspace(args.workspace)
    cfg = ws.config
    shots = _segments(ws, episode=args.episode)

    print(f"=== {cfg.get('drama_name', '未命名')} ===")
    feishu_url = cfg.get("feishu", {}).get("url", "")
    if feishu_url:
        print(f"飞书表格: {feishu_url}")
    print(f"本地目录: {ws.root}")
    print(f"预算: {cfg.get('budget', {}).get('spent', 0):.2f} / {cfg.get('budget', {}).get('total_limit', 5000)} 元")
    print(f"分镜设计稿: {len(shots)} 段")
    _print_edit_plan(shots)
    for shot in shots:
        for problem in shot.get("metadata_issues", []):
            print(f"  {shot['shot_id']}: {problem}")

    lib = ws.load_assets_lib()
    chars = [a for a in lib if a.get("kind") == "角色"]
    scenes = [a for a in lib if a.get("kind") == "场景"]
    props = [a for a in lib if a.get("kind") == "道具"]
    print(f"角色: {len(chars)} 个  |  场景: {len(scenes)} 个  |  道具: {len(props)} 个")
    print()

    status_count = {}
    for s in shots:
        st = s.get("status", "未知")
        status_count[st] = status_count.get(st, 0) + 1

    for st, cnt in sorted(status_count.items()):
        print(f"  {st}: {cnt}")
    print()

    for s in shots:
        audio = "✓" if s.get("audio_path") else "·"
        video = "✓" if s.get("video_path") else "·"
        print(f"  {s['shot_id']:12s}  [{s.get('status', '?'):6s}]  音频{audio}  视频{video}  {s['timeline']}  {(s.get('title') or _dialogue_from_prompt(s.get('prompt','')) or '')[:24]}")


def _add_asset(ws, asset_type, name, file_path, model, prompt):
    """往飞书素材库追加一条记录（静默失败）。"""
    from datetime import datetime
    asset_id = f"{name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    try:
        ws.feishu.add_asset(ws, {
            "name": asset_id,
            "file_path": file_path,
            "asset_type": asset_type,
            "model": model,
            "prompt": prompt[:500],
            "source": "AIGC生成",
        })
    except Exception as e:
        print(f"  素材库记录失败: {e}")


def _fix_image_ext(abs_path: str) -> str:
    """接口可能返回 JPEG/WebP；按文件头把扩展名改对，避免 .png 里装 JPEG。"""
    try:
        with open(abs_path, "rb") as f:
            head = f.read(12)
    except OSError:
        return abs_path
    ext = ""
    if head.startswith(b"\x89PNG"):
        ext = ".png"
    elif head.startswith(b"\xff\xd8\xff"):
        ext = ".jpg"
    elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        ext = ".webp"
    if ext and not abs_path.lower().endswith(ext):
        new_path = os.path.splitext(abs_path)[0] + ext
        os.replace(abs_path, new_path)
        return new_path
    return abs_path


def _image_prompt_from_desc(desc: str) -> str:
    """没有 gen_prompt 时，用资产描述当出图提示词；场景先去掉给分镜用的空间锚点行。"""
    d = re.split(r"空间锚点[：:]", desc or "")[0]
    return d.strip().strip("。；;，, \n")


def cmd_asset_preflight(args):
    """查看实际请求，不调用图片生成服务。"""
    import json
    from contextlib import redirect_stdout
    from vomin.asset_design import preview

    try:
        with redirect_stdout(sys.stderr if args.json else sys.stdout):
            result = preview(resolve_workspace(args.workspace), args)
    except (OSError, ValueError, RuntimeError) as exc:
        result = {"ok": False, "errors": [str(exc)], "assets": []}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("本地缓存预览" if args.local else "资产请求预览")
        for plan in result["assets"]:
            print(f"【{plan['name']}】{plan['ratio']}  原图{plan['image']}")
            print("随图参考", plan["references"], "仅核对", plan["check_only"])
            if "display" in plan:
                spec = plan["display"]
                print(f"  {spec['category']} · {spec['background']} · {len(spec['views'])} 个展示区")
            if "art_review" in plan:
                print("  道具美术复核", *plan["art_review"].values())
            print(plan["prompt"])
        for error in result["errors"]:
            print("  !", error)
        print("预览不代表成图验收通过。")
    if not result["ok"]:
        sys.exit(1)


def _generate_asset_lib(ws, asset, lib):
    """提交与 asset-preflight 一致的提示词、画幅和参考图。"""
    from vomin.asset_design import asset_plan, check_target_source

    plan = asset_plan(ws, asset, lib)
    if plan["blockers"]:
        raise ValueError(" / ".join(plan["blockers"]))
    check_target_source(ws, asset["name"])
    from vomin.ark.client import ArkClient
    from vomin.ark.image import ImageClient

    kind = plan["kind"]
    final_prompt = plan["prompt"]
    ref_images = [ws.abs(p) for p in plan["references"]]
    for ref in plan["references"]:
        print(f"  参考图: {ref}")
    model = ws.config.get("ark", {}).get("image_model", "doubao-seedream-5-0-flash-260915")
    ratio = plan["ratio"]
    sub = {"角色": "characters", "场景": "scenes", "道具": "props"}.get(kind, "props")

    print(f"  模型: {model}")
    print(f"  提示词: {final_prompt[:80]}...")
    if ref_images:
        print(f"  参考图: {len(ref_images)} 张")

    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    paths = ImageClient(ArkClient()).generate_to_dir(
        model=model, prompt=final_prompt, save_dir=ws.abs(f"ref/{sub}"), n=1,
        size=_resolve_image_size("2K", ratio),
        **({"ref_images": ref_images} if ref_images else {}))
    if not paths:
        print("  生成失败")
        return
    safe = str(asset["name"]).replace(" ", "_")
    rel = f"ref/{sub}/{safe}_{ts}.png"
    os.rename(paths[0], ws.abs(rel))
    rel = ws.rel(_fix_image_ext(ws.abs(rel)))
    previous_path = asset.get("file_path", "")
    asset["file_path"] = ws.asset_file_path(rel)
    ws.save_json("assets_lib.json", lib)
    if ws.feishu:
        try:
            ws.feishu.push_assets_lib(ws, rows=[{
                "name": asset["name"], "_record_id": asset.get("_record_id"),
                "file_path": asset["file_path"], "expected_file_path": previous_path,
            }])
            print(f"  飞书已更新: {asset['name']}")
        except Exception as e:
            print(f"  飞书更新失败: {e}")
    print(f"  已保存: {rel}")

def _resolve_image_size(resolution: str, ratio: str) -> str:
    """把「2K + 16:9」换算成具体像素；分辨率本身写了 1024x768 时原样使用。

    平台限制：单图面积 ≤ 4,624,220 像素，长边 ≤ 4096。22:9 这类超宽比例要按面积反算长边。
    """
    MAX_AREA = 4624220
    r = (resolution or "").strip()
    if re.fullmatch(r"\d+\s*[xX×]\s*\d+", r):
        return r.replace(" ", "").replace("×", "x").replace("X", "x")
    base = {"1K": 1024, "2K": 2048, "4K": 4096}.get(r.upper(), 2048)
    ratio = (ratio or "16:9").strip()
    if ratio == "22:9":          # 场景资料板：6600×2700 同比例，受面积上限约束
        w = min(base, 3360)      # 3360×1374 = 4,616,640 ≤ 上限
        while (w * (w * 9 // 22)) > MAX_AREA and w > 512:
            w -= 8
        return f"{w}x{w * 9 // 22}"
    if ratio == "9:16":
        return f"{base * 9 // 16}x{base}"
    return f"{base}x{base * 9 // 16}"


def _generate_workbench_task(ws, task, tasks_list):
    """执行一条生图工作台任务。"""
    from vomin.ark.client import ArkClient
    from vomin.ark.image import ImageClient

    prompt_template = (task.get("prompt") or "").strip()
    if not prompt_template:
        print("  跳过：未填写提示词")
        return
    if not task.get("name"):
        task["name"] = prompt_template.splitlines()[0][:20]

    ark = ArkClient()
    image = ImageClient(ark)
    default_model = ws.config.get("ark", {}).get("image_model", "doubao-seedream-5-0-flash-260915")
    model = task.get("model") or default_model
    ratio = task.get("ratio") or "16:9"
    size = _resolve_image_size(task.get("size") or "2K", ratio)

    final_prompt, ref_images_abs, _, _, _ = ws.expand_prompt(prompt_template)

    ref_images = ref_images_abs if ref_images_abs else None
    if ref_images:
        for p in ref_images:
            print(f"  参考图: {ws.rel(p)}")

    task["status"] = "生成中"
    ws.save_json("workbench.json", tasks_list)
    # 本地新建、飞书还没有对应记录时，先建行，保证结果能回填到同一条记录
    if ws.feishu and not task.get("_record_id"):
        try:
            ws.feishu.push_workbench(ws)
            fresh = next((t for t in ws.load_json("workbench.json")
                          if t.get("name") == task.get("name")), None)
            if fresh:
                task.clear()
                task.update(fresh)
        except Exception as e:
            print(f"  飞书建行失败（继续生成，结果只落本地）: {e}")
    if ws.feishu:
        try:
            ws.feishu.update_workbench_task(ws, task)
        except Exception:
            pass

    print(f"  模型: {model}")
    print(f"  画面: {ratio} / {size}")
    print(f"  提示词: {final_prompt[:80]}...")

    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = task["name"].replace(" ", "_").replace("/", "_")
    rel_path = f"ref/workbench/{safe_name}_{ts}.png"

    try:
        paths = image.generate_to_dir(model=model, prompt=final_prompt,
                                      save_dir=ws.abs("ref/workbench"), n=1,
                                      size=size, ref_images=ref_images)
        if paths:
            os.rename(paths[0], ws.abs(rel_path))
            rel_path = ws.rel(_fix_image_ext(ws.abs(rel_path)))
            task["result_path"] = rel_path
            task["status"] = "已完成"
            ws.save_json("workbench.json", tasks_list)
            if ws.feishu:
                try:
                    ws.feishu.update_workbench_task(ws, task)
                except Exception as e:
                    print(f"  飞书更新失败: {e}")
            fsize = os.path.getsize(ws.abs(rel_path)) / 1024
            print(f"  已保存: {rel_path} ({fsize:.0f} KB)")
    except Exception as e:
        task["status"] = "生成失败"
        task["notes"] = str(e)[:200]
        ws.save_json("workbench.json", tasks_list)
        if ws.feishu:
            try:
                ws.feishu.update_workbench_task(ws, task)
            except Exception:
                pass
        print(f"  生成失败: {e}")


_TIMELINE_RE = re.compile(r"\s*(\d+):(\d+)\s*[-–—~]\s*(\d+):(\d+)")
_TIMELINE_S_RE = re.compile(r"\s*\[?\s*([\d.]+)s?\s*[-–—~]\s*([\d.]+)s\s*\]?")
_DIALOGUE_LINE_RE = re.compile(r"^\s*([^：:\n]{1,60}?)\s*[：:]\s*(.+?)\s*$")
MAX_SHOT_SECONDS = 30


def _shot_duration(shot, default):
    """成片时长取分段 timeline（如 00:00-00:20）的真实秒数，上限 30 秒；解析不出则用配置默认值。"""
    tl = shot.get("timeline") or ""
    m = _TIMELINE_RE.match(tl)
    if m:
        span = (int(m[3]) * 60 + int(m[4])) - (int(m[1]) * 60 + int(m[2]))
        if span > 0:
            return min(span, MAX_SHOT_SECONDS)
    m = _TIMELINE_S_RE.match(tl)
    if m:
        span = float(m[2]) - float(m[1])
        if span > 0:
            span = min(span, MAX_SHOT_SECONDS)
            return int(span) if span == int(span) else span
    return default


def _timeline_span(shot) -> float | None:
    """解析分镜 timeline 的真实秒数（00:00-00:20 / [0s-20s]）；解析不出返回 None。

    与 _shot_duration 的区别：这里不按 30 秒封顶，用来检查是否超模型上限。
    """
    tl = shot.get("timeline") or ""
    m = _TIMELINE_RE.match(tl)
    if m:
        span = (int(m[3]) * 60 + int(m[4])) - (int(m[1]) * 60 + int(m[2]))
        return span if span > 0 else None
    m = _TIMELINE_S_RE.match(tl)
    if m:
        span = float(m[2]) - float(m[1])
        return span if span > 0 else None
    return None


def _video_model_cfg(ws) -> dict:
    """本次出片要用的视频模型档位：飞书「系统设置」> workspace.yaml。

    返回 {"slug", "label", "model", "max_seconds", "source"}；结果缓存在 ws 上。
    """
    cached = getattr(ws, "_video_model_cfg_cache", None)
    if cached:
        return cached

    from vomin.video_models import (
        CONFIG_KEY, VIDEO_MODEL_PRESETS, choices_line, normalize_video_model,
        resolve_video_model,
    )

    raw, source = "", "workspace.yaml ark.video_model"
    if ws.feishu:
        table_id = ws.config.get("feishu", {}).get("tables", {}).get("系统设置", "")
        try:
            raw = ws.feishu.get_config_value(CONFIG_KEY, table_id=table_id)
            source = "飞书系统设置"
        except Exception as e:
            print(f"  读取系统设置「{CONFIG_KEY}」失败，退回 workspace.yaml: {e}")
    if not raw:
        raw = (ws.config.get("ark", {}) or {}).get("video_model", "")

    slug = resolve_video_model(raw)
    if raw and normalize_video_model(raw) is None:
        print(f"  警告: 视频生成模型「{raw}」不是枚举值（{choices_line()}），按 {slug} 处理")
    preset = VIDEO_MODEL_PRESETS[slug]
    cfg = {
        "slug": slug,
        "label": preset["label"],
        "model": preset["model"],
        "max_seconds": preset["max_seconds"],
        "source": source,
    }
    ws._video_model_cfg_cache = cfg
    return cfg


def _guard_segment_length(shots, video_cfg: dict):
    """超过所选档位单段上限的分镜直接拦下，不进入付费生成。"""
    max_sec = video_cfg["max_seconds"]
    over = []
    for s in shots:
        span = _timeline_span(s)
        if span is not None and span > max_sec:
            over.append((s.get("shot_id") or s.get("title") or "?", span))
    if not over:
        return
    print(f"✗ 有 {len(over)} 段超过 {video_cfg['label']} 的单段上限 {max_sec} 秒，已阻止生成视频：")
    for sid, span in over:
        print(f"  - {sid}: {span:g} 秒（上限 {max_sec} 秒）")
    print(f"请先按「{video_cfg['slug']}」的 {max_sec} 秒上限重新分段"
          f"（见 drama-director-design 第 19 节），再生成。")
    sys.exit(1)


_PROMPT_DLG_RE = re.compile(r"^【对白\s*[\d:.]+\s*-\s*[\d:.]+\s*s?】(.+)$")


def _dialogue_from_prompt(prompt: str) -> str:
    """从设计稿的发声时窗提取说话人与原话，兼容原先的【对白】行。"""
    from vomin.voice import parse_delivery
    lines = []
    for raw in (prompt or "").splitlines():
        timed = parse_delivery(raw)
        if timed:
            lines.append(f"{timed.speaker}：{timed.text}")
            continue
        m = _PROMPT_DLG_RE.match(raw.strip())
        if m:
            lines.append(m.group(1).strip())
    return "\n".join(lines)


def _dialogue_lines(shot, fallback_speaker):
    """把分镜 dialogue 拆成 [(说话人, 台词)]；无「角色：」前缀的行归给 fallback_speaker。"""
    lines = []
    for raw in (shot.get("dialogue") or "").splitlines():
        if not raw.strip():
            continue
        m = _DIALOGUE_LINE_RE.match(raw)
        if m:
            speaker = re.sub(r"[（(].*?[）)]", "", m[1]).strip() or fallback_speaker
            # 3.0 格式：说话者写成「R02陈诚」「R02陈诚画外音」，取音色前剥掉编号与画外音标记
            speaker = re.sub(r"^[A-Z]{1,2}\d{2}", "", speaker).strip() or fallback_speaker
            speaker = re.sub(r"画外音$", "", speaker).strip() or fallback_speaker
            lines.append((speaker, m[2]))
        else:
            lines.append((fallback_speaker, raw.strip()))
    return lines


def _voice_preflight(ws, shots):
    from vomin.voice import check_voices, load_profiles
    from vomin.timbre import REFERENCE, VoiceLibrary
    try:
        profiles = load_profiles(ws.root)
        if profiles is None and any(re.search(r"声音设定[:：]", s["prompt"]) for s in shots):
            profiles = {}
        library = None
        if any(REFERENCE.search(s["prompt"]) for s in shots):
            library = VoiceLibrary(ws.root, ws.load_voices())
        errors, notes = check_voices(shots, profiles, library, review_cues=True)
    except (OSError, ValueError) as exc:
        return [f"声音档案读取失败：{exc}"]
    for note in notes:
        print(f"  试读提醒：{note}")
    return errors


def _tts_prompts(shot, fallback, char_map, profiles):
    """用发声原行构建可选配音文本。状态栏的简写会丢掉语气，不能用于配音。"""
    from vomin.voice import parse_delivery
    timed = [d for raw in shot.get("prompt", "").splitlines() if (d := parse_delivery(raw))]

    def voice(name):
        return ((profiles or {}).get(name, {}).get("voice")
                or char_map.get(name, {}).get("voice_desc") or "青年，普通话标准")

    if timed:
        return [line.tts_prompt(voice(line.speaker)) for line in timed]
    dialogue = shot.get("dialogue") or _dialogue_from_prompt(shot.get("prompt", ""))
    return [f'{name}（{voice(name)}）说道："{text}"'
            for name, text in _dialogue_lines({"dialogue": dialogue}, fallback)]


def _model_prompt(prompt, global_style=""):
    """预览、预检与真正提交共用。参数始终是正文和全局风格两个字符串。"""
    from vomin.design_metadata import model_text
    from vomin.video_prompt import merge_video_style
    return model_text(merge_video_style(prompt, global_style))


def _generate_shot(ws, shot, *, tts_only=False, video_cfg: dict | None = None):
    """生成单个分镜的配音和/或视频。"""
    import base64 as b64
    from vomin.tts.doubao import DoubaoTTS

    cfg = ws.config
    video_cfg = video_cfg or _video_model_cfg(ws)

    # 超档位上限的段先拦下（在配音/出片之前，避免白花钱）
    if not tts_only:
        # 批量排队期间可能换图，提交本段前用新实例重读文件指纹。
        from vomin.scene_review import SceneReview
        try:
            review = SceneReview(ws)
        except (OSError, ValueError) as exc:
            sys.exit(f"无法核实当前资产：{exc}")
        issues = _preflight_shots(ws, [shot], review=review)
        if issues:
            sys.exit("已阻止生成视频：\n" + "\n".join(issues))
        snapshot = review.data["shots"].get(shot["shot_id"])
        if snapshot:
            shot["scene_version"] = snapshot["version"]
        span = _timeline_span(shot)
        if span is not None and span > video_cfg["max_seconds"]:
            print(f"  跳过: 本段 {span:g} 秒超过 {video_cfg['label']} 单段上限 "
                  f"{video_cfg['max_seconds']} 秒，需先重新分段")
            return

    char_map = {x["name"]: x for x in ws.load_assets_lib() if x.get("kind") == "角色"}
    ep = shot["episode"]
    shot_id = shot["shot_id"]

    dialogue = shot.get("dialogue") or _dialogue_from_prompt(shot.get("prompt", ""))
    tts_enabled = (cfg.get("tts", {}) or {}).get("enabled", True)
    if dialogue and tts_enabled:
        from vomin.voice import load_profiles
        if tts_only:
            problems = _voice_preflight(ws, [shot])
            if problems:
                sys.exit("已阻止配音：\n" + "\n".join(problems))
        _, _, prompt_chars, _, _ = ws.expand_prompt(shot.get("prompt", ""))
        fallback = shot.get("speaker") or (prompt_chars[0] if prompt_chars else "旁白")
        lines = _tts_prompts(shot, fallback, char_map, load_profiles(ws.root))

        for old_rel in filter(None, (shot.get("audio_path") or "").split(";")):
            bak = ws.backup(old_rel)
            if bak:
                print(f"  备份旧配音: {bak}")

        tts = DoubaoTTS()
        tts_cfg = cfg.get("tts", {}) or {}
        audio_rels = []
        for idx, text_prompt in enumerate(lines, 1):
            audio_rel = f"ep{ep:02d}/audio/{shot_id}_{idx:02d}.mp3"
            os.makedirs(os.path.dirname(ws.abs(audio_rel)), exist_ok=True)
            print(f"  TTS[{idx}/{len(lines)}]: {text_prompt[:50]}...")
            result = tts.create_to_file(
                text_prompt, ws.abs(audio_rel),
                model=tts_cfg.get("model", "seed-audio-1.0"),
                fmt=tts_cfg.get("format", "mp3"),
                sample_rate=tts_cfg.get("sample_rate", 48000),
            )
            audio_rels.append(audio_rel)
            print(f"  配音完成: {audio_rel} ({result.get('original_duration', 0):.1f}s)")
        shot["audio_path"] = ";".join(audio_rels)

    # --- 视频生成 ---
    if not tts_only:
        from vomin.ark.client import ArkClient
        from vomin.ark.video import VideoClient
        ref_audios: list[str] = []
        final_prompt, ref_images, chars_found, scenes_found, ref_videos = ws.expand_prompt(
            shot["prompt"], audio_out=ref_audios)

        global_prompt_raw = ws.get_global_prompt()
        global_expanded = ""
        if global_prompt_raw:
            global_expanded, global_refs, _, _, global_videos = ws.expand_prompt(
                global_prompt_raw, audio_out=ref_audios)
            ref_images = list(ref_images) + [r for r in global_refs if r not in ref_images]
            ref_videos = list(ref_videos) + [r for r in global_videos if r not in ref_videos]

        final_prompt = _model_prompt(final_prompt, global_expanded)
        print(f"  提示词: {final_prompt[:80]}...")
        content = [{"type": "text", "text": final_prompt}]

        all_refs = list(ref_images)
        for abs_gimg in ws.get_global_ref_images():
            if abs_gimg not in all_refs:
                all_refs.append(abs_gimg)

        for img_path in all_refs:
            with open(img_path, "rb") as imgf:
                image_data = imgf.read()
            if snapshot:
                import hashlib
                if hashlib.sha256(image_data).hexdigest() != review.hashes.get(img_path):
                    sys.exit(f"复核后图片发生变化，已阻止生成视频：{ws.rel(img_path)}")
            img_b64 = b64.b64encode(image_data).decode()
            ext = os.path.splitext(img_path)[1].lstrip(".").lower() or "png"
            mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif", "bmp": "image/bmp"}.get(ext, "image/png")
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{img_b64}"},
                "role": "reference_image",
            })
            print(f"  参考图: {ws.rel(img_path)}")

        for vid_path in ref_videos:
            with open(vid_path, "rb") as vidf:
                vid_b64 = b64.b64encode(vidf.read()).decode()
            ext = os.path.splitext(vid_path)[1].lstrip(".").lower() or "mp4"
            mime = {"mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm"}.get(ext, "video/mp4")
            content.append({
                "type": "video_url",
                "video_url": {"url": f"data:{mime};base64,{vid_b64}"},
                "role": "reference_video",
            })
            print(f"  参考视频: {ws.rel(vid_path)}")

        # 只发送实际绑定的样音。提交前复核本次读到的内容，避免上传被换掉的文件。
        import hashlib
        from pathlib import Path
        from vomin.timbre import audio_problems
        audio_errors = audio_problems(ref_audios, video_cfg.get("slug"), bool(all_refs or ref_videos))
        if audio_errors:
            sys.exit("已阻止生成视频：" + "；".join(audio_errors))
        shot["audio_hashes"] = []
        for audio_abs in ref_audios:
            with open(audio_abs, "rb") as af:
                raw_audio = af.read()
            digest = hashlib.sha256(raw_audio).hexdigest()
            shot["audio_hashes"].append(digest)
            if ws.rel(audio_abs).replace("\\", "/").casefold().startswith("ref/voices/approved/"):
                if digest != Path(audio_abs).stem:
                    sys.exit("正式样音已变，已阻止视频提交")
            audio_b64 = b64.b64encode(raw_audio).decode()
            ext = os.path.splitext(audio_abs)[1].lstrip(".").lower() or "mp3"
            mime = {"mp3": "audio/mpeg", "wav": "audio/wav", "m4a": "audio/mp4",
                    "aac": "audio/aac", "flac": "audio/flac"}.get(ext, "audio/mpeg")
            content.append({
                "type": "audio_url",
                "audio_url": {"url": f"data:{mime};base64,{audio_b64}"},
                "role": "reference_audio",
            })
            print(f"  参考音频: {ws.rel(audio_abs)}")

        video_rel = f"ep{ep:02d}/video/{shot_id}.mp4"
        os.makedirs(os.path.dirname(ws.abs(video_rel)), exist_ok=True)
        bak = ws.backup(video_rel)
        if bak:
            print(f"  备份旧视频: {bak}")
        for key in ("video_path", "task_id", "notes"):
            shot.pop(key, None)

        ark_cfg = cfg.get("ark", {})
        duration = _shot_duration(shot, ark_cfg.get("default_duration", 5))
        print(f"  成片时长: {duration} 秒")
        shot["status"] = "生成中"
        ws.save_segment_state(shot)

        try:
            ark = ArkClient()
            video_client = VideoClient(ark)
            video_model = video_cfg["model"]
            task = video_client.create_and_download(
                model=video_model,
                content=content,
                save_path=ws.abs(video_rel),
                resolution=ark_cfg.get("default_resolution", "720p"),
                ratio=ark_cfg.get("default_ratio", "9:16"),
                duration=duration,
                # 2.5 原生音画同步：默认开；不能因为"没有参考音频"就关掉，否则成片是默片
                generate_audio=bool(ark_cfg.get("generate_audio", True)),
            )
            shot["video_path"] = video_rel
            shot["task_id"] = task.get("id")
            shot["status"] = "待审核"
            cost = duration * 0.6
            ws.update_budget(cost)
            print(f"  视频完成: {video_rel} (预估 {cost:.1f} 元)")
        except Exception as e:
            shot["status"] = "生成失败"
            shot["notes"] = str(e)[:200]
            print(f"  视频失败: {e}")

    ws.save_segment_state(shot)


def _preflight_shots(ws, shots, *, review=None) -> list[str]:
    """每个生成入口在消费预算前执行相同的文件与空间复核。"""
    from vomin.scene_review import SceneReview
    from vomin.segments import segment_problems
    from vomin.directing import review_direction
    from vomin.screen_reading import reading_label, reading_summary
    from vomin.timbre import audio_problems

    try:
        review = review or SceneReview(ws)
    except (OSError, ValueError) as exc:
        return [f"场景复核文件读取失败：{exc}"]
    problems = _voice_preflight(ws, shots)
    try:
        global_prompt = ws.get_global_prompt()
    except (ValueError, OSError) as exc:
        return problems + [f"全局风格读取失败：{exc}"]
    loads = []
    for note in review_direction(shots, global_prompt, loads=loads, errors=problems):
        print(f"  导演复核：{note}")
    if loads:
        flagged = sum(any(n.startswith(("动作负荷", "执行时窗", "微表演")) for n in row["notes"]) for row in loads)
        print(f"  单镜动作负荷筛查 {len(loads)} 镜，时窗待复核 {flagged} 镜（文字估算）")
        summary = reading_summary(loads)
        if summary["shots"]:
            print("  " + reading_label(summary))
    for shot in shots:
        issues = segment_problems(shot) + ws.validate_asset_refs(shot["prompt"])
        if not issues:
            try:
                audios = []
                expanded, images, _, _, videos = ws.expand_prompt(shot["prompt"], audio_out=audios)
                style, extra, _, _, other = ws.expand_prompt(global_prompt, audio_out=audios)
                _model_prompt(expanded, style)
                if audios:
                    visual = bool(images or extra or videos or other or ws.get_global_ref_images())
                    issues.extend(audio_problems(audios, _video_model_cfg(ws)["slug"], visual))
                issues.extend(review.check(shot))
            except (OSError, ValueError) as exc:
                issues.append(str(exc))
        for p in issues:
            problems.append(f"{shot.get('shot_id', '?')}: {p}")
    return problems


def _review_targets(ws, args):
    """文字稿可离线试检，正式生成仍只接受剧本表。"""
    from pathlib import Path
    from vomin.design_metadata import load_draft
    episode, sid = getattr(args, "episode", None), getattr(args, "shot", None)
    metadata = getattr(args, "metadata", None)
    if getattr(args, "script", None) and not getattr(args, "design", None):
        sys.exit("--script 只能配合本地 --design 使用，在线预检总是读取同一行剧本")
    if metadata is not None and not getattr(args, "design", None):
        sys.exit("--metadata 只能配合本地 --design 使用，在线预检总是读取同一行元数据")
    if getattr(args, "design", None):
        if episode is None:
            sys.exit("--design 须同时指定 --episode")
        try:
            shots = load_draft(episode, args.design, metadata)
        except (OSError, ValueError) as exc:
            sys.exit(f"本地分镜读取失败：{exc}")
    else:
        if sid and episode is None:
            return _segments(ws, shot_id=sid)
        shots = _segments(ws, episode=episode)
    if sid:
        shots = [s for s in shots if s["shot_id"] == sid]
    if not shots:
        sys.exit("找不到匹配的分镜设计稿或段号")
    return shots


def cmd_scene_review(args):
    """显式建立本地待核记录，不能代替看图，不能自动签发通过。"""
    from vomin.scene_review import SceneReview, REVIEWS
    ws = resolve_workspace(args.workspace)
    try:
        review = SceneReview(ws)
        if args.link:
            if args.episode is not None or args.design or args.shot:
                sys.exit("--link 单独准备一组原图复核，不兼用集号或段号")
            review.prepare_link(args.link)
        else:
            for shot in _review_targets(ws, args):
                issues = review.check(shot, prepare=True)
                item = review.data["shots"].get(shot["shot_id"])
                if item:
                    print(f"{shot['shot_id']} 调度{item['result']} 主场景 {item['main']} "
                          f"关联 {item['visible']} 仅核对 {item['check_only']}")
                for issue in issues:
                    print(f"  {shot['shot_id']} {issue}")
        review.save_pending()
    except (OSError, ValueError) as exc:
        sys.exit(f"无法准备空间复核：{exc}")
    print(f"本地 {REVIEWS} 已准备。核对原图后填写结论和依据，再运行 preflight。")


def cmd_review(args):
    """本地只读验收，--prepare 仅创建待填记录。"""
    import json
    from vomin import episode_review as review
    ws = resolve_workspace(args.workspace)
    try:
        if args.script_only and (args.design or args.metadata):
            raise ValueError("--script-only 不能同时传入分镜或元数据")
        row = review.draft(ws, args.episode, script=args.script, design=args.design,
                           metadata=args.metadata, script_only=args.script_only)
        result = review.inspect(ws, row, prepare=args.prepare, script_only=args.script_only,
                                limit=args.target)
    except (OSError, ValueError, RecursionError) as exc:
        if args.json:
            print(json.dumps({"episode": args.episode, "passed": False,
                              "errors": [str(exc)], "pending": {}}, ensure_ascii=False))
            sys.exit(1)
        sys.exit(f"文字复核失败：{exc}")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(review.summary(result))
        print(result["path"])
        for error in result["errors"]:
            print(f"  ! {error}")
        for key, reason in result["pending"].items():
            print(f"  - {key} {reason}")
        if result["passed"]:
            print("文字复核通过。素材就绪情况另由 preflight 核实。")
    if not result["passed"]:
        sys.exit(1)


def _require_episode_reviews(ws, shots, *, local=None):
    """按整集核对本次任务来源，单段、批量和仅配音走同一路径。"""
    from vomin import episode_review as review
    from vomin.segments import split_design
    from vomin.design_metadata import bind_metadata, FIELD
    try:
        limit = _video_model_cfg(ws)["max_seconds"]
        # 提交前重读剧本表，不能用本地试稿替代线上版本。
        rows = [local] if local is not None else ws.current_episodes()
        for ep in sorted({s["episode"] for s in shots}):
            matches = [r for r in rows if review.episode_number(r.get("episode")) == ep]
            if len(matches) != 1:
                raise ValueError(f"剧本表第{ep}集缺失或集号重复")
            row = matches[0]
            result = review.require(ws, row, limit=limit)
            actual = split_design(ep, row[review.DESIGN])
            bind_metadata(actual, row[FIELD])
            expected = {s["shot_id"]: (s["prompt"], s["cut_at"]) for s in actual}
            for s in shots:
                if s["episode"] == ep and expected.get(s["shot_id"]) != (s["prompt"], s.get("cut_at")):
                    raise ValueError(f"{s['shot_id']} 排队期间稿件有变，请重新核对")
            print(review.summary(result))
    except (ValueError, OSError, RuntimeError, RecursionError) as exc:
        sys.exit(f"整集文字复核未通过：{exc}")


def cmd_preflight(args):
    from vomin.episode_review import draft
    ws = resolve_workspace(args.workspace)
    shots = _review_targets(ws, args)
    source = "本地试稿" if getattr(args, "design", None) else "剧本表"
    print(f"{source}分镜设计稿预检：{len(shots)} 段")
    _print_edit_plan(shots)
    _guard_segment_length(shots, _video_model_cfg(ws))
    problems = _preflight_shots(ws, shots)
    try:
        local = None
        if getattr(args, "design", None):
            local = draft(ws, args.episode, design=args.design, metadata=getattr(args, "metadata", None),
                          script=getattr(args, "script", None))
        _require_episode_reviews(ws, shots, local=local)
    except (OSError, ValueError, SystemExit) as exc:
        problems.append(f"文字复核：{exc}")
    if problems:
        blocked = {p.partition(": ")[0] for p in problems}
        if blocked <= {s["shot_id"] for s in shots}:
            passed = [s["shot_id"] for s in shots if s["shot_id"] not in blocked]
            print(f"通过 {len(passed)} 段，受阻 {len(blocked)} 段")
            if passed:
                print("通过段：" + "、".join(passed))
        print(f"\n✗ 未通过 {len(problems)} 项：")
        for p in problems:
            print(f"  - {p}")
        print("\n预览可以继续，但禁止调用模型生成视频。")
        sys.exit(1)
    print("✓ 时码、发声时窗、素材与空间复核检查通过。导演提示请人工复核，表演、接镜及光声仍需看片试听。")


def cmd_generate(args):
    from vomin.workspace import Workspace
    ws = resolve_workspace(args.workspace)
    video_cfg = None  # 懒加载：只有出分镜视频时才读系统设置档位

    if args.target:
        parts = args.target.split(":", 1)
        if len(parts) != 2:
            print("--target 格式: 资产库:名 / 分镜段:ep01_p01 / 生图工作台:任务名或all")
            sys.exit(1)
        if args.episode is not None:
            sys.exit("--episode 用于按集生成，单段请只指定 --target 分镜段:ep01_p01")
        kind, target_id = parts

        if kind == "资产库":
            try:
                ws.require_review_sources()
            except ValueError as exc:
                sys.exit(str(exc))
            lib = ws.load_assets_lib()
            targets = [a for a in lib if a["name"] == target_id]
            if len(targets) != 1:
                sys.exit(f"须精确指定唯一资产，名称缺失或重复: {target_id}")
            for a in targets:
                print(f"=== 生成资产: {a['name']}（{a['kind']}）===")
                try:
                    _generate_asset_lib(ws, a, lib)
                except (ValueError, OSError) as exc:
                    sys.exit(f"资产生成中止：{exc}")

        elif kind == "分镜段":
            shot = _segments(ws, shot_id=target_id)[0]
            _require_episode_reviews(ws, [shot])
            if not args.tts_only:
                problems = _preflight_shots(ws, [shot])
                if problems:
                    print("✗ 资产未就绪，已阻止生成视频：")
                    for p in problems:
                        print(f"  - {p}")
                    sys.exit(1)
                video_cfg = video_cfg or _video_model_cfg(ws)
                _guard_segment_length([shot], video_cfg)
                _require_episode_reviews(ws, [shot])
            print(f"=== 生成分镜: {target_id} ===")
            _generate_shot(ws, shot, tts_only=args.tts_only, video_cfg=video_cfg)

        elif kind == "生图工作台":
            tasks = ws.load_workbench()
            if target_id in ("all", "*", "全部"):
                pending = [t for t in tasks if t.get("status") not in ("已完成", "已生成")]
                if not pending:
                    print("没有待生成的工作台任务")
                    return
                print(f"批量生成工作台任务: {len(pending)} 条")
                for task in pending:
                    print(f"\n=== {task.get('name') or '（无任务名）'} ===")
                    _generate_workbench_task(ws, task, tasks)
            else:
                task = next((t for t in tasks if t.get("name") == target_id), None)
                if not task:
                    print(f"生图工作台中找不到: {target_id}")
                    sys.exit(1)
                print(f"=== 工作台任务: {target_id} ===")
                _generate_workbench_task(ws, task, tasks)

        else:
            print(f"未知类型: {kind}，支持: 资产库 / 分镜段 / 生图工作台")
            sys.exit(1)
    else:
        shots = _segments(ws, episode=args.episode)
        stale = [s["shot_id"] for s in shots if s.get("status") == "待复核"]
        if stale:
            print("以下旧成片依赖已变或复核失效，保留原文件，未加入批量生成：" + "、".join(stale))
        pending = [s for s in shots if s.get("status") in ("待生成", "返工")]
        if not pending:
            print("没有待生成的分镜")
            return
        print(f"批量生成: {len(pending)} 个分镜" + (" (仅TTS)" if args.tts_only else ""))
        _require_episode_reviews(ws, pending)
        if args.tts_only:
            problems = _voice_preflight(ws, pending)
            if problems:
                sys.exit("已阻止配音：\n" + "\n".join(problems))
        if not args.tts_only:
            problems = _preflight_shots(ws, pending)
            if problems:
                print("✗ 资产未就绪，已阻止生成视频：")
                for p in problems:
                    print(f"  - {p}")
                sys.exit(1)
            video_cfg = video_cfg or _video_model_cfg(ws)
            _guard_segment_length(pending, video_cfg)
        for shot in pending:
            _require_episode_reviews(ws, [shot])
            print(f"\n=== {shot['shot_id']} ===")
            _generate_shot(ws, shot, tts_only=args.tts_only, video_cfg=video_cfg)

    print("\n生成完成。")


def cmd_workbench(args):
    """生图工作台批量出图：所有未完成的任务依次生成。"""
    from vomin.workspace import Workspace

    ws = resolve_workspace(args.workspace)
    tasks = ws.load_workbench()
    pending = [t for t in tasks if t.get("status") not in ("已完成", "已生成")]
    if not pending:
        print("没有待生成的工作台任务")
        return
    print(f"生图工作台开始工作：{len(pending)} 条待生成")
    for task in pending:
        print(f"\n=== {task.get('name') or '（无任务名）'} ===")
        _generate_workbench_task(ws, task, tasks)
    print("\n全部完成")


def cmd_push(args):
    from vomin.workspace import Workspace
    ws = resolve_workspace(args.workspace)
    if not ws.feishu:
        print("未配置飞书，跳过")
        return

    print("同步本地数据到飞书...")
    try:
        ws.feishu.push_episodes(ws, validate_only=True)
    except Exception as exc:
        sys.exit(f"同步前整集检查失败，未提交任何表：{exc}")
    print("\n[资产库]")
    try:
        ws.feishu.push_assets_lib(ws)
    except Exception as e:
        print(f"  跳过资产库: {e}")
    print("\n[剧本设定]")
    ws.feishu.push_settings(ws)
    print("\n[剧本表]")
    expected = ws.feishu.push_episodes(ws)
    if expected:
        from vomin.episode_review import verify_readback
        try:
            verify_readback(expected, ws.feishu.pull_episodes(ws))
        except Exception as exc:
            sys.exit(f"剧本表已写入，但回读失败，请勿重复提交：{exc}")
        print(f"  已回读核对 {len(expected)} 集文字字段")
    print("\n完成")


def cmd_pull(args):
    from vomin.workspace import Workspace
    ws = resolve_workspace(args.workspace)
    if not ws.feishu:
        print("未配置飞书，跳过")
        return

    print("从飞书拉取到本地缓存...")
    ws.invalidate_cache()
    print("\n[资产库]")
    try:
        alib = ws.feishu.pull_assets_lib(ws)
        print(f"  {len(alib)} 条资产")
    except Exception as e:
        print(f"  跳过资产库: {e}")
    print("\n[剧本设定]")
    settings = ws.feishu.pull_settings(ws)
    print("\n[剧本表]")
    episodes = ws.feishu.pull_episodes(ws)
    print(f"  {len(episodes)} 条剧集")
    print("\n[素材库]")
    assets = ws.feishu.pull_assets(ws)
    print(f"  {len(assets)} 条素材")
    print("\n[生图工作台]")
    tasks = ws.feishu.pull_workbench(ws)
    print(f"  {len(tasks)} 条任务")
    try:
        print("\n[小说表]")
        novels = ws.feishu.pull_novels(ws)
        print(f"  {len(novels)} 章")
    except Exception as e:
        print(f"  跳过小说表: {e}")
    print("\n完成")


def cmd_init_from_url(args):
    from vomin.workspace import Workspace
    from vomin.feishu.bitable import FeishuBitable

    ws_path = resolve_init_path(args.workspace, args.name)
    if os.path.exists(os.path.join(ws_path, "workspace.yaml")):
        print(f"workspace 已存在: {ws_path}")
        sys.exit(1)

    app_token = FeishuBitable.parse_app_token(args.url)
    print(f"解析飞书 app_token: {app_token}")

    feishu = FeishuBitable(app_token=app_token)
    existing = feishu.discover_tables()
    print(f"已发现 {len(existing)} 张表: {', '.join(existing.keys())}")

    tables = feishu.ensure_tables(existing)
    print(f"表结构已就绪（共 {len(tables)} 张）")

    ws = Workspace.init_workspace(
        ws_path,
        drama_name=args.name,
        feishu_app_token=app_token,
        feishu_tables=tables,
        feishu_url=args.url,
    )
    print(f"workspace 已创建: {ws.root}")

    # 绑定已有表格后，同样把项目路径等引导配置写回「系统设置」
    try:
        write_system_config(feishu, tables, ws.root, args.name)
    except Exception as e:
        print(f"  警告: 写入系统设置失败（不影响本地初始化）: {e}")

    ws.feishu = feishu
    ws.invalidate_cache()
    for pull_method, label in [
        ("pull_assets_lib", "资产库"),
        ("pull_settings", "剧本设定"),
        ("pull_episodes", "剧本表"),
    ]:
        try:
            data = getattr(feishu, pull_method)(ws)
            print(f"  已拉取 {label}: {len(data)} 条")
        except Exception as e:
            print(f"  拉取 {label} 失败: {e}")

    print(f"\n飞书表格: {args.url}")
    print(f"本地目录: {ws.root}")


def cmd_write(args):
    import json as _json
    from vomin.workspace import Workspace

    ws = resolve_workspace(args.workspace)
    table = args.table

    raw = args.data
    if raw.startswith("@"):
        with open(raw[1:], "r", encoding="utf-8-sig") as f:
            data = _json.load(f)
    else:
        data = _json.loads(raw)

    if table == "音色库":
        if not ws.feishu:
            sys.exit("声音档案同步需要连接飞书音色库")
        try:
            ws.feishu.sync_voice_profiles(ws, data)
        except Exception as exc:
            sys.exit(f"声音档案同步未完成，请先回读音色库核对：{exc}")
        return

    if isinstance(data, dict):
        data = [data]

    # 资产表幂等：复用项不重写（否则会用空描述覆盖库里已有资产）
    if table == "资产库":
        reused_rows = [r for r in data if isinstance(r, dict) and str(r.get("status")) == "复用"]
        if reused_rows:
            data = [r for r in data if not (isinstance(r, dict) and str(r.get("status")) == "复用")]
            print(f"  跳过复用项 {len(reused_rows)} 条（不重写已有资产）")
        if not data:
            print(f"[{table}] 没有需要写入的新建项")
            return

        if not ws.feishu:
            for row in data:
                if "file_path" in row:
                    row["file_path"] = ws.asset_file_path(row["file_path"])

    if table == "剧本表" and not ws.feishu and ws.config.get("feishu", {}).get("app_token"):
        sys.exit("无法连接已绑定的飞书项目，剧本表未写入")
    if table in ("剧本表", "资产库") and ws.feishu:
        push, pull = ((ws.feishu.push_episodes, ws.feishu.pull_episodes) if table == "剧本表"
                      else (ws.feishu.push_assets_lib, ws.feishu.pull_assets_lib))
        try:
            expected = push(ws, data)
        except Exception as exc:
            sys.exit(f"{table}同步失败，请核对线上记录：{exc}")
        try:
            online = pull(ws)
            if table == "剧本表":
                from vomin.episode_review import verify_readback
                verify_readback(expected, online)
                for item in expected:
                    print(f"  已回读核对第 {item['episode']} 集文字字段")
        except Exception as exc:
            sys.exit(f"{table}已写入，但回读失败，请勿重复提交：{exc}")
        return

    match_keys = { "剧本设定": "name",
        "生图工作台": "name", "素材库": "name",
        "剧本表": "episode", "小说表": "章节", "资产库": "name",
    }
    mk = match_keys.get(table)
    if not mk:
        print(f"不支持写入的表: {table}")
        sys.exit(1)

    json_files = {
        "剧本设定": "settings.json",
        "生图工作台": "workbench.json", "素材库": "assets.json",
        "剧本表": "episodes.json", "资产库": "assets_lib.json",
        "小说表": "novels.json",
    }
    json_file = json_files[table]
    existing = ws.load_json(json_file)
    def _row_key(r):
        v = r.get(mk)
        if mk == "episode":
            value = str(v).strip().removesuffix(".0")
            return str(int(value)) if value.isdecimal() else None
        return v

    existing_map = {_row_key(r): r for r in existing if r.get(mk)}
    if table == "剧本表":
        from vomin.episode_review import validate_change
        seen = set()
        for row in data:
            key = _row_key(row)
            if (not key or not key.isdecimal() or int(key) < 1 or key in seen
                    or sum(_row_key(r) == key for r in existing) > 1):
                sys.exit(f"集号无效或重复：{key}")
            seen.add(key)
            try:
                validate_change(ws, existing_map.get(key, {}), row)
            except (OSError, ValueError, RecursionError) as exc:
                sys.exit(f"剧本表未写入：{exc}")

    updated, created = 0, 0
    for row in data:
        if not row.get(mk):
            print(f"  跳过: 缺少 {mk} 字段")
            continue
        key = _row_key(row)
        if key in existing_map:
            existing_map[key].update(row)
            updated += 1
        else:
            existing.append(row)
            existing_map[key] = row
            created += 1

    ws.save_json(json_file, existing)
    print(f"[{table}] 新增 {created}, 更新 {updated}")

    if ws.feishu:
        push_methods = {
            "剧本设定": "push_settings",
            "小说表": "push_novels", "生图工作台": "push_workbench",
            "素材库": "push_assets",
        }
        push_method = push_methods.get(table)
        if push_method:
            try:
                getattr(ws.feishu, push_method)(ws)
                print(f"  已同步到飞书")
            except Exception as e:
                print(f"  飞书同步失败: {e}")


def cmd_read(args):
    import json as _json
    from vomin.workspace import Workspace

    ws = resolve_workspace(args.workspace)
    table = args.table

    loaders = {
        "剧本设定": ws.load_settings,
        "音色库": ws.load_voices,
        "生图工作台": ws.load_workbench, "素材库": ws.load_assets,
        "剧本表": ws.load_episodes, "资产库": ws.load_assets_lib,
        "小说表": lambda: ws.load_json("novels.json"),
    }
    loader = loaders.get(table)
    if not loader:
        print(f"不支持读取的表: {table}", file=sys.stderr)
        sys.exit(1)

    if ws.feishu and table == "剧本表":
        data = ws.feishu.pull_episodes(ws)
    elif ws.feishu and table == "资产库":
        data = ws.feishu.pull_assets_lib(ws)
    else:
        data = loader()

    # 按集数过滤（剧本表）：拆分镜时只读当前集 ± 相邻集，
    # 禁止一次性读入全部剧集原文，避免上下文膨胀
    if args.episode is not None and table == "剧本表":
        def _ep_num(rec):
            try:
                return int(rec.get("episode"))
            except (TypeError, ValueError):
                return None

        context = max(int(args.context or 0), 0)
        lo, hi = args.episode - context, args.episode + context
        data = [r for r in data if (e := _ep_num(r)) is not None and lo <= e <= hi]
        data.sort(key=lambda r: int(r["episode"]))
        if context:
            print(f"[过滤] 第 {lo}~{hi} 集（实际 {len(data)} 条）", file=sys.stderr)
        else:
            print(f"[过滤] 仅第 {args.episode} 集（实际 {len(data)} 条）", file=sys.stderr)
    elif args.episode is not None:
        print(f"--episode/--context 仅支持剧本表，已忽略", file=sys.stderr)

    # 小说表：只读 对应原小说章节 里列出的章节
    if table == "小说表" and getattr(args, "chapter", None):
        want = {x.strip() for x in re.split(r"[,，、\s]+", str(args.chapter)) if x.strip()}
        data = [r for r in data if str(r.get("章节", "")).strip() in want]
        print(f"[过滤] 仅章节 {sorted(want)}（实际 {len(data)} 条）", file=sys.stderr)

    print(_json.dumps(data, ensure_ascii=False, indent=2))


def cmd_expand(args):
    from vomin.video_prompt import select_video_style
    ws = resolve_workspace(args.workspace)
    targets = _review_targets(ws, args)

    global_prompt_raw = ws.get_global_prompt()
    global_refs = ws.get_global_ref_images()
    if global_prompt_raw or global_refs:
        print(f"[全局设定]")
        if global_prompt_raw:
            global_expanded, _, _, _, _ = ws.expand_prompt(global_prompt_raw)
            print(f"  全局提示词（原文）: {global_prompt_raw}")
            if global_expanded != global_prompt_raw:
                print(f"  全局提示词（展开）: {global_expanded}")
        if global_refs:
            print(f"  全局参考图: {', '.join(ws.rel(p) for p in global_refs)}")
        print()

    for s in targets:
        template = s.get("prompt", "")
        ref_audio = []
        expanded, ref_imgs, chars, scenes, ref_vids = ws.expand_prompt(template, audio_out=ref_audio)
        if global_prompt_raw:
            global_expanded, global_extra_refs, _, _, global_extra_vids = ws.expand_prompt(
                global_prompt_raw, audio_out=ref_audio)
            ref_imgs = list(ref_imgs) + [r for r in global_extra_refs if r not in ref_imgs]
            ref_vids = list(ref_vids) + [r for r in global_extra_vids if r not in ref_vids]
        try:
            full_prompt = _model_prompt(expanded, global_expanded if global_prompt_raw else "")
        except ValueError as exc:
            sys.exit(f"{s['shot_id']} 无法展开：{exc}")
        all_refs = list(ref_imgs) + [g for g in global_refs if g not in ref_imgs]
        print(f"=== {s['shot_id']} ===")
        for issue in s.get("metadata_issues", []):
            print(f"  待复核：{issue}")
        if global_prompt_raw:
            _, omitted = select_video_style(expanded, global_expanded)
            if omitted:
                print("  本段摄影要求优先，未合入全局标签：" + "、".join(omitted))
        print(f"  模板:     {template}")
        print(f"  最终提示词: {full_prompt}")
        print(f"  角色:     {', '.join(chars) if chars else '(无)'}")
        print(f"  场景:     {', '.join(scenes) if scenes else '(无)'}")
        print(f"  参考图:   {', '.join(ws.rel(p) for p in all_refs) if all_refs else '(无)'}")
        print(f"  参考视频: {', '.join(ws.rel(p) for p in ref_vids) if ref_vids else '(无)'}")
        print(f"  参考音频: {', '.join(ws.rel(p) for p in ref_audio) if ref_audio else '(无)'}")
        print()


def cmd_migrate_schema(args):
    """存量飞书表迁移：剧集表→剧本表，补对应原小说章节与资产字段。

    --dry-run 只读，打印计划；不带则执行写入（须先在对话里列清单并拿到用户确认）。
    """
    ws = resolve_workspace(args.workspace)
    if not ws.feishu:
        print("未配置飞书（缺少 app_token 或 FEISHU_APP_ID/SECRET 凭据），无法迁移")
        sys.exit(1)

    if args.metadata_only:
        try:
            ws.feishu.ensure_design_metadata(ws, dry_run=args.dry_run)
        except (OSError, ValueError, RuntimeError) as exc:
            sys.exit(f"分镜元数据字段核对失败：{exc}")
        return
    plan = ws.feishu.plan_schema_migration()
    existing_tables = plan["table_ids"]
    missing_tables = [x for x in ws.feishu.EXPECTED_TABLES if x not in existing_tables]

    print("[迁移计划]")
    if plan["rename"]:
        print(f"  1. 表改名: {plan['rename'][0]} → {plan['rename'][1]}")
    else:
        print("  1. 表改名: 无需（已是「剧本表」或不存在「剧集表」）")
    if plan["add_fields"]:
        for tname, fields in plan["add_fields"].items():
            print(f"  2. {tname} 新增字段: {', '.join(f['field_name'] for f in fields)}")
    else:
        print("  2. 新增字段: 无需")
    print(f"  3. 初版剧本 → 小说内容（并置状态「待转剧本」）: {plan['move_rows']} 行")
    local = ws.config.get("feishu", {}).get("tables", {})
    rename_local = "剧集表" in local and "剧本表" not in local
    print("  4. 本地 workspace.yaml: " + ("剧集表 → 剧本表" if rename_local else "无需"))
    print(f"  5. 补齐缺失标准表: {', '.join(missing_tables) if missing_tables else '无需'}")

    if args.dry_run:
        print("\n--dry-run：以上为计划，未执行任何写入")
        return

    nothing = (not plan["rename"] and not plan["add_fields"] and plan["move_rows"] == 0
               and not missing_tables)
    if not nothing:
        ws.feishu.apply_schema_migration(plan)

    if missing_tables:
        all_tables = ws.feishu.ensure_tables(existing_tables)
        tables_cfg = ws.config.get("feishu", {}).setdefault("tables", {})
        changed = False
        for name in missing_tables:
            tid = all_tables.get(name)
            if tid and tables_cfg.get(name) != tid:
                tables_cfg[name] = tid
                changed = True
        if changed:
            ws.save_config()
        print(f"  已补齐缺失表: {', '.join(missing_tables)}")

    tables_cfg = ws.config.get("feishu", {}).setdefault("tables", {})
    if rename_local:
        tables_cfg["剧本表"] = tables_cfg.pop("剧集表")
        ws.save_config()
        print("  已更新本地 workspace.yaml: 剧集表 → 剧本表")
    elif nothing:
        print("\n无需迁移，已是最新结构")
    ws.invalidate_cache()
    print("\n迁移完成")


def main():
    from vomin import voice_cli
    parser = argparse.ArgumentParser(description="Vomin Studio — AI 短剧制作流水线")
    sub = parser.add_subparsers(dest="command", required=True)
    voice_cli.register(sub)

    p_init = sub.add_parser("init", help="初始化 workspace（创建新飞书表格）")
    p_init.add_argument("workspace", nargs="?", default=None,
                        help="workspace 目录路径；省略时默认为 项目根/workspace/{剧名}")
    p_init.add_argument("--name", default="demo短剧", help="剧名")

    p_init_url = sub.add_parser("init-from-url", help="从飞书链接初始化 workspace")
    p_init_url.add_argument("url", help="飞书多维表格 URL")
    p_init_url.add_argument("workspace", nargs="?", default=None,
                            help="workspace 目录路径；省略时默认为 项目根/workspace/{剧名}")
    p_init_url.add_argument("--name", default="新项目", help="剧名（建议显式传入，用作默认目录名）")

    p_status = sub.add_parser("status", help="查看状态和预算")
    p_status.add_argument("workspace", help="workspace 目录路径")
    p_status.add_argument("--episode", type=int, help="只看指定集的分镜段")

    p_gen = sub.add_parser("generate", help="生成素材（角色图/场景图/配音/视频）")
    p_gen.add_argument("workspace", help="workspace 目录路径")
    p_gen.add_argument("--episode", type=int, help="只生成指定集待生成的段")
    p_gen.add_argument("--target", help="指定生成目标，格式: 资产库:名 / 分镜段:ep01_p01 / 生图工作台:任务名或all")
    p_gen.add_argument("--tts-only", action="store_true", help="分镜只生成配音，不生成视频（省钱）")

    p_pre = sub.add_parser("preflight", help="只读检查时码、资产和空间复核记录")
    p_art = sub.add_parser("asset-preflight", help="只读预览资产生图请求和美术复核状态")
    p_art.add_argument("workspace")
    pick = p_art.add_mutually_exclusive_group(required=True)
    pick.add_argument("--name", help="精确资产名")
    pick.add_argument("--episode", type=int, help="核对逐集资产清单与剧本")
    p_art.add_argument("--prompt-file", help="与 --name 配合，逐字比对拟提交给外部生图工具的文本")
    p_art.add_argument("--local", action="store_true", help="显式使用本地缓存，不能授权生成")
    p_art.add_argument("--json", action="store_true")
    p_art.add_argument("--require-images", action="store_true", help="同时要求已有成图且验收通过")
    p_pre.add_argument("--script", help="本地试稿对应剧本，默认取分镜同目录的 script.md")
    p_review = sub.add_parser("review", help="核对整集文字稿与逐项复核进度，不调用生成或写飞书")
    p_review.add_argument("workspace")
    p_review.add_argument("--episode", type=int, required=True)
    p_review.add_argument("--prepare", action="store_true", help="为新增或失效内容创建待核项")
    p_review.add_argument("--script-only", action="store_true", help="仅编剧阶段，无法代替分镜验收")
    p_review.add_argument("--script", help="默认 drafts/epNN/script.md")
    p_review.add_argument("--design", help="默认 drafts/epNN/design.txt")
    p_review.add_argument("--metadata", help="默认与分镜同名的 .metadata.json")
    p_review.add_argument("--target", type=int, choices=(15, 30), help="离线核对单段时长上限")
    p_review.add_argument("--json", action="store_true")
    p_scene = sub.add_parser("scene-review", help="为新增或变更的场景、分镜准备本地待核记录")
    p_scene.add_argument("--link", help="仅准备指定场景关系的原图复核")
    p_push = sub.add_parser("push", help="同步资产库、剧本设定和剧本表到飞书")
    p_push.add_argument("workspace", help="workspace 目录路径")

    p_pull = sub.add_parser("pull", help="从飞书拉取剧本、分镜设计稿和资产")
    p_pull.add_argument("workspace", help="workspace 目录路径")

    p_wb = sub.add_parser("workbench", help="生图工作台：批量生成所有未完成任务")
    p_wb.add_argument("workspace", help="workspace 目录路径或飞书 URL")

    p_expand = sub.add_parser("expand", help="预览提示词模板展开结果")
    for subparser in (p_pre, p_scene, p_expand):
        subparser.add_argument("workspace", help="workspace 目录路径")
        subparser.add_argument("--episode", type=int, help="限定集号")
        subparser.add_argument("--shot", help="限定段号，如 ep01_p01")
        subparser.add_argument("--metadata", help="本地分镜元数据文件，默认查找设计稿同名 .metadata.json")
        subparser.add_argument("--design", help="本地试稿路径，配合 --episode，不写飞书")

    p_write = sub.add_parser("write", help="写入数据到指定表（JSON upsert）")
    p_write.add_argument("workspace", help="workspace 目录路径")
    p_write.add_argument("--table", required=True, help="目标表名（资产库/音色库/剧本设定/剧本表/生图工作台/素材库）")
    p_write.add_argument("--data", required=True, help="JSON 数据字符串，或 @文件路径")

    p_setpath = sub.add_parser("set-path", help="把当前本地 workspace 路径写回飞书系统设置")
    p_setpath.add_argument("workspace", help="workspace 本地目录路径")

    p_cfg = sub.add_parser("config", help="读取/写入飞书系统设置（视频生成模型二选一）")
    p_cfg.add_argument("workspace", help="workspace 目录路径或飞书 URL")
    p_cfg.add_argument("--json", action="store_true", help="以 JSON 输出（含单段最长秒数），便于技能解析")
    p_cfg.add_argument("--set-model", default=None, metavar="档位",
                       help="写入视频生成模型：seedance-2.5（单段最长 30 秒）/ "
                            "seedance-2.0-fast（单段最长 15 秒）")

    p_read = sub.add_parser("read", help="读取指定表数据并输出 JSON")
    p_read.add_argument("workspace", help="workspace 目录路径")
    p_read.add_argument("--table", required=True, help="表名（资产库/音色库/剧本设定/剧本表/生图工作台/素材库）")
    p_read.add_argument("--episode", type=int, default=None,
                        help="仅剧本表：只读指定集（拆分镜时禁止无过滤读全量剧集）")
    p_read.add_argument("--context", type=int, default=0,
                        help="配合 --episode：连同前后各 N 集（拆分镜建议 --context 1）")
    p_read.add_argument("--chapter", default=None,
                        help="仅小说表：只读指定章节，逗号分隔，如 1,2")

    p_mig = sub.add_parser("migrate-schema",
                           help="存量飞书表迁移：剧集表→剧本表，补小说字段与资产字段")
    p_mig.add_argument("workspace", help="workspace 目录路径或飞书 URL")
    p_mig.add_argument("--metadata-only", action="store_true", help="只增加并回读剧本表的分镜元数据文本字段")
    p_mig.add_argument("--dry-run", action="store_true", help="只读：打印迁移计划，不执行写入")

    args = parser.parse_args()
    if args.command == "voice":
        return voice_cli.run(args, resolve_workspace, _video_model_cfg)
    {"init": cmd_init, "init-from-url": cmd_init_from_url,
     "status": cmd_status, "generate": cmd_generate, "preflight": cmd_preflight,
     "asset-preflight": cmd_asset_preflight, "scene-review": cmd_scene_review, "review": cmd_review,
     "workbench": cmd_workbench,
     "push": cmd_push, "pull": cmd_pull, "expand": cmd_expand,
     "write": cmd_write, "read": cmd_read,
     "set-path": cmd_set_path, "config": cmd_config,
     "migrate-schema": cmd_migrate_schema}[args.command](args)


if __name__ == "__main__":
    main()

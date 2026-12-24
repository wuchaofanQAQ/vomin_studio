import hashlib
import os
import re
import json
import shutil
from datetime import datetime
from pathlib import PurePosixPath, PureWindowsPath

import yaml

from .segments import split_design
from .timbre import ROLE, SOUND, VoiceLibrary


class Workspace:
    """一个 workspace = 一部剧的所有数据和素材。
    所有路径存相对路径，运行时拼接 root 得到绝对路径。
    数据源优先级：飞书表格 > 本地 JSON 缓存。"""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        cfg_path = self.abs("workspace.yaml")
        if os.path.exists(cfg_path):
            self._config = self._load_config()
        else:
            self._config = {}
        self._cache = {}
        self.feishu = self._init_feishu()

    def _load_config(self) -> dict:
        with open(self.abs("workspace.yaml"), "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def save_config(self):
        with open(self.abs("workspace.yaml"), "w", encoding="utf-8") as f:
            yaml.dump(self._config, f, allow_unicode=True, default_flow_style=False)

    def _init_feishu(self):
        """根据 workspace.yaml 中的飞书配置初始化 FeishuBitable 实例。"""
        feishu_cfg = self._config.get("feishu", {})
        app_token = feishu_cfg.get("app_token", "")
        if not app_token:
            return None
        try:
            from vomin.feishu.bitable import FeishuBitable
            return FeishuBitable(app_token=app_token)
        except Exception:
            return None

    def invalidate_cache(self, key: str = None):
        if key:
            self._cache.pop(key, None)
        else:
            self._cache.clear()
        self._review_sources_loaded = False

    def require_review_sources(self):
        """复核和生成使用本次命令的线上资产与全局设定。不可静默降级到旧路径。"""
        if not self.feishu:
            if self.config.get("feishu", {}).get("app_token"):
                raise ValueError("无法连接已绑定的飞书项目，不能核实当前资产")
            return
        if getattr(self, "_review_sources_loaded", False):
            return
        try:
            library = self.feishu.pull_assets_lib(self)
            settings = self.feishu.pull_settings(self)
        except Exception as exc:
            raise ValueError(f"飞书资产或剧本设定读取失败，不能用旧缓存复核：{exc}") from exc
        self._cache.update(assets_lib=library, settings=settings)
        self._review_sources_loaded = True

    def abs(self, rel_path: str) -> str:
        """旧记录可混用两种分隔符。仅在解析项目相对路径时转换，不改原始字段。"""
        path = os.fspath(rel_path)
        if not PureWindowsPath(path).anchor:
            path = path.replace("\\", os.sep).replace("/", os.sep)
        return os.path.join(self.root, path)

    def rel(self, abs_path: str) -> str:
        return os.path.relpath(abs_path, self.root).replace(os.sep, "/")

    def episode_dir(self, ep: int, sub: str = "") -> str:
        d = self.abs(f"ep{ep:02d}/{sub}" if sub else f"ep{ep:02d}")
        os.makedirs(d, exist_ok=True)
        return d

    def backup(self, rel_path: str) -> str | None:
        """如果文件存在，移到 bak/ 目录并加时间戳，返回备份路径。"""
        src = self.abs(rel_path)
        if not os.path.exists(src):
            return None
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        name, ext = os.path.splitext(os.path.basename(rel_path))
        bak_dir = self.abs("bak")
        os.makedirs(bak_dir, exist_ok=True)
        dst = os.path.join(bak_dir, f"{name}_{ts}{ext}")
        shutil.move(src, dst)
        return dst

    @property
    def config(self) -> dict:
        return self._config

    def load_json(self, rel_path: str) -> list | dict:
        path = self.abs(rel_path)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_json(self, rel_path: str, data):
        with open(self.abs(rel_path), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _load_from_feishu(self, cache_key: str, pull_method: str, json_file: str) -> list[dict]:
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.feishu:
            try:
                data = getattr(self.feishu, pull_method)(self)
                self._cache[cache_key] = data
                return data
            except Exception as e:
                print(f"  飞书读取失败({cache_key})，降级读本地缓存: {e}")
        data = self.load_json(json_file)
        self._cache[cache_key] = data
        return data

    def current_episodes(self) -> list[dict]:
        """正式复核与生成读取整集，读取失败时不能拿旧缓存替代。"""
        if self.feishu:
            episodes = self.feishu.pull_episodes(self)
        elif self.config.get("feishu", {}).get("app_token"):
            raise RuntimeError("无法连接已绑定的飞书项目，请先检查飞书配置")
        else:
            episodes = self.load_json("episodes.json")
        self._cache["episodes"] = episodes
        return episodes

    def load_segments(self, episode: int | None = None) -> list[dict]:
        from .episode_review import episode_number
        episodes = self.current_episodes()
        state = self.load_json("generation_state.json") or {}
        segments = []
        review = None
        seen = set()
        for row in episodes:
            design = (row.get("分镜设计稿") or "").strip()
            if not design:
                continue
            number = episode_number(row.get("episode"))
            if episode is not None and number != episode:
                continue
            if number in seen:
                raise ValueError(f"剧本表第 {number} 集有多份设计稿，请先消除重复集号")
            seen.add(number)
            from .design_metadata import FIELD, bind_metadata, needs_metadata
            chunks = split_design(number, design)
            if row.get(FIELD) or (FIELD in row and needs_metadata(chunks)):
                bind_metadata(chunks, row[FIELD])
            for segment in chunks:
                previous = state.get(segment["shot_id"], {})
                if previous.get("version") == self._segment_version(segment):
                    segment.update({k: previous[k] for k in self._STATE_KEYS if k in previous})
                    if segment.get("video_path") and (previous.get("audio_hashes") or "音色库" in segment["prompt"]):
                        # 音色ID不变也可能已经换声。只标记受影响的旧片，保留成片与任务ID。
                        try:
                            audio = []
                            self.expand_prompt(segment["prompt"], audio_out=audio)
                            self.expand_prompt(self.get_global_prompt(), audio_out=audio)
                            current_audio = []
                            for path in audio:
                                with open(path, "rb") as f:
                                    current_audio.append(hashlib.sha256(f.read()).hexdigest())
                            if current_audio != previous.get("audio_hashes"):
                                segment["status"] = "待复核"
                        except (OSError, ValueError):
                            segment["status"] = "待复核"
                    if segment.get("video_path") and (previous.get("scene_version") or "场景：" in segment["prompt"]):
                        # 保留旧成片供比对，避免沿用审核结论或自动重跑收费任务。
                        from .scene_review import SceneReview
                        try:
                            review = review or SceneReview(self)
                            problems = review.check(segment)
                            current = review.data["shots"].get(segment["shot_id"], {}).get("version")
                            if problems or not current or previous.get("scene_version") != current:
                                segment["status"] = "待复核"
                        except (OSError, ValueError):
                            segment["status"] = "待复核"
                if segment.get("metadata_issues") and segment.get("video_path"):
                    segment["status"] = "待复核"
                segments.append(segment)
        return sorted(segments, key=lambda s: s["episode"])

    _STATE_KEYS = ("status", "task_id", "video_path", "audio_path", "notes", "scene_version", "audio_hashes")

    @staticmethod
    def _segment_version(segment: dict) -> str:
        return hashlib.sha256(segment["prompt"].encode("utf-8")).hexdigest()

    def save_segment_state(self, segment: dict):
        """只记录本地运行结果，改稿时同段号的旧结果自动失效。"""
        state = self.load_json("generation_state.json") or {}
        state[segment["shot_id"]] = {
            "version": self._segment_version(segment),
            **{k: segment[k] for k in self._STATE_KEYS if k in segment},
        }
        self.save_json("generation_state.json.tmp", state)
        os.replace(self.abs("generation_state.json.tmp"), self.abs("generation_state.json"))

    def load_assets_lib(self) -> list[dict]:
        return self._load_from_feishu("assets_lib", "pull_assets_lib", "assets_lib.json")

    def load_settings(self) -> list[dict]:
        return self._load_from_feishu("settings", "pull_settings", "settings.json")

    def save_settings(self, data: list[dict]):
        self.save_json("settings.json", data)
        self._cache["settings"] = data

    def load_episodes(self) -> list[dict]:
        return self._load_from_feishu("episodes", "pull_episodes", "episodes.json")

    def save_episodes(self, data: list[dict]):
        self.save_json("episodes.json", data)
        self._cache["episodes"] = data

    def load_workbench(self) -> list[dict]:
        return self._load_from_feishu("workbench", "pull_workbench", "workbench.json")

    def load_assets(self) -> list[dict]:
        return self._load_from_feishu("assets", "pull_assets", "assets.json")

    def load_voices(self) -> list[dict]:
        """音色文件按音色 ID 查找，已绑定的项目不可用过期缓存代替在线核对。"""
        if "voices" in self._cache:
            return self._cache["voices"]
        if self.feishu:
            try:
                self._cache["voices"] = self.feishu.pull_voices(self)
            except Exception as exc:
                raise ValueError(f"音色库读取失败，不能用旧缓存绑定音频：{exc}") from exc
        elif self.config.get("feishu", {}).get("app_token"):
            raise ValueError("无法连接已绑定的飞书项目，不能核实音色库")
        else:
            self._cache["voices"] = self.load_json("voices.json")
        return self._cache["voices"]

    def get_global_prompt(self) -> str:
        """从 settings.json 中收集所有设定项的全局提示词，拼接返回。"""
        settings = self.load_settings()
        parts = []
        for s in settings:
            gp = s.get("global_prompt", "").strip()
            # 画面风格/人物风格常写成同一段，去重避免同一串画风重复三遍
            if gp and gp not in parts:
                parts.append(gp)
        return "，".join(parts) if parts else self.config.get("global", {}).get("prompt_suffix", "")

    def get_global_ref_images(self) -> list[str]:
        """从 settings.json 中收集所有全局参考图路径，返回绝对路径列表。"""
        settings = self.load_settings()
        paths = []
        for s in settings:
            ref = s.get("ref_image_path", "").strip()
            if ref:
                for p in ref.split(","):
                    p = p.strip()
                    if p:
                        abs_p = self.abs(p)
                        if os.path.exists(abs_p) and abs_p not in paths:
                            paths.append(abs_p)
        if not paths:
            for g in self.config.get("global", {}).get("ref_images", []):
                abs_g = self.abs(g)
                if os.path.exists(abs_g) and abs_g not in paths:
                    paths.append(abs_g)
        return paths

    # 提示词引用支持的表：表名 -> (加载方法名, 行主键字段, 携带素材的文件字段[按优先级])
    REF_SHEETS = {
        "资产库": ("load_assets_lib", "name", ["file_path"]),
        "生图工作台": ("load_workbench", "name", ["result_path", "ref_image"]),
        "素材库": ("load_assets", "name", ["file_path"]),
        "剧本设定": ("load_settings", "name", ["ref_image_path"]),
        "音色库": ("load_voices", "name", ["file_path"]),
        "剧本表": ("load_episodes", "episode", []),
    }

    IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
    VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
    AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac"}

    @staticmethod
    def _image_problem(path: str) -> str:
        magic = {
            ".png": (b"\x89PNG\r\n\x1a\n",),
            ".jpg": (b"\xff\xd8\xff",),
            ".jpeg": (b"\xff\xd8\xff",),
            ".webp": (b"RIFF",),
        }
        ext = os.path.splitext(path)[1].lower()
        if ext not in magic:
            return f"不支持的图片扩展名 {ext}: {path}"
        try:
            with open(path, "rb") as fh:
                head = fh.read(16)
        except OSError as exc:
            return f"读取失败 {path}: {exc}"
        if not head.startswith(magic[ext]) or (ext == ".webp" and head[8:12] != b"WEBP"):
            return f"文件格式与扩展名不符（内容不是 {ext}）: {path}"
        return ""

    def asset_file_path(self, value: str) -> str:
        """资产库写入统一使用带正斜杠的项目相对路径，空值代表待出图。"""
        if value == "":
            return ""
        if not isinstance(value, str):
            raise ValueError("资产路径必须为字符串")
        path = PurePosixPath(value.replace("\\", "/"))
        if PureWindowsPath(value).anchor or path.is_absolute() or ".." in path.parts:
            raise ValueError(f"资产路径必须在项目内并使用相对路径：{value}")
        absolute = self.abs(path.as_posix())
        if not os.path.isfile(absolute):
            raise ValueError(f"找不到资产文件：{value}")
        problem = self._image_problem(absolute)
        if problem:
            raise ValueError(problem)
        return path.as_posix()

    def expand_prompt(self, template: str, *,
                      skip_self: tuple[str, str] | None = None,
                      audio_out: list[str] | None = None,
                      ) -> tuple[str, list[str], list[str], list[str], list[str]]:
        """把 prompt 模板中的 {表名:行标识} 标记移除，同时收集引用到的参考素材。

        通用语法（中英文冒号均可，推荐中文冒号）：
            {资产库：林砚}          → 收集角色的形象图（等价 {资产库:林砚}）
            {资产库：写字楼大堂}     → 收集场景的参考图
            {音色库：声线A}         → 按音色ID收集参考音频并保留角色对应关系
            {生图工作台：任务名}     → 收集工作台任务的结果图
            {素材库：素材ID}        → 按素材文件类型收集图片/视频
            {剧本设定：画面风格}     → 收集设定项的全局参考图
            通用形式 {sheetName:rowId}：sheetName 为上表任一表名，rowId 为该行主键。

        标记会从提示词正文中移除（画面由参考素材锚定，不重复文字描述），
        引用到的图片/视频作为参考素材随 API 请求传递。

        返回 (文本, 参考图绝对路径列表, 角色名列表, 场景名列表, 参考视频绝对路径列表)。
        """
        ref_images = []
        ref_videos = []
        characters_found = []
        scenes_found = []
        errors = []
        audios = audio_out if audio_out is not None else []
        sheet_cache: dict[str, dict] = {}

        def _row_map(sheet: str):
            if sheet not in sheet_cache:
                loader_name, key_field, _ = self.REF_SHEETS[sheet]
                rows = getattr(self, loader_name)()
                sheet_cache[sheet] = {str(r.get(key_field, "")): r for r in rows}
            return sheet_cache[sheet]

        def _collect_file(kind, name, path_val):
            if not path_val:
                errors.append(f"{{{kind}：{name}}} 对象存在但没有关联素材文件")
                return
            abs_file = self.abs(path_val)
            if not os.path.exists(abs_file):
                errors.append(f"{{{kind}：{name}}} 素材文件不存在: {path_val}")
                return
            ext = os.path.splitext(abs_file)[1].lower()
            if ext in self.IMAGE_EXTS:
                if abs_file not in ref_images:
                    ref_images.append(abs_file)
            elif ext in self.VIDEO_EXTS:
                if abs_file not in ref_videos:
                    ref_videos.append(abs_file)
            elif ext in self.AUDIO_EXTS:
                if abs_file not in audios:
                    audios.append(abs_file)
            else:
                errors.append(f"{{{kind}：{name}}} 不支持的素材类型: {path_val}")

        def _replace(m):
            kind = m.group(1).strip()
            name = m.group(2).strip()
            if skip_self and (kind, name) == skip_self:
                return m.group(0)
            if kind not in self.REF_SHEETS:
                errors.append(
                    f"不支持的引用表「{kind}」；可用表：{ '、'.join(self.REF_SHEETS.keys()) }"
                )
                return ""
            prefix = template[template.rfind("\n", 0, m.start()) + 1:m.start()].strip()
            if kind == "音色库":
                role = ROLE.match(prefix)
                speaker = role[1] if role else None
                try:
                    path = VoiceLibrary(self.root, self.load_voices()).resolve(name, speaker)
                except (ValueError, OSError) as exc:
                    errors.append(str(exc))
                    return ""
                if path not in audios:
                    audios.append(path)
                # 此序号仅属于此请求实际附带的音频列表，画布稿不使用素材序号。
                return f"沿用参考音频{audios.index(path) + 1}的音色" if SOUND.search(prefix) else ""
            _, _, file_fields = self.REF_SHEETS[kind]
            row = _row_map(kind).get(name)
            if row:
                if row.get("kind") == "角色" and name not in characters_found:
                    characters_found.append(name)
                if row.get("kind") == "场景" and name not in scenes_found:
                    scenes_found.append(name)
            if row is None:
                errors.append(f"{kind}中找不到「{name}」")
                return ""
            if not file_fields:
                errors.append(
                    f"{{{kind}：{name}}} 该表不携带可传递的素材文件；"
                    f"引用资产请用 {{资产库：名字}}"
                )
                return ""
            collected = False
            missing_paths = []
            for field in file_fields:
                path_val = row.get(field)
                if not path_val:
                    continue
                if not os.path.exists(self.abs(path_val)):
                    missing_paths.append(path_val)
                    continue
                _collect_file(kind, name, path_val)
                collected = True
                break
            if not collected:
                if missing_paths:
                    errors.append(f"{{{kind}：{name}}} 素材文件不存在: {missing_paths[0]}")
                else:
                    errors.append(f"{{{kind}：{name}}} 对象存在但没有关联素材文件")
            if kind == "资产库" and re.search(r"外貌设定[：:]$", prefix):
                if row.get("kind") != "角色" or os.path.splitext(row.get("file_path") or "")[1].lower() not in self.IMAGE_EXTS:
                    errors.append(f"【{name}】外貌设定须引用角色图片")
                return f"沿用【{name}】的角色参考图"
            return ""

        # 通用 {sheetName:rowId} / {sheetName：rowId}，中英文冒号均支持
        text = re.sub(r"\{([^{}:：]+)\s*[:：]\s*([^{}]+?)\s*\}", _replace, template)
        # 资产锁定写成【名：{表：行}】时，标记被移除后会剩下「名：」，收干净
        text = re.sub(r"：\s*】", "】", text)
        # 锚点后还有补充内容时，收掉挂在末尾的逗号/顿号：`…硬壳，】` → `…硬壳】`
        text = re.sub(r"[，、；;]\s*】", "】", text)
        # 名称版锁定行「【名】：{…}」去掉锚点后会剩一个空冒号，收掉：`【沈幼怡】：` → `【沈幼怡】`
        text = re.sub(r"(?m)^(【[^】]+】)\s*(?:画面参考\s*[：:])?\s*[：:]\s*$", r"\1", text)

        if errors:
            raise ValueError("提示词引用解析失败:\n  " + "\n  ".join(errors))

        return text, ref_images, characters_found, scenes_found, ref_videos

    def validate_asset_refs(self, prompt: str) -> list[str]:
        """生产态前置校验：提示词里每个 {表：行} 引用是否真的能拿到可用素材。

        返回问题列表（空 = 通过）。不抛异常，供 preflight / generate 前的闸门使用。
        """
        VIDEO_EXT = set(getattr(self, "VIDEO_EXTS", (".mp4", ".mov")))
        problems: list[str] = []
        try:
            _, images, _, _, videos = self.expand_prompt(prompt)
        except ValueError as e:
            return [ln.strip() for ln in str(e).splitlines()[1:] if ln.strip()] or [str(e)]

        for path in images:
            problem = self._image_problem(path)
            if problem:
                problems.append(problem)
        for path in videos:
            if not os.path.splitext(path)[1].lower() in VIDEO_EXT:
                problems.append(f"不支持的视频扩展名: {path}")
        return problems

    def update_budget(self, cost: float):
        budget = self._config.setdefault("budget", {"total_limit": 5000, "spent": 0})
        budget["spent"] = round(budget.get("spent", 0) + cost, 2)
        if budget["spent"] > budget["total_limit"]:
            raise RuntimeError(
                f"预算超限！已花费 {budget['spent']} 元，上限 {budget['total_limit']} 元"
            )
        self.save_config()

    @staticmethod
    def init_workspace(root: str, drama_name: str = "新项目",
                       feishu_app_token: str = "",
                       feishu_tables: dict | None = None,
                       feishu_url: str = "") -> "Workspace":
        root = os.path.abspath(root)
        dirs = [
            "ref/characters", "ref/scenes", "ref/workbench", "ref/global",
            "music", "bak",
        ]
        for d in dirs:
            os.makedirs(os.path.join(root, d), exist_ok=True)

        config = {
            "drama_name": drama_name,
            "feishu": {
                "url": feishu_url,
                "app_token": feishu_app_token,
                "tables": feishu_tables or {},
            },
            "ark": {
                "video_model": "doubao-seedance-2-5-260628",
                "video_model_fast": "doubao-seedance-2-0-fast-260128",
                "image_model": "doubao-seedream-5-0-flash-260915",
                "default_resolution": "720p",
                "default_ratio": "9:16",
                "default_duration": 5,
            },
            "tts": {
                "model": "seed-audio-1.0",
                "format": "mp3",
                "sample_rate": 48000,
            },
            "budget": {
                "total_limit": 5000,
                "spent": 0,
            },
        }
        ws = Workspace(root)
        ws._config = config
        ws.save_config()

        ws.save_json("characters.json", [])
        ws.save_json("scenes.json", [])
        ws.save_json("settings.json", [])
        ws.save_json("episodes.json", [])

        return ws

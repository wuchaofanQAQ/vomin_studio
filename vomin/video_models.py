"""视频生成模型档位（飞书「系统设置」表 · 配置项「视频生成模型」）。

一个档位 = 一次生成的规格：Ark model id + 单次最长生成时长。
分镜分段的单段上限（段头结束时码）由这里决定：
  seedance-2.5       → 单段最长 30 秒
  seedance-2.0-fast  → 单段最长 15 秒

drama-director-design / drama-segment-generation 按 `max_segment_seconds()` 分段；
`python cli.py generate` 也按同一上限拦截超长段，避免提交后才失败。
"""

import re

DEFAULT_VIDEO_MODEL = "seedance-2.5"

#: 「系统设置」表里的配置项名称
CONFIG_KEY = "视频生成模型"

#: 枚举顺序即写入/展示顺序（2.5 在前，作为默认档位）
VIDEO_MODEL_PRESETS: dict[str, dict] = {
    "seedance-2.5": {
        "label": "Seedance 2.5",
        "model": "doubao-seedance-2-5-260628",
        "max_seconds": 30,
        "summary": "单段最长 30 秒",
    },
    "seedance-2.0-fast": {
        "label": "Seedance 2.0 Fast",
        "model": "doubao-seedance-2-0-fast-260128",
        "max_seconds": 15,
        "summary": "单段最长 15 秒",
    },
}


def _compact(value) -> str:
    """把枚举值/模型 id/中文写法压成同一个比对形态：小写、去空格与分隔符。"""
    s = str(value or "").strip().lower()
    s = s.replace("（", "(").replace("）", ")").replace("．", ".")
    return re.sub(r"[\s\-_./·]+", "", s)


def _build_aliases() -> dict[str, str]:
    aliases: dict[str, str] = {}
    for key, preset in VIDEO_MODEL_PRESETS.items():
        for alias in (key, preset["model"], preset["label"]):
            aliases[_compact(alias)] = key
    # 手工补的短写法（含常见笔误），让线上手填也能识别
    aliases.update({
        "25": "seedance-2.5",
        "seeddance25": "seedance-2.5",
        "20fast": "seedance-2.0-fast",
        "seeddance20fast": "seedance-2.0-fast",
        "fast": "seedance-2.0-fast",
    })
    return aliases


_ALIASES = _build_aliases()


def normalize_video_model(value) -> str | None:
    """把各种写法归一成枚举值；认不出返回 None。"""
    return _ALIASES.get(_compact(value))


def resolve_video_model(value) -> str:
    """归一成枚举值；空值或认不出时回退默认档位（2.5）。"""
    return normalize_video_model(value) or DEFAULT_VIDEO_MODEL


def get_preset(value) -> dict:
    """取档位详情（label/model/max_seconds/summary），未知值回退默认档位。"""
    return VIDEO_MODEL_PRESETS[resolve_video_model(value)]


def max_segment_seconds(value) -> int:
    """该档位一次生成最长能出多少秒 —— 分镜单段上限。"""
    return get_preset(value)["max_seconds"]


def choices_line() -> str:
    """「配置项」可选值的单行说明，用于提示与报错。"""
    return " / ".join(f"{k}（{p['summary']}）" for k, p in VIDEO_MODEL_PRESETS.items())

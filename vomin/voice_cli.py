"""角色样音子命令。生成参数以 JSON 输出给 Sound，进度与诊断留在 stderr。"""
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

from . import voice_samples as samples
from .segments import split_design
from .timbre import VoiceLibrary, audio_problems
from .video_prompt import format_design
from .voice import check_voices, load_profiles


def register(sub):
    p = sub.add_parser("voice", help="角色样音制作、试听、选定、回填与分镜绑定")
    p.add_argument("workspace", help="项目目录或已绑定的飞书链接")
    actions = p.add_subparsers(dest="action", required=True)
    plan = actions.add_parser("prepare", help="准备 Sound 候选和两阶段参数，不调用模型")
    plan.add_argument("--role", required=True)
    plan.add_argument("--text", default=samples.DEFAULT_TEXT, help="正式试听句")
    plan.add_argument("--hint", default=samples.DEFAULT_HINT, help="创建新音色时使用的另一句试声词")
    plan.add_argument("--seconds", default=10.0, type=float)
    plan.add_argument("--dry-run", action="store_true", help="仅预览，不建立本地候选")
    request = actions.add_parser("request", help="使用选定的 Sound 声音构建 extend_audio 参数")
    choice = request.add_mutually_exclusive_group(required=True)
    choice.add_argument("--sound-voice-id", help="Sound 声音 ID，与飞书音色ID分开")
    choice.add_argument("--reuse-take", help="沿用同角色已选定或已回填候选的声音，另读新样句")
    receive = actions.add_parser("receive", help="接收 Sound 输出，登记为待试听")
    receive.add_argument("--wav", required=True, type=Path)
    imported = actions.add_parser("import-doubao", help="登记已有的豆包 TTS 试音及候选提示词，不生成或回填")
    imported.add_argument("--role", required=True)
    imported.add_argument("--wav", type=Path, required=True)
    imported.add_argument("--text", required=True, help="试音原话")
    imported.add_argument("--voice", required=True, help="分镜用的短声线")
    imported.add_argument("--design-prompt", required=True, help="本候选的音色设计提示词")
    listen = actions.add_parser("listen", help="生成离线试听页，支持多个候选")
    listen.add_argument("--take", nargs="+", required=True)
    review = actions.add_parser("review", help="按用户试听反馈选定或退回，不写飞书")
    review.add_argument("--fingerprint", required=True, help="试听页中的文件校验码")
    verdict = review.add_mutually_exclusive_group(required=True)
    verdict.add_argument("--accept", action="store_true")
    verdict.add_argument("--reject", action="store_true")
    review.add_argument("--note", default="")
    publish = actions.add_parser("publish", help="预览选定版本的回填清单，--confirm 才写入并回读")
    publish.add_argument("--confirm", action="store_true")
    for cmd in (request, receive, review, publish):
        cmd.add_argument("--take", required=True, help="本地候选编号")
    status = actions.add_parser("status", help="查看候选与试听进度")
    status.add_argument("--role")
    bind = actions.add_parser("bind", help="按本段发声人绑定已发布样音，另存新稿")
    bind.add_argument("--design", required=True, type=Path)
    bind.add_argument("--output", required=True, type=Path)
    bind.add_argument("--text-voices", action="store_true", help="使用角色文字声线，不引用样音")


def bind(ws, design, output, text_voices, get_config):
    profiles = load_profiles(ws.root) or {}
    library = None if text_voices else VoiceLibrary(ws.root, ws.load_voices())
    text = format_design(design.read_text(encoding="utf-8-sig"), profiles, library, text_voices=text_voices)
    chunks = split_design(1, text)
    errors, notes = check_voices(chunks, profiles, library)
    if errors:
        raise ValueError("；".join(errors))
    bindings = {}
    for index, segment in enumerate(chunks, 1):
        paths = []
        prompt = segment["prompt"]
        if "{音色库" not in prompt:
            continue
        _, images, _, _, videos = ws.expand_prompt(prompt, audio_out=paths)
        _, extra, _, _, other = ws.expand_prompt(ws.get_global_prompt(), audio_out=paths)
        visual = bool(images or videos or extra or other or ws.get_global_ref_images())
        problems = audio_problems(paths, get_config(ws)["slug"], visual)
        notes.extend(f"第{index:02d}段方舟提交前须处理：{problem}" for problem in problems)
        bindings[f"第{index:02d}段"] = [ws.rel(p) for p in paths]
    with output.open("x", encoding="utf-8", newline="\n") as dest:
        dest.write(text)
    return {"output": str(output.resolve()), "segments": len(chunks), "audio": bindings, "notes": notes}


def run(args, resolve_workspace, get_config):
    try:
        with redirect_stdout(sys.stderr):
            ws = resolve_workspace(args.workspace)
            if args.action == "bind":
                result = bind(ws, args.design, args.output, args.text_voices, get_config)
            elif args.action == "status":
                result = samples.status(ws, args.role)
            elif args.action == "prepare":
                result = samples.prepare(ws, args.role, text=args.text, hint=args.hint, seconds=args.seconds,
                                         dry_run=args.dry_run)
            elif args.action == "request":
                result = samples.render_request(ws, args.take, args.sound_voice_id, args.reuse_take)
            elif args.action == "receive":
                result = samples.receive(ws, args.take, args.wav)
            elif args.action == "import-doubao":
                result = samples.import_doubao(ws, args.role, args.wav, args.text, args.voice, args.design_prompt)
            elif args.action == "listen":
                result = samples.listen(ws, args.take)
            elif args.action == "review":
                result = samples.review(ws, args.take, args.fingerprint, args.accept, args.note)
            elif args.action == "publish":
                result = samples.publish(ws, args.take, args.confirm)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        sys.exit(f"样音操作未完成：{exc}")

---
name: drama-voice-generation
description: 为 AI 短剧角色选声、生成中文干声样音、试听对比、确认换声、回填飞书音色库并将样音绑定到发声段。用于角色试音、制作声音资产、更新参考音频和检查样音可用性。只设计文字声线交给 drama-asset-extraction，逐句表演和分镜写回交给 drama-director-design。
---

# 角色样音

在项目根目录运行。`WS` 指本机项目目录。每个候选对应一个人、一次渲染和一份试听记录。按用户所需阶段开始，查状态不触发生成或写入。

## 准备

从[声音档案](../drama-asset-extraction/references/voice-profiles.md)取角色名、`voice`、`design_prompt`、`habit`。核对线上音色ID、角色名、音色描述和旧文件。当前有合适的正式样音就复用。只为本次指定的人制样，别因抽到了静默角色就自动生成。缺档先补档，多版先核实 `voice_id`。

```bash
python cli.py voice "$WS" status
python cli.py voice "$WS" prepare --role "陈诚" --dry-run
```

- 先做一人一版。默认 10 秒。以完整的日常陈述、一个短问和一句自然收尾听出年龄、音色、咬字和气口。试不同声线时保持同一句、同一时长、相近音量。可用 `--text` 指定正式试音词，`--hint` 为另写的一句建声用语。剧情台词只按指定原话。试音不进入剧本。
- 参考音频预算按**每次实际提交给方舟的文件总时长**计算。先看同段有几个发声人。2.0 Fast 两人同段可各用 7 秒，三人可各用 4.8 秒，给短版另写读得完的整句。例如 `--seconds 7 --text "我刚到楼下，正想问你呢。这么晚了，你怎么还在这儿等我？"`。同一角色另读短版可用 `request --reuse-take` 沿用已选声音，仍单独试听选定。已选样音不擅自截断。没有合适的短版时可交文字声线稿。
- 生成前列明姓名、候选数、秒数、试听句、建声与渲染各几次、费用或无法估价的部分。只为已授权的范围调用。要新建私人声音时说明保存位置及删除能力，得到同意后再保存。已有授权或选定声音直接复用。重新生成另计。

## 生成与试听

使用 Sound 的 `audiogen:generate-audio`，打开其语音与交付指南，再按[调用步骤](references/sound.md)处理。项目 CLI 准备请求并接收结果，Skill 在当前会话调用 Sound。不要启动剧集 `generate`、逐句 TTS 或视频任务。没有 Sound 时说明需要添加插件，保留文字稿和已有样音。

```bash
python cli.py voice "$WS" prepare --role "陈诚"
# 保存本次返回的 take 为 TAKE，按调用步骤选声和生成，然后接收同一候选的结果
python cli.py voice "$WS" receive --take "$TAKE" --wav "$WAV"
python cli.py voice "$WS" listen --take "$TAKE"
```

如用户已用豆包 TTS 生成候选，可直接登记对应的 WAV。核对试音原话、用于分镜的短声线和该版建声提示词。提示词只取角色声音设计部分，排除试音台词和时间码。登记只在本地创建候选，沿用下方试听、选定和回填步骤。

```bash
python cli.py voice "$WS" import-doubao --role "$ROLE" --wav "$WAV" --text "$TEXT" --voice "$VOICE" --design-prompt "$PROMPT"
# 将本次返回的 take 赋给 TAKE
python cli.py voice "$WS" listen --take "$TAKE"
```

`listen` 可一次给多个候选编号。将可播放的候选和角色、编号、原句交给用户。网页供本地对比，校验码对应试听文件。先自己听完首尾，确认普通话、音色、停连、呼吸与档案相符，发音清楚且不吞尾字。检查底噪、削波、突兀变声、配乐和其他人声。明确哪些是文件检查，哪些是实际听感。

**只有用户明确选中候选才执行通过命令。** “已提供试听”只说明展示了试听入口。若用户只反馈问题，记录退回，不替用户通过或自动重做。多版不能凭先后顺序推测选择。

```bash
python cli.py voice "$WS" review --take "$TAKE" --fingerprint "$CODE" --accept
# 退回时改用 --reject --note "用户的反馈"
python cli.py voice "$WS" publish --take "$TAKE"
```

## 回填与引用

上一条命令只预览。核对候选、音色ID、旧路径、新路径、来源及声线变更，用户已授权该项飞书变更后才加 `--confirm`。同一份明确授权可同时包含“选中并回填”。保留旧音频。若发布结果不确定，先回读并比对同一候选，避免重复写入。账号、原行、声音档案、文件内容有变先核对。

```bash
python cli.py voice "$WS" publish --take "$TAKE" --confirm
python cli.py read "$WS" --table 音色库
python cli.py voice "$WS" bind --design "$SOURCE" --output "$DRAFT"
python cli.py expand "$WS" --episode "$N" --design "$DRAFT"
python cli.py preflight "$WS" --episode "$N" --design "$DRAFT"
```

- 常规回填更新 `文件路径` 和 `来源=TTS合成`。若用户同时授权更新音色设计，导入候选可一并更新 `音色描述` 和 `备注` 中的声音底色，保留说话习惯和其他备注。飞书回读一致后才更新本地档案。未授权改动声线时，登记候选沿用原档案。
- 正式 WAV 存 `ref/voices/approved/`，Mac 和 Windows 同步项目时连同该目录一起同步。`.voice-auditions/` 留在本机，含私有材料，不放到飞书、Git、画布或成片里。
- `bind` 另存新文件，仅给有对白、独白或画外音的角色绑定 `{音色库：实际音色ID}`。只出声时省略外貌。无可用样音就复用短声线。原稿中已失效的显式引用先报错，需另存纯文字版时用 `--text-voices`。按[导演第 17 节](../drama-director-design/SKILL.md)复查原话、时窗与空间。已用样音被换掉后，相关旧成片标为「待复核」，不会自动重生成。更新线上分镜和出片是独立操作。
- [方舟请求约束](https://docs.volcengine.com/docs/ark/create-video-generation-task-api?lang=zh)见“音频信息”下的时长与数量。2.0 Fast 单条及合计最多 15 秒，最多 3 条，须有参考图或视频。2.5 单条及合计最多 30 秒，最多 10 条。两档每条至少 2 秒。LibTV 画布须另核实接线与平台规则。每段保留人声和现场声，禁 BGM。

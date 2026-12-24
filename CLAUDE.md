# Vomin Studio — AI 短剧生产底座

本项目是 AI 短剧生产流水线：7 个 skill + CLI 执行层 + 飞书多维表格。输入为用户上传的小说章节或剧本。

## 快速上手

用户说以下任一形式即触发全自动流程：
- "飞书链接: https://xxx.feishu.cn/base/XxxYyyZzz，剧本: （上传剧本）"
- "剧本: （上传剧本文件）"
- "剧本初始化"、"导入剧本"、"拆分镜" 等触发词

收到后，读取 `skills/ai-drama-harness/SKILL.md` 按其流程编排。

## 生图工作台直接出图

用户说「**生图工作台现在开始工作**」即视为对当前工作台待生成任务的授权，直接执行：

```bash
python cli.py workbench <WS>
```

执行前用一行汇总要跑的任务（条数 + 每行提示词首句 + 画面比例），然后开跑。生成完成后 `结果路径` 与 `状态` 自动回填到飞书工作台。

**续生**：用户在新行里用 `{生图工作台：任务名}` 引用上一条结果图继续生成——所以要做"接着改"的任务，**请填任务名**（任务名留空时按提示词首行前 20 字派生，不好引用）。

工作台字段：`任务名`（可空）、`提示词`（必填，可含 `{}`）、`模型`、`分辨率`、`画面比例`（三个都是下拉，留空走默认）、`状态`、`结果路径`、`备注`。默认值：模型 `ark.image_model`、分辨率 `2K`、比例 `16:9`。

## 核心纪律

逐集制稿或中断续审先运行 `python cli.py review "$WS" --episode "$N" --json`。按[整集文字复核](skills/ai-drama-harness/references/episode-review.md)补齐本地逐项原文和判断。只交剧本时加 `--script-only`。有错误或待核项时报告具体缺口，不得把局部检查称为整集完成。文字复核、素材预检、创作者确认分别执行。

写完必须回读飞书：任何 write/push 之后，用 list_records / pull 回读线上数据并与要写的内容比对；只读本地缓存或本地 JSON 不算验收，不一致就重试或报错。

生成必须逐次确认：任何生图 / 生视频 / TTS 调用（含同一资产的**重出、重试、换提示词再跑**）都要先说明「要调几次、大概多少钱」，拿到用户明确同意才执行；发现生成结果不符合要求时，先停下来报告问题并请求授权，不得自行重跑。

聊天归聊天，写入归写入：用户在对话中的意见/讨论/否定只产生文字草案；任何 `init`/`write`/`generate`/`push` 动作都必须先列出写入清单、拿到用户明确确认后执行。只读命令（read/pull/expand/status）无需确认。

## Skill 清单

| Skill | 路径 | 触发词 |
|---|---|---|
| ai-drama-harness | `skills/ai-drama-harness/SKILL.md` | 飞书链接+上传剧本、剧本初始化 |
| drama-initializer | `skills/drama-initializer/SKILL.md` | 剧本初始化、导入剧本、导入小说、上传剧本 |
| novel-to-drama | `skills/novel-to-drama/SKILL.md` | 小说转剧本、转化小说章节、改编小说 |
| drama-asset-generation | `skills/drama-asset-generation/SKILL.md` | 出角色 9:16 四视角竖图、场景资料图、道具按用途选面和背景、特效参考图 |
| drama-asset-extraction | `skills/drama-asset-extraction/SKILL.md` | 抽资产、抽角色、抽场景、抽道具、资产描述 |
| drama-voice-generation | `skills/drama-voice-generation/SKILL.md` | 角色样音、试听选声、换声确认、回填音色库、分镜绑定参考音频 |
| drama-director-design | `skills/drama-director-design/SKILL.md` | 分镜设计稿、剧集分段、剧本转提示词、资产绑定、拆分镜、分镜脚本、视频提示词、逐镜自检 |

剧本表每集维护两份正式稿件。`初版剧本` 存常规剧本，导演内部拆镜后把 AI 提示词写入 `分镜设计稿`。同一行的 `分镜元数据` 单独保存 JSON，记录切点、分段指纹和导演复核重点，不进入模型提示词。旧切镜头稿兼容读取，需要时可单独导出。预览、预检、出片都从段头解析。设计稿写回和付费生成分别确认。

## 使用规则

1. 收到触发词后，先读取对应 skill 的 SKILL.md，严格按其 Workflow 执行
2. harness 调度下游 skill 时，也要先读取该 skill 的 SKILL.md
3. 所有飞书读写通过 `python cli.py` 执行，不直接调用 Python 模块
4. 使用手册：`skills/AI短剧生产底座使用手册.md`

## 不要修改的文件

- `vomin/ark/client.py`
- `vomin/ark/image.py`
- `vomin/ark/video.py`
- `vomin/tts/doubao.py`

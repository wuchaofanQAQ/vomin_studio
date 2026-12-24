# CLI 命令速查表

harness 通过以下 CLI 命令与飞书表格和本地 workspace 交互。

> **权限分类**
> - 🔍 **只读**：随时可执行，不需要用户确认。
> - ✏️ **写入/消费**：会改变飞书数据或消耗生成预算，**必须在确认点向用户列出清单并得到明确确认后执行**。

## 初始化

**项目路径**　默认在当前仓库的 `workspace/{剧名}`，每台电脑的仓库目录可以不同。直接传飞书链接时优先匹配本机工作区，绑定以 `workspace.yaml` 的 `feishu.app_token` 为准。多份匹配时显式指定目录。无匹配才读「系统设置」中的旧路径，并校验绑定。

```bash
# 从飞书链接创建 workspace（自动发现/补全表结构，绑定已有表格）
#   路径省略 → 自动用 项目根/workspace/剧名
python cli.py init-from-url "<飞书URL>" --name "剧名"
python cli.py init-from-url "<飞书URL>" "D:\my_dramas\剧名" --name "剧名"

# 从零创建（自动建飞书多维表格 + 本地 workspace）
python cli.py init --name "剧名"
python cli.py init "D:\my_dramas\剧名" --name "剧名"
```

- 两个命令完成后都会**自动写入飞书「系统设置」表**：`项目路径`、`剧名`、`创建时间`、`视频生成模型`
- 系统设置里的 `视频生成模型` 是二选一枚举：`seedance-2.5`（单段最长 30 秒，默认）/ `seedance-2.0-fast`（单段最长 15 秒）；分镜分段的单段上限按它控制
- 新绑定才用 `init-from-url`。它会补齐缺表、写入系统设置并拉取数据。已有项目换机时直接用原链接或指定本机项目目录。
- `init` 会新建飞书多维表格，必须在确认点 1 用户确认后执行
- 剧名含非法路径字符（`\ / : * ? " < > |`）时 CLI 自动替换为 `_`
- Windows 和 macOS 读取素材相对路径时兼容 `/` 与 `\`，新路径存为 `ref/分类/文件名.扩展名`，保留原有字段。两端需有相同的素材文件。仅需更新共享备用路径时使用 `set-path`。

## 读数据（🔍 只读）

```bash
# 读取指定表当前数据（JSON 输出到 stdout）
python cli.py read <workspace> --table 剧本设定
python cli.py read <workspace> --table 资产库
python cli.py read <workspace> --table 音色库

# 分镜读同一行的剧本、分镜设计稿与分镜元数据。只将正文发给模型
python cli.py migrate-schema "$WS" --metadata-only --dry-run
python cli.py read <workspace> --table 剧本表 --episode 5
# 小说仅供编剧和资产提取按需取用
python cli.py read <workspace> --table 小说表 --chapter 1,2

python cli.py read <workspace> --table 生图工作台
python cli.py read <workspace> --table 素材库
# 全量读剧本表仅用于总览/检查，不得作为分镜生成/场景抽取的输入
python cli.py read <workspace> --table 剧本表
```

## 角色样音

从 `python cli.py voice "$WS" prepare --role "陈诚" --dry-run` 预览样句。实际生成由 [角色样音 Skill](../../drama-voice-generation/SKILL.md) 调用 Sound，`receive` 接收结果，`listen` 提供试听，`review` 记录用户选择，`publish` 预览回填，`publish --confirm` 才写入并回读，`bind` 另存分镜。全部参数见 `python cli.py voice "$WS" --help`。

## 剧本文字复核

从 `python cli.py review "$WS" --episode "$N" --json` 查当前进度。加 `--prepare` 只在本机更新待核清单，剧本阶段加 `--script-only`。详细步骤见[整集文字复核](episode-review.md)。分镜写回和生成前自动重查完整稿件。

## 写数据（✏️ 需确认）

```bash
# 同步已确认的声音档案。按音色ID新增，跳过完全一致的记录，出现冲突时停止。
python cli.py write "$WS" --table 音色库 --data "@$WS/voice_profiles.json"
python cli.py read "$WS" --table 音色库

# JSON 字符串直接写入（upsert：按 match key 更新已有/插入新增）
python cli.py write <workspace> --table 资产库 --data '[{"name":"林砚","kind":"角色","description":"..."}]'

# 从文件读取 JSON 写入
python cli.py write <workspace> --table 剧本设定 --data @settings.json
```

各表 match key：

| 表名 | match key | 说明 |
|---|---|---|
| 剧本设定 | `name` | 设定项名 |
| 剧本表 | `episode` | 集号（数字） |
| 资产库 | `name` | 角色、场景或道具名称 |
| 生图工作台 | `name` | 任务名 |
| 素材库 | `name` | 素材ID |

## 系统设置（🔍 读 / ✏️ 写）

```bash
# 🔍 只读：列出系统设置，并按「视频生成模型」换算单段上限
python cli.py config <workspace>
# 🔍 只读：机读格式（含 max_segment_seconds），技能用它定分段上限
python cli.py config <workspace> --json

# ✏️ 需确认：切换视频生成模型档位（只接受两个枚举值）
python cli.py config <workspace> --set-model seedance-2.5          # 单段最长 30 秒（默认）
python cli.py config <workspace> --set-model seedance-2.0-fast     # 单段最长 15 秒
```

改档位只影响**之后**的分段与出片：已写好的 30 秒稿换到 2.0 fast 后必须重新分段。切档位属于写入系统设置，需先列清单并确认。

## 生成素材（✏️ 需确认，花预算）

```bash
# 生成指定角色/场景/分镜/工作台任务的素材
python cli.py generate <workspace> --target 资产库:林砚
python cli.py generate <workspace> --target 资产库:写字楼大堂
python cli.py generate <workspace> --target 分镜段:ep01_p01
python cli.py generate <workspace> --target 生图工作台:任务名

# 仅在整集待生成与返工段均已确认时批量执行
python cli.py generate <workspace> --episode 1

# 仅生成配音（本项目已关闭 TTS，tts.enabled=false 时此命令为空操作）
python cli.py generate <workspace> --target 分镜段:ep01_p01 --tts-only
```

角色行如 `【张三】外貌设定：{资产库：张三}`。有发声就同一行追加 `，声音设定：{音色库：实际音色ID}` 或声线原文。`expand` 预览图片和参考音频，项目提交时按实际附件顺序展开样音指代，正文仍用 `【张三】`。每段终态后放完整视频尾缀，展开时全局风格置于尾缀前。具体格式见[导演设计第 16 节](../../drama-director-design/SKILL.md)。

出片前会按系统设置档位的单段上限校验设计稿段头时长：`seedance-2.5` ≤ 30 秒、`seedance-2.0-fast` ≤ 15 秒，超长段整批拦下并列出段号，不会静默截断，也不会自动改稿。

## 同步（🔍 pull 只读 / ✏️ push 需确认）

```bash
# 全量同步本地表数据到飞书。单集修改使用 write，勿追加 push
python cli.py push <workspace>

# 从飞书拉取到本地缓存（🔍）
python cli.py pull <workspace>
```

## 辅助（🔍 只读）

```bash
# 查看 workspace 状态、预算
python cli.py status <workspace> --episode 1
python cli.py preflight <workspace> --episode 1

# 预览提示词模板展开结果（引用解析后的最终文本 + 参考图/参考视频/参考音频清单）
python cli.py expand <workspace>
python cli.py expand <workspace> --shot ep01_p01
```

`expand` 读取当前设计稿。先回读确认写入结果，再预检并展开目标段。出片状态、任务 ID 和路径保存在本地 `generation_state.json`，不会上传。修改该段提示词后，旧版状态不再适用。

## 表结构迁移（存量飞书表）

```bash
# 🔍 只读：打印迁移计划（表改名 / 新增字段 / 受影响行数），不做任何写入
python cli.py migrate-schema <workspace> --dry-run

# ✏️ 需确认：执行存量旧表迁移（剧集表→剧本表；补当前字段；
#            旧表若仍有「小说内容」字段，旧「初版剧本」会复制到该字段后清空，状态置「待转剧本」；
#            改写本地 workspace.yaml）
# 注意：当前新表没有「小说内容」字段，新项目不要依赖这一步。
python cli.py migrate-schema <workspace>
```

幂等：已完成的步骤自动跳过。执行前须先列清单并拿到用户明确确认。

# 完整编排流程 + 节点依赖/产出/CLI 集成

> 所有写入动作（init/write/generate/push）都必须在对应确认点获得用户明确确认后执行，只读动作（read/pull/expand/status）随时可执行。详见 `checkpoint-protocol.md`。

## 阶段与交付

| 阶段 | 负责的 Skill | 输入与结果 |
|---|---|---|
| A1 初始化 | `drama-initializer` | 上传的小说或剧本 → 剧本设定与核心资产，确认后建表或绑定项目 |
| A2 角色图 | `drama-asset-generation` | 角色描述 → 9:16 四视角竖图，逐张确认费用、生成和验收 |
| B0a 改编 | `novel-to-drama` | 阅读窗口、前集结尾与设定 → 本集常规剧本及取材区间。成品剧本可直接入初版剧本 |
| B0b 资产 | `drama-asset-extraction` | 本集剧本与对应章节 → 角色、场景、道具的描述和涉及资产清单，统一资产库同名复用 |
| 按需试音 | [drama-voice-generation](../../drama-voice-generation/SKILL.md) | 角色音色档案 → Sound 单人候选 → 用户试听选定 → 音色库文件路径和来源 → 分镜实际发声段 |
| B1 导演 | `drama-director-design` | 已定稿剧本、参考图、设定与当前模型档位 → 剧本表同一集的分镜设计稿与分镜元数据 |
| B2 审核 | `ai-drama-harness` | 从已批准的设计稿派生生成段，按要求预检、出片、核对文件与返工 |

另用 `drafts/epNN/design.metadata.json` 管理切点与复核要点，不传给模型。每集正式稿件为 `drafts/epNN/script.md` 和 `drafts/epNN/design.txt`，分别对应 `script` 与 `分镜设计稿`。旧切镜头稿可读，审镜导出只在指定时提供，不作为中间依赖。

## 分镜与素材的先后关系

1. 编剧先确定取材区间，写入初版剧本时保留分镜设计稿。重做剧本后提示重新核对资产和分镜，避免把旧稿当新版出片。
2. 按集读取涉及资产并与统一资产库核对。已就绪的图直接复用，缺行回 B0b，缺图按需调用资产生图。场景要通过[空间一致性检查](../../drama-asset-extraction/references/scene-consistency.md)。可先评审带待补说明的文字稿。
3. B1 先读当前剧本和线上手改稿。由[导演](../../drama-director-design/SKILL.md)内部拆镜、分段，直接对照同集常规剧本完成四项检查。改分镜同写「分镜设计稿」和「分镜元数据」。联合交付可用同一份已确认的清单提交两份稿件，再按集回读逐字核对。仅委托设计时在此结束。
4. 出片时由 CLI 从同一份设计稿重新解析段号、秒数、全文。核对素材和时长，按段报价，确认后生成。状态在本地查看，旧结果不会改写设计稿。具体命令见 [CLI 速查](cli-commands.md)。

## 编排注意

- 下游 skill 产出文字草案 + 结构化 JSON；**展示并确认后** harness 才通过 CLI `write` 写入
- 出图/出视频通过 `generate` 触发；generate 花预算，每次都要在确认清单中列明对象与预估花费
- 用户跳过某环节 → harness 按需裁剪，不强制全流程，但跳过的写入动作同样要用户点头

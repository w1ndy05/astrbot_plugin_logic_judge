# Logic Judge 开源项目源码调研

调研日期：2026-12-02。所有仓库均下载到项目外层的 `references/`；大仓库采用 sparse checkout，但保留了被审查目录的 Git 元数据。检查范围包括 README、目录、核心源码/提示词、数据、测试、许可证、依赖、Issue API 和实际执行路径。本报告不把 README 的自述当作实现证据。

## 结论与复用策略

消息层以 OneBot v11/NapCat 公共协议为边界独立实现，综合 `forward_reader` 的容错场景与 `forward_merged_reply` 的模块化/递归思路，但不复制 AGPL 代码。逻辑层采用 LLM 输出的轻量 Logical Structure Tree 等价 JSON（主张、前提、证据、结论、反驳及关系），结合 `chaizhao` 的钢人化与定罪前反查方法；没有引入 Stanza、Transformers 或训练框架。裁判层执行匿名化、标签互换、重复运行、第二模型复核与逐字引文验证。运行时除 AstrBot 外零新增依赖。

许可证决策：MIT/Apache 项目只借鉴必要方法并保留声明；AGPL 项目不复制源码；无许可证项目不复制代码或数据。`references/` 不进入安装包。

## AstrBot 消息项目

### EraAsh/astrbot_plugin_forward_reader

- 快照：主分支；`metadata.yaml` v2.1.0，声明 AstrBot `>=3.4.0,<5`、Python >=3.8、AGPL-3.0。GitHub API 的 open count 为 2（可能包含 PR；查询时没有返回独立 open issue 条目）。
- 实现核对：核心集中于一个较大的 `main.py`。先尝试 forward segment 的内联 `content`，再调用 `get_forward_msg`；递归展开节点并设置层数、消息数、去重、分段和媒体占位；随后选择 provider 发给 LLM。配置和打包说明齐全，但测试目录缺失。
- 兼容性：调用形态包含 `event.bot.api.call_action(..., id=...)`，在不同 AstrBot/适配器版本中不稳定；当前 AstrBot v4.30.0 的 aiocqhttp 事件暴露 `event.bot.call_action`。项目声明的宽版本范围不能替代逐版本验证。
- 可借鉴：内联载荷优先、递归、限流、媒体缺失提示、长文本分段。
- 不复用：AGPL 源码、人格化分析、额外多模态依赖。本项目以干净实现同时尝试 `message_id`/`id`，不形成派生复制。

### ahuai114514/astrbot_plugin_forward_merged_reply

- 快照：主分支；MIT；`requirements.txt` 为 `astrbot>=4.24,<5`；open count 0。
- 实现核对：`main.py` 编排，`fmr_forward.py` 递归展开转发，`fmr_reply.py` 定位引用，`fmr_persona.py` 处理人格；设置 depth/nodes/chars 上限，模块边界优于前者。无自动化测试。
- 兼容性：明确要求较新的 AstrBot 4.24；适合作为当前 4.x 设计参考。
- 可借鉴：回复中发现 forward、递归保护、独立文件职责和 MIT 许可思路。
- 不适用：会继承/修改人格提示词，与本项目“禁止人格和偏好影响裁决”冲突；未复制该模块。

### TaiLaaa/astrbot_plugin_cross_session_awareness

- 快照：主分支；仓库未发现 LICENSE；open count 1（API 计数可能含 PR）。
- 实现核对：单个 `main.py` 保存跨会话消息，构造跨群/跨用户上下文并调用 `context.llm_generate`；无测试。它确实实现长期/跨会话注入，不只是 README 概念。
- 兼容性：提供了当前 provider API 的有用实例，但其存储与上下文注入路径不适合争议盲审。
- 决策：不复用代码；明确排除跨群记忆、人格和无关历史。无许可证也阻止源码复制。

## 逻辑谬误项目

### zerozhh/chaizhao

- 快照：主分支 v1.3.0；MIT；open count 0。结构为技能提示词、分主题 references、JSONL eval、校验脚本；不是训练分类器。
- 实现核对：实际提示词要求语音归属、钢人化、形式检查、定罪前误判检查、最短原文锚点、机制/证据/改写/反驳链；知识文件约 62 类。eval 同时含正负例，报告主动披露同源提示词造成的泄漏风险。
- 可借鉴：分析方法、正常论证反例、谬误谬误警告。Logic Judge 重新撰写系统提示词和 42 类知识库，并保留 notice。
- 不适用：技能面向单次文本，不含 QQ 协议、严格 JSON、身份互换或真实多模型执行；其自评结果不能当本项目准确率。

### causalNLP/logical-fallacy

- 快照：主分支；仓库根无 LICENSE；open count 1。包含 Logic/LogicClimate 等 CSV、notebook、零样本/微调代码和模型说明。
- 实现核对：代码使用 Transformers/PyTorch 等重依赖，训练和评估脚本报告 micro/macro 指标；研究目标是英文单段分类，不是多人对话裁决。测试文件更像实验入口，不是隔离的单元测试。
- 可借鉴：分层标签、Macro-F1 与 train/dev/test 隔离的方法论。
- 不复用：许可证不明的代码/数据、旧模型栈和大依赖。

### yuanyuanlei-nlp/logical_fallacy_emnlp_2024

- 快照：主分支；无 LICENSE；open count 0。包含 9 个训练/推理脚本、4 组 TSV 数据及 `construct_logical_structure_tree.py`。
- 实现核对：先用成分句法/连接词构建结构树，再供 Llama/Flan-T5/Roberta 分类；依赖 Stanza/Stanford parser/Transformers，未提供完整锁定依赖或单元测试。
- 可借鉴：结构先于分类、显式支持/反驳关系。Logic Judge 以 LLM JSON 生成等价轻量结构，不复制代码和数据。
- 不适用：英文单论证、模型训练成本高、许可证不明，且不处理消息引用/说话人。

### usc-isi-i2/logical-fallacy-identification

- 快照：主分支，仓库已归档；根无统一 LICENSE（子目录有第三方声明）；open count 0。稀疏检出 README、CBR、数据、augmentation、curriculum/direct fine-tuning 和 GPT prompt。
- 实现核对：包含 RoBERTa/CBR/增强/课程学习实验和指标脚本；依赖 sklearn、transformers、torch、sentence-transformers 等。数据与训练入口存在，但不是可直接嵌入 AstrBot 的库。
- 可借鉴：分层评估和 case-based explanation 概念。
- 不复用：无根许可证、归档状态、重依赖、英文静态数据以及非会话结构。

### tmakesense/logical-fallacy

- 快照：主分支；无 LICENSE；open count 2（API 可能含 PR）。大量目录是 causalNLP 项目的镜像，新增 `dataset-fixed/edu_all_fixed.csv`。
- 实现核对：主要价值是修订数据；核心模型代码与 causalNLP 高度重合。没有说明可覆盖全仓的授权，也没有独立软件测试。
- 决策：不复制修订数据或代码；只把“标签清洗需可审计”写入数据流程。

### kar1hsu/objectivity-review

- 快照：主分支；MIT；open count 0。包含中英技能、criteria、构建/安装脚本、分发包和分布测试。
- 实现核对：明确区分可观察主张、解释、预测、感受和价值判断；要求一致标准、相关替代解释、校准确定性、拒绝“客观度分数”；`tests/test_distribution.py` 验证构建产物完整性而非语义准确率。
- 可借鉴：不把无证据等同虚假、角色互换检查、反讽/翻译歧义、同标准不同结果仍可合理。
- 不适用：它是通用文本审查技能，不提供 OneBot、JSON schema 或模型一致性统计。

## AI 裁判与公平性

### haizelabs/Awesome-LLM-Judges

- 快照：master；无 LICENSE；open count 2（查询未得到独立 issue 条目）。实际只有一个 README 资源列表，没有可执行代码、数据或测试。
- 可借鉴：用于定位论文/基准。
- 不复用：不能把链接清单当实现，也无授权可复制内容。

### sksoumik/judging-the-judges

- 快照：主分支；MIT；open count 0；TMLR 论文配套代码。
- 实现核对：`src/judges`、9 种 `strategies`、agreement/kappa/bias 指标、375 对控制集、缓存和 bootstrap CI；覆盖 position、verbosity、style、self-preference。依赖 Python >=3.13、多个云 SDK、pandas/scipy/sklearn/statsmodels 等。
- 可借鉴：身份/位置交换必须映射回原候选、缓存原始结果、分开报告偏差维度和置信区间。
- 不适用：其候选答案 pairwise winner 任务不同于多人论证；依赖过重，未引入运行时。

### Henrymachiyu/Multi_Agent_Judge_Bias

- 快照：主分支；Apache-2.0；open count 0。
- 实现核对：`judge_critic.py`、`meta_judge.py`、多 provider client、位置/从众/CoT prompt 和运行脚本；environment 固定了庞大的 CUDA、Transformers、DeepSpeed、RewardBench 栈。部分代码存在实验性瑕疵（如 debug 分支变量命名），不是生产库。
- 可借鉴：独立 critic/meta-judge 与多模型不共享先验的思想。
- 不适用：多 agent 会显著增费且环境过重；Logic Judge 只做可选第二 provider 独立复核。

### Tajaddin/llm-judge-bench

- 快照：主分支；MIT；open count 0；Python >=3.10，核心依赖 pydantic/scipy，可选 Groq/Anthropic。
- 实现核对：有 30 对内置样本、mock pathological judges、position/length flip、agreement 与 Cohen κ，`tests/test_bias.py` 验证诊断逻辑。README 的演示数字来自 mock，不是现实模型准确率。
- 可借鉴：可复现 mock 测试、交换后 flip rate、跨 judge agreement。
- 不适用：长度填充会改变 QQ 争议原文，不作为线上公平性操作；未复制依赖和代码。

## 自动化测试数据

### google/BIG-bench/logical_fallacy_detection

- 快照：BIG-bench 已归档，根许可证 Apache-2.0；仓库 open count 106（含整个归档仓库的 issues/PR，不特指该任务）。任务文件有 2,800 个多选 query，源自 1,400 个实例的两种提示；包括 147 个非形式谬误、53 个正常非形式论证，以及形式三段论/线性推理正负例。
- 实现核对：`task.json` 使用 Valid/Invalid target score，并在 comment 元数据记录类型；README、dummy/model transcripts 和生成代码存在。它测试二分类而非细粒度中文对话标签。
- 可借鉴：正常论证比例、形式/非形式分层、双提示鲁棒性、公开英文基准。插件提供导入器从用户本地 Apache 快照生成只读 eval manifest；不把 benchmark 样本重新打进安装 ZIP。
- 不适用：不能直接当中文 QQ 线上准确率，也不能混入提示词开发数据；其 canary 明确提示避免进入训练语料。

## AstrBot 与协议兼容性结论

- 源码核对版本为 AstrBot v4.30.0：`event.get_messages()` 可读 `Forward.id`/`Reply.chain`，`context.llm_generate` 支持独立 `system_prompt` 和空 `contexts`，aiocqhttp 使用 `send_group_forward_msg`。
- 插件最低版本声明 `>=4.5.7,<5`，但完整验收基准是 v4.30.0；较老 4.x 若 adapter 不暴露 `event.bot.call_action` 会得到明确“不支持”提示。
- NapCat `get_forward_msg` 的 ID 会受协议端缓存/过期影响；嵌套 forward、机器人自身消息上报和子节点伪 `group_id` 存在已知边界。本实现以外层消息确定群范围、忽略子节点 group_id，并对缺失内容如实标注。

## 法律与发布清单

1. 安装 ZIP 仅包含本项目 MIT 源码、独立撰写知识库/提示词和自建测试；不包含 `references/`。
2. `THIRD_PARTY_NOTICES.md` 保留 MIT/Apache 项目作者、用途和许可证提示。
3. 无许可证与 AGPL 项目没有被复制进 MIT 源码；若未来决定直接移植 AGPL 代码，必须把相应派生发布路径改为兼容 AGPL 并履行完整源码义务。
4. 项目源码地址配置的默认值是占位符，正式公开发布前必须替换为真实 URL；否则 `/逻辑来源` 会明确显示占位地址。

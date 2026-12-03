# Third-party notices

Logic Judge 的运行时源码为独立实现。发布包不包含 `references/` 中的第三方仓库源码或数据集。

## 允许借鉴且已保留声明的项目

- `astrbot_plugin_forward_merged_reply`，ahuai114514，MIT：参考其“递归发现回复/转发、设置深度与长度上限”的工程方法；未逐字复制源码。
- `chaizhao`，zerozhh，MIT：参考钢人化、定罪前反查、原文锚点和“谬误不等于结论为假”的方法；本项目提示词和知识库为重新撰写。原许可证见研究快照。
- `objectivity-review`，kar1hsu，MIT：参考区分事实、推断、价值判断和一致标准的方法；未打包其技能文件。
- `judging-the-judges`，sksoumik，MIT：参考位置偏差与重复/跨模型比较的评估思路。
- `llm-judge-bench`，Tajaddin Gafarov，MIT：参考候选互换和一致性指标的测试思路。
- `Multi_Agent_Judge_Bias`，Henrymachiyu 等，Apache-2.0：仅参考多裁判独立复核的方法论。
- `BIG-bench logical_fallacy_detection`，Google 与任务作者，Apache-2.0：评估导入器读取用户本地的原始任务文件；不在插件包内重分发基准样本。

## 仅研究、未复制的项目

- `astrbot_plugin_forward_reader` 为 AGPL-3.0。本项目没有复制、链接或再分发其源码，以免给 MIT 插件引入 AGPL 传播义务；仅基于公开协议重新实现相同行为。
- `cross_session_awareness`、`causalNLP/logical-fallacy`、`logical_fallacy_emnlp_2024`、`logical-fallacy-identification`、`tmakesense/logical-fallacy`、`Awesome-LLM-Judges` 在检查时未发现覆盖仓库内容的明确许可证，故不复制其代码或数据。学术方法只作引用。

详细文件、依赖、问题与适用性见 `OPEN_SOURCE_RESEARCH.md`。引用不意味着原作者认可本项目。

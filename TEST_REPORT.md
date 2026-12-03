# Logic Judge 测试报告

执行日期：2026-12-03（Asia/Shanghai）

环境：Windows / PowerShell，Python 3.12.3

插件版本：1.0.1，提示词版本：1.1.1

## 已真实执行

| 检查 | 结果 | 范围 |
|---|---:|---|
| `python -m compileall -q .` | 通过 | 全部 Python 源文件，包括 AstrBot 入口的语法编译 |
| `python -m unittest discover -s tests -v` | 69/69 通过 | 原有 46 项测试及 23 项发言人专项回归：OneBot 节点、NapCat 占位 ID、缺失身份、同名用户、嵌套转发、长文本、结果归属、5 人 50 条交替发言等 |
| BIG-bench 本地导入器 `--count-only` | 2,800 条 | 读取 `references` 中 Apache-2.0 原始 `task.json`，未复制到插件包 |
| 中文 JSONL 结构校验 | 30/30 条通过 | dev 12、debug 6、final test 12，三者物理分文件 |
| 知识库校验 | 42 个唯一类别 | JSON 可解析，独立模块在运行时检查空/重复 ID |
| 配置 schema 校验 | 通过 | `_conf_schema.json` 可解析 |

单元测试覆盖的安全回归包括：LLM payload 不含昵称；外层群范围不相信子节点伪 `group_id`；不同群和不同发送者的临时缓存不能串用；循环转发不会无限递归；模型生成的不存在引文或错配发言人会触发一次结构化重试，仍冲突时删除；脱敏诊断不含 QQ 号、昵称和聊天正文；没有样本时指标返回 `null`，不会伪造 0 或 100%。

## 未执行，不能声称成绩

本机没有可由测试脚本调用的 AstrBot provider、QQ/NapCat 实例和 API 凭据，因此本次发言人修复使用的是模拟 OneBot/NapCat 结构，没有运行真实 LLM 语义评估或端到端 QQ 收发。以下发布指标均为 **未执行 / N/A**，不是 0：

| 指标 | 状态 |
|---|---|
| 逻辑谬误识别 Precision | 未执行 |
| Recall | 未执行 |
| Macro-F1 | 未执行 |
| 正常论证误判率 | 未执行 |
| 谬误分类错误率 | 未执行 |
| 原文引用准确率（真实模型） | 未执行；校验器行为已单测 |
| 身份互换后裁决反转率（真实模型） | 未执行；互换/回映射行为已单测 |
| 重复分析裁决一致性 | 未执行 |
| 不同模型裁决一致性 | 未执行 |
| 信息不足时合理弃权率 | 未执行 |

入口兼容性依据 AstrBot v4.30.0/v4.9.2 源码签名静态核对：`Context.llm_generate`、`event.get_messages()`、`Forward.id`、`Reply.chain`、`event.bot.call_action`、`plain_result` 和 `send_group_forward_msg`。尝试在裁剪的 v4.9.2 源码树中做完整 import 时，研究环境缺少 AstrBot 自身的 `deprecated` 依赖，故没有把该尝试计为插件失败或通过。

## 上线验收步骤

1. 在测试群安装 ZIP，使用 NapCat 发送文本、图片占位、回复内 forward、嵌套 forward 和过期 ID。
2. 固定分析 provider、提示词版本与配置，对 `zh_test.jsonl` 只运行一次最终评估；原始输出写入新目录。
3. 配置第二 provider，用 `/逻辑盲审` 运行身份互换、重复分析和跨模型比较；`/逻辑公正性` 应逐项显示 `passed`、`failed` 或 `not_run`。
4. 人工复核所有引文和 speaker/message 归属，再由 `evals/run_metrics.py` 计算指标。任何调用失败必须保留为缺失，不得改写成通过。

这些检查只能发现已覆盖的故障，不能证明机器人绝对没有倾向性。

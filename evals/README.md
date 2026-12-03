# Evaluation data policy

- `data/zh_dev.jsonl`：开发集，可用于提示词设计。
- `data/zh_debug.jsonl`：调试集，仅用于定位解析、反讽、引用等故障。
- `data/zh_test.jsonl`：最终发布评估保留集；不得根据结果逐条改提示词后仍称为同一轮最终测试。
- 英文公开基准不随插件重分发。使用 `prepare_bigbench.py <BIG-bench task.json> --count-only` 验证本地 2,800 条任务，并在隔离运行目录中评估。
- JSONL 的 `gold_labels=[]` 表示正常论证，`should_abstain=true` 表示合理结果应弃权。中文样本是工程自建小型挑战集，不代表真实 QQ 总体分布。
- LLM 预测必须写入新的时间戳运行目录；不得覆盖 gold 文件。模型、provider、提示词版本、温度（若可控）和原始输出都需记录。

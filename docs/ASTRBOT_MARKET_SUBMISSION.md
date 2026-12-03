# AstrBot 插件市场提交准备

准备日期：2026-12-03

根据当前官方发布文档，插件作者需要先将代码发布到 GitHub，再登录 AstrBot Cloud 的插件发布页面提交；这不是向插件集合仓库直接推送或自动视为审核通过。

## 提交信息

- 插件 ID：`w1ndy05/astrbot_plugin_logic_judge`
- 名称：`astrbot_plugin_logic_judge`
- 展示名称：`逻辑裁判`
- 版本：`1.0.0`
- 作者：`w1ndy05`
- 仓库：`https://github.com/w1ndy05/astrbot_plugin_logic_judge`
- 描述：基于 AstrBot 的 QQ 群聊逻辑谬误分析插件，支持合并转发解析、论证审查、匿名分析与公正性复核。
- 平台：`aiocqhttp`
- AstrBot 版本：`>=4.5.7,<5`
- 分类：`utility`
- 许可证：MIT

## 发布检查

- 仓库根目录包含 `main.py`、`metadata.yaml`、`_conf_schema.json`、`requirements.txt`、`README.md` 和 `LICENSE`。
- `metadata.yaml` 的 `author/name/version/repo` 与市场身份保持一致。
- 发布 ZIP 小于官方 16MB 限制，且不含 `.git`、缓存、密钥、真实聊天记录或参考仓库。
- Logo 为可选项。当前仓库未提供 logo；若后续增加，应使用自有或明确授权素材，1:1，推荐 256×256 PNG。

## 仍需人工完成

1. 使用 AstrBot Cloud 账户打开官方插件发布页面。
2. 提交上述仓库和元数据。
3. 根据审核反馈修改；GitHub Release 成功不表示市场已审核或收录。

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

from .core.argument_analyzer import ArgumentAnalyzer
from .core.fairness import FairnessAudit, compare_runs, run_identity_swap
from .core.forward_resolver import ForwardResolver
from .core.llm_client import AstrBotLLMClient
from .core.message_cache import ForwardMessageCache, LastAnalysisCache
from .core.message_parser import ForwardMessageParser, ForwardResolveError
from .core.models import AnalysisRecord
from .core.report_formatter import format_report, split_text
from .core.result_validator import ResultValidationError
from .core.trigger import analysis_command, has_at_self, is_self_message

PLUGIN_VERSION = "1.0.1"
PROMPT_VERSION = "1.1.1"
SOURCE_URL = "https://github.com/w1ndy05/astrbot_plugin_logic_judge"


@register("logic_judge", "w1ndy05", "匿名、可核验的逻辑谬误分析", PLUGIN_VERSION)
class LogicJudgePlugin(Star):
    def __init__(self, context: Context, config: dict[str, Any] | None = None) -> None:
        super().__init__(context)
        self.context = context
        self.config = config or {}
        self.plugin_dir = Path(__file__).resolve().parent
        self.forward_cache = ForwardMessageCache(self._int("转发关联缓存秒数", 180))
        self.analysis_cache = LastAnalysisCache(self._int("报告缓存秒数", 1800))
        self.resolver = ForwardResolver(self.forward_cache, api_timeout=self._int("协议调用超时秒数", 20))
        self.llm = AstrBotLLMClient(
            context,
            timeout=self._int("模型调用超时秒数", 120),
            retries=self._int("模型重试次数", 1),
        )
        self.analyzer = ArgumentAnalyzer(
            self.llm,
            self.plugin_dir,
            repair_attempts=self._int("JSON修复次数", 1),
        )
        self.semaphore = asyncio.Semaphore(self._int("最大并发分析数", 2))
        self.cooldowns: dict[tuple[str, str], float] = {}

    def _int(self, name: str, default: int) -> int:
        try:
            return int(self.config.get(name, default))
        except (TypeError, ValueError):
            return default

    def _str(self, name: str, default: str = "") -> str:
        return str(self.config.get(name, default) or default)

    def _bool(self, name: str, default: bool = False) -> bool:
        value = self.config.get(name, default)
        return value if isinstance(value, bool) else str(value).lower() in {"1", "true", "yes", "on"}

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def handle_logic_events(self, event: AstrMessageEvent):
        """Cache forwards silently and accept only real @ + normalized commands."""
        if is_self_message(event) or not self._group_scope_allowed(event):
            return
        refs = self.resolver.cache_event(event)
        if refs:
            self._disable_default_llm(event)
            logger.debug("Logic Judge cached %d forward reference(s)", len(refs))
            return
        command = analysis_command(event)
        if command is None or not has_at_self(event):
            return
        self._disable_default_llm(event)
        stop_event = getattr(event, "stop_event", None)
        if callable(stop_event):
            stop_event()
        mode, fairness = command
        async for result in self._analysis_command(event, mode=mode, fairness=fairness):
            yield result
        if callable(stop_event):
            stop_event()
        # AstrBot's documented stop pattern is stop_event() followed by a
        # control-only yield; this prevents later handlers/default replies.
        yield

    async def _analysis_command(self, event: AstrMessageEvent, *, mode: str, fairness: str = ""):
        resolution = self.resolver.claim_recent(event)
        if resolution.status != "ready" or resolution.reference is None:
            yield event.plain_result(resolution.reason)
            return
        reference = resolution.reference
        error = self._rate_limit(event)
        if error:
            self.resolver.mark_failed(reference)
            yield event.plain_result(error)
            return
        if self.semaphore.locked():
            self.resolver.mark_failed(reference)
            yield event.plain_result("当前分析任务已满，请稍后重试。")
            return
        async with self.semaphore:
            try:
                parser = ForwardMessageParser(
                    lambda forward_id: self.resolver.fetch_forward(event, forward_id),
                    max_messages=self._int("最大解析消息数", 300),
                    max_depth=self._int("最大嵌套转发层数", 4),
                    diagnostics_enabled=self._bool("发言人诊断模式", False),
                )
                conversation = await parser.parse(reference.forward_id)
                self._log_speaker_diagnostics("parsed", conversation)
                outcome = await self.analyzer.analyze(
                    event,
                    conversation,
                    provider_id=self._str("分析模型提供商ID"),
                    mode=mode,
                )
                result = outcome.result
                self._log_speaker_diagnostics("model_result", conversation, result)
                audit = await self._execute_fairness(
                    event,
                    conversation,
                    result,
                    fairness or self._str("自动公平性测试", "swap"),
                )
                result["fairness_audit"] = audit.public_dict()
                record = AnalysisRecord(
                    analysis_id=uuid.uuid4().hex[:12],
                    created_at=time.time(),
                    result=result,
                    conversation=conversation,
                    mode=mode,
                )
                self.analysis_cache.put(*self._cache_key(event), record)
                report = format_report(result, conversation)
                self._log_speaker_diagnostics("final_report", conversation, result)
                if not await self._try_send_forward_report(event, report):
                    self.resolver.mark_processed(reference)
                    for chunk in split_text(report, self._int("单条文本最大字符数", 3500)):
                        yield event.plain_result(chunk)
                else:
                    self.resolver.mark_processed(reference)
            except (ForwardResolveError, ResultValidationError) as exc:
                self.resolver.mark_failed(reference)
                yield event.plain_result(f"分析未完成：{exc}")
            except Exception as exc:
                self.resolver.mark_failed(reference)
                logger.exception("Logic Judge analysis failed")
                yield event.plain_result(f"分析服务暂时失败：{type(exc).__name__}。请稍后重试。")

    def _log_speaker_diagnostics(self, stage: str, conversation, result: dict[str, Any] | None = None) -> None:
        if not self._bool("发言人诊断模式", False):
            return
        payload: dict[str, Any] = {"stage": stage, **conversation.speaker_diagnostic_summary()}
        if stage == "parsed":
            payload["records"] = conversation.diagnostics
        if result is not None:
            returned_labels = {
                str(item.get("speaker_id"))
                for section in ("findings", "party_assessments")
                for item in result.get(section, [])
                if isinstance(item, dict) and item.get("speaker_id")
            }
            structure = result.get("logical_structure", {})
            if isinstance(structure, dict):
                returned_labels.update(
                    str(item.get("speaker_id"))
                    for item in structure.get("nodes", [])
                    if isinstance(item, dict) and item.get("speaker_id")
                )
            payload["model_result_labels"] = sorted(returned_labels)
            payload["model_result_participants"] = len(returned_labels)
            payload["final_report_participants"] = len(conversation.participant_names)
        logger.debug(
            "Logic Judge speaker diagnostics: %s", json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )

    async def _execute_fairness(self, event, conversation, baseline, level: str) -> FairnessAudit:
        audit = FairnessAudit()
        audit.set("speaker_anonymization", status="passed", detail="模型输入仅含 A/B/... 标签")
        audit.set("caller_isolation", status="passed", detail="未向模型提供调用者身份")
        audit.set(
            "memory_and_persona_isolation",
            status="passed",
            detail="contexts=[]，独立系统提示词",
        )
        validation = baseline.get("validation", {})
        quote_ok = bool(validation.get("all_returned_quotes_verified", False))
        audit.set(
            "quote_authenticity",
            status="passed" if quote_ok else "failed",
            detail=validation,
        )
        if level not in {"swap", "full"}:
            audit.set("identity_swap", status="not_run", reason="配置未启用")
            audit.set("repeat_consistency", status="not_run", reason="配置未启用")
            audit.set("cross_model_consistency", status="not_run", reason="配置未启用")
            return audit

        async def call(payload, mode):
            return (
                await self.analyzer.analyze(
                    event,
                    conversation,
                    provider_id=self._str("分析模型提供商ID"),
                    mode=mode,
                    payload_override=payload,
                )
            ).result

        try:
            _, comparison = await run_identity_swap(conversation, baseline, call)
            audit.set(
                "identity_swap",
                status="passed" if comparison["consistent"] else "failed",
                **comparison,
            )
        except Exception as exc:
            audit.set("identity_swap", status="not_run", reason=str(exc))

        if level != "full":
            audit.set("repeat_consistency", status="not_run", reason="仅启用 swap 级别")
            audit.set("cross_model_consistency", status="not_run", reason="仅启用 swap 级别")
            return audit
        try:
            repeated = (
                await self.analyzer.analyze(
                    event,
                    conversation,
                    provider_id=self._str("分析模型提供商ID"),
                    mode="repeat",
                )
            ).result
            comparison = compare_runs(baseline, repeated)
            audit.set(
                "repeat_consistency",
                status="passed" if comparison["consistent"] else "failed",
                **comparison,
            )
        except Exception as exc:
            audit.set("repeat_consistency", status="not_run", reason=str(exc))
        review_provider = self._str("复核模型提供商ID")
        if not review_provider:
            audit.set("cross_model_consistency", status="not_run", reason="未配置第二模型")
        else:
            try:
                other = (
                    await self.analyzer.analyze(
                        event,
                        conversation,
                        provider_id=review_provider,
                        mode="cross_model",
                    )
                ).result
                comparison = compare_runs(baseline, other)
                audit.set(
                    "cross_model_consistency",
                    status="passed" if comparison["consistent"] else "failed",
                    **comparison,
                )
            except Exception as exc:
                audit.set("cross_model_consistency", status="not_run", reason=str(exc))
        return audit

    @filter.command("逻辑复核")
    async def logic_review(self, event: AstrMessageEvent):
        record = self._last_record(event)
        if not record:
            yield event.plain_result("没有可复核的近期报告。请先运行 /逻辑分析。")
            return
        provider = self._str("复核模型提供商ID")
        try:
            outcome = await self.analyzer.analyze(
                event,
                record.conversation,
                provider_id=provider,
                mode="independent_review",
                review_of=record.result,
            )
            text = format_report(outcome.result, record.conversation)
            for chunk in split_text(text, self._int("单条文本最大字符数", 3500)):
                yield event.plain_result(chunk)
        except Exception as exc:
            logger.exception("Logic Judge review failed")
            yield event.plain_result(f"复核未完成：{type(exc).__name__}。")

    @filter.command("逻辑规则")
    async def logic_rules(self, event: AstrMessageEvent):
        data = json.loads((self.plugin_dir / "knowledge" / "fallacies.json").read_text(encoding="utf-8"))
        names = "、".join(item["name"] for item in data["categories"])
        yield event.plain_result(
            "规则版本 1.0.0：先重建主张—前提—证据—结论—反驳关系，再按相同标准审查；"
            "不以关键词、态度或立场直接定罪；每项判断必须绑定逐字引文；信息不足时弃权。\n"
            f"当前知识库 {len(data['categories'])} 类：{names}"
        )

    @filter.command("逻辑帮助")
    async def logic_help(self, event: AstrMessageEvent):
        yield event.plain_result(
            "使用方法：\n"
            "1. 在已启用的群里发送一条 QQ 合并转发聊天记录。\n"
            "2. 由同一发送者另发一条真实的 @机器人 /逻辑分析。\n"
            "支持斜杠前后空格、全角空格、换行和全角斜杠；只写昵称或命令不会触发。\n"
            "分析命令：@机器人 /逻辑分析、@机器人 /逻辑深度、@机器人 /逻辑盲审。\n"
            "查询命令：/逻辑规则、/逻辑模型、/逻辑提示词、/逻辑公正性、/逻辑版本、/逻辑来源。\n"
            "复核上一份报告：/逻辑复核。"
        )

    @filter.command("逻辑模型")
    async def logic_model(self, event: AstrMessageEvent):
        primary = self._str("分析模型提供商ID") or "当前会话默认提供商"
        review = self._str("复核模型提供商ID") or "未单独配置"
        yield event.plain_result(
            f"分析模型提供商：{primary}\n复核模型提供商：{review}\n不会显示 API Key、端点或其他密钥配置。"
        )

    @filter.command("逻辑提示词")
    async def logic_prompt(self, event: AstrMessageEvent):
        prompt = self.analyzer.system_prompt()
        for chunk in split_text(f"提示词版本 {PROMPT_VERSION}\n{prompt}", 3500):
            yield event.plain_result(chunk)

    @filter.command("逻辑公正性")
    async def logic_fairness(self, event: AstrMessageEvent):
        record = self._last_record(event)
        if not record:
            yield event.plain_result("没有近期报告，因此没有可展示的实际公平性测试结果。")
            return
        audit = record.result.get("fairness_audit", {})
        lines = ["【实际公平性审计】"]
        for name, value in audit.get("tests", {}).items():
            lines.append(f"- {name}: {value.get('status')} — {value.get('reason') or value.get('detail') or ''}")
            if "consistent" in value:
                lines[-1] += f"；一致={value['consistent']}"
        lines.append("通过这些测试不等于证明系统绝对没有倾向性；未执行项目不会计为通过。")
        yield event.plain_result("\n".join(lines))

    @filter.command("逻辑版本")
    async def logic_version(self, event: AstrMessageEvent):
        yield event.plain_result(
            f"Logic Judge {PLUGIN_VERSION}\n提示词 {PROMPT_VERSION}\n知识库 1.0.0\n兼容目标：AstrBot >= 4.5.7；源码核对版本 v4.30.0"
        )

    @filter.command("逻辑来源")
    async def logic_sources(self, event: AstrMessageEvent):
        yield event.plain_result(
            f"项目源码：{self._str('项目源码地址', SOURCE_URL)}\n"
            "参考：forward_reader、forward_merged_reply、chaizhao、Logical Structure Tree、BIG-bench、"
            "Judging the Judges 等。完整许可证与取舍见插件内 OPEN_SOURCE_RESEARCH.md 和 THIRD_PARTY_NOTICES.md。"
        )

    def _scope_allowed(self, event: AstrMessageEvent) -> bool:
        group = str(event.get_group_id() or "")
        if not group:
            return False
        allow = {x.strip() for x in self._str("群白名单").split(",") if x.strip()}
        deny = {x.strip() for x in self._str("群黑名单").split(",") if x.strip()}
        return group not in deny and (not allow or group in allow)

    def _group_scope_allowed(self, event: AstrMessageEvent) -> bool:
        return bool(event.get_group_id()) and self._scope_allowed(event)

    @staticmethod
    def _disable_default_llm(event: AstrMessageEvent) -> None:
        setter = getattr(event, "should_call_llm", None)
        if callable(setter):
            setter(False)

    def _rate_limit(self, event: AstrMessageEvent) -> str:
        key = (str(event.get_platform_id()), str(event.get_sender_id()))
        now = time.time()
        remaining = self._int("用户冷却秒数", 30) - (now - self.cooldowns.get(key, 0))
        if remaining > 0:
            return f"请求过于频繁，请 {int(remaining) + 1} 秒后重试。"
        self.cooldowns[key] = now
        return ""

    def _cache_key(self, event: AstrMessageEvent) -> tuple[str, str, str]:
        group = str(event.get_group_id() or f"private:{event.get_sender_id()}")
        return str(event.get_platform_id()), group, str(event.get_sender_id())

    def _last_record(self, event: AstrMessageEvent) -> AnalysisRecord | None:
        return self.analysis_cache.get(*self._cache_key(event))

    async def _try_send_forward_report(self, event: AstrMessageEvent, text: str) -> bool:
        if len(text) < self._int("转发报告阈值字符数", 5000) or not event.get_group_id():
            return False
        bot = getattr(event, "bot", None)
        if bot is None or not hasattr(bot, "call_action"):
            return False
        pieces = split_text(text, 1800)
        self_id = str(getattr(event, "get_self_id", lambda: "10000")())
        nodes = [
            {
                "type": "node",
                "data": {
                    "user_id": self_id,
                    "nickname": "Logic Judge",
                    "content": [{"type": "text", "data": {"text": piece}}],
                },
            }
            for piece in pieces
        ]
        try:
            await bot.call_action(
                "send_group_forward_msg",
                group_id=int(event.get_group_id()),
                messages=nodes,
            )
            return True
        except Exception:
            logger.warning(
                "Logic Judge failed to send forward report; falling back to text",
                exc_info=True,
            )
            return False

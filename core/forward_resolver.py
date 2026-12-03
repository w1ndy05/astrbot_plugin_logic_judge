from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from .message_cache import ForwardMessageCache
from .models import ForwardReference


@dataclass(slots=True)
class Resolution:
    reference: ForwardReference | None
    reason: str
    ambiguous: bool = False
    status: str = ""


def component_type(component: Any) -> str:
    value = getattr(component, "type", "")
    raw = getattr(value, "value", value)
    return str(raw).lower()


def extract_direct_forwards(event: Any) -> list[str]:
    found: list[str] = []
    for component in event.get_messages():
        if component_type(component).endswith("forward"):
            forward_id = getattr(component, "id", None)
            if forward_id:
                found.append(str(forward_id))
    return found


def extract_reply_components(event: Any) -> list[Any]:
    return [component for component in event.get_messages() if component_type(component).endswith("reply")]


class ForwardResolver:
    def __init__(self, cache: ForwardMessageCache, *, api_timeout: int = 20) -> None:
        self.cache = cache
        self.api_timeout = max(3, int(api_timeout))

    def cache_event(self, event: Any, now: float | None = None) -> list[ForwardReference]:
        current = time.time() if now is None else now
        references: list[ForwardReference] = []
        for forward_id in extract_direct_forwards(event):
            ref = self._reference(event, forward_id, current)
            self.cache.add(ref)
            references.append(ref)
        return references

    def claim_recent(self, event: Any, now: float | None = None) -> Resolution:
        lookup = self.cache.claim_latest(
            platform_id=str(event.get_platform_id()),
            group_id=self._scope_id(event),
            forwarder_id=str(event.get_sender_id()),
            now=now,
        )
        reasons = {
            "missing": "请先发送一条合并转发聊天记录，再 @我发送 /逻辑分析。",
            "expired": "聊天记录已过期，请重新转发后发起分析。",
            "processing": "这份聊天记录正在分析，请勿重复提交。",
            "processed": "这份聊天记录已经分析过，请发送新的合并转发聊天记录。",
            "ready": "ready",
        }
        return Resolution(lookup.reference, reasons[lookup.status], status=lookup.status)

    def mark_processed(self, reference: ForwardReference) -> None:
        self.cache.mark_processed(reference)

    def mark_failed(self, reference: ForwardReference) -> None:
        self.cache.mark_failed(reference)

    async def resolve(self, event: Any, now: float | None = None) -> Resolution:
        current = time.time() if now is None else now
        direct = extract_direct_forwards(event)
        if len(direct) == 1:
            return Resolution(self._reference(event, direct[0], current), "direct")
        if len(direct) > 1:
            return Resolution(None, "同一条消息中包含多条合并转发。", ambiguous=True)

        quoted_ids: list[str] = []
        for reply in extract_reply_components(event):
            chain = getattr(reply, "chain", None) or []
            for component in chain:
                if component_type(component).endswith("forward") and getattr(component, "id", None):
                    quoted_ids.append(str(component.id))
            if not quoted_ids and getattr(reply, "id", None):
                quoted_ids.extend(await self._forward_ids_from_message(event, str(reply.id)))
        quoted_ids = list(dict.fromkeys(quoted_ids))
        if len(quoted_ids) == 1:
            return Resolution(self._reference(event, quoted_ids[0], current), "reply")
        if len(quoted_ids) > 1:
            return Resolution(None, "被引用消息中包含多条合并转发。", ambiguous=True)

        candidates = self.cache.candidates(
            platform_id=str(event.get_platform_id()),
            group_id=self._scope_id(event),
            forwarder_id=str(event.get_sender_id()),
            now=current,
        )
        if len(candidates) == 1:
            return Resolution(candidates[0], "recent_by_sender")
        if len(candidates) > 1:
            return Resolution(
                None,
                "近期找到多条由你发送的合并转发，请引用要分析的那一条。",
                ambiguous=True,
            )
        return Resolution(None, "未找到可关联的合并转发消息。")

    async def fetch_forward(self, event: Any, forward_id: str) -> Any:
        bot = getattr(event, "bot", None)
        if bot is None or not hasattr(bot, "call_action"):
            raise NotImplementedError("event.bot.call_action 不可用")
        try:
            return await asyncio.wait_for(
                bot.call_action("get_forward_msg", message_id=forward_id),
                timeout=self.api_timeout,
            )
        except Exception as first_error:
            # OneBot implementations disagree on whether this parameter is
            # named ``message_id`` or ``id``. NapCat accepts the former while
            # several adapters/plugins use the latter.
            try:
                return await asyncio.wait_for(
                    bot.call_action("get_forward_msg", id=forward_id),
                    timeout=self.api_timeout,
                )
            except Exception:
                raise first_error from None

    async def _forward_ids_from_message(self, event: Any, message_id: str) -> list[str]:
        bot = getattr(event, "bot", None)
        if bot is None or not hasattr(bot, "call_action"):
            return []
        try:
            payload = await asyncio.wait_for(
                bot.call_action("get_msg", message_id=int(message_id)),
                timeout=self.api_timeout,
            )
        except (Exception, ValueError):
            return []
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            payload = payload["data"]
        segments = payload.get("message", []) if isinstance(payload, dict) else []
        result: list[str] = []
        for segment in segments if isinstance(segments, list) else []:
            if not isinstance(segment, dict) or segment.get("type") != "forward":
                continue
            data = segment.get("data") if isinstance(segment.get("data"), dict) else {}
            if data.get("id"):
                result.append(str(data["id"]))
        return result

    def _reference(self, event: Any, forward_id: str, now: float) -> ForwardReference:
        message_obj = getattr(event, "message_obj", None)
        return ForwardReference(
            platform_id=str(event.get_platform_id()),
            group_id=self._scope_id(event),
            forwarder_id=str(event.get_sender_id()),
            message_id=str(getattr(message_obj, "message_id", "")),
            forward_id=str(forward_id),
            received_at=now,
        )

    @staticmethod
    def _scope_id(event: Any) -> str:
        group_id = str(event.get_group_id() or "")
        return group_id or f"private:{event.get_sender_id()}"

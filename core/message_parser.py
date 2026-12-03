from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from .models import AnalysisMessage, ParsedConversation


class ForwardResolveError(RuntimeError):
    pass


class ForwardUnsupportedError(ForwardResolveError):
    pass


class ForwardExpiredError(ForwardResolveError):
    pass


class ParseLimitError(ForwardResolveError):
    pass


ForwardFetcher = Callable[[str], Awaitable[Any]]


class ForwardMessageParser:
    """Normalize OneBot v11/NapCat merged-forward payloads.

    The parser deliberately ignores child ``group_id`` fields: NapCat may use
    placeholder values in protocol fallback paths. Group isolation is enforced
    by the caller when it associates the outer forward message.
    """

    def __init__(
        self,
        fetch_forward: ForwardFetcher,
        *,
        max_messages: int = 300,
        max_depth: int = 4,
    ) -> None:
        self.fetch_forward = fetch_forward
        self.max_messages = max(1, int(max_messages))
        self.max_depth = max(0, int(max_depth))
        self._messages: list[AnalysisMessage] = []
        self._warnings: list[str] = []
        self._speaker_labels: dict[str, str] = {}
        self._participant_names: dict[str, str] = {}
        self._source_to_analysis: dict[str, str] = {}
        self._active_forward_ids: set[str] = set()

    async def parse(self, forward_id: str) -> ParsedConversation:
        self._reset()
        await self._parse_forward_id(str(forward_id), depth=0)
        self._link_replies()
        if not self._messages:
            raise ForwardExpiredError("合并转发消息没有可解析的子消息，可能已失效。")
        return ParsedConversation(
            messages=self._messages,
            participant_names=self._participant_names,
            warnings=self._warnings,
        )

    async def parse_payload(self, payload: Any) -> ParsedConversation:
        self._reset()
        await self._parse_payload(payload, depth=0)
        self._link_replies()
        if not self._messages:
            raise ForwardExpiredError("合并转发消息没有可解析的子消息。")
        return ParsedConversation(
            messages=self._messages,
            participant_names=self._participant_names,
            warnings=self._warnings,
        )

    def _reset(self) -> None:
        self._messages = []
        self._warnings = []
        self._speaker_labels = {}
        self._participant_names = {}
        self._source_to_analysis = {}
        self._active_forward_ids = set()

    async def _parse_forward_id(self, forward_id: str, depth: int) -> None:
        if depth > self.max_depth:
            raise ParseLimitError(f"嵌套合并转发超过上限 {self.max_depth} 层。")
        if forward_id in self._active_forward_ids:
            self._warnings.append(f"检测到循环嵌套转发，已跳过转发 ID {forward_id}。")
            return
        self._active_forward_ids.add(forward_id)
        try:
            payload = await self.fetch_forward(forward_id)
        except TimeoutError as exc:
            raise ForwardResolveError("读取合并转发消息超时。") from exc
        except NotImplementedError as exc:
            raise ForwardUnsupportedError("当前平台不支持读取合并转发消息。") from exc
        except Exception as exc:
            text = str(exc).lower()
            if any(word in text for word in ("not found", "expired", "失效", "不存在")):
                raise ForwardExpiredError("合并转发消息已失效或协议端缓存中不存在。") from exc
            raise ForwardResolveError(f"读取合并转发消息失败：{exc}") from exc
        try:
            await self._parse_payload(payload, depth)
        finally:
            # Keep the ID active while recursively parsing its children so a
            # malformed A -> B -> A chain cannot recurse forever.
            self._active_forward_ids.discard(forward_id)

    async def _parse_payload(self, payload: Any, depth: int) -> None:
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            payload = payload["data"]
        nodes: Any = payload
        if isinstance(payload, dict):
            nodes = (
                payload.get("messages")
                or payload.get("message")
                or payload.get("content")
                or payload.get("nodes")
                or []
            )
        if not isinstance(nodes, list):
            raise ForwardResolveError("协议端返回的合并转发数据格式无法识别。")

        for node in nodes:
            if len(self._messages) >= self.max_messages:
                raise ParseLimitError(f"聊天记录超过最大解析数量 {self.max_messages} 条。")
            if not isinstance(node, dict):
                continue
            if node.get("type") == "node":
                data = node.get("data") or {}
                await self._parse_node(data, depth)
            elif "message" in node or "sender" in node or "user_id" in node:
                await self._parse_node(node, depth)
            elif node.get("type") == "forward":
                await self._parse_nested_forward(node.get("data") or {}, depth + 1)

    async def _parse_node(self, node: dict[str, Any], depth: int) -> None:
        sender = node.get("sender") if isinstance(node.get("sender"), dict) else {}
        user_id = str(
            sender.get("user_id")
            or node.get("user_id")
            or node.get("uin")
            or node.get("sender_id")
            or f"unknown:{len(self._speaker_labels) + 1}"
        )
        nickname = str(
            sender.get("card") or sender.get("nickname") or node.get("nickname") or node.get("name") or "未知发言人"
        )
        label = self._label_for(user_id, nickname)
        segments = node.get("message")
        if not isinstance(segments, list):
            segments = node.get("content")
        if isinstance(segments, dict):
            segments = [segments]
        if not isinstance(segments, list):
            raw = node.get("raw_message")
            segments = [{"type": "text", "data": {"text": str(raw)}}] if raw else []

        text_parts: list[str] = []
        message_types: set[str] = set()
        missing = False
        reply_source_id = ""
        nested: list[dict[str, Any]] = []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            seg_type = str(segment.get("type", "unknown")).lower()
            data = segment.get("data") if isinstance(segment.get("data"), dict) else {}
            message_types.add(seg_type)
            if seg_type == "text":
                text_parts.append(str(data.get("text", "")))
            elif seg_type == "reply":
                reply_source_id = str(data.get("id", ""))
            elif seg_type == "at":
                text_parts.append("@某位群成员")
            elif seg_type == "image":
                summary = str(data.get("summary") or "图片内容未解析")
                text_parts.append(f"[图片：{summary}]")
                missing = True
            elif seg_type in {"record", "voice"}:
                text_parts.append("[语音：内容未解析]")
                missing = True
            elif seg_type == "video":
                text_parts.append("[视频：内容未解析]")
                missing = True
            elif seg_type == "file":
                name = str(data.get("name") or data.get("file") or "未知文件")
                text_parts.append(f"[文件：{name}，内容未解析]")
                missing = True
            elif seg_type in {"face", "mface", "emoji"}:
                text_parts.append("[表情]")
            elif seg_type == "forward":
                nested.append(data)
                text_parts.append("[嵌套合并转发，内容见后续编号]")
            elif seg_type == "json":
                text_parts.append("[JSON 卡片：内容未解析]")
                missing = True
            else:
                text_parts.append(f"[{seg_type or '未知消息类型'}：内容未解析]")
                missing = True

        source_message_id = str(node.get("message_id") or node.get("id") or node.get("message_seq") or "")
        analysis_id = f"M{len(self._messages) + 1:03d}"
        message = AnalysisMessage(
            analysis_id=analysis_id,
            speaker_key=user_id,
            speaker_label=label,
            nickname=nickname,
            timestamp=self._optional_int(node.get("time")),
            text="".join(text_parts).strip() or "[空消息]",
            message_type=self._summarize_types(message_types),
            source_message_id=source_message_id,
            reply_to_source_id=reply_source_id,
            forward_depth=depth,
            content_missing=missing,
            raw_segments=segments,
        )
        self._messages.append(message)
        if source_message_id:
            self._source_to_analysis[source_message_id] = analysis_id
        for data in nested:
            await self._parse_nested_forward(data, depth + 1)

    async def _parse_nested_forward(self, data: dict[str, Any], depth: int) -> None:
        if depth > self.max_depth:
            self._warnings.append(f"嵌套合并转发超过上限 {self.max_depth} 层，深层内容已跳过。")
            return
        content = data.get("content")
        if isinstance(content, list) and content:
            await self._parse_payload({"messages": content}, depth)
            return
        forward_id = data.get("id") or data.get("message_id")
        if forward_id:
            try:
                await self._parse_forward_id(str(forward_id), depth)
            except ForwardResolveError as exc:
                self._warnings.append(f"嵌套转发读取失败：{exc}")
            return
        self._warnings.append("发现无法定位 ID 的嵌套转发，内容缺失。")

    def _label_for(self, speaker_key: str, nickname: str) -> str:
        if speaker_key not in self._speaker_labels:
            index = len(self._speaker_labels)
            label = self._alpha_label(index)
            self._speaker_labels[speaker_key] = label
            self._participant_names[label] = nickname
        return self._speaker_labels[speaker_key]

    @staticmethod
    def _alpha_label(index: int) -> str:
        value = index
        chars: list[str] = []
        while True:
            chars.append(chr(ord("A") + value % 26))
            value = value // 26 - 1
            if value < 0:
                return "".join(reversed(chars))

    def _link_replies(self) -> None:
        for message in self._messages:
            if message.reply_to_source_id:
                message.reply_to_analysis_id = self._source_to_analysis.get(message.reply_to_source_id, "")

    @staticmethod
    def _summarize_types(types: Iterable[str]) -> str:
        filtered = sorted(item for item in types if item and item != "reply")
        return "+".join(filtered) if filtered else "unknown"

    @staticmethod
    def _optional_int(value: Any) -> int | None:
        try:
            return int(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            return None

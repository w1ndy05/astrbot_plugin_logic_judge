"""Offline contract tests; these do not claim live NeroNet interoperability."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_logic_judge.core.forward_resolver import ForwardResolver
from astrbot_plugin_logic_judge.core.message_cache import ForwardMessageCache
from astrbot_plugin_logic_judge.core.message_parser import ForwardMessageParser


class OneBotBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_standard_response_through_resolver_and_parser(self):
        payload = {
            "status": "ok",
            "retcode": 0,
            "data": {
                "messages": [
                    {
                        "sender": {"user_id": 123, "nickname": "测试昵称"},
                        "content": [{"type": "text", "data": {"text": "这是一条论证。"}}],
                    }
                ]
            },
        }
        bot = SimpleNamespace(call_action=AsyncMock(return_value=payload))
        event = SimpleNamespace(bot=bot)
        resolver = ForwardResolver(ForwardMessageCache(180))
        parsed = await ForwardMessageParser(lambda fid: resolver.fetch_forward(event, fid)).parse("forward-resource-id")
        bot.call_action.assert_awaited_once_with("get_forward_msg", message_id="forward-resource-id")
        self.assertEqual(parsed.messages[0].text, "这是一条论证。")
        self.assertEqual(parsed.messages[0].speaker_label, "A")

    async def test_id_parameter_fallback(self):
        bot = SimpleNamespace(
            call_action=AsyncMock(side_effect=[RuntimeError("unsupported parameter"), {"messages": []}])
        )
        resolver = ForwardResolver(ForwardMessageCache(180))
        result = await resolver.fetch_forward(SimpleNamespace(bot=bot), "resource")
        self.assertEqual(result, {"messages": []})
        self.assertEqual(bot.call_action.await_args_list[1].kwargs, {"id": "resource"})

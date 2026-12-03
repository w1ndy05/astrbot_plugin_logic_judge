from __future__ import annotations

import asyncio
import importlib
import logging
import sys
import types
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN.parent))


class _Filter:
    class EventMessageType:
        ALL = "all"

    @staticmethod
    def _decorator(*_args, **_kwargs):
        return lambda function: function

    command = _decorator
    regex = _decorator
    event_message_type = _decorator


class EntrypointTests(unittest.TestCase):
    def test_imports_with_public_astrbot_surface(self):
        astrbot = types.ModuleType("astrbot")
        api = types.ModuleType("astrbot.api")
        event = types.ModuleType("astrbot.api.event")
        star = types.ModuleType("astrbot.api.star")
        api.logger = logging.getLogger("test")
        event.AstrMessageEvent = type("AstrMessageEvent", (), {})
        event.filter = _Filter

        class Star:
            def __init__(self, context, config=None):
                self.context = context

        star.Context = type("Context", (), {})
        star.Star = Star
        star.register = lambda *_args, **_kwargs: lambda cls: cls
        saved = {
            name: sys.modules.get(name)
            for name in (
                "astrbot",
                "astrbot.api",
                "astrbot.api.event",
                "astrbot.api.star",
            )
        }
        sys.modules.update(
            {
                "astrbot": astrbot,
                "astrbot.api": api,
                "astrbot.api.event": event,
                "astrbot.api.star": star,
            }
        )
        try:
            module = importlib.import_module("astrbot_plugin_logic_judge.main")
            self.assertTrue(issubclass(module.LogicJudgePlugin, Star))
            self.assertEqual(module.PLUGIN_VERSION, "1.0.1")

            class Context:
                llm_calls = 0

                async def llm_generate(self, **_kwargs):
                    self.llm_calls += 1
                    raise AssertionError("forward-only event must not call the model")

            class Component:
                def __init__(self, kind, **values):
                    self.type = kind
                    for key, value in values.items():
                        setattr(self, key, value)

            class Event:
                def __init__(self, components):
                    self.components = components
                    self.message_obj = type("Message", (), {"message_id": "outer-1"})()
                    self.default_llm = True
                    self.stopped = False

                def get_messages(self):
                    return self.components

                def get_platform_id(self):
                    return "aiocqhttp"

                def get_group_id(self):
                    return "group-1"

                def get_sender_id(self):
                    return "user-1"

                def get_self_id(self):
                    return "bot-1"

                def get_message_str(self):
                    return ""

                def should_call_llm(self, value):
                    self.default_llm = value

                def stop_event(self):
                    self.stopped = True

                def plain_result(self, text):
                    return text

            context = Context()
            plugin = module.LogicJudgePlugin(context, {"转发关联缓存秒数": 180})

            async def exercise():
                forward = Event([Component("Forward", id="forward-1")])
                cached_output = [item async for item in plugin.handle_logic_events(forward)]
                self.assertEqual(cached_output, [])
                self.assertFalse(forward.default_llm)
                self.assertEqual(context.llm_calls, 0)

                calls = []

                async def fake_analysis(event, *, mode, fairness=""):
                    calls.append((mode, fairness))
                    yield event.plain_result("once")

                plugin._analysis_command = fake_analysis
                command = Event(
                    [
                        Component("At", qq="bot-1"),
                        Component("Plain", text=" ／ 逻辑\n分析 "),
                    ]
                )
                output = [item async for item in plugin.handle_logic_events(command)]
                self.assertEqual(output, ["once", None])
                self.assertEqual(calls, [("standard", "")])
                self.assertTrue(command.stopped)
                self.assertFalse(command.default_llm)

            asyncio.run(exercise())
        finally:
            sys.modules.pop("astrbot_plugin_logic_judge.main", None)
            for name, value in saved.items():
                if value is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = value


if __name__ == "__main__":
    unittest.main()

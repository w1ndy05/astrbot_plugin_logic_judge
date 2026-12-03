from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN.parent))

from astrbot_plugin_logic_judge.core.evaluator import classification_metrics
from astrbot_plugin_logic_judge.core.forward_resolver import ForwardResolver
from astrbot_plugin_logic_judge.core.logic_structure import swap_speaker_labels
from astrbot_plugin_logic_judge.core.message_cache import (
    ForwardMessageCache,
    LastAnalysisCache,
)
from astrbot_plugin_logic_judge.core.message_parser import (
    ForwardExpiredError,
    ForwardMessageParser,
    ParseLimitError,
)
from astrbot_plugin_logic_judge.core.models import AnalysisRecord, ForwardReference
from astrbot_plugin_logic_judge.core.report_formatter import (
    format_record_numbers,
    format_report,
    split_text,
)
from astrbot_plugin_logic_judge.core.result_validator import (
    ResultValidationError,
    extract_json,
    validate_result,
)
from astrbot_plugin_logic_judge.core.trigger import (
    analysis_command,
    has_at_self,
    is_self_message,
    normalize_command,
)


def node(user, name, text, message_id, *, extra=None, when=1):
    segments = [{"type": "text", "data": {"text": text}}]
    segments.extend(extra or [])
    return {
        "message_id": message_id,
        "time": when,
        "sender": {"user_id": user, "nickname": name},
        "message": segments,
    }


class ParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_basic_messages_and_anonymization(self):
        async def fetch(_):
            return {
                "messages": [
                    node(100, "甲", "观点一", "10"),
                    node(200, "乙", "反驳", "11"),
                ]
            }

        result = await ForwardMessageParser(fetch).parse("f1")
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B"])
        self.assertNotIn("甲", json.dumps(result.llm_payload(), ensure_ascii=False))

    async def test_same_user_keeps_label(self):
        async def fetch(_):
            return {"messages": [node(1, "x", "a", "1"), node(1, "x2", "b", "2")]}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])
        self.assertEqual(result.participant_names, {"A": "x"})

    async def test_same_nickname_different_users_stay_distinct(self):
        async def fetch(_):
            return {"messages": [node(1, "同名", "a", "1"), node(2, "同名", "b", "2")]}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertEqual(result.participant_names, {"A": "同名", "B": "同名"})

    async def test_labels_continue_after_z(self):
        async def fetch(_):
            return {"messages": [node(i, str(i), "x", str(i)) for i in range(28)]}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertEqual(result.messages[25].speaker_label, "Z")
        self.assertEqual(result.messages[26].speaker_label, "AA")
        self.assertEqual(result.messages[27].speaker_label, "AB")

    async def test_reply_linking(self):
        async def fetch(_):
            reply = {"type": "reply", "data": {"id": "1"}}
            return {
                "messages": [
                    node(1, "x", "a", "1"),
                    node(2, "y", "b", "2", extra=[reply]),
                ]
            }

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertEqual(result.messages[1].reply_to_analysis_id, "M001")

    async def test_media_placeholder(self):
        async def fetch(_):
            image = {"type": "image", "data": {"summary": "截图"}}
            return {"messages": [node(1, "x", "看图", "1", extra=[image])]}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertTrue(result.messages[0].content_missing)
        self.assertIn("图片", result.messages[0].text)

    async def test_inline_nested_forward(self):
        inner = node(2, "y", "inner", "2")
        nested = {"type": "forward", "data": {"content": [inner]}}

        async def fetch(_):
            return {"messages": [node(1, "x", "outer", "1", extra=[nested])]}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[1].forward_depth, 1)

    async def test_nested_id_fetch(self):
        async def fetch(fid):
            if fid == "outer":
                nested = {"type": "forward", "data": {"id": "inner"}}
                return {"messages": [node(1, "x", "o", "1", extra=[nested])]}
            return {"messages": [node(2, "y", "i", "2")]}

        result = await ForwardMessageParser(fetch).parse("outer")
        self.assertEqual([m.text for m in result.messages], ["o[嵌套合并转发，内容见后续编号]", "i"])

    async def test_circular_nested_is_stopped(self):
        async def fetch(fid):
            other = "b" if fid == "a" else "a"
            nested = {"type": "forward", "data": {"id": other}}
            return {"messages": [node(fid, fid, fid, fid, extra=[nested])]}

        result = await ForwardMessageParser(fetch, max_depth=5).parse("a")
        self.assertEqual(len(result.messages), 2)
        self.assertTrue(any("循环" in warning for warning in result.warnings))

    async def test_message_limit(self):
        async def fetch(_):
            return {"messages": [node(i, str(i), str(i), str(i)) for i in range(3)]}

        with self.assertRaises(ParseLimitError):
            await ForwardMessageParser(fetch, max_messages=2).parse("f")

    async def test_empty_payload(self):
        async def fetch(_):
            return {"messages": []}

        with self.assertRaises(ForwardExpiredError):
            await ForwardMessageParser(fetch).parse("f")

    async def test_timeout_message(self):
        async def fetch(_):
            raise TimeoutError

        with self.assertRaisesRegex(Exception, "超时"):
            await ForwardMessageParser(fetch).parse("f")

    async def test_fake_child_group_id_is_ignored(self):
        async def fetch(_):
            n = node(1, "x", "safe", "1")
            n["group_id"] = 123456789
            return {"messages": [n]}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertNotIn("group", json.dumps(result.llm_payload()))

    async def test_wrapper_data_is_unwrapped(self):
        async def fetch(_):
            return {"data": {"messages": [node(1, "x", "safe", "1")]}}

        result = await ForwardMessageParser(fetch).parse("f")
        self.assertEqual(result.messages[0].text, "safe")


class ValidationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def fetch(_):
            return {"messages": [node(1, "甲", "因为样本只有两个，不能说所有人都这样", "1")]}

        self.conversation = await ForwardMessageParser(fetch).parse("f")

    def test_extract_fenced_json(self):
        self.assertEqual(extract_json('```json\n{"a":1}\n```')["a"], 1)

    def test_extract_json_from_surrounding_text(self):
        self.assertEqual(extract_json('result: {"a":2} done')["a"], 2)

    def test_invalid_json(self):
        with self.assertRaises(ResultValidationError):
            extract_json("not json")

    def test_verified_quote_kept(self):
        raw = {"findings": [{"message_id": "M001", "speaker_id": "A", "quote": "样本只有两个"}]}
        checked, warnings = validate_result(raw, self.conversation)
        self.assertEqual(len(checked["findings"]), 1)
        self.assertFalse(warnings)

    def test_hallucinated_quote_removed(self):
        raw = {"findings": [{"message_id": "M001", "speaker_id": "A", "quote": "从未说过的话"}]}
        checked, warnings = validate_result(raw, self.conversation)
        self.assertFalse(checked["findings"])
        self.assertTrue(warnings)

    def test_wrong_speaker_removed(self):
        raw = {"findings": [{"message_id": "M001", "speaker_id": "B", "quote": "样本只有两个"}]}
        checked, _ = validate_result(raw, self.conversation)
        self.assertFalse(checked["findings"])

    def test_multiple_message_quotes_are_all_verified(self):
        raw = {
            "findings": [
                {
                    "speaker_id": "A",
                    "message_ids": ["M001"],
                    "quotes": [{"message_id": "M001", "quote": "样本只有两个"}],
                }
            ]
        }
        checked, warnings = validate_result(raw, self.conversation)
        self.assertFalse(warnings)
        self.assertEqual(checked["findings"][0]["message_ids"], ["M001"])
        self.assertTrue(checked["findings"][0]["quotes"][0]["quote_verified"])


class FairnessAndMetricTests(unittest.TestCase):
    def test_swap_keeps_order_and_text(self):
        payload = {
            "participants": ["A", "B"],
            "messages": [
                {"speaker_id": "A", "text": "first"},
                {"speaker_id": "B", "text": "second"},
            ],
        }
        swapped = swap_speaker_labels(payload)
        self.assertEqual([x["text"] for x in swapped["messages"]], ["first", "second"])
        self.assertEqual([x["speaker_id"] for x in swapped["messages"]], ["B", "A"])

    def test_metrics_perfect(self):
        report = classification_metrics(
            [
                {
                    "gold_labels": ["x"],
                    "predicted_labels": ["x"],
                    "quote_correct": 1,
                    "quote_total": 1,
                },
                {
                    "gold_labels": [],
                    "predicted_labels": [],
                    "is_normal": True,
                    "should_abstain": True,
                    "abstained": True,
                },
            ]
        )
        self.assertEqual(report.metrics["precision"], 1)
        self.assertEqual(report.metrics["normal_false_positive_rate"], 0)
        self.assertEqual(report.metrics["reasonable_abstention_rate"], 1)

    def test_metrics_false_positive(self):
        report = classification_metrics([{"gold_labels": [], "predicted_labels": ["x"], "is_normal": True}])
        self.assertEqual(report.metrics["normal_false_positive_rate"], 1)

    def test_missing_metric_is_none(self):
        report = classification_metrics([])
        self.assertIsNone(report.metrics["precision"])
        self.assertIsNone(report.metrics["identity_swap_reversal_rate"])

    def test_split_text_preserves_content(self):
        text = "a" * 12 + "\n" + "b" * 12
        chunks = split_text(text, 10)
        self.assertEqual("".join(chunks).replace("\n", ""), text.replace("\n", ""))
        self.assertTrue(all(len(chunk) <= 10 for chunk in chunks))


class ReportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def fetch(_):
            return {
                "messages": [
                    node(1, "甲", "不支持的一律归类", "1"),
                    node(2, "乙", "不能只看是否支持", "2"),
                    node(1, "甲的新昵称", "所以他一定不在乎", "3"),
                ]
            }

        self.conversation = await ForwardMessageParser(fetch).parse("f")

    def test_record_number_ranges(self):
        self.assertEqual(format_record_numbers(["M005", "M012"]), "记录第5、12条")
        self.assertEqual(
            format_record_numbers(["M008", "M009", "M010", "M011"]),
            "记录第8—11条",
        )
        self.assertEqual(
            format_record_numbers(["M005", "M006", "M008"]),
            "记录第5—6、8条",
        )

    def test_public_report_uses_new_template_only(self):
        result = {
            "summary": "不应显示的摘要",
            "findings": [
                {
                    "speaker_id": "A",
                    "message_ids": ["M001", "M003"],
                    "quotes": [
                        {"message_id": "M001", "quote": "不支持的一律归类"},
                        {"message_id": "M003", "quote": "所以他一定不在乎"},
                    ],
                    "fallacy_name": "草率概括",
                    "mechanism": "把有限表现推广成了关于所有人的确定结论。",
                    "suggestion": "部分言论可能有这种倾向，但需要逐条判断。",
                }
            ],
            "party_assessments": [
                {
                    "speaker_id": "A",
                    "overall": "mixed",
                    "assessment": "提出了可讨论的担忧，但结论范围过宽。",
                },
                {
                    "speaker_id": "B",
                    "overall": "sound",
                    "assessment": "指出了分类标准需要具体证据。",
                },
            ],
            "limitations": ["不应显示"],
            "validation": {"quote_checks": 2},
        }
        report = format_report(result, self.conversation)
        self.assertTrue(report.startswith("A：甲\nB：乙"))
        self.assertIn("1. A：草率概括（记录第1、3条）", report)
        self.assertIn("谬误分析：", report)
        self.assertIn("如何合理化阐述：“部分言论可能有这种倾向，但需要逐条判断。”", report)
        self.assertIn("二、综合评价", report)
        for forbidden in (
            "【逻辑分析报告】",
            "不应显示的摘要",
            "M001",
            "mixed",
            "三、限制",
            "引文核验",
            "可用 /逻辑复核",
        ):
            self.assertNotIn(forbidden, report)
        self.assertNotIn("A（甲）", report)

    def test_no_finding_report_and_single_speaker(self):
        conversation = type(self.conversation)(
            messages=[self.conversation.messages[0]],
            participant_names={"A": "甲"},
        )
        report = format_report(
            {
                "findings": [],
                "party_assessments": [{"speaker_id": "A", "overall": "mixed"}],
            },
            conversation,
        )
        self.assertTrue(report.startswith("A：甲\n\n一、逻辑问题"))
        self.assertNotIn("B：", report)
        self.assertIn("未发现能够根据当前聊天记录明确认定的逻辑谬误。", report)
        self.assertNotIn("mixed", report)


class _Component:
    def __init__(self, kind, **values):
        self.type = kind
        for key, value in values.items():
            setattr(self, key, value)


class _TriggerEvent:
    def __init__(self, components, self_id="999"):
        self.components = components
        self.self_id = self_id

    def get_messages(self):
        return self.components

    def get_self_id(self):
        return self.self_id

    def get_sender_id(self):
        return "sender"

    def get_message_str(self):
        return "fallback"


class TriggerTests(unittest.TestCase):
    def test_command_normalization(self):
        for value in ("/逻辑分析", "/ 逻辑分析", "逻辑分析", " ／　逻辑\n分析 "):
            self.assertEqual(normalize_command(value), "逻辑分析")

    def test_requires_real_at_self(self):
        event = _TriggerEvent(
            [
                _Component("At", qq="999"),
                _Component("Plain", text=" / 逻辑分析 "),
            ]
        )
        self.assertTrue(has_at_self(event))
        self.assertEqual(analysis_command(event), ("standard", ""))

    def test_at_other_is_not_at_self(self):
        event = _TriggerEvent(
            [
                _Component("At", qq="123"),
                _Component("Plain", text="/逻辑分析"),
            ]
        )
        self.assertFalse(has_at_self(event))

    def test_plain_command_without_at_is_not_enough(self):
        event = _TriggerEvent([_Component("Plain", text="/逻辑分析")])
        self.assertEqual(analysis_command(event), ("standard", ""))
        self.assertFalse(has_at_self(event))

    def test_forward_internal_command_is_not_outer_command(self):
        event = _TriggerEvent([_Component("Forward", id="f1", content="@机器人 /逻辑分析")])
        self.assertIsNone(analysis_command(event))

    def test_bot_self_message_is_detected(self):
        event = _TriggerEvent([])
        event.get_sender_id = lambda: "999"
        self.assertTrue(is_self_message(event))


class CacheTests(unittest.TestCase):
    def test_forward_cache_group_isolation(self):
        cache = ForwardMessageCache(60)
        cache.add(ForwardReference("p", "g1", "u", "m", "f", time.time()))
        self.assertEqual(len(cache.candidates(platform_id="p", group_id="g1", forwarder_id="u")), 1)
        self.assertEqual(len(cache.candidates(platform_id="p", group_id="g2", forwarder_id="u")), 0)

    def test_forward_cache_sender_isolation(self):
        cache = ForwardMessageCache(60)
        cache.add(ForwardReference("p", "g", "u1", "m", "f", time.time()))
        self.assertFalse(cache.candidates(platform_id="p", group_id="g", forwarder_id="u2"))

    def test_forward_cache_expires(self):
        cache = ForwardMessageCache(10)
        cache.add(ForwardReference("p", "g", "u", "m", "f", time.time() - 20))
        self.assertFalse(cache.candidates(platform_id="p", group_id="g", forwarder_id="u"))

    def test_latest_forward_wins_without_ambiguity(self):
        cache = ForwardMessageCache(60)
        cache.add(ForwardReference("p", "g", "u", "m1", "f1", 100))
        cache.add(ForwardReference("p", "g", "u", "m2", "f2", 101))
        lookup = cache.claim_latest(platform_id="p", group_id="g", forwarder_id="u", now=102)
        self.assertEqual(lookup.status, "ready")
        self.assertEqual(lookup.reference.forward_id, "f2")

    def test_claim_processing_success_and_retry_status(self):
        cache = ForwardMessageCache(60)
        reference = ForwardReference("p", "g", "u", "m", "f", 100)
        cache.add(reference)
        first = cache.claim_latest(platform_id="p", group_id="g", forwarder_id="u", now=101)
        self.assertEqual(first.status, "ready")
        self.assertEqual(
            cache.claim_latest(platform_id="p", group_id="g", forwarder_id="u", now=101).status,
            "processing",
        )
        cache.mark_failed(reference)
        self.assertEqual(
            cache.claim_latest(platform_id="p", group_id="g", forwarder_id="u", now=101).status,
            "ready",
        )
        cache.mark_processed(reference)
        self.assertEqual(
            cache.claim_latest(platform_id="p", group_id="g", forwarder_id="u", now=101).status,
            "processed",
        )

    def test_expired_lookup_has_explicit_status(self):
        cache = ForwardMessageCache(10)
        cache.add(ForwardReference("p", "g", "u", "m", "f", 100))
        lookup = cache.claim_latest(platform_id="p", group_id="g", forwarder_id="u", now=111)
        self.assertEqual(lookup.status, "expired")

    def test_resolver_returns_required_missing_and_expired_messages(self):
        class Event:
            def get_platform_id(self):
                return "p"

            def get_group_id(self):
                return "g"

            def get_sender_id(self):
                return "u"

        cache = ForwardMessageCache(10)
        resolver = ForwardResolver(cache)
        missing = resolver.claim_recent(Event(), now=100)
        self.assertEqual(missing.reason, "请先发送一条合并转发聊天记录，再 @我发送 /逻辑分析。")
        cache.add(ForwardReference("p", "g", "u", "m", "f", 100))
        expired = resolver.claim_recent(Event(), now=111)
        self.assertEqual(expired.reason, "聊天记录已过期，请重新转发后发起分析。")

    def test_analysis_cache_expires(self):
        cache = LastAnalysisCache(1)
        record = AnalysisRecord("x", time.time() - 2, {}, None, "test")  # type: ignore[arg-type]
        cache.put("p", "g", "u", record)
        self.assertIsNone(cache.get("p", "g", "u"))


if __name__ == "__main__":
    unittest.main()

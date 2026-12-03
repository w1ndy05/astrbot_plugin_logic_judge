"""Deterministic speaker-attribution regression tests using simulated OneBot payloads."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from astrbot_plugin_logic_judge.core.argument_analyzer import ArgumentAnalyzer
from astrbot_plugin_logic_judge.core.message_parser import ForwardMessageParser
from astrbot_plugin_logic_judge.core.report_formatter import format_report
from astrbot_plugin_logic_judge.core.result_validator import validate_result

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
NAPCAT_FALLBACK_PLACEHOLDER = 1094950020


def message_node(
    user_id,
    nickname: str | None,
    text: str,
    message_id: str,
    *,
    segments: list[dict] | None = None,
    wrap: bool = False,
) -> dict:
    sender = {}
    if user_id is not None:
        sender["user_id"] = user_id
    if nickname is not None:
        sender["nickname"] = nickname
    data = {
        "sender": sender,
        "message_id": message_id,
        "time": 1700000000 + int(message_id.strip("m") or 0),
        "message": segments or [{"type": "text", "data": {"text": text}}],
    }
    return {"type": "node", "data": data} if wrap else data


async def parse_nodes(nodes: list[dict], *, diagnostics: bool = False):
    async def fetch(_):
        return {"data": {"messages": nodes}}

    return await ForwardMessageParser(fetch, diagnostics_enabled=diagnostics).parse("forward-id")


class SpeakerIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_speaker(self):
        result = await parse_nodes([message_node(1, "甲", "一", "m1"), message_node("1", "甲", "二", "m2")])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])

    async def test_two_speakers_alternate(self):
        nodes = [
            message_node(1 if i % 2 == 0 else 2, "甲" if i % 2 == 0 else "乙", str(i), f"m{i}") for i in range(1, 7)
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "A", "B", "A", "B"])

    async def test_three_speakers_preserve_first_seen_order(self):
        nodes = [
            message_node(user, name, name, f"m{i}")
            for i, (user, name) in enumerate([(10, "甲"), (20, "乙"), (30, "丙"), (10, "甲"), (20, "乙")], 1)
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "C", "A", "B"])
        self.assertEqual(result.participant_names, {"A": "甲", "B": "乙", "C": "丙"})

    async def test_same_user_keeps_label_after_nickname_change(self):
        result = await parse_nodes([message_node(1, "旧昵称", "一", "m1"), message_node(1, "新昵称", "二", "m2")])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])

    async def test_same_nickname_different_ids_remain_distinct(self):
        result = await parse_nodes([message_node(1, "同名", "一", "m1"), message_node(2, "同名", "二", "m2")])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B"])

    async def test_numeric_and_string_id_are_normalized(self):
        result = await parse_nodes([message_node(123, "甲", "一", "m1"), message_node("123", "甲", "二", "m2")])
        self.assertEqual(len(result.participant_names), 1)

    async def test_missing_ids_with_same_nickname_are_merged(self):
        result = await parse_nodes([message_node(None, "同名", "一", "m1"), message_node(None, "同名", "二", "m2")])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])
        self.assertTrue(all(m.identity_uncertain for m in result.messages))
        self.assertTrue(all(m.identity_basis == "nickname_inferred" for m in result.messages))
        self.assertEqual(result.participant_names, {"A": "同名"})

    async def test_missing_nickname_does_not_remove_reliable_identity(self):
        result = await parse_nodes([message_node(1, None, "一", "m1"), message_node(2, None, "二", "m2")])
        self.assertEqual(len(result.participant_names), 2)
        self.assertTrue(all(name == "未知发言人" for name in result.participant_names.values()))

    async def test_known_napcat_fallback_placeholder_is_not_shared(self):
        nodes = [
            message_node(NAPCAT_FALLBACK_PLACEHOLDER, "甲", "一", "m1"),
            message_node(NAPCAT_FALLBACK_PLACEHOLDER, "乙", "二", "m2"),
            message_node(NAPCAT_FALLBACK_PLACEHOLDER, "丙", "三", "m3"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "C"])
        self.assertTrue(all(m.identity_uncertain for m in result.messages))

    async def test_known_placeholder_uses_nickname_fallback(self):
        nodes = [
            message_node(NAPCAT_FALLBACK_PLACEHOLDER, "红龙", "一", "m1"),
            message_node(NAPCAT_FALLBACK_PLACEHOLDER, "红龙", "二", "m2"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])
        self.assertEqual(result.messages[0].identity_basis, "nickname_inferred")

    async def test_missing_id_matches_unique_verified_nickname(self):
        nodes = [
            message_node(10001, "红龙", "一", "m1"),
            message_node(None, "红龙", "二", "m2"),
            message_node(10002, "添添", "三", "m3"),
            message_node(None, "红龙", "四", "m4"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A", "B", "A"])
        self.assertEqual(result.messages[1].identity_basis, "nickname_inferred")
        self.assertEqual(result.messages[0].speaker_key, result.messages[1].speaker_key)

    async def test_missing_id_before_verified_id_is_resolved_in_second_stage(self):
        nodes = [
            message_node(None, "红龙", "先出现但无 ID", "m1"),
            message_node(10001, "红龙", "后出现可靠 ID", "m2"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])
        self.assertEqual(result.messages[0].speaker_key, result.messages[1].speaker_key)
        self.assertEqual(result.messages[0].identity_basis, "nickname_inferred")

    async def test_ambiguous_nickname_is_not_attached_to_either_verified_id(self):
        nodes = [
            message_node(10001, "同名", "一", "m1"),
            message_node(10002, "同名", "二", "m2"),
            message_node(None, "同名", "三", "m3"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "C"])
        self.assertEqual(result.messages[2].identity_basis, "unresolved")
        self.assertNotEqual(result.messages[2].speaker_key, result.messages[0].speaker_key)
        self.assertNotEqual(result.messages[2].speaker_key, result.messages[1].speaker_key)

    async def test_nickname_edge_whitespace_and_invisible_controls_are_normalized(self):
        result = await parse_nodes(
            [
                message_node(None, " 红龙 ", "一", "m1"),
                message_node(None, "\u200b红龙\u200e", "二", "m2"),
            ]
        )
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])
        self.assertEqual(result.participant_names, {"A": "红龙"})

    async def test_nickname_unicode_nfc_equivalence_is_merged(self):
        result = await parse_nodes(
            [
                message_node(None, "Café", "一", "m1"),
                message_node(None, "Cafe\u0301", "二", "m2"),
            ]
        )
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A"])

    async def test_nickname_special_characters_and_case_are_not_over_normalized(self):
        names = ["红龙", "红龙2", "朝闻道 # 夕死可矣..", "朝闻道#夕死可矣..", "User", "user"]
        result = await parse_nodes([message_node(None, name, name, f"m{i}") for i, name in enumerate(names, 1)])
        self.assertEqual([m.speaker_label for m in result.messages], list("ABCDEF"))

    async def test_standard_onebot_node_data_fields(self):
        result = await parse_nodes([message_node(1, "甲", "标准节点", "m1", wrap=True)])
        self.assertEqual(result.messages[0].sender_source, "sender.user_id")
        self.assertEqual(result.messages[0].text, "标准节点")

    async def test_onebot_standard_message_array_is_supported(self):
        async def fetch(_):
            return {"data": {"message": [message_node(1, "甲", "标准 message 数组", "m1", wrap=True)]}}

        result = await ForwardMessageParser(fetch).parse("forward-id")
        self.assertEqual(result.messages[0].speaker_label, "A")
        self.assertEqual(result.messages[0].text, "标准 message 数组")

    async def test_nested_forward_shares_global_mapping_and_indices(self):
        inner = [message_node(2, "乙", "内一", "m2"), message_node(1, "甲", "内二", "m3")]
        nested = {"type": "forward", "data": {"content": inner}}
        outer_segments = [{"type": "text", "data": {"text": "外"}}, nested]
        result = await parse_nodes([message_node(1, "甲", "", "m1", segments=outer_segments)])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "A"])
        self.assertEqual([m.record_index for m in result.messages], [1, 2, 3])
        self.assertEqual(result.messages[1].forward_depth, 1)

    async def test_nested_nickname_fallback_shares_global_mapping(self):
        inner = [message_node(None, "红龙", "内一", "m2"), message_node(None, "添添", "内二", "m3")]
        nested = {"type": "forward", "data": {"content": inner}}
        outer = message_node(None, "红龙", "", "m1", segments=[nested])
        result = await parse_nodes([outer])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "A", "B"])

    async def test_outer_forwarder_is_never_used_as_inner_sender(self):
        result = await parse_nodes([message_node(10, "甲", "一", "m1"), message_node(20, "乙", "二", "m2")])
        self.assertNotIn("999999", {m.speaker_key for m in result.messages})

    async def test_media_and_emoji_keep_speaker(self):
        segments = [
            {"type": "image", "data": {"summary": "图"}},
            {"type": "face", "data": {"id": "14"}},
        ]
        result = await parse_nodes(
            [message_node(1, "甲", "", "m1", segments=segments), message_node(2, "乙", "文本", "m2")]
        )
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B"])
        self.assertIn("[表情]", result.messages[0].text)

    async def test_five_users_fifty_messages_have_exact_global_mapping(self):
        nodes = [message_node((i % 5) + 100, f"用户{i % 5}", f"第{i + 1}条", f"m{i + 1}") for i in range(50)]
        result = await parse_nodes(nodes)
        expected = ["ABCDE"[i % 5] for i in range(50)]
        self.assertEqual([m.speaker_label for m in result.messages], expected)
        self.assertEqual([m.record_index for m in result.messages], list(range(1, 51)))
        payload = result.llm_payload()
        self.assertEqual([m["speaker_id"] for m in payload["messages"]], expected)
        self.assertEqual([m["record_index"] for m in payload["messages"]], list(range(1, 51)))

    async def test_long_messages_keep_global_speaker_mapping(self):
        nodes = [
            message_node(1, "甲", "甲" * 6000, "m1"),
            message_node(2, "乙", "乙" * 6000, "m2"),
            message_node(1, "甲", "补充" * 3000, "m3"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "A"])
        self.assertEqual([m["speaker_id"] for m in result.llm_payload()["messages"]], ["A", "B", "A"])

    async def test_nickname_only_long_messages_keep_one_mapping(self):
        nodes = [
            message_node(None, "红龙", "甲" * 6000, "m1"),
            message_node(None, "添添", "乙" * 6000, "m2"),
            message_node(None, "红龙", "补充" * 3000, "m3"),
        ]
        result = await parse_nodes(nodes)
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B", "A"])

    async def test_no_id_and_no_nickname_stays_unresolved_and_separate(self):
        result = await parse_nodes([message_node(None, None, "一", "m1"), message_node(None, None, "二", "m2")])
        self.assertEqual([m.speaker_label for m in result.messages], ["A", "B"])
        self.assertTrue(all(m.identity_basis == "unresolved" for m in result.messages))

    async def test_real_fifteen_message_nickname_regression(self):
        names = [
            "甲方 # 特殊符号..",
            "甲方 # 特殊符号..",
            "甲方 # 特殊符号..",
            "乙方🐉",
            "乙方🐉",
            "乙方🐉",
            "甲方 # 特殊符号..",
            "乙方🐉",
            "甲方 # 特殊符号..",
            "甲方 # 特殊符号..",
            "乙方🐉",
            "甲方 # 特殊符号..",
            "乙方🐉",
            "乙方🐉",
            "丙方",
        ]
        nodes = [
            message_node(NAPCAT_FALLBACK_PLACEHOLDER, name, f"脱敏记录{i}", f"m{i}") for i, name in enumerate(names, 1)
        ]
        result = await parse_nodes(nodes)
        expected = ["A", "A", "A", "B", "B", "B", "A", "B", "A", "A", "B", "A", "B", "B", "C"]
        self.assertEqual([m.speaker_label for m in result.messages], expected)
        self.assertEqual([m.record_index for m in result.messages], list(range(1, 16)))
        self.assertEqual(result.participant_names, {"A": names[0], "B": "乙方🐉", "C": "丙方"})
        self.assertEqual(expected.count("A"), 7)
        self.assertEqual(expected.count("B"), 7)
        self.assertEqual(expected.count("C"), 1)
        validated, _ = validate_result({"findings": [], "party_assessments": []}, result)
        report = format_report(validated, result)
        self.assertNotIn("身份未确认", report)

    async def test_parallel_tasks_do_not_share_speaker_maps(self):
        first = await parse_nodes([message_node(None, "甲", "一", "m1"), message_node(None, "乙", "二", "m2")])
        second = await parse_nodes([message_node(None, "乙", "三", "m3")])
        self.assertEqual(list(first.participant_names), ["A", "B"])
        self.assertEqual(list(second.participant_names), ["A"])

    async def test_diagnostics_are_opt_in_and_redacted(self):
        plain = await parse_nodes([message_node(123456789, "私密昵称", "私人内容", "m1")])
        debug = await parse_nodes([message_node(123456789, "私密昵称", "私人内容", "m1")], diagnostics=True)
        self.assertFalse(plain.diagnostics)
        serialized = json.dumps(debug.diagnostics, ensure_ascii=False)
        self.assertNotIn("123456789", serialized)
        self.assertNotIn("私密昵称", serialized)
        self.assertNotIn("私人内容", serialized)
        self.assertEqual(debug.diagnostics[0]["speaker_label"], "A")

    async def test_report_maps_participant_without_finding(self):
        conversation = await parse_nodes([message_node(1, "甲", "主张", "m1"), message_node(2, "乙", "附和", "m2")])
        result, _ = validate_result({"findings": [], "party_assessments": []}, conversation)
        report = format_report(result, conversation)
        self.assertTrue(report.startswith("A：甲\nB：乙"))
        self.assertIn("B：现有记录不足以对其整体论证作出更具体的评价。", report)


class SpeakerAttributionValidationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conversation = await parse_nodes(
            [message_node(1, "甲", "甲的观点", "m1"), message_node(2, "乙", "乙的反驳", "m2")]
        )

    def test_wrong_primary_speaker_is_discarded(self):
        raw = {
            "findings": [{"speaker_id": "A", "message_id": "M002", "quote": "乙的反驳"}],
        }
        checked, warnings = validate_result(raw, self.conversation)
        self.assertFalse(checked["findings"])
        self.assertTrue(any("归属冲突" in warning for warning in warnings))

    def test_cross_speaker_context_is_allowed_for_straw_man(self):
        raw = {
            "findings": [
                {
                    "speaker_id": "B",
                    "fallacy_id": "straw_man",
                    "message_ids": ["M002", "M001"],
                    "quotes": [
                        {"message_id": "M002", "quote": "乙的反驳"},
                        {"message_id": "M001", "quote": "甲的观点"},
                    ],
                }
            ]
        }
        checked, warnings = validate_result(raw, self.conversation)
        self.assertEqual(len(checked["findings"]), 1)
        self.assertFalse(warnings)

    def test_two_people_cannot_be_one_persons_inconsistency(self):
        raw = {
            "findings": [
                {
                    "speaker_id": "A",
                    "fallacy_id": "inconsistency",
                    "message_ids": ["M001", "M002"],
                    "quotes": [
                        {"message_id": "M001", "quote": "甲的观点"},
                        {"message_id": "M002", "quote": "乙的反驳"},
                    ],
                }
            ]
        }
        checked, warnings = validate_result(raw, self.conversation)
        self.assertFalse(checked["findings"])
        self.assertTrue(any("同一人" in warning for warning in warnings))

    async def test_nickname_inferred_identity_can_support_inconsistency(self):
        conversation = await parse_nodes(
            [message_node(None, "红龙", "我支持甲", "m1"), message_node(None, "红龙", "我不支持甲", "m2")]
        )
        raw = {
            "findings": [
                {
                    "speaker_id": "A",
                    "fallacy_id": "inconsistency",
                    "message_ids": ["M001", "M002"],
                    "quotes": [
                        {"message_id": "M001", "quote": "我支持甲"},
                        {"message_id": "M002", "quote": "我不支持甲"},
                    ],
                }
            ]
        }
        checked, warnings = validate_result(raw, conversation)
        self.assertEqual(len(checked["findings"]), 1)
        self.assertFalse(warnings)

    async def test_analyzer_retries_wrong_speaker_assignment(self):
        bad = json.dumps(
            {"findings": [{"speaker_id": "A", "message_id": "M002", "quote": "乙的反驳"}]}, ensure_ascii=False
        )
        good = json.dumps(
            {"findings": [{"speaker_id": "B", "message_id": "M002", "quote": "乙的反驳"}]}, ensure_ascii=False
        )

        class FakeLLM:
            def __init__(self):
                self.responses = [bad, good]
                self.prompts = []

            async def generate(self, _event, *, prompt, system_prompt, provider_id=""):
                self.prompts.append(prompt)
                return SimpleNamespace(text=self.responses.pop(0), provider_id="test-provider")

        llm = FakeLLM()
        analyzer = ArgumentAnalyzer(llm, PLUGIN_ROOT, repair_attempts=1)
        outcome = await analyzer.analyze(None, self.conversation)
        self.assertEqual(outcome.result["findings"][0]["speaker_id"], "B")
        self.assertEqual(len(llm.prompts), 2)
        self.assertIn("权威聊天记录", llm.prompts[1])


if __name__ == "__main__":
    unittest.main()

"""DP-089：澄清结构化应答纯函数单元测试（FR-066 子能力 D）。

TDD 先红后绿：覆盖 BR-079（答案合法性）与问答块组装（喂模型重解析）。
"""

from __future__ import annotations

import pytest

from datapilot.services.clarification_service import (
    ClarificationAnswerError,
    assemble_clarifications_block,
    validate_and_build_answers,
)

_CLARIFICATION = {
    "schema_version": "1.0",
    "missing": ["metric"],
    "questions": [
        {
            "question_id": "q1",
            "text": "要查询哪个指标？",
            "kind": "single_choice",
            "option_ids": ["f_amount", "f_quantity"],
        },
        {
            "question_id": "q2",
            "text": "时间范围是？",
            "kind": "single_choice",
            "option_ids": ["f_date"],
        },
    ],
}

_LABELS = {"f_amount": "销售金额", "f_quantity": "销售数量", "f_date": "订单日期"}


class TestValidateAndBuild:
    def test_valid_answers_build_qa_pairs(self) -> None:
        pairs = validate_and_build_answers(
            _CLARIFICATION,
            [
                {"question_id": "q1", "option_id": "f_amount"},
                {"question_id": "q2", "option_id": "f_date"},
            ],
            _LABELS,
        )
        assert pairs == [
            {
                "question_id": "q1",
                "option_id": "f_amount",
                "question": "要查询哪个指标？",
                "answer": "销售金额",
            },
            {
                "question_id": "q2",
                "option_id": "f_date",
                "question": "时间范围是？",
                "answer": "订单日期",
            },
        ]

    def test_option_without_label_uses_option_id(self) -> None:
        pairs = validate_and_build_answers(
            _CLARIFICATION,
            [{"question_id": "q1", "option_id": "f_amount"}, {"question_id": "q2", "option_id": "f_date"}],
            {},
        )
        assert pairs[0]["answer"] == "f_amount"

    def test_missing_required_answer_rejected(self) -> None:
        """漏答必答项（带选项的问题）→ 拒绝（EX-068）。"""
        with pytest.raises(ClarificationAnswerError):
            validate_and_build_answers(
                _CLARIFICATION,
                [{"question_id": "q1", "option_id": "f_amount"}],
                _LABELS,
            )

    def test_empty_answers_rejected(self) -> None:
        with pytest.raises(ClarificationAnswerError):
            validate_and_build_answers(_CLARIFICATION, [], _LABELS)

    def test_unknown_question_id_rejected(self) -> None:
        with pytest.raises(ClarificationAnswerError):
            validate_and_build_answers(
                _CLARIFICATION,
                [
                    {"question_id": "q9", "option_id": "f_amount"},
                    {"question_id": "q2", "option_id": "f_date"},
                ],
                _LABELS,
            )

    def test_option_out_of_range_rejected(self) -> None:
        """option_id 不在该问题选项内 → 拒绝（BR-079）。"""
        with pytest.raises(ClarificationAnswerError):
            validate_and_build_answers(
                _CLARIFICATION,
                [
                    {"question_id": "q1", "option_id": "f_date"},  # f_date 是 q2 的选项
                    {"question_id": "q2", "option_id": "f_date"},
                ],
                _LABELS,
            )

    def test_duplicate_answer_rejected(self) -> None:
        with pytest.raises(ClarificationAnswerError):
            validate_and_build_answers(
                _CLARIFICATION,
                [
                    {"question_id": "q1", "option_id": "f_amount"},
                    {"question_id": "q1", "option_id": "f_quantity"},
                    {"question_id": "q2", "option_id": "f_date"},
                ],
                _LABELS,
            )

    def test_text_question_without_options_not_required(self) -> None:
        """kind=text 且无选项的问题不要求结构化应答（用户可另行提问）。"""
        clar = {
            "schema_version": "1.0",
            "missing": ["filter_value"],
            "questions": [
                {"question_id": "q1", "text": "要看哪个渠道？", "kind": "text", "option_ids": []},
                {"question_id": "q2", "text": "指标？", "kind": "single_choice", "option_ids": ["f_amount"]},
            ],
        }
        pairs = validate_and_build_answers(
            clar, [{"question_id": "q2", "option_id": "f_amount"}], _LABELS
        )
        assert [p["question_id"] for p in pairs] == ["q2"]

    def test_no_questions_in_clarification_rejected(self) -> None:
        with pytest.raises(ClarificationAnswerError):
            validate_and_build_answers({"questions": []}, [{"question_id": "q1", "option_id": "x"}], {})


class TestAssembleBlock:
    def test_assemble_flattens_rounds(self) -> None:
        """多轮澄清问答累计展平（喂模型的 [{question, answer}] 块）。"""
        payloads = [
            {
                "round": 1,
                "answers": [
                    {"question_id": "q1", "option_id": "f_amount", "question": "指标？", "answer": "销售金额"}
                ],
            },
            {
                "round": 2,
                "answers": [
                    {"question_id": "q1", "option_id": "f_date", "question": "时间？", "answer": "订单日期"}
                ],
            },
        ]
        block = assemble_clarifications_block(payloads)
        assert block == [
            {"question": "指标？", "answer": "销售金额"},
            {"question": "时间？", "answer": "订单日期"},
        ]

    def test_assemble_handles_empty(self) -> None:
        assert assemble_clarifications_block([]) == []

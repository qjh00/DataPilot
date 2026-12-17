"""DP-089：澄清结构化应答（FR-066 子能力 D，路线乙 DEC-20261209-70）。

纯确定性程序，不调模型：
- validate_and_build_answers：校验结构化答案（BR-079 / EX-068）并生成问答块
- assemble_clarifications_block：把历轮澄清问答展平成喂模型的
  [{"question", "answer"}] 列表（多轮累计，BR-080）

答案 → 最终查询的转换不由本模块负责：由模型按提示词 v11
【澄清问答使用规则】重解析输出完整意图（结构化重解析）。
"""

from __future__ import annotations

from typing import Any


class ClarificationAnswerError(Exception):
    """澄清答案非法（BR-079/EX-068）：缺答、未知问题、选项越界、重复应答。"""


class ClarificationNotPendingError(Exception):
    """run 不在 PENDING_CLARIFICATION 态，无法提交澄清答案（EX-068 → 409）。"""

    def __init__(self, run_id: str) -> None:
        super().__init__(f"运行不在待澄清状态: {run_id}")
        self.run_id = run_id


def validate_and_build_answers(
    clarification: dict[str, Any],
    answers: list[dict[str, str]],
    labels: dict[str, str],
) -> list[dict[str, str]]:
    """校验结构化答案并生成问答块。

    参数：
    - clarification：ClarificationRequest 的 dict（runs.clarification_json）
    - answers：[{"question_id", "option_id"}]，用户点选的结构化答案
    - labels：option_id → 展示名（字段 source_name；缺省回退 option_id）

    规则（BR-079）：
    - 每个带 option_ids 的问题必须被回答（漏答必答项 → 拒绝）
    - question_id 必须存在；option_id 必须在该问题的 option_ids 内
    - 同一问题禁止重复回答
    - kind=text 且无 option_ids 的问题无法结构化应答 → 不要求回答
      （用户可在输入框另行描述后重新提问）

    返回 [{"question_id", "option_id", "question", "answer"}]，
    其中 question/answer 为人类可读文字（问题原文 + 目录标签），供
    ① 组装模型上下文 ② run.clarification_answered 事件审计。
    """
    questions = clarification.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ClarificationAnswerError("澄清信息缺失，无法提交答案")

    by_id: dict[str, dict[str, Any]] = {}
    required: list[str] = []
    for q in questions:
        if not isinstance(q, dict):
            continue
        qid = q.get("question_id")
        if not isinstance(qid, str) or qid in by_id:
            continue
        by_id[qid] = q
        if q.get("option_ids"):
            required.append(qid)

    if not answers:
        raise ClarificationAnswerError("答案不能为空")

    seen: set[str] = set()
    answered: dict[str, dict[str, str]] = {}
    for item in answers:
        qid = (item or {}).get("question_id")
        oid = (item or {}).get("option_id")
        if not isinstance(qid, str) or not isinstance(oid, str):
            raise ClarificationAnswerError("答案格式错误，需要 question_id 与 option_id")
        if qid in seen:
            raise ClarificationAnswerError(f"问题 {qid} 重复回答")
        seen.add(qid)
        q = by_id.get(qid)
        if q is None:
            raise ClarificationAnswerError(f"问题 {qid} 不存在于本轮澄清")
        option_ids = q.get("option_ids") or []
        if oid not in option_ids:
            raise ClarificationAnswerError(f"选项 {oid} 不在问题 {qid} 的可选项内")
        answered[qid] = {
            "question_id": qid,
            "option_id": oid,
            "question": str(q.get("text") or qid),
            "answer": labels.get(oid, oid),
        }

    missing = [qid for qid in required if qid not in answered]
    if missing:
        raise ClarificationAnswerError(f"有 {len(missing)} 个问题未回答")

    # 按澄清问题顺序输出，保证上下文稳定
    return [answered[qid] for qid in by_id if qid in answered]


def assemble_clarifications_block(
    answered_payloads: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """把历轮 run.clarification_answered 事件的问答展平为模型上下文块。

    返回 [{"question", "answer"}]（多轮累计，BR-080）。
    """
    block: list[dict[str, str]] = []
    for payload in answered_payloads:
        for item in (payload or {}).get("answers", []):
            if isinstance(item, dict) and item.get("question") and item.get("answer"):
                block.append({"question": item["question"], "answer": item["answer"]})
    return block

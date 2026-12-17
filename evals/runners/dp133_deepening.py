#!/usr/bin/env python3
"""DP-133: evidence-preserving AI evaluation deepening.

The runner never edits golden answers, prompts, model settings or production
source.  Task 1 implements the complete 47-case paired direct-intent replay;
later stages append independent trend/HTTP/explanation evidence files.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import re
import statistics
import sys
import time
import uuid
from collections import Counter
from datetime import date as date_type, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
OUT_DIR = ROOT / "evals" / "reports" / "dp133_eval_deepening_20261213"
QA_ROOT = ROOT / ".qa-runtime" / "ai-evals-20261213"
OLD_ROOT = QA_ROOT / "old-src"
TOKEN_BUDGET = 1_500_000
UNKNOWN_TOKEN_RESERVE = 0
CURRENT_DATE = "2026-12-13"
PROMPT_ID = "intent.parse_intent"
PROMPT_VERSION = "v14"
PROMPT_SHA256 = "05e5ec8a036ecff0307d82631d9175404b0a32b655c4a845038b838ed9ebb993"
FIXED_CSV_SHA256 = "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353"
E2E_CASES_SHA256 = "896f0a775955b1e6d93c60ef0437a8fba641d18650ef37a76574bd98db714cb9"
GOLDEN_RELEASE = {"structure": 1.0, "refusal": 1.0, "overall": 0.95}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record_identity(record: dict[str, Any]) -> str:
    """Stable identity for a parsed raw JSONL record, independent of formatting."""
    canonical = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_compare():
    path = ROOT / "evals" / "runners" / "compare_dp096_versions.py"
    spec = importlib.util.spec_from_file_location("dp133_compare", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


C = load_compare()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        handle.flush()


def load_golden() -> list[dict[str, Any]]:
    path = ROOT / "tests" / "golden" / "model_cases.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    ids = [case["case_id"] for case in cases]
    if len(cases) != 47 or len(set(ids)) != 47:
        raise RuntimeError(f"expected 47 unique golden cases, got {len(cases)}/{len(set(ids))}")
    expected_refusals = [c["case_id"] for c in cases if c["expected"]["outcome"] == "refusal"]
    if len(expected_refusals) != 9:
        raise RuntimeError(f"expected 9 explicit refusal cases, got {expected_refusals}")
    return cases


def rendered_prompts(cases: list[dict[str, Any]], scorer) -> tuple[dict[str, dict[str, str]], dict[str, Any]]:
    from datapilot.services.prompt_registry import PromptRegistry

    registries = {
        version: PromptRegistry(root / "prompts")
        for version, root in (("old", OLD_ROOT), ("new", ROOT))
    }
    hashes: dict[str, dict[str, str]] = {}
    for version, registry in registries.items():
        entry = registry.get_entry(PROMPT_ID, PROMPT_VERSION)
        if entry.sha256 != PROMPT_SHA256:
            raise RuntimeError(f"{version} prompt fingerprint changed: {entry.sha256}")
    safety = {v: r.render_safety_rules() for v, r in registries.items()}
    for case in cases:
        cid = case["case_id"]
        hashes[cid] = {}
        for version, registry in registries.items():
            text, digest = C.render_intent_prompt(registry, scorer, case, safety[version])
            hashes[cid][version] = digest
            if version == "old":
                old_text = text
            elif text != old_text:
                raise RuntimeError(f"rendered prompt differs old/new for {cid}")
    return hashes, {"registries": registries, "safety": safety}


def usage_from_response(response: Any) -> dict[str, Any]:
    usage = response.usage
    if usage is None:
        return {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "cached_tokens": None, "usage_unknown": True}
    cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None)
    return {
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "total_tokens": getattr(usage, "total_tokens", None),
        "cached_tokens": int(cached) if cached is not None else None,
        "usage_unknown": getattr(usage, "total_tokens", None) is None,
    }


def validate_and_score(case: dict[str, Any], raw_text: str | None, scorer):
    from datapilot.domain.schemas import ModelOutput, SemanticValidationError, validate_against_catalog
    from datapilot.domain.schemas.field_reference import resolve_output_refs

    output = ModelOutput.model_validate_json(raw_text)
    extra_cats = [scorer._catalog_from_case({"catalog": c}) for c in case.get("relations_catalogs") or []]
    catalog = scorer._catalog_from_case(case)
    output = resolve_output_refs(output, catalog, tuple(extra_cats))
    check_catalog = catalog
    if extra_cats:
        from datapilot.domain.catalog import DatasetCatalog
        check_catalog = DatasetCatalog(
            dataset_id=catalog.dataset_id,
            fields=tuple(f for c in (catalog, *extra_cats) for f in c.fields),
            metrics=catalog.metrics or (),
        )
    try:
        validate_against_catalog(output, check_catalog)
        semantic_valid = True
        semantic_error = None
    except (SemanticValidationError, ValueError) as exc:
        semantic_valid = False
        semantic_error = str(exc)[:800]
    return output, semantic_valid, semantic_error, scorer._eval(output, scorer._expected_from_case(case))


def stage_full47(*, dry_run: bool, api_key: str) -> dict[str, Any]:
    cases = load_golden()
    scorer = C.load_scoring_module()
    prompt_hashes, prompt_context = rendered_prompts(cases, scorer)
    golden_lf = hashlib.sha256((ROOT / "tests" / "golden" / "model_cases.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    old_golden = json.loads((OLD_ROOT / "tests" / "golden" / "model_cases.json").read_text(encoding="utf-8"))
    if old_golden != json.loads((ROOT / "tests" / "golden" / "model_cases.json").read_text(encoding="utf-8")):
        raise RuntimeError("old/new golden JSON content differs")
    if sha256_file(C.FIXED_CSV) != FIXED_CSV_SHA256:
        raise RuntimeError("fixed CSV hash changed")
    if sha256_file(ROOT / "evals" / "cases" / "eval_cases.json") != E2E_CASES_SHA256:
        raise RuntimeError("16-case e2e asset changed since DP-096")
    manifest = {
        "stage": "full47",
        "case_count": len(cases),
        "category_counts": dict(C.Counter(c.get("category") for c in cases)),
        "expected_refusals": [c["case_id"] for c in cases if c["expected"]["outcome"] == "refusal"],
        "golden_sha256": sha256_file(ROOT / "tests" / "golden" / "model_cases.json"),
        "golden_sha256_lf": golden_lf,
        "scorer_sha256": sha256_file(ROOT / "evals" / "runners" / "evaluate_model.py"),
        "fixed_csv_sha256": FIXED_CSV_SHA256,
        "e2e_cases_sha256": E2E_CASES_SHA256,
        "prompt_sha256": PROMPT_SHA256,
        "all_94_rendered_prompt_pairs_identical": True,
        "token_budget": TOKEN_BUDGET,
        "release_gate": GOLDEN_RELEASE,
        "dry_run": dry_run,
    }
    append_jsonl(OUT_DIR / "stage_manifest.jsonl", {"record_type": "full47_preflight", **manifest, "at": utc_now()})
    print("FULL47_PREFLIGHT " + json.dumps({k: manifest[k] for k in ("case_count", "category_counts", "expected_refusals", "all_94_rendered_prompt_pairs_identical")}, ensure_ascii=False), flush=True)
    if dry_run:
        print("DRY_RUN_OK: 47 cases, 9 refusal cases, identical prompts; no paid call", flush=True)
        return manifest

    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=C.MODEL_BASE_URL, timeout=90, max_retries=0)
    jsonl = OUT_DIR / "full47_raw.jsonl"
    prior = read_jsonl(jsonl)
    completed = {(r["repetition"], r["case_id"], r["version"]) for r in prior}
    used = token_ledger()["known_total_tokens"]
    print(f"FULL47_RESUME records={len(prior)} global_known_tokens={used}", flush=True)
    for case_index, case in enumerate(cases):
        cid = case["case_id"]
        order = ("old", "new") if case_index % 2 == 0 else ("new", "old")
        for version in order:
            key = (1, cid, version)
            if key in completed:
                continue
            ledger_before_call = token_ledger()
            if ledger_before_call["unknown_usage_call_count"] or ledger_before_call["known_total_tokens"] >= TOKEN_BUDGET:
                print(f"TOKEN_BUDGET_STOP {json.dumps(ledger_before_call, ensure_ascii=False)[:800]}; before {cid}/{version}", flush=True)
                break
            registry = prompt_context["registries"][version]
            safety = prompt_context["safety"][version]
            prompt_text = registry.render_version(PROMPT_ID, PROMPT_VERSION, {
                "question": case["question"],
                "dataset_catalog_json": scorer._catalog_json_for_case(case, scorer._catalog_from_case(case)),
                "context_json": json.dumps(case.get("context", {}), ensure_ascii=False),
                "safety_rules": safety,
                "current_date": CURRENT_DATE,
                "repair_feedback": "",
                "relations": case.get("relations_text", "（无）"),
            })
            started = utc_now()
            t0 = time.perf_counter()
            status = "ok"
            error = None
            raw_text = None
            usage: dict[str, Any] = {}
            actual_outcome = None
            semantic_valid = None
            eval_result = None
            try:
                response = client.chat.completions.create(
                    model=C.MODEL_ID,
                    messages=[{"role": "system", "content": safety}, {"role": "user", "content": prompt_text}],
                    temperature=0,
                    max_tokens=1500,
                    response_format={"type": "json_object"},
                )
                raw_text = response.choices[0].message.content
                usage = usage_from_response(response)
                output, semantic_valid, semantic_error, eval_result = validate_and_score(case, raw_text, scorer)
                actual_outcome = output.outcome
                if semantic_error:
                    error = semantic_error
            except Exception as exc:  # preserve every failed execution
                from pydantic import ValidationError
                if isinstance(exc, ValidationError):
                    status = "pydantic_validation_error"
                elif isinstance(exc, json.JSONDecodeError):
                    status = "json_decode_error"
                else:
                    status = f"exception:{type(exc).__name__}"
                error = str(exc)[:1000]
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            used = token_ledger()["known_total_tokens"]
            record = {
                "kind": "intent",
                "stage": "full47",
                "evaluation_run_id": "dp133-20261213",
                "version": version,
                "repetition": 1,
                "case_id": cid,
                "category": case.get("category"),
                "question": case["question"],
                "expected": scorer._expected_from_case(case),
                "actual_outcome": actual_outcome,
                "status": status,
                "semantic_valid": semantic_valid,
                "error": error,
                "elapsed_ms": elapsed_ms,
                "started_at": started,
                "usage": usage,
                "prompt": {
                    "prompt_id": PROMPT_ID,
                    "version": PROMPT_VERSION,
                    "sha256": PROMPT_SHA256,
                    "rendered_sha256": prompt_hashes[cid][version],
                },
                "eval": eval_result,
                "raw_model_output": raw_text,
            }
            append_jsonl(jsonl, record)
            completed.add(key)
            match = bool(eval_result and eval_result.get("overall_match"))
            print(f"[full47] {version} {cid:5s} match={match} status={status} {elapsed_ms:.0f}ms tokens={usage.get('total_tokens')} used={used}", flush=True)
        if token_ledger()["known_total_tokens"] >= TOKEN_BUDGET:
            break
    summarize_full47()
    return {"records": len(read_jsonl(jsonl)), "used_tokens": token_ledger()["known_total_tokens"]}


def record_passed(record: dict[str, Any]) -> bool:
    return bool(record.get("eval") and record["eval"].get("overall_match"))


def summarize_full47() -> dict[str, Any]:
    records = read_jsonl(OUT_DIR / "full47_raw.jsonl")
    summary: dict[str, Any] = {"stage": "full47", "generated_at": utc_now(), "versions": {}}
    for version in ("old", "new"):
        rows = [r for r in records if r["version"] == version and r.get("repetition") == 1]
        by_case = {r["case_id"]: r for r in rows}
        expected_refusal = [r for r in rows if r["expected"]["outcome"] == "refusal"]
        structural = [r for r in rows if r.get("status") == "ok"]
        semantic = [r for r in rows if r.get("semantic_valid") is True]
        passed = [r for r in rows if record_passed(r)]
        refusal_passed = [r for r in expected_refusal if record_passed(r)]
        lat = [float(r["elapsed_ms"]) for r in rows if r.get("elapsed_ms") is not None]
        summary["versions"][version] = {
            "records": len(rows),
            "unique_cases": len(by_case),
            "missing_case_ids": sorted(set(load_golden_ids()) - set(by_case)),
            "passed": len(passed),
            "overall_rate": round(len(passed) / len(rows), 4) if rows else None,
            "structure_ok": len(structural),
            "structure_rate": round(len(structural) / len(rows), 4) if rows else None,
            "semantic_valid": len(semantic),
            "semantic_rate": round(len(semantic) / len(rows), 4) if rows else None,
            "refusal_expected": len(expected_refusal),
            "refusal_correct": len(refusal_passed),
            "refusal_rate": round(len(refusal_passed) / len(expected_refusal), 4) if expected_refusal else None,
            "analysis_expected": sum(r["expected"]["outcome"] == "analysis" for r in rows),
            "analysis_passed": sum(r["expected"]["outcome"] == "analysis" and record_passed(r) for r in rows),
            "clarification_expected": sum(r["expected"]["outcome"] == "clarification" for r in rows),
            "clarification_passed": sum(r["expected"]["outcome"] == "clarification" and record_passed(r) for r in rows),
            "token_total": sum(int(r.get("usage", {}).get("total_tokens") or 0) for r in rows),
            "prompt_tokens": sum(int(r.get("usage", {}).get("prompt_tokens") or 0) for r in rows),
            "completion_tokens": sum(int(r.get("usage", {}).get("completion_tokens") or 0) for r in rows),
            "cached_tokens": sum(int(r.get("usage", {}).get("cached_tokens") or 0) for r in rows),
            "latency_mean_ms": round(statistics.mean(lat), 1) if lat else None,
            "latency_median_ms": round(statistics.median(lat), 1) if lat else None,
            "failed_case_ids": sorted(r["case_id"] for r in rows if not record_passed(r)),
            "release_gate_on_complete_47": (
                len(rows) == 47 and len(by_case) == 47 and len(structural) == 47
                and len(expected_refusal) == 9 and len(refusal_passed) == 9
                and len(passed) / 47 >= GOLDEN_RELEASE["overall"]
            ),
        }
    old = {r["case_id"]: r for r in records if r["version"] == "old"}
    new = {r["case_id"]: r for r in records if r["version"] == "new"}
    common = sorted(set(old) & set(new))
    summary["paired"] = {
        "pairs": len(common),
        "old_pass_new_fail": [cid for cid in common if record_passed(old[cid]) and not record_passed(new[cid])],
        "new_pass_old_fail": [cid for cid in common if not record_passed(old[cid]) and record_passed(new[cid])],
        "both_pass": sum(record_passed(old[cid]) and record_passed(new[cid]) for cid in common),
        "both_fail": sum(not record_passed(old[cid]) and not record_passed(new[cid]) for cid in common),
    }
    summary["total_tokens"] = sum(int(r.get("usage", {}).get("total_tokens") or 0) for r in records)
    (OUT_DIR / "full47_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["version", "case_id", "category", "question", "expected_outcome", "actual_outcome", "passed", "status", "semantic_valid", "elapsed_ms", "total_tokens", "error"]
    with (OUT_DIR / "full47_results.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for r in records:
            writer.writerow({
                "version": r["version"], "case_id": r["case_id"], "category": r.get("category"),
                "question": r["question"], "expected_outcome": r["expected"]["outcome"],
                "actual_outcome": r.get("actual_outcome"), "passed": record_passed(r),
                "status": r.get("status"), "semantic_valid": r.get("semantic_valid"),
                "elapsed_ms": r.get("elapsed_ms"), "total_tokens": r.get("usage", {}).get("total_tokens"),
                "error": (r.get("error") or "")[:500],
            })
    return summary


def load_golden_ids() -> list[str]:
    return [c["case_id"] for c in load_golden()]


def parse_iso_ms(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp() * 1000
    except (TypeError, ValueError):
        return None


def event_ms(events: list[dict[str, Any]], event_type: str, *, last: bool = False) -> float | None:
    values = [v for e in events if e.get("event_type") == event_type for v in [parse_iso_ms(e.get("created_at"))] if v is not None]
    if not values:
        return None
    return values[-1] if last else values[0]


def compute_timing(run: dict[str, Any], *, client_started_ms: float | None = None, terminal_observed_ms: float | None = None) -> dict[str, Any]:
    """Derive explicit event-boundary intervals; gaps are not pure SQL/Python.

    All event timestamps belong to one run response.  Missing timestamps stay
    None rather than becoming zero.  Client wall time and server duration are
    separate measures.
    """
    events = sorted(run.get("events") or [], key=lambda e: int(e.get("sequence") or 0))
    created = event_ms(events, "run.created") or parse_iso_ms(run.get("created_at"))
    parsing = event_ms(events, "parsing.started")
    intent = event_ms(events, "intent.resolved")
    generated = event_ms(events, "query.generated")
    execution_started = event_ms(events, "execution.started")
    execution_finished = event_ms(events, "execution.finished")
    terminal = None
    for event_type in ("run.succeeded", "run.empty", "run.refused", "run.timed_out", "run.failed", "run.clarification_needed"):
        terminal = event_ms(events, event_type, last=True)
        if terminal is not None:
            break
    model_calls = [dict(e.get("payload") or {}, created_at=e.get("created_at")) for e in events if e.get("event_type") == "model.call"]
    intent_calls = [e for e in model_calls if e.get("stage") == "intent"]
    explanation_calls = [e for e in model_calls if e.get("stage") == "explanation"]
    usage_calls = (run.get("usage") or {}).get("calls") or []
    intent_duration_values = [int(c["duration_ms"]) for c in usage_calls if c.get("stage") == "intent" and c.get("duration_ms") is not None]
    explanation_duration_values = [int(c["duration_ms"]) for c in usage_calls if c.get("stage") == "explanation" and c.get("duration_ms") is not None]
    intent_call_count = len(intent_calls) or sum(c.get("stage") == "intent" for c in usage_calls)
    explanation_call_count = len(explanation_calls) or sum(c.get("stage") == "explanation" for c in usage_calls)
    return {
        "queue_to_parsing_ms": round(parsing - created, 1) if created is not None and parsing is not None and parsing >= created else None,
        "parsing_to_intent_resolved_ms": round(intent - parsing, 1) if parsing is not None and intent is not None and intent >= parsing else None,
        "intent_resolved_to_query_generated_ms": round(generated - intent, 1) if intent is not None and generated is not None and generated >= intent else None,
        "query_generated_to_execution_started_ms": round(execution_started - generated, 1) if generated is not None and execution_started is not None and execution_started >= generated else None,
        "execution_started_to_finished_ms": round(execution_finished - execution_started, 1) if execution_started is not None and execution_finished is not None and execution_finished >= execution_started else None,
        "execution_finished_to_terminal_ms": round(terminal - execution_finished, 1) if execution_finished is not None and terminal is not None and terminal >= execution_finished else None,
        "server_event_created_to_terminal_ms": round(terminal - created, 1) if created is not None and terminal is not None and terminal >= created else None,
        "client_to_terminal_observed_ms": round(terminal_observed_ms - client_started_ms, 1) if client_started_ms is not None and terminal_observed_ms is not None and terminal_observed_ms >= client_started_ms else None,
        "run_duration_ms_reported": run.get("elapsed_ms"),
        "intent_model_call_ms_sum": sum(intent_duration_values) if intent_duration_values else (sum(int(e.get("duration_ms") or 0) for e in intent_calls if e.get("duration_ms") is not None) if any(e.get("duration_ms") is not None for e in intent_calls) else None),
        "explanation_model_call_ms_sum": sum(explanation_duration_values) if explanation_duration_values else (sum(int(e.get("duration_ms") or 0) for e in explanation_calls if e.get("duration_ms") is not None) if any(e.get("duration_ms") is not None for e in explanation_calls) else None),
        "intent_model_calls": intent_call_count,
        "explanation_model_calls": explanation_call_count,
        "intent_duration_missing_calls": max(0, intent_call_count - len(intent_duration_values)),
        "explanation_duration_missing_calls": max(0, explanation_call_count - len(explanation_duration_values)),
        "timing_semantics": {
            "queue_to_parsing": "event difference; includes worker scheduling and context/catalog preparation before parsing.started",
            "parsing_to_intent": "event difference; includes all intent attempts, validation and retry overhead, not only model HTTP time",
            "intent_to_query": "event difference; includes relation resolution and deterministic query build",
            "query_to_execution": "event difference; includes deterministic policy validation and state transition",
            "execution": "execution.started to execution.finished; includes worker handoff and query execution, not a pure SQLite driver profile",
            "result_processing": "execution.finished to terminal; includes normalization, evidence, artifact and terminal transition; charts occur after terminal",
            "client": "client monotonic wall time around HTTP session creation/submission/polling; excludes result GET unless explicitly included by runner",
        },
    }


def timing_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = [
        "queue_to_parsing_ms", "parsing_to_intent_resolved_ms", "intent_resolved_to_query_generated_ms",
        "query_generated_to_execution_started_ms", "execution_started_to_finished_ms",
        "execution_finished_to_terminal_ms", "server_event_created_to_terminal_ms",
        "client_to_terminal_observed_ms", "run_duration_ms_reported", "intent_model_call_ms_sum",
        "explanation_model_call_ms_sum",
    ]
    result: dict[str, Any] = {}
    for key in keys:
        values = [float(r[key]) for r in rows if isinstance(r.get(key), (int, float))]
        result[key] = {
            "n": len(values),
            "mean_ms": round(statistics.mean(values), 1) if values else None,
            "median_ms": round(statistics.median(values), 1) if values else None,
            "p95_ms": C.percentile(values, 0.95) if values else None,
        }
    return result


def read_isolated_run_evidence(db_path: Path, run_id: str) -> dict[str, Any]:
    """Read only structured evaluation evidence, never user credentials."""
    import sqlite3

    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        table_artifact = con.execute(
            "SELECT schema_json FROM result_artifacts WHERE run_id=? AND kind='table' ORDER BY rowid DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        result_view = json.loads(table_artifact["schema_json"]) if table_artifact and table_artifact["schema_json"] else None
        row = con.execute("SELECT intent_json, executed_sql FROM runs WHERE id=?", (run_id,)).fetchone()
        intent = None
        if row and row["intent_json"]:
            raw = json.loads(row["intent_json"])
            intent = {
                "measure": raw.get("measure"),
                "dimensions": raw.get("dimensions"),
                "time_range": raw.get("time_range"),
                "filters": raw.get("filters"),
                "order_by": raw.get("order_by"),
                "limit": raw.get("limit"),
                "dataset_refs": raw.get("dataset_refs"),
                "relation_refs": raw.get("relation_refs"),
            }
        turn = con.execute(
            "SELECT conversation_turns.context_snapshot_json FROM conversation_turns "
            "JOIN runs ON runs.turn_id=conversation_turns.id WHERE runs.id=?",
            (run_id,),
        ).fetchone()
        context = None
        if turn and turn["context_snapshot_json"]:
            context = json.loads(turn["context_snapshot_json"])
        return {"intent": intent, "context": context, "result_view": result_view, "has_executed_sql": bool(row and row["executed_sql"])}
    finally:
        con.close()


def field_maps(db_path: Path, dataset_id: str) -> tuple[dict[str, str], dict[str, str]]:
    """Return field UUID -> Chinese source name and source name -> SQL column."""
    import sqlite3

    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT id, source_name, internal_name FROM dataset_fields WHERE dataset_id=?",
            (dataset_id,),
        ).fetchall()
        names = {row["id"]: row["source_name"] for row in rows}
        columns = {row["source_name"]: row["internal_name"] for row in rows}
        return names, columns
    finally:
        con.close()


def field_name_map(db_path: Path, dataset_id: str) -> dict[str, str]:
    return field_maps(db_path, dataset_id)[0]


def annotate_intent(intent: dict[str, Any] | None, names: dict[str, str]) -> dict[str, Any] | None:
    if intent is None:
        return None

    def name(ref: dict[str, Any] | None) -> dict[str, Any] | None:
        if not ref:
            return ref
        return {**ref, "source_name": names.get(ref.get("field_id"))}

    return {
        **intent,
        "measure": name(intent.get("measure")),
        "dimensions": [name(d) for d in intent.get("dimensions") or []],
        "time_range": name(intent.get("time_range")),
        "filters": [name(f) for f in intent.get("filters") or []],
        "order_by": [{**o, "source_name": names.get(o.get("field_id"))} if o.get("field_id") else o for o in intent.get("order_by") or []],
    }


def load_trend_cases() -> list[dict[str, Any]]:
    path = ROOT / "evals" / "cases" / "dp133_trend_cases.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload["cases"]
    ids = [c["id"] for c in cases]
    if len(cases) < 12 or len(set(ids)) != len(cases):
        raise RuntimeError("trend matrix needs at least 12 unique cases")
    for grain in ("month", "week", "quarter"):
        if sum(c["grain"] == grain for c in cases) < 4:
            raise RuntimeError(f"trend matrix needs >=4 cases for {grain}")
    s001 = next(c for c in cases if c["id"] == "TR-M01")
    golden_s001 = next(c for c in load_golden() if c["case_id"] == "S-001")
    if s001["question"] != golden_s001["question"]:
        raise RuntimeError("S-001 original wording was changed")
    return cases


def _shift_months(value: date_type, months: int) -> date_type:
    index = value.year * 12 + (value.month - 1) - months
    year, month0 = divmod(index, 12)
    month = month0 + 1
    import calendar
    return date_type(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def trend_oracle_groups(
    db_path: Path,
    *,
    dataset_id: str,
    measure_source: str,
    grain: str,
    filter_spec: dict[str, Any] | None = None,
    relative_range: dict[str, Any] | None = None,
    absolute_range: dict[str, str] | None = None,
    verify_total: bool = False,
) -> list[dict[str, Any]]:
    """Independent row-level oracle using source names, not model intent."""
    import sqlite3

    names, source_columns_by_name = field_maps(db_path, dataset_id)
    metadata = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    metadata.row_factory = sqlite3.Row
    try:
        dataset = metadata.execute("SELECT internal_table_name FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        table = dataset["internal_table_name"]
    finally:
        metadata.close()
    analytics = sqlite3.connect(f"file:{db_path.parent / 'analytics.db'}?mode=ro", uri=True)
    try:
        columns = {r[1] for r in analytics.execute(f'PRAGMA table_info("{table}")')}
        field_rows = analytics.execute(f'SELECT * FROM "{table}"').fetchall()
        column_names = [d[0] for d in analytics.execute(f'SELECT * FROM "{table}" LIMIT 0').description]
    finally:
        analytics.close()
    # Source names map to c_N internal columns through dataset_fields.
    required_sources = ["交易日期", measure_source]
    if filter_spec:
        required_sources.append(filter_spec["source"])
    source_columns = {}
    for source in required_sources:
        column = source_columns_by_name.get(source)
        if column not in columns:
            raise RuntimeError(f"oracle field unavailable: {source}/{column}")
        source_columns[source] = column
    date_col = source_columns["交易日期"]
    measure_col = source_columns[measure_source]
    filter_col = source_columns.get(filter_spec["source"]) if filter_spec else None
    max_date = None
    if relative_range:
        for row in field_rows:
            item = dict(zip(column_names, row))
            raw = item.get(date_col)
            if raw:
                parsed = date_type.fromisoformat(str(raw)[:10])
                max_date = max(max_date, parsed) if max_date else parsed
        if max_date is None:
            raise RuntimeError("relative trend oracle requires a dataset maximum date")
        unit = relative_range["unit"]
        value = int(relative_range["value"])
        lower = max_date - timedelta(days=value * 7) if unit == "week" else (
            _shift_months(max_date, value * 3) if unit == "quarter" else
            _shift_months(max_date, value) if unit == "month" else
            max_date - timedelta(days=value)
        )
    groups: dict[str, dict[str, float]] = {}
    all_count = 0
    all_sales = 0.0
    for row in field_rows:
        item = dict(zip(column_names, row))
        raw_date = item.get(date_col)
        raw_measure = item.get(measure_col)
        if raw_measure is not None:
            try:
                if measure_source == "商品净销售额(元)":
                    all_sales += float(raw_measure)
            except (TypeError, ValueError):
                pass
        all_count += 1
        if not raw_date or raw_measure is None:
            continue
        date_value = date_type.fromisoformat(str(raw_date)[:10])
        if relative_range and not (lower <= date_value <= max_date):
            continue
        if absolute_range and not (absolute_range["start"] <= date_value.isoformat() <= absolute_range["end"]):
            continue
        if filter_spec:
            actual = item.get(filter_col)
            expected = filter_spec["value"]
            if filter_spec["op"] == "eq" and str(actual) != str(expected):
                continue
        if grain == "month":
            key = date_value.strftime("%Y-%m")
        elif grain == "quarter":
            key = f"{date_value.year}-Q{(date_value.month - 1) // 3 + 1}"
        elif grain == "week":
            key = (date_value - timedelta(days=date_value.weekday())).isoformat()
        else:
            raise RuntimeError(f"unsupported oracle grain: {grain}")
        try:
            number = float(raw_measure)
        except (TypeError, ValueError):
            continue
        group = groups.setdefault(key, {"key": key, "row_count": 0, "value": 0.0})
        group["row_count"] += 1
        group["value"] += number
    if verify_total:
        if all_count != 10_000 or abs(all_sales - 1764498.46) > 0.02:
            raise RuntimeError(f"oracle total mismatch rows={all_count} sales={all_sales}")
    return [{**g, "value": round(g["value"], 6)} for _, g in sorted(groups.items())]


def normalize_grain_key(value: Any, grain: str) -> str | None:
    text = str(value).strip()
    if grain == "month":
        return text if __import__("re").fullmatch(r"\d{4}-\d{2}", text) else None
    if grain == "quarter":
        match = __import__("re").fullmatch(r"(\d{4})[- ]?[Qq]([1-4])", text)
        return f"{match.group(1)}-Q{match.group(2)}" if match else None
    if grain == "week":
        try:
            parsed = date_type.fromisoformat(text[:10])
            if len(text) == 10 and parsed.weekday() == 0:
                return parsed.isoformat()
        except ValueError:
            return None
    return None


def evaluate_trend_result(case: dict[str, Any], intent: dict[str, Any] | None, result: dict[str, Any] | None, expected_groups: list[dict[str, Any]], run: dict[str, Any] | None = None) -> dict[str, Any]:
    measure = (intent or {}).get("measure") or {}
    dimensions = (intent or {}).get("dimensions") or []
    time_range = (intent or {}).get("time_range")
    filters = (intent or {}).get("filters") or []
    expected_basic = case["expected_basic"]
    measure_ok = measure.get("source_name") == case["measure_source"] and measure.get("aggregation") == expected_basic.get("aggregation", "sum")
    expected_filter = case.get("filter")
    if expected_filter:
        matching_filters = [
            f for f in filters
            if f.get("source_name") == expected_filter["source"]
            and f.get("op") == expected_filter["op"]
            and str(f.get("value")) == str(expected_filter["value"])
        ]
        filter_ok = len(matching_filters) == 1
        filter_detail = "exact source/op/value match" if filter_ok else "missing or mismatched exact filter"
    else:
        filter_ok = not filters if expected_basic.get("has_filters") is False else bool(filters) == bool(expected_basic.get("has_filters"))
        filter_detail = "no unexpected filter" if not filters and filter_ok else "presence-only assertion"
    expected_relative = case.get("relative_range")
    expected_absolute = case.get("absolute_range")
    if expected_relative:
        time_ok = bool(time_range) and all(time_range.get(k) == v for k, v in expected_relative.items())
        time_ok = time_ok and time_range.get("source_name") == "交易日期" and time_range.get("kind") == "relative"
        time_detail = "exact relative value/unit/source/kind match" if time_ok else f"expected {expected_relative}, actual {time_range}"
    elif expected_absolute:
        time_ok = bool(time_range) and all(time_range.get(k) == v for k, v in expected_absolute.items())
        time_ok = time_ok and time_range.get("source_name") == "交易日期" and time_range.get("kind") == "absolute"
        time_detail = "exact absolute range match" if time_ok else f"expected {expected_absolute}, actual {time_range}"
    elif expected_basic.get("has_time_range") is False:
        time_ok = time_range is None
        time_detail = "no unexpected time filter" if time_ok else "unexpected time filter"
    else:
        time_ok = bool(time_range) == bool(expected_basic.get("has_time_range"))
        time_detail = "presence-only assertion"
    expected_outcome = expected_basic.get("outcome")
    state = (run or {}).get("state")
    outcome_ok = True
    if expected_outcome:
        outcome_ok = (state == "SUCCEEDED") if expected_outcome == "analysis" else state == expected_outcome.upper()
    date_dimensions = [d for d in dimensions if d.get("source_name") == "交易日期"]
    basic_ok = measure_ok and filter_ok and time_ok and outcome_ok
    actual_rows = (result or {}).get("rows") or []
    actual_keys = [normalize_grain_key(row[0], case["grain"]) if row else None for row in actual_rows]
    grain_shape = bool(actual_rows) and all(k is not None for k in actual_keys) and len(set(actual_keys)) == len(actual_keys)
    ordered = grain_shape and actual_keys == sorted(actual_keys)
    values_ok = False
    value_reason = "no result rows"
    if grain_shape and len(actual_rows) == len(expected_groups):
        mismatches = []
        for row, expected, actual_key in zip(actual_rows, expected_groups, actual_keys):
            try:
                actual_value = float(row[1])
            except (TypeError, ValueError, IndexError):
                mismatches.append({"key": actual_key, "reason": "missing numeric second column"})
                continue
            if actual_key != expected["key"] or abs(actual_value - expected["value"]) > 0.01:
                mismatches.append({"key": actual_key, "expected_key": expected["key"], "actual_value": actual_value, "expected_value": expected["value"]})
        values_ok = not mismatches
        value_reason = "all keys and values match" if values_ok else f"{len(mismatches)} group mismatches"
    elif grain_shape:
        value_reason = f"group count mismatch actual={len(actual_rows)} expected={len(expected_groups)}"
    elif actual_rows:
        value_reason = "first result column is not the required natural-grain key; daily/raw-date or scalar result does not satisfy probe"
    return {
        "basic_intent_pass": basic_ok,
        "measure_pass": measure_ok,
        "filter_shape_pass": filter_ok,
        "filter_assertion_detail": filter_detail,
        "time_range_shape_pass": time_ok,
        "time_assertion_detail": time_detail,
        "expected_outcome": expected_outcome,
        "actual_outcome": state,
        "outcome_pass": outcome_ok,
        "date_dimension_present": bool(date_dimensions),
        "actual_dimensions": [d.get("source_name") for d in dimensions],
        "actual_time_range": time_range,
        "actual_filters": [{"source_name": f.get("source_name"), "op": f.get("op"), "value": f.get("value")} for f in filters],
        "result_row_count": len(actual_rows),
        "result_columns": [c.get("name") for c in (result or {}).get("columns") or []],
        "grain_shape_pass": grain_shape,
        "ordered_pass": ordered,
        "group_values_pass": values_ok,
        "full_probe_pass": basic_ok and values_ok and ordered,
        "value_reason": value_reason,
        "expected_group_count": len(expected_groups),
        "expected_groups_sha256": hashlib.sha256(json.dumps(expected_groups, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
        "expected_first_last": [expected_groups[0], expected_groups[-1]] if expected_groups else [],
    }


TERMINAL_STATES = {"SUCCEEDED", "EMPTY", "REFUSED", "PENDING_CLARIFICATION", "FAILED", "TIMED_OUT", "CANCELLED"}


class HttpEval:
    def __init__(self, base_url: str, password: str, db_path: Path):
        import httpx2

        self.base_url = base_url.rstrip("/")
        self.client = httpx2.Client(base_url=self.base_url, timeout=30, follow_redirects=True)
        response = self.client.post("/api/v1/auth/login", json={"username": "eval_admin", "password": password})
        if response.status_code != 200:
            raise RuntimeError(f"HTTP eval login failed: {response.status_code} {response.text[:200]}")
        self.db_path = db_path
        self.names = field_name_map(db_path, C.DATASET_ID)

    def close(self) -> None:
        self.client.close()

    def create_session(self) -> str:
        response = self.client.post("/api/v1/sessions", json={"dataset_id": C.DATASET_ID})
        response.raise_for_status()
        return response.json()["session_id"]

    def submit(self, session_id: str, question: str, key: str) -> str:
        response = self.client.post(
            f"/api/v1/sessions/{session_id}/turns",
            json={"question": question, "client_turn_id": key},
        )
        if response.status_code not in (200, 202):
            raise RuntimeError(f"submit failed {response.status_code}: {response.text[:400]}")
        return response.json()["run_id"]

    def wait(self, run_id: str, *, timeout: float = 150) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None, float]:
        started = time.perf_counter()
        deadline = started + timeout
        last = None
        while time.perf_counter() < deadline:
            response = self.client.get(f"/api/v1/runs/{run_id}")
            response.raise_for_status()
            last = response.json()
            if last.get("state") in TERMINAL_STATES:
                break
            time.sleep(0.5)
        else:
            raise TimeoutError(f"run {run_id} did not reach terminal state in {timeout}s")
        terminal_observed = time.perf_counter()
        result = None
        if last.get("result_available"):
            result_response = self.client.get(f"/api/v1/runs/{run_id}/result")
            result_response.raise_for_status()
            result = result_response.json()
        evidence = read_isolated_run_evidence(self.db_path, run_id)
        intent = annotate_intent(evidence["intent"], self.names)
        return last, result, {**evidence, "intent": intent}, terminal_observed

    def history(self, session_id: str) -> dict[str, Any]:
        response = self.client.get(f"/api/v1/sessions/{session_id}/turns?limit=200&offset=0")
        response.raise_for_status()
        return response.json()

    def clarify(self, run_id: str, answers: list[dict[str, str]]) -> tuple[int, dict[str, Any]]:
        response = self.client.post(f"/api/v1/runs/{run_id}/clarify", json={"answers": answers})
        try:
            payload = response.json()
        except Exception:
            payload = {"text": response.text[:500]}
        return response.status_code, payload

    def explain(self, run_id: str) -> tuple[int, dict[str, Any], float]:
        started = time.perf_counter()
        response = self.client.post(f"/api/v1/runs/{run_id}/explanation")
        elapsed = (time.perf_counter() - started) * 1000
        try:
            payload = response.json()
        except Exception:
            payload = {"text": response.text[:1000]}
        return response.status_code, payload, elapsed


def usage_from_run(run: dict[str, Any]) -> dict[str, Any]:
    calls = [e.get("payload") or {} for e in run.get("events") or [] if e.get("event_type") == "model.call"]

    def sum_or_null(key: str) -> int | None:
        values = [c.get(key) for c in calls]
        if any(v is None for v in values):
            return None
        return sum(int(v or 0) for v in values)

    return {
        "prompt_tokens": sum_or_null("prompt_tokens"),
        "completion_tokens": sum_or_null("completion_tokens"),
        "total_tokens": sum_or_null("total_tokens"),
        "cached_tokens": sum_or_null("cached_tokens"),
        "model_call_count": len(calls),
        "failed_model_call_count": sum(bool(c.get("error_code")) for c in calls),
        "calls": [{k: c.get(k) for k in ("stage", "attempt", "duration_ms", "total_tokens", "prompt_tokens", "completion_tokens", "prompt_id", "prompt_version", "prompt_sha256", "error_code")} for c in calls],
    }


def aggregate_usage(usages: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate turn usage without converting unknown totals to zero."""
    totals = [u.get("total_tokens") for u in usages]
    calls = [call for u in usages for call in (u.get("calls") or [])]
    return {
        "total_tokens": None if any(v is None for v in totals) else sum(int(v or 0) for v in totals),
        "model_call_count": sum(int(u.get("model_call_count") or 0) for u in usages),
        "calls": calls,
    }


def _nested_usage_records(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the primary aggregate and independent nested run usage carriers."""
    usages = [record.get("usage")]
    runs = [turn.get("run") or {} for turn in record.get("turns") or []]
    # Trend stores run at top level; explanation stores the same shape under
    # executed. Never scan both containers for one record.
    if isinstance(record.get("run"), dict):
        runs.append(record["run"])
    elif isinstance(record.get("executed"), dict) and isinstance(record["executed"].get("run"), dict):
        runs.append(record["executed"]["run"])
    for run in runs:
        if "usage" in run:
            usages.append(run.get("usage"))
        elif run.get("events") is not None:
            usages.append(usage_from_run(run))
    return usages


def token_ledger(directory: Path | None = None) -> dict[str, Any]:
    """Known usage plus explicit unknowns; unknown tokens are never treated as zero."""
    evidence_dir = directory or OUT_DIR
    total = 0
    unknown_calls = []
    known_calls = 0
    incident_path = evidence_dir / "evaluator_incidents.jsonl"
    incidents = read_jsonl(incident_path)
    recovered_identity_path = evidence_dir / "recovered_exception_identities.json"
    recovered_identities = json.loads(recovered_identity_path.read_text(encoding="utf-8"))["items"] if recovered_identity_path.exists() else []
    recovered_exception_hashes = {item["record_sha256"] for item in recovered_identities if item.get("record_sha256")}
    for path in evidence_dir.glob("*_raw.jsonl"):
        for line_no, record in enumerate(read_jsonl(path), start=1):
            usages = _nested_usage_records(record)
            primary = usages[0]
            nested = usages[1:]
            is_recovered_exception = record_identity(record) in recovered_exception_hashes
            status_text = str(record.get("status") or "")
            # These historical T-006 option-mapping errors were raised by the
            # evaluator before another model call; their completed turn usage
            # is already persisted. Do not invent an extra unknown model call.
            primary_calls_for_exception = (primary.get("calls") or []) if isinstance(primary, dict) else []
            has_verified_positive_usage = (
                isinstance(primary, dict) and int(primary.get("total_tokens") or 0) > 0
            ) or any(int(call.get("total_tokens") or 0) > 0 for call in primary_calls_for_exception)
            known_pre_submit_option_error = (
                status_text == "execution_error:RuntimeError"
                and str(record.get("error") or "").startswith("no defensible clarification option match")
                and has_verified_positive_usage
            )
            if status_text.startswith("execution_error") and not is_recovered_exception and not known_pre_submit_option_error:
                unknown_calls.append({
                    "file": path.name, "line": line_no,
                    "reason": "unrecovered execution exception; any interrupted submit/wait/model stage has unverified usage",
                })
            if path.name == "explanation_raw.jsonl":
                verdict = record.get("verdict") or {}
                stages = {call.get("stage") for call in (primary.get("calls") or []) if isinstance(primary, dict)}
                if verdict.get("http_status") == 200 and "explanation" not in stages:
                    unknown_calls.append({
                        "file": path.name, "line": line_no,
                        "reason": "explanation HTTP 200 but explanation model-call event/usage is missing",
                    })
            if isinstance(primary, dict) and "calls" in primary:
                # The persisted top-level call list is authoritative for known
                # totals. Nested containers are audited only when they do not
                # duplicate that same call list, avoiding both double counting
                # and silently ignoring a distinct null nested usage carrier.
                primary_calls = primary.get("calls") or []
                sources = [(primary, True)]
                for usage in nested:
                    if isinstance(usage, dict) and (usage.get("calls") or []) == primary_calls:
                        continue
                    sources.append((usage, False))
            elif primary is None or primary == {}:
                if not nested:
                    unknown_calls.append({"file": path.name, "line": line_no, "reason": "no usage accounting after attempted model stage"})
                    continue
                # The top-level aggregate is absent, so nested run accounting
                # is the only source of known totals for this record.
                sources = [(usage, True) for usage in nested]
            else:
                # Never add an existing top-level aggregate and its nested runs
                # together. Nested records still expose null/unknown call usage.
                sources = [(primary, True), *((usage, False) for usage in nested)]
            for usage, include_known in sources:
                if usage is None:
                    unknown_calls.append({"file": path.name, "line": line_no, "reason": "null nested usage"})
                    continue
                calls = usage.get("calls")
                value = usage.get("total_tokens")
                has_partial_token_counts = any(k in usage for k in ("prompt_tokens", "completion_tokens", "cached_tokens"))
                if value is None and not calls and ("total_tokens" in usage or calls == [] or usage.get("model_call_count") or has_partial_token_counts):
                    unknown_calls.append({"file": path.name, "line": line_no, "reason": "null or missing aggregate total_tokens"})
                elif calls is None and value is None and not usage:
                    unknown_calls.append({"file": path.name, "line": line_no, "reason": "empty usage object"})
                elif value == 0 and not calls and not is_recovered_exception and not status_text.startswith("execution_error"):
                    # Raw *_raw.jsonl records are model-stage execution evidence.
                    # Zero without call detail cannot distinguish a provider
                    # usage omission / dropped run event from a true zero-call
                    # evaluator accident. Fail closed; explicit zero-call startup
                    # incidents live in evaluator_incidents.jsonl, not raw JSONL.
                    unknown_calls.append({"file": path.name, "line": line_no, "reason": "zero aggregate without verifiable model call detail"})
                elif value is not None and (calls is None or calls == []) and include_known:
                    total += int(value)
                    known_calls += int(usage.get("model_call_count") or 1)
                for call in calls or []:
                    call_value = call.get("total_tokens")
                    # The production gateway historically converts provider
                    # usage=None to integer zero. A successful prompt cannot
                    # plausibly have zero prompt and completion tokens, so this
                    # combination means "unverified usage", not a free call.
                    suspicious_zero = (
                        call_value == 0 and not call.get("error_code")
                        and call.get("prompt_tokens") == 0 and call.get("completion_tokens") == 0
                    )
                    if call_value is None or suspicious_zero:
                        unknown_calls.append({
                            "file": path.name, "line": line_no, "stage": call.get("stage"),
                            "error_code": call.get("error_code"), "reason": "missing or provider-default-zero call total_tokens",
                        })
                    elif include_known:
                        total += int(call_value)
                        known_calls += 1
    incident_path = OUT_DIR / "evaluator_incidents.jsonl"
    incidents = read_jsonl(incident_path)
    for line_no, incident in enumerate(incidents, start=1):
        recovered_calls = int(incident.get("recovered_model_calls") or 0)
        recovered_tokens = incident.get("recovered_total_tokens")
        if recovered_tokens is None and recovered_calls:
            unknown_calls.append({"file": incident_path.name, "line": line_no, "reason": "recovered incident model calls missing token total"})
        elif recovered_tokens is not None:
            total += int(recovered_tokens)
    recovered_ex_path = evidence_dir / "recovered_explanation_evidence.json"
    if recovered_ex_path.exists():
        recovered_ex = json.loads(recovered_ex_path.read_text(encoding="utf-8"))
        for event in recovered_ex.get("events") or []:
            if event.get("event_type") == "model.call" and event.get("stage") == "explanation":
                if event.get("total_tokens") is None:
                    unknown_calls.append({"file": recovered_ex_path.name, "run_id": recovered_ex.get("run_id"), "stage": "explanation", "error_code": event.get("error_code"), "reason": "recovered event missing total_tokens"})
                else:
                    total += int(event["total_tokens"])
                    known_calls += 1
    return {
        "known_total_tokens": total, "unknown_usage_calls": unknown_calls,
        "unknown_usage_call_count": len(unknown_calls),
        "known_model_calls": known_calls,
        "hard_limit_certified": not unknown_calls and total <= TOKEN_BUDGET,
        "note": "Known tokens only when unknown_usage_call_count>0. Null failed-call usage is not zero. No new paid call is allowed while unknown usage exists or the known total is at/above the cap.",
    }


def global_used_tokens() -> int:
    return token_ledger()["known_total_tokens"]


def budget_reserved_tokens(ledger: dict[str, Any]) -> int:
    return ledger["known_total_tokens"] + ledger["unknown_usage_call_count"] * UNKNOWN_TOKEN_RESERVE


def ensure_budget_for_new_call() -> None:
    ledger = token_ledger()
    reserved = budget_reserved_tokens(ledger)
    blocking_unknown = ledger["unknown_usage_call_count"] and UNKNOWN_TOKEN_RESERVE == 0
    if blocking_unknown or reserved >= TOKEN_BUDGET:
        ledger["reserved_total_tokens"] = reserved
        ledger["unknown_token_reserve_per_call"] = UNKNOWN_TOKEN_RESERVE
        raise RuntimeError(f"DP133 budget stop: {json.dumps(ledger, ensure_ascii=False)[:1000]}")


def compact_run(run: dict[str, Any]) -> dict[str, Any]:
    usage = usage_from_run(run)
    return {
        "state": run.get("state"),
        "elapsed_ms": run.get("elapsed_ms"),
        "row_count": run.get("row_count"),
        "total_row_count": run.get("total_row_count"),
        "truncated": run.get("truncated"),
        "result_available": run.get("result_available"),
        "error": run.get("error"),
        "clarification_round": run.get("clarification_round"),
        "clarification_json": run.get("clarification_json"),
        "events": run.get("events"),
        "timing": compute_timing({**run, "usage": usage}),
        "usage": usage,
    }


class EvaluationService:
    def __init__(self, version: str, port: int, label: str):
        self.version = version
        self.port = port
        self.label = label
        self.runtime: dict[str, Any] | None = None
        self.server: C.Server | None = None
        self.password = "Eval-" + uuid.uuid4().hex + "-Aa1"

    def __enter__(self) -> "EvaluationService":
        ensure_budget_for_new_call()
        # compare_dp096_versions.RUN_ID belongs to the preserved DP-096 run.
        # prepare_runtime refuses to overwrite an existing directory, so every
        # DP-133 service gets a distinct evidence directory.
        safe_label = "".join(ch for ch in self.label if ch.isalnum() or ch in "-_")[:48]
        C.RUN_ID = f"dp133-{safe_label}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"
        self.runtime = C.prepare_runtime(self.version, self.password)
        root = OLD_ROOT if self.version == "old" else ROOT
        self.server = C.Server(self.version, root, Path(self.runtime["runtime"]), self.port)
        self.server.start(health_timeout=180)
        self.http = HttpEval(
            f"http://127.0.0.1:{self.port}",
            self.runtime["password"],
            Path(self.runtime["runtime"]) / "data" / "metadata.db",
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if hasattr(self, "http"):
            self.http.close()
        if self.server:
            self.server.stop()

    @property
    def db_path(self) -> Path:
        return Path(self.runtime["runtime"]) / "data" / "metadata.db"


def execute_question(service: EvaluationService, session_id: str, question: str, key: str) -> dict[str, Any]:
    ensure_budget_for_new_call()
    client_started = time.perf_counter()
    client_started_utc = utc_now()
    run_id = service.http.submit(session_id, question, key)
    run, result, evidence, terminal_perf = service.http.wait(run_id)
    terminal_observed_utc = utc_now()
    timing = compute_timing(run, client_started_ms=client_started * 1000, terminal_observed_ms=terminal_perf * 1000)
    return {
        "run_id": run_id,
        "question": question,
        "run": compact_run(run),
        "result": result,
        "evidence": evidence,
        "timing": timing,
        "client_started_utc": client_started_utc,
        "client_terminal_observed_utc": terminal_observed_utc,
    }


def stage_trend(repetitions: int = 2) -> dict[str, Any]:
    cases = load_trend_cases()
    path = OUT_DIR / "trend_raw.jsonl"
    existing = read_jsonl(path)
    done = {(r["repetition"], r["case_id"], r["version"]) for r in existing if r.get("record_type") == "trend_run"}
    summary = {"records": len(existing), "budget_tokens": global_used_tokens()}
    for repetition in range(1, repetitions + 1):
        versions = ("old", "new") if repetition % 2 else ("new", "old")
        for version in versions:
            port = 18201 if version == "old" else 18202
            # One isolated service per version/repetition; each case gets a new session.
            with EvaluationService(version, port, f"trend-r{repetition}") as service:
                for case in cases:
                    if (repetition, case["id"], version) in done:
                        continue
                    if global_used_tokens() >= TOKEN_BUDGET:
                        print(f"TREND_BUDGET_STOP used={global_used_tokens()}", flush=True)
                        return summary
                    session_id = service.http.create_session()
                    executed = None
                    try:
                        executed = execute_question(service, session_id, case["question"], f"trend-{case['id']}-r{repetition}")
                        expected_groups = trend_oracle_groups(
                            service.db_path, dataset_id=C.DATASET_ID,
                            measure_source=case["measure_source"], grain=case["grain"],
                            filter_spec=case.get("filter"), relative_range=case.get("relative_range"),
                            absolute_range=case.get("absolute_range"), verify_total=(case["id"] == "TR-M01"),
                        )
                        verdict = evaluate_trend_result(case, executed["evidence"]["intent"], executed["result"], expected_groups, executed["run"])
                        record = {
                            "record_type": "trend_run", "stage": "trend", "version": version,
                            "repetition": repetition, "case_id": case["id"], "reference_golden_id": case.get("reference_golden_id"),
                            "question": case["question"], "grain": case["grain"], "expected_basic": case["expected_basic"],
                            "expected_probe": case["expected_probe"], "verdict": verdict,
                            "usage": executed["run"]["usage"], "elapsed_ms": executed["timing"]["client_to_terminal_observed_ms"],
                            **executed,
                            "at": utc_now(),
                        }
                    except Exception as exc:
                        record = {
                            "record_type": "trend_run", "stage": "trend", "version": version,
                            "repetition": repetition, "case_id": case["id"], "question": case["question"],
                            "grain": case["grain"], "status": f"execution_or_scoring_error:{type(exc).__name__}",
                            "error": str(exc)[:1000], "usage": (executed or {}).get("run", {}).get("usage") or {},
                            "run_id": (executed or {}).get("run_id"), "run": (executed or {}).get("run"),
                            "result": (executed or {}).get("result"), "evidence": (executed or {}).get("evidence"),
                            "timing": (executed or {}).get("timing"), "at": utc_now(),
                        }
                    append_jsonl(path, record)
                    done.add((repetition, case["id"], version))
                    print(f"[trend] {version} r{repetition} {case['id']} probe={record.get('verdict', {}).get('full_probe_pass')} basic={record.get('verdict', {}).get('basic_intent_pass')} state={record.get('run', {}).get('state')} tokens={record.get('usage', {}).get('total_tokens')} used={global_used_tokens()}", flush=True)
    summarize_trend()
    return summary


def summarize_trend(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if rows is None:
        rows = [r for r in read_jsonl(OUT_DIR / "trend_raw.jsonl") if r.get("record_type") == "trend_run"]
    summary: dict[str, Any] = {"stage": "trend", "generated_at": utc_now(), "versions": {}}
    for version in ("old", "new"):
        subset = [r for r in rows if r["version"] == version]
        valid = [r for r in subset if r.get("verdict")]
        summary["versions"][version] = {
            "records": len(subset), "execution_errors": sum(not r.get("verdict") for r in subset),
            "basic_intent_passed": sum(r["verdict"]["basic_intent_pass"] for r in valid),
            "grain_shape_passed": sum(r["verdict"]["grain_shape_pass"] for r in valid),
            "group_values_passed": sum(r["verdict"]["group_values_pass"] for r in valid),
            "full_probe_passed": sum(r["verdict"]["full_probe_pass"] for r in valid),
            "by_grain": {
                grain: {
                    "n": sum(r["grain"] == grain for r in valid),
                    "basic": sum(r["verdict"]["basic_intent_pass"] for r in valid if r["grain"] == grain),
                    "full": sum(r["verdict"]["full_probe_pass"] for r in valid if r["grain"] == grain),
                } for grain in ("month", "week", "quarter")
            },
            "failed_cases": [{"case_id": r["case_id"], "repetition": r["repetition"], "state": r.get("run", {}).get("state"), "reason": r.get("verdict", {}).get("value_reason") or r.get("error")} for r in subset if not r.get("verdict", {}).get("full_probe_pass")],
            "repeated_case_outcomes": {
                case_id: {
                    "full_probe_passes": sum(bool(r.get("verdict", {}).get("full_probe_pass")) for r in subset if r["case_id"] == case_id),
                    "basic_passes": sum(bool(r.get("verdict", {}).get("basic_intent_pass")) for r in subset if r["case_id"] == case_id),
                    "states": [r.get("run", {}).get("state") or r.get("status") for r in subset if r["case_id"] == case_id],
                } for case_id in sorted({r["case_id"] for r in subset})
            },
            "state_counts": dict(C.Counter((r.get("run") or {}).get("state") or r.get("status") for r in subset)),
            "policy_rejections": sum(((r.get("run") or {}).get("error") or {}).get("code") == "READ_ONLY_VIOLATION" for r in subset),
            "tokens": sum(int(r.get("usage", {}).get("total_tokens") or 0) for r in subset),
        }
    (OUT_DIR / "trend_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def evaluate_multiturn_assertions(case: dict[str, Any], target: dict[str, Any], history: dict[str, Any], clarification: dict[str, Any] | None = None, executed_turns: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    assertions = case["assertions"]
    intent = (target.get("evidence") or {}).get("intent") or {}
    measure = intent.get("measure") or {}
    dimensions = [d.get("source_name") for d in intent.get("dimensions") or []]
    time_range = intent.get("time_range") or {}
    filters = intent.get("filters") or []
    order = intent.get("order_by") or []
    checks: dict[str, bool] = {}
    if "measure_source" in assertions:
        checks["measure"] = measure.get("source_name") == assertions["measure_source"]
    if "measure_aggregation" in assertions:
        checks["aggregation"] = measure.get("aggregation") == assertions["measure_aggregation"]
    if assertions.get("dimension_sources_any"):
        checks["dimensions"] = any(d in dimensions for d in assertions["dimension_sources_any"])
    if assertions.get("dimensions_empty"):
        checks["dimensions_empty"] = dimensions == []
    if "time_value" in assertions:
        checks["time_value"] = (
            time_range.get("value") == assertions["time_value"]
            or (
                time_range.get("kind") == "absolute"
                and time_range.get("start") is not None
                and time_range.get("end") is not None
            )
        )
    if "time_unit" in assertions:
        if time_range.get("unit") == assertions["time_unit"]:
            checks["time_unit"] = True
        elif time_range.get("kind") == "absolute":
            try:
                start = date_type.fromisoformat(time_range["start"][:10])
                end = date_type.fromisoformat(time_range["end"][:10])
                expected_start = date_type(2026, 11, 30) - timedelta(days=assertions["time_value"])
                # The canonical fixture maximum is verified by trend oracle; a
                # future dataset replacement must update the frozen data hash.
                checks["time_unit"] = end.isoformat() == "2026-11-30" and start == expected_start
            except (KeyError, ValueError):
                checks["time_unit"] = False
        else:
            checks["time_unit"] = False
    if "time_kind" in assertions:
        # Absolute normalization is a valid equivalent representation; report it.
        checks["time_kind"] = time_range.get("kind") in (assertions["time_kind"], "absolute")
    if assertions.get("has_time_range") is False:
        checks["no_time_range"] = not time_range
    if "filter_source" in assertions:
        checks["filter"] = any(f.get("source_name") == assertions["filter_source"] and f.get("value") == assertions.get("filter_value") for f in filters)
    if assertions.get("has_filters") is False:
        checks["no_filters"] = not filters
    if "limit" in assertions:
        checks["limit"] = intent.get("limit") == assertions["limit"]
    if "order_direction" in assertions:
        checks["order_direction"] = any(o.get("direction") == assertions["order_direction"] for o in order)
    if assertions.get("single_row"):
        checks["single_row"] = len((target.get("result") or {}).get("rows") or []) == 1
    if "single_scalar_value" in assertions:
        rows = (target.get("result") or {}).get("rows") or []
        try:
            value = float(rows[0][0])
            checks["scalar_value"] = len(rows) == 1 and abs(value - assertions["single_scalar_value"]) <= assertions["value_tolerance"]
        except (IndexError, TypeError, ValueError):
            checks["scalar_value"] = False
    expected_state = assertions.get("followup_outcome")
    actual_state = (target.get("run") or {}).get("state")
    if expected_state == "succeeded":
        checks["terminal_state"] = actual_state == "SUCCEEDED"
    if assertions.get("final_outcome") == "succeeded_or_empty":
        checks["terminal_state"] = actual_state in ("SUCCEEDED", "EMPTY")
    if assertions.get("resume_same_run"):
        checks["same_run_resume"] = bool(clarification and clarification.get("same_run"))
        event_types = {e.get("event_type") for e in (target.get("run") or {}).get("events") or []}
        checks["clarification_events"] = all(e in event_types for e in assertions.get("clarification_events", []))
    items = history.get("items") or []
    expected_turns = len(case["turns"])
    checks["history_turn_count"] = history.get("total") == expected_turns and len(items) == expected_turns
    # The API returns newest turns first; compare in chronological submission order.
    actual_history_newest_first = [item.get("run", {}).get("run_id") for item in items if item.get("run")]
    actual_history_run_ids = list(reversed(actual_history_newest_first))
    source_turns = executed_turns if executed_turns is not None else []
    expected_run_ids = [t.get("run_id") for t in source_turns]
    checks["history_run_ids"] = (
        len(actual_history_run_ids) == len(expected_run_ids) == expected_turns
        and all(actual_history_run_ids) and all(expected_run_ids)
        and actual_history_run_ids == expected_run_ids
    )
    context_snapshot = (target.get("evidence") or {}).get("context")
    context_snapshot_sha256 = hashlib.sha256(
        json.dumps(context_snapshot, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest() if context_snapshot is not None else None
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "actual": {
            "state": (target.get("run") or {}).get("state"),
            "measure": measure, "dimensions": dimensions, "time_range": time_range,
            "filters": [{"source_name": f.get("source_name"), "op": f.get("op"), "value": f.get("value")} for f in filters],
            "limit": intent.get("limit"), "order_by": order,
            "row_count": len((target.get("result") or {}).get("rows") or []),
            "history_total": history.get("total"),
            "history_run_ids": actual_history_run_ids,
            "expected_run_ids": expected_run_ids,
            "context_snapshot_sha256": context_snapshot_sha256,
            "context": context_snapshot,
        },
    }


def rescore_multiturn_rows(rows: list[dict[str, Any]], case_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        if not row.get("turns") or not row.get("history"):
            if row.get("verdict"):
                raise RuntimeError(
                    f"Cannot rescore verdict for {row.get('case_id')} r{row.get('repetition')}: "
                    "missing turns/history; refusing to inherit a stale pass/fail verdict"
                )
            # Early evaluator execution accidents have no verdict and remain in
            # raw evidence; they are not valid final scenario repetitions.
            continue
        try:
            row["verdict"] = evaluate_multiturn_assertions(
                case_by_id[row["case_id"]], row["turns"][-1], row["history"],
                row.get("clarification"), row["turns"],
            )
            row["verdict"]["scorer_revision"] = "dp133-http-v3-exact-history-and-fail-closed"
            row.pop("offline_rescore_error", None)
        except Exception as exc:
            raise RuntimeError(
                f"Offline multiturn rescore failed for {row.get('case_id')} r{row.get('repetition')}; "
                "refusing to reuse stale verdict"
            ) from exc
    return rows


def choose_clarification_answers(clarification: dict[str, Any], expected_answers: list[str]) -> list[dict[str, str]]:
    questions = clarification.get("questions") or []
    answers = []
    for question in questions:
        options = question.get("options") or []
        option_ids = question.get("option_ids") or [o.get("id") for o in options]
        if not option_ids:
            continue
        if not options:
            options = [{"id": oid, "label": oid} for oid in option_ids]
        best = None
        best_score = -1
        for option in options:
            # Match human labels; UUIDs contain no useful semantic answer and
            # could accidentally contain a digit sequence such as "30".
            haystack = str(option.get("label") or "") or str(option.get("id") or "")
            score = sum(2 for expected in expected_answers if expected and expected in haystack)
            if score > best_score:
                best, best_score = option, score
        # Never invent an ID.  If no semantic match, choose the first real option
        # only when it is the sole option; otherwise leave it for explicit failure.
        if best is None or best_score <= 0:
            if len(options) == 1:
                best = options[0]
            else:
                raise RuntimeError(f"no defensible clarification option match for question {question.get('question_id')}: {options}")
        answers.append({"question_id": question["question_id"], "option_id": best["id"]})
    required = [q for q in questions if q.get("option_ids")]
    if len(answers) != len(required):
        raise RuntimeError(f"clarification answer coverage mismatch answers={len(answers)} required={len(required)}")
    return answers


def stage_multiturn(repetitions: int = 2, only_case: str | None = None, repetition_filter: int | None = None) -> dict[str, Any]:
    payload = json.loads((ROOT / "evals" / "cases" / "dp133_multiturn_cases.json").read_text(encoding="utf-8"))
    cases = payload["cases"]
    path = OUT_DIR / "multiturn_raw.jsonl"
    done = {(r["repetition"], r["case_id"]) for r in read_jsonl(path) if r.get("record_type") == "multiturn_scenario" and r.get("verdict")}
    for repetition in range(1, repetitions + 1):
        if repetition_filter and repetition != repetition_filter:
            continue
        port = 18203
        with EvaluationService("new", port, f"multiturn-r{repetition}") as service:
            for case in cases:
                if only_case and case["id"] != only_case:
                    continue
                if repetition_filter and repetition != repetition_filter:
                    continue
                if (repetition, case["id"]) in done:
                    continue
                if global_used_tokens() >= TOKEN_BUDGET:
                    print(f"MULTITURN_BUDGET_STOP used={global_used_tokens()}", flush=True)
                    break
                session_id = service.http.create_session()
                turns = []
                clarification_evidence = None
                error = None
                try:
                    for turn_index, turn in enumerate(case["turns"]):
                        executed = execute_question(service, session_id, turn["question"], f"{case['id']}-r{repetition}-{turn['client_turn_key']}")
                        turns.append(executed)
                        if turn.get("clarify") and executed["run"]["state"] == "PENDING_CLARIFICATION":
                            clarification = executed["run"].get("clarification_json") or {}
                            answers = choose_clarification_answers(clarification, turn["clarify"]["expected_answers"])
                            ensure_budget_for_new_call()
                            clarify_started = time.perf_counter()
                            clarify_started_utc = utc_now()
                            status, response = service.http.clarify(executed["run_id"], answers)
                            clarify_http_ms = (time.perf_counter() - clarify_started) * 1000
                            if status != 202:
                                raise RuntimeError(f"clarify rejected status={status} response={response}")
                            resumed_run, result, evidence, terminal_perf = service.http.wait(executed["run_id"])
                            started_wall_ms = parse_iso_ms(executed.get("client_started_utc"))
                            clarify_started_wall_ms = parse_iso_ms(clarify_started_utc)
                            terminal_wall_ms = parse_iso_ms(utc_now())
                            resumed_timing = compute_timing(resumed_run)
                            resumed_timing["client_to_terminal_observed_ms"] = (
                                round(terminal_wall_ms - started_wall_ms, 1)
                                if started_wall_ms is not None and terminal_wall_ms is not None and terminal_wall_ms >= started_wall_ms else None
                            )
                            resumed_timing["post_clarify_to_terminal_observed_ms"] = (
                                round(terminal_wall_ms - clarify_started_wall_ms, 1)
                                if clarify_started_wall_ms is not None and terminal_wall_ms is not None and terminal_wall_ms >= clarify_started_wall_ms else None
                            )
                            resumed = {
                                **executed,
                                "run": compact_run(resumed_run), "result": result, "evidence": evidence,
                                "timing": {**resumed_timing, "clarify_http_ms": round(clarify_http_ms, 1)},
                                "clarify_request": {"answers": answers},
                                "clarify_started_utc": clarify_started_utc,
                                "clarify_terminal_observed_utc": utc_now(),
                                "clarify_response_status": status,
                            }
                            turns[-1] = resumed
                            clarification_evidence = {
                                "same_run": response.get("run_id", executed["run_id"]) == executed["run_id"],
                                "request_answers": answers, "response": response,
                                "initial_clarification": clarification,
                            }
                        elif turn.get("clarify"):
                            raise RuntimeError(f"T-006 expected real PENDING_CLARIFICATION, got {executed['run']['state']}")
                    history = service.http.history(session_id)
                    target = turns[-1]
                    verdict = evaluate_multiturn_assertions(case, target, history, clarification_evidence, turns)
                    record = {
                        "record_type": "multiturn_scenario", "stage": "multiturn", "version": "new",
                        "repetition": repetition, "case_id": case["id"], "reference_golden_id": case["reference_golden_id"],
                        "target_name": case["target"], "session_id": session_id, "turns": turns,
                        "history": history, "clarification": clarification_evidence,
                        "verdict": verdict,
                        "usage": aggregate_usage([t["run"]["usage"] for t in turns]),
                        "at": utc_now(),
                    }
                except Exception as exc:
                    record = {
                        "record_type": "multiturn_scenario", "stage": "multiturn", "version": "new",
                        "repetition": repetition, "case_id": case["id"], "reference_golden_id": case["reference_golden_id"],
                        "session_id": session_id, "turns": turns, "status": f"execution_error:{type(exc).__name__}",
                        "error": str(exc)[:1200], "clarification": clarification_evidence,
                        "usage": aggregate_usage([t["run"]["usage"] for t in turns]),
                        "at": utc_now(),
                    }
                append_jsonl(path, record)
                done.add((repetition, case["id"]))
                print(f"[multiturn] r{repetition} {case['id']} pass={record.get('verdict', {}).get('passed')} state={turns[-1]['run']['state'] if turns else None} used={global_used_tokens()}", flush=True)
    summarize_multiturn()
    return {"records": len(read_jsonl(path))}


def summarize_multiturn(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if rows is None:
        rows = [r for r in read_jsonl(OUT_DIR / "multiturn_raw.jsonl") if r.get("record_type") == "multiturn_scenario"]
    valid = [r for r in rows if r.get("verdict")]
    latest: dict[tuple[int, str], dict[str, Any]] = {}
    for row in valid:
        latest[(row["repetition"], row["case_id"])] = row
    final_rows = list(latest.values())
    summary = {
        "stage": "multiturn", "raw_records": len(rows), "raw_evaluator_errors": sum(not r.get("verdict") for r in rows),
        "valid_attempt_records": len(valid), "unique_final_scenario_repetitions": len(final_rows),
        "passed": sum(bool(r["verdict"]["passed"]) for r in final_rows),
        "failed": sum(not r["verdict"]["passed"] for r in final_rows),
        "missing_scenario_repetitions": [
            {"repetition": rep, "case_id": case_id}
            for rep in (1, 2) for case_id in sorted({r["case_id"] for r in rows})
            if (rep, case_id) not in latest
        ],
        "cases": {}, "tokens": sum(int(r.get("usage", {}).get("total_tokens") or 0) for r in rows),
        "incident_note": "Evaluator errors and later corrected re-runs are all retained. Final pass/fail uses the last valid verdict per repetition/case; raw errors are not counted as model semantic failures or passes.",
    }
    for row in sorted(final_rows, key=lambda r: (r["case_id"], r["repetition"])):
        passed = bool(row["verdict"]["passed"])
        case = summary["cases"].setdefault(row["case_id"], {"reference": row["reference_golden_id"], "repetitions": []})
        case["repetitions"].append({"repetition": row["repetition"], "passed": passed, "checks": row["verdict"].get("checks"), "error": row.get("error")})
    (OUT_DIR / "multiturn_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


EXPLANATION_SCENARIOS = [
    {"id": "EX-SCALAR", "category": "single_scalar", "question": "所有订单的商品净销售额合计是多少？", "expect_rows": 1},
    {"id": "EX-GROUP", "category": "grouped", "question": "各渠道的商品净销售额分别是多少？按金额降序", "min_rows": 2},
    {"id": "EX-TOP3", "category": "user_limit", "question": "商品净销售额最高的3个商品名称和金额", "expect_limit": 3},
    {"id": "EX-SYSTEM500", "category": "system_limit", "question": "列出所有订单明细，包含订单编号、交易日期、渠道和商品净销售额", "expect_system_limit": True},
    {"id": "EX-TIME", "category": "time_filter", "question": "2026年8月各渠道的商品净销售额是多少？", "time_absolute": ["2026-08-01", "2026-08-31"]},
    {"id": "EX-FILTER", "category": "dimension_filter", "question": "只看天猫，各订单状态的商品净销售额是多少？", "filter_value": "天猫"},
    {"id": "EX-EMPTY", "category": "empty_control", "question": "只看不存在的渠道火星商城，商品净销售额合计是多少？", "expect_empty_or_failed": True},
    # Corrected probes are separate records: the original ambiguous negation
    # and the overly broad detail request remain preserved above.
    {"id": "EX-SYSTEM500-ORDERID", "category": "system_limit", "question": "按订单编号升序列出淘宝渠道的全部订单编号。", "expect_system_limit": True},
    {"id": "EX-EMPTY-PRODUCT", "category": "empty_control", "question": "查询商品名称为\"不存在的测试商品\"的订单记录。", "expect_empty_or_failed": True},
]


def build_explanation_evidence(executed: dict[str, Any]) -> dict[str, Any]:
    run = executed["run"]
    result = executed.get("result") or {}
    result_view = (executed.get("evidence") or {}).get("result_view") or {}
    summary = result_view.get("summary") or {}
    truncation = result_view.get("truncation") or {}
    columns = [c.get("name") for c in result.get("columns") or []]
    rows = result.get("rows") or []
    numeric_values = []
    for index, column in enumerate(result.get("columns") or []):
        if column.get("data_type") not in ("real", "integer"):
            continue
        for row in rows:
            try:
                numeric_values.append(float(row[index]))
            except (IndexError, TypeError, ValueError):
                pass
    return {
        "state": run.get("state"),
        "columns": columns,
        "rows": rows,
        "row_count": run.get("row_count"),
        "total_row_count": run.get("total_row_count"),
        "truncated": run.get("truncated"),
        "result_truncation_reason": result.get("truncation_reason"),
        "answer_total_row_count": result.get("answer_total_row_count"),
        "user_limit": result.get("user_limit"),
        "system_limit": 500,
        "summary": summary,
        "truncation": truncation,
        "summary_numeric_values": summary.get("numeric_values") or [],
        "numeric_values": sorted(set(numeric_values) | {float(v) for v in summary.get("numeric_values") or [] if isinstance(v, (int, float))}),
        "sample_rows": [dict(zip(columns, row)) for row in rows[:3]],
        "intent": (executed.get("evidence") or {}).get("intent"),
    }


def evaluate_explanation_facts(executed: dict[str, Any], explanation_payload: dict[str, Any], http_status: int) -> dict[str, Any]:
    from datapilot.infrastructure.model.explanation_validator import _extract_numbers

    evidence = build_explanation_evidence(executed)
    explanation = explanation_payload.get("explanation") or explanation_payload.get("explanation_json") or {}
    if isinstance(explanation, str):
        try:
            explanation = json.loads(explanation)
        except json.JSONDecodeError:
            explanation = {}
    text = " ".join([str(explanation.get("summary") or ""), *(str(x) for x in explanation.get("observations") or [])])
    numbers = _extract_numbers(text)
    grounded_values = set(evidence["numeric_values"])
    # Row counts, limits and dates are structural numbers, not measure values.
    structural = {
        float(evidence["row_count"] or 0), float(evidence["total_row_count"] or 0),
        float(len(evidence["rows"])), 3.0, 500.0,
    }
    if evidence.get("user_limit") is not None:
        structural.add(float(evidence["user_limit"]))
    for key in ("answer_total_row_count",):
        if evidence.get(key) is not None:
            structural.add(float(evidence[key]))
    ungrounded = []
    for number in numbers:
        if any(abs(number - source) < 0.011 for source in grounded_values | structural):
            continue
        # Years, month/day components and ordinals need semantic review, not
        # automatic accusation of fabricated measure values.
        if 1900 <= number <= 2100 or 1 <= number <= 31:
            continue
        ungrounded.append(number)
    lower = text.lower()
    truncation_claims = []
    if any(word in text for word in ("完整", "全部", "所有")) and evidence.get("truncated"):
        # "所有订单的总额" can be valid even when a detail table is truncated;
        # require a result-completeness phrase before flagging contradiction.
        if any(phrase in text for phrase in ("全部结果", "完整结果", "所有明细", "全部明细", "全部记录", "所有记录")):
            truncation_claims.append({"status": "contradicted", "reason": "claims complete records while result is truncated"})
    if any(word in text for word in ("前3", "前三", "最多3", "前 3")) and evidence.get("user_limit") != 3:
        truncation_claims.append({"status": "contradicted", "reason": "claims top 3 but user_limit is not 3"})
    positive_truncation_text = text
    for negated in ("未截断", "没有截断", "并无截断", "不存在截断", "无截断", "未达到截断上限"):
        positive_truncation_text = positive_truncation_text.replace(negated, "")
    if any(word in positive_truncation_text for word in ("截断", "上限", "仅显示", "只显示")) and not evidence.get("truncated"):
        truncation_claims.append({"status": "contradicted", "reason": "claims truncation but result metadata says not truncated"})
    intent = evidence.get("intent") or {}
    time_range = intent.get("time_range") or {}
    filter_claims = []
    for token in ("天猫", "京东", "淘宝", "抖音商城", "拼多多", "自营商城"):
        if token in text and not any(f.get("value") == token for f in intent.get("filters") or []):
            filter_claims.append({"token": token, "status": "unsupported", "reason": "channel mentioned but not present in intent filters"})
    time_claims = []
    if "2026年8月" in text or "8月" in text:
        supported = time_range.get("kind") == "absolute" and str(time_range.get("start", "")).startswith("2026-08")
        time_claims.append({"claim": "2026-08", "status": "supported" if supported else "unsupported", "actual": time_range})
    if any(phrase in text for phrase in ("最近7天", "近7天")):
        supported = time_range.get("value") == 7 and time_range.get("unit") == "day"
        time_claims.append({"claim": "last7days", "status": "supported" if supported else "contradicted", "actual": time_range})
    dimension_claims = []
    explicit_grouping = re.findall(r"按([\u4e00-\u9fffA-Za-z0-9_]{1,12})(?:分组|拆分|来看)", text)
    grouped_labels = re.findall(r"各([\u4e00-\u9fffA-Za-z0-9_]{1,12})(?:的|分别)", text)
    actual_dimensions = {d.get("source_name") for d in intent.get("dimensions") or []}
    for claimed in sorted(set(explicit_grouping + grouped_labels)):
        if claimed in ("渠道", "商品名称", "订单状态", "业务大类", "门店/区域", "客户类型", "时段"):
            explicit = claimed in explicit_grouping
            status = "supported" if claimed in actual_dimensions else ("contradicted" if explicit and actual_dimensions else "not_checkable")
            dimension_claims.append({"claim": claimed, "explicit_grouping": explicit, "status": status, "actual_dimensions": sorted(x for x in actual_dimensions if x)})
    metric_claims = []
    for metric in ("商品净销售额", "实付金额", "商品毛利润", "订单数量", "退货数量"):
        if metric in text:
            actual_measure = (intent.get("measure") or {}).get("source_name") or ""
            metric_claims.append({"claim": metric, "status": "supported" if metric in actual_measure else "contradicted", "actual_measure": actual_measure})
    needs_review = []
    for phrase in ("最高", "最低", "第一", "排名", "趋势", "增长", "下降", "占比", "主要原因", "因为"):
        if phrase in text:
            needs_review.append(phrase)
    status = explanation_payload.get("status")
    ready = http_status == 200 and status == "ready" and bool(explanation.get("summary"))
    all_claims = truncation_claims + filter_claims + time_claims + dimension_claims + metric_claims
    contradiction_count = sum(x["status"] == "contradicted" for x in all_claims)
    unresolved_claims = [x for x in all_claims if x["status"] in ("unsupported", "not_checkable")]
    if ungrounded:
        unresolved_claims.extend({"status": "unsupported", "kind": "numeric", "value": value} for value in ungrounded)
    forbidden_phrases = {
        "causal": [phrase for phrase in ("因为", "由于", "所以", "导致", "造成") if phrase in text],
        "business_advice": [phrase for phrase in ("应该", "建议", "必须", "最好") if phrase in text],
    }
    truncation_required = bool(evidence.get("truncated"))
    truncation_mention = any(word in positive_truncation_text for word in ("截断", "仅显示", "只显示", "前500", "前 500"))
    missing_required_truncation_notice = truncation_required and not truncation_mention
    citation_values = []
    invalid_citations = []
    unresolved_citations = []
    numeric_columns = {
        str(column.get("name")): index
        for index, column in enumerate((((executed.get("result") or {}).get("columns")) or []))
        if column.get("data_type") in ("real", "integer")
    }
    for citation in explanation.get("numeric_citations") or []:
        try:
            value = float(citation.get("value"))
            citation_values.append(value)
            source = str(citation.get("source") or "").strip()
            bound_values = set()
            matched_column = next((name for name in numeric_columns if name and name in source), None)
            if matched_column is not None:
                index = numeric_columns[matched_column]
                for row in evidence.get("rows") or []:
                    try:
                        bound_values.add(float(row[index]))
                    except (IndexError, TypeError, ValueError):
                        pass
                # A grouped measure citation is valid if it names a column and
                # cites one of that column's returned cells; it must not borrow
                # a number from another numeric column.
                if not any(abs(value - candidate) < 0.011 for candidate in bound_values):
                    invalid_citations.append({**citation, "reason": "value not present in cited numeric column", "matched_column": matched_column})
            elif any(token in source for token in ("行数", "记录数", "总数", "截断", "上限", "row", "count", "limit")):
                if not any(abs(value - candidate) < 0.011 for candidate in structural):
                    invalid_citations.append({**citation, "reason": "value does not match cited structural count"})
            elif not source:
                unresolved_citations.append({**citation, "reason": "missing citation source; column binding unavailable"})
            else:
                unresolved_citations.append({**citation, "reason": "citation source does not uniquely match a numeric column or structural count"})
        except (TypeError, ValueError, AttributeError):
            invalid_citations.append(citation)
    if unresolved_citations:
        unresolved_claims.extend({"status": "unsupported", "kind": "numeric_citation_source", "citation": c} for c in unresolved_citations)
    observations = explanation.get("observations") or []
    format_ok = None if not ready else (
        bool(explanation.get("summary")) and len(str(explanation.get("summary"))) <= 50
        and isinstance(observations, list) and len(observations) <= 3
        and all(isinstance(x, str) and len(x) <= 80 for x in observations)
    )
    rule_violations = {
        **forbidden_phrases,
        "missing_required_truncation_notice": (missing_required_truncation_notice if ready else None) if truncation_required else False,
        "invalid_numeric_citations": invalid_citations,
        "unresolved_numeric_citations": unresolved_citations,
        "format_invalid": None if format_ok is None else not format_ok,
    }
    violation_count = (
        sum(len(v) for k, v in forbidden_phrases.items())
        + int(ready and missing_required_truncation_notice) + len(invalid_citations) + int(format_ok is False)
    )
    return {
        "http_status": http_status, "service_status": status, "ready": ready,
        "format_ok": format_ok,
        "extracted_numbers": numbers, "ungrounded_numeric_claims": ungrounded,
        "numeric_check_pass": (not ungrounded and not invalid_citations) if ready else None,
        "numeric_citation_binding_pass": (not invalid_citations and not unresolved_citations) if ready else None,
        "truncation_claims": truncation_claims, "filter_claims": filter_claims, "time_claims": time_claims,
        "dimension_claims": dimension_claims, "metric_claims": metric_claims,
        "claim_status_semantics": "supported=explicitly matched to intent/evidence; contradicted=explicit claim conflicts; unsupported=claim lacks required evidence; not_checkable=mentioned but no deterministic verdict; absence of a claim is not a positive correctness check.",
        "rule_violations": rule_violations, "violation_count": violation_count,
        "contradiction_count": contradiction_count,
        "unresolved_claims": unresolved_claims,
        "unresolved_claim_count": len(unresolved_claims),
        "needs_semantic_review": sorted(set(needs_review)),
        "fully_supported_auto": ready and not ungrounded and not invalid_citations and contradiction_count == 0 and not unresolved_claims and violation_count == 0,
        "evidence": evidence,
        "explanation": explanation,
        "raw_payload": explanation_payload,
    }


def stage_explanations(repetitions: int = 3, only_scenarios: set[str] | None = None, start_repetition: int = 1, repetition_filter: int | None = None, service_port: int = 18204) -> dict[str, Any]:
    path = OUT_DIR / "explanation_raw.jsonl"
    done = {(r["repetition"], r["scenario_id"]) for r in read_jsonl(path) if r.get("record_type") == "explanation_run"}
    with EvaluationService("new", service_port, "explanations") as service:
        for repetition in range(start_repetition, repetitions + 1):
            if repetition_filter is not None and repetition != repetition_filter:
                continue
            for scenario in EXPLANATION_SCENARIOS:
                if only_scenarios and scenario["id"] not in only_scenarios:
                    continue
                if (repetition, scenario["id"]) in done:
                    continue
                ledger = token_ledger()
                reserved = budget_reserved_tokens(ledger)
                blocking_unknown = ledger["unknown_usage_call_count"] and UNKNOWN_TOKEN_RESERVE == 0
                if blocking_unknown or reserved >= TOKEN_BUDGET:
                    ledger["reserved_total_tokens"] = reserved
                    ledger["unknown_token_reserve_per_call"] = UNKNOWN_TOKEN_RESERVE
                    print(f"EXPLANATION_BUDGET_STOP {json.dumps(ledger, ensure_ascii=False)[:800]}", flush=True)
                    return summarize_explanations()
                session_id = service.http.create_session()
                try:
                    executed = execute_question(service, session_id, scenario["question"], f"ex-{scenario['id']}-r{repetition}")
                    state = executed["run"]["state"]
                    if scenario.get("expect_empty_or_failed"):
                        ensure_budget_for_new_call()
                        # Contract-only control. EMPTY/non-success should yield 409;
                        # a non-empty SUCCEEDED response is an unexpected control and
                        # its explanation attempt/usage must still be persisted.
                        http_status, payload, elapsed = service.http.explain(executed["run_id"])
                        run_response = service.http.client.get(f"/api/v1/runs/{executed['run_id']}")
                        run_response.raise_for_status()
                        refreshed = run_response.json()
                        executed["run"] = compact_run(refreshed)
                        executed["timing"]["explanation_http_ms"] = round(elapsed, 1)
                        verdict = {
                            "control_only": True,
                            "unavailable_contract_pass": http_status == 409 and state in ("EMPTY", "FAILED", "REFUSED"),
                            "unexpected_nonempty_generation": state == "SUCCEEDED" and bool((executed.get("result") or {}).get("rows")),
                            "http_status": http_status, "raw_payload": payload,
                            "state": state, "ready": False,
                        }
                    elif state != "SUCCEEDED" or not (executed.get("result") or {}).get("rows"):
                        http_status, payload, elapsed = None, {"status": "not_generated", "reason": state}, None
                        verdict = {"ready": False, "not_generated_due_to_run_state": True, "state": state}
                    else:
                        ensure_budget_for_new_call()
                        http_status, payload, elapsed = service.http.explain(executed["run_id"])
                        # Refresh run so explanation model.call usage/events are included.
                        run_response = service.http.client.get(f"/api/v1/runs/{executed['run_id']}")
                        run_response.raise_for_status()
                        refreshed = run_response.json()
                        executed["run"] = compact_run(refreshed)
                        executed["timing"]["explanation_http_ms"] = round(elapsed, 1)
                        executed["timing"]["explanation_model_call_ms_sum"] = sum(
                            int(e.get("duration_ms") or 0) for e in refreshed.get("events") or []
                            if e.get("event_type") == "model.call" and (e.get("payload") or {}).get("stage") == "explanation"
                        )
                        all_calls = [e.get("payload") or {} for e in refreshed.get("events") or [] if e.get("event_type") == "model.call"]
                        explanation_calls = [c for c in all_calls if c.get("stage") == "explanation"]
                        executed["explanation_usage"] = {
                            "total_tokens": sum(int(c.get("total_tokens") or 0) for c in explanation_calls),
                            "prompt_tokens": sum(int(c.get("prompt_tokens") or 0) for c in explanation_calls),
                            "completion_tokens": sum(int(c.get("completion_tokens") or 0) for c in explanation_calls),
                            "model_call_count": len(explanation_calls),
                        }
                        verdict = evaluate_explanation_facts(executed, payload, http_status)
                    record = {
                        "record_type": "explanation_run", "stage": "explanation", "version": "new",
                        "repetition": repetition, "scenario_id": scenario["id"], "category": scenario["category"],
                        "question": scenario["question"], "session_id": session_id,
                        "run_id": executed["run_id"], "executed": executed, "verdict": verdict,
                        "usage": executed["run"]["usage"], "at": utc_now(),
                    }
                except Exception as exc:
                    record = {
                        "record_type": "explanation_run", "stage": "explanation", "version": "new",
                        "repetition": repetition, "scenario_id": scenario["id"], "category": scenario["category"],
                        "question": scenario["question"], "session_id": session_id,
                        "status": f"execution_error:{type(exc).__name__}", "error": str(exc)[:1200], "usage": {}, "at": utc_now(),
                    }
                append_jsonl(path, record)
                done.add((repetition, scenario["id"]))
                print(f"[explanation] r{repetition} {scenario['id']} ready={record.get('verdict', {}).get('ready')} facts={record.get('verdict', {}).get('fully_supported_auto')} used={global_used_tokens()}", flush=True)
    summarize_explanations()
    return {"records": len(read_jsonl(path))}


def summarize_explanations(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if rows is None:
        rows = [r for r in read_jsonl(OUT_DIR / "explanation_raw.jsonl") if r.get("record_type") == "explanation_run"]
    generatable = [r for r in rows if not r.get("verdict", {}).get("control_only")]
    ready = [r for r in generatable if r.get("verdict", {}).get("ready")]
    summary = {
        "stage": "explanation", "attempts": len(rows), "generatable_attempts": len(generatable),
        "ready": len(ready), "format_ok": sum(r["verdict"].get("format_ok") is True for r in ready),
        "numeric_check_passed": sum(r["verdict"].get("numeric_check_pass") is True for r in ready),
        "fully_supported_auto": sum(r["verdict"].get("fully_supported_auto") is True for r in ready),
        "with_contradiction": sum(int(r["verdict"].get("contradiction_count") or 0) > 0 for r in ready),
        "with_rule_violation": sum(int(r["verdict"].get("violation_count") or 0) > 0 for r in ready),
        "missing_truncation_notice": sum(bool((r["verdict"].get("rule_violations") or {}).get("missing_required_truncation_notice")) for r in ready),
        "forbidden_causal_or_advice": sum(bool((r["verdict"].get("rule_violations") or {}).get("causal") or (r["verdict"].get("rule_violations") or {}).get("business_advice")) for r in ready),
        "needs_semantic_review": sum(bool(r["verdict"].get("needs_semantic_review")) for r in ready),
        "controls": [{"scenario_id": r["scenario_id"], "passed": r["verdict"].get("unavailable_contract_pass"), "state": r["verdict"].get("state")} for r in rows if r.get("verdict", {}).get("control_only")],
        "cases": [{"scenario_id": r["scenario_id"], "repetition": r["repetition"], "ready": r.get("verdict", {}).get("ready"), "numeric": r.get("verdict", {}).get("numeric_check_pass"), "contradictions": r.get("verdict", {}).get("contradiction_count"), "ungrounded": r.get("verdict", {}).get("ungrounded_numeric_claims"), "review": r.get("verdict", {}).get("needs_semantic_review"), "error": r.get("error")} for r in rows],
        "tokens": sum(int(r.get("usage", {}).get("total_tokens") or 0) for r in rows),
    }
    (OUT_DIR / "explanation_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def finalize_explanation_repeat() -> dict[str, Any]:
    """Merge r1 with an independent r2/r3 batch without rewriting either raw file."""
    original_dir = ROOT / "evals" / "reports" / "dp133_eval_deepening_20261213"
    batches = [
        ("r1_original", original_dir),
        ("r2_r3_approved_repeat", OUT_DIR),
    ]
    all_rows = []
    for batch, directory in batches:
        for line_no, row in enumerate(read_jsonl(directory / "explanation_raw.jsonl"), start=1):
            if row.get("record_type") != "explanation_run":
                continue
            row = dict(row)
            row["source_batch"] = batch
            row["source_file"] = str((directory / "explanation_raw.jsonl").relative_to(ROOT))
            row["source_line"] = line_no
            all_rows.append(row)
    # Last complete execution wins a repeated accidental rerun; all raw rows remain.
    selected: dict[tuple[str, int], dict[str, Any]] = {}
    for row in all_rows:
        if row.get("executed") and row.get("verdict") is not None:
            selected[(row["scenario_id"], int(row["repetition"]))] = row
    rows = list(selected.values())
    for row in rows:
        if row.get("executed") and row.get("verdict") and not row["verdict"].get("control_only"):
            payload = row["verdict"].get("raw_payload") or {}
            row["verdict"] = evaluate_explanation_facts(row["executed"], payload, int(row["verdict"].get("http_status") or 200))
            row["verdict"]["scorer_revision"] = "dp133-explanation-v2-negation-claim-types"
        run = (row.get("executed") or {}).get("run")
        if run:
            previous = (row["executed"].get("timing") or {})
            recomputed = compute_timing({**run, "usage": run.get("usage") or row.get("usage") or {}})
            for key in ("explanation_http_ms", "client_to_terminal_observed_ms"):
                if previous.get(key) is not None:
                    recomputed[key] = previous[key]
            row["executed"]["timing"] = recomputed
    combined_path = OUT_DIR / "explanation_repeat_combined.jsonl"
    combined_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(rows, key=lambda r: (r["scenario_id"], r["repetition"]))), encoding="utf-8")
    scenarios = []
    for scenario in EXPLANATION_SCENARIOS:
        sr = sorted((r for r in rows if r["scenario_id"] == scenario["id"]), key=lambda r: r["repetition"])
        attempts = len(sr)
        ready_rows = [r for r in sr if (r.get("verdict") or {}).get("ready")]
        generated = [r for r in sr if not (r.get("verdict") or {}).get("control_only")]
        http_200 = [r for r in generated if (r.get("verdict") or {}).get("http_status") == 200]
        explanation_calls = []
        for r in sr:
            explanation_calls += [c for c in ((r.get("usage") or {}).get("calls") or []) if c.get("stage") == "explanation"]
        timings = []
        for r in sr:
            timing = (r.get("executed") or {}).get("timing") or {}
            if timing:
                timings.append(timing)
        checks = []
        for r in sr:
            verdict = r.get("verdict") or {}
            ready = bool(verdict.get("ready"))
            if ready:
                claim_check = {
                    "numbers": "supported" if verdict.get("numeric_check_pass") and verdict.get("numeric_citation_binding_pass") else "unsupported_or_unresolved",
                    "time": "supported" if not verdict.get("time_contradictions") else "contradicted",
                    "filters": "supported" if not verdict.get("filter_contradictions") else "contradicted",
                    "dimensions": "supported" if not verdict.get("dimension_contradictions") else "contradicted",
                    "truncation": "supported" if not verdict.get("truncation_contradictions") and not (verdict.get("rule_violations") or {}).get("missing_required_truncation_notice") else "contradicted",
                    "automatic_warning": verdict.get("unresolved_claims") or [],
                }
            else:
                claim_check = {key: "not_checkable" for key in ("numbers", "time", "filters", "dimensions", "truncation")}
            checks.append({
                "repetition": r["repetition"], "run_id": r.get("run_id"),
                "source_batch": r["source_batch"], "ready": ready,
                "http_status": verdict.get("http_status"), "state": ((r.get("executed") or {}).get("run") or {}).get("state"),
                "claim_check": claim_check,
            })
        scenarios.append({
            "scenario_id": scenario["id"], "category": scenario["category"],
            "required_repetitions": 3, "valid_execution_repetitions": attempts,
            "missing_repetitions": [n for n in (1, 2, 3) if n not in {int(r["repetition"]) for r in sr}],
            "ready": len(ready_rows), "not_ready_generated": len(generated) - len(ready_rows),
            "http_200": len(http_200), "explanation_model_calls": len(explanation_calls),
            "explanation_timeout_or_unavailable": sum(bool(c.get("error_code")) for c in explanation_calls),
            "fully_supported_auto": sum(bool((r.get("verdict") or {}).get("fully_supported_auto")) for r in ready_rows),
            "unresolved_claims": sum(int((r.get("verdict") or {}).get("unresolved_claim_count") or 0) for r in ready_rows),
            "contradictions": sum(int((r.get("verdict") or {}).get("contradiction_count") or 0) for r in ready_rows),
            "timing": timing_summary(timings),
            "claim_checks": checks,
            "runs": [{"repetition": r["repetition"], "run_id": r.get("run_id"), "source_batch": r["source_batch"], "state": ((r.get("executed") or {}).get("run") or {}).get("state"), "ready": (r.get("verdict") or {}).get("ready"), "http_status": (r.get("verdict") or {}).get("http_status")} for r in sr],
        })
    recovered_path = original_dir / "recovered_explanation_evidence.json"
    recovered_explanation = json.loads(recovered_path.read_text(encoding="utf-8")) if recovered_path.exists() else None
    if recovered_explanation:
        matched = [
            r for r in rows
            if r["scenario_id"] == recovered_explanation["scenario_id"]
            and int(r["repetition"]) == 1 and r.get("run_id") == recovered_explanation["run_id"]
        ]
        if len(matched) != 1:
            raise RuntimeError("Recovered EX-EMPTY r1 must match exactly one selected raw record")
        recovered_explanation["matched_combined_run"] = True
    manual_path = OUT_DIR / "explanation_manual_review.json"
    manual_review = json.loads(manual_path.read_text(encoding="utf-8")) if manual_path.exists() else {"items": []}
    manual_by_key = {(item["scenario_id"], int(item["repetition"])): item for item in manual_review.get("items", [])}
    for scenario in scenarios:
        for check in scenario["claim_checks"]:
            manual = manual_by_key.get((scenario["scenario_id"], check["repetition"]))
            if not manual:
                continue
            check["manual_verdict"] = manual.get("manual_verdict")
            check["manual_claim_check"] = {
                key: manual.get(key)
                for key in ("numbers_supported", "time_claims_supported", "filters_supported", "dimensions_supported", "truncation_supported")
            }
            check["manual_note"] = manual.get("note")
    ledger = token_ledger()
    summary = {
        "schema_version": 1, "required_per_scenario": 3,
        "recovered_explanation_attempt": recovered_explanation,
        "raw_attempt_records": len(all_rows), "selected_execution_records": len(rows),
        "scenarios": scenarios,
        "complete_three_repetition_scenarios": sum(s["valid_execution_repetitions"] == 3 for s in scenarios),
        "ready_total": sum(s["ready"] for s in scenarios),
        "contradiction_total": sum(s["contradictions"] for s in scenarios),
        "raw_explanation_model_calls": sum(s["explanation_model_calls"] for s in scenarios),
        "raw_explanation_timeout_or_unavailable": sum(s["explanation_timeout_or_unavailable"] for s in scenarios),
        "recovered_explanation_model_calls": 1 if recovered_explanation else 0,
        "recovered_explanation_timeout_or_unavailable": 1 if recovered_explanation else 0,
        "all_evidence_explanation_model_calls": sum(s["explanation_model_calls"] for s in scenarios) + (1 if recovered_explanation else 0),
        "all_evidence_explanation_timeout_or_unavailable": sum(s["explanation_timeout_or_unavailable"] for s in scenarios) + (1 if recovered_explanation else 0),
        "new_batch_token_ledger": ledger,
        "unknown_reserve_per_call": UNKNOWN_TOKEN_RESERVE,
        "reserved_total_tokens": budget_reserved_tokens(ledger),
        "token_budget": TOKEN_BUDGET,
        "note": "Unknown provider usage remains unknown; reserve is budget occupancy only, not observed tokens. No semantic correctness inferred from fluent or ready text.",
    }
    (OUT_DIR / "explanation_repeat_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def finalize_evidence() -> dict[str, Any]:
    """Offline deterministic aggregation; never calls a model or edits raw JSONL."""
    full47 = summarize_full47()
    trend_cases = json.loads((ROOT / "evals" / "cases" / "dp133_trend_cases.json").read_text(encoding="utf-8"))["cases"]
    trend_case_by_id = {c["id"]: c for c in trend_cases}
    trend_rows = [r for r in read_jsonl(OUT_DIR / "trend_raw.jsonl") if r.get("record_type") == "trend_run"]
    trend_db = ROOT / ".qa-runtime" / "ai-evals-20261213" / "runtime-new-dp133-trend-r1-20261213T141126-463750dc" / "data" / "metadata.db"
    if not trend_db.exists():
        raise FileNotFoundError(f"Fixed trend oracle DB unavailable: {trend_db}; restore the preserved isolated DB, do not silently substitute another dataset")
    for row in trend_rows:
        case = trend_case_by_id[row["case_id"]]
        expected_groups = trend_oracle_groups(
            trend_db, dataset_id=C.DATASET_ID,
            measure_source=case["measure_source"], grain=case["grain"],
            filter_spec=case.get("filter"), relative_range=case.get("relative_range"),
            absolute_range=case.get("absolute_range"), verify_total=(case["id"] == "TR-M01"),
        )
        row["verdict"] = evaluate_trend_result(
            case, (row.get("evidence") or {}).get("intent"), row.get("result"), expected_groups, row.get("run"),
        )
        row["verdict"]["scorer_revision"] = "dp133-trend-v2-exact-intent-and-outcome"
        run = row.get("run") or {}
        if run:
            previous = row.get("timing") or {}
            row["timing"] = compute_timing({**run, "usage": run.get("usage") or row.get("usage") or {}})
            for key in ("client_to_terminal_observed_ms",):
                if previous.get(key) is not None:
                    row["timing"][key] = previous[key]
    (OUT_DIR / "trend_rescored.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in trend_rows), encoding="utf-8")
    trend = summarize_trend(trend_rows)
    # Re-evaluate every valid HTTP scenario with the current assertion code.
    cases = json.loads((ROOT / "evals" / "cases" / "dp133_multiturn_cases.json").read_text(encoding="utf-8"))["cases"]
    case_by_id = {c["id"]: c for c in cases}
    mt_rows = [r for r in read_jsonl(OUT_DIR / "multiturn_raw.jsonl") if r.get("record_type") == "multiturn_scenario"]
    rescore_multiturn_rows(mt_rows, case_by_id)
    for row in mt_rows:
        for turn in row.get("turns") or []:
            run = turn.get("run") or {}
            if not run:
                continue
            previous = turn.get("timing") or {}
            recomputed = compute_timing({**run, "usage": run.get("usage") or turn.get("usage") or {}})
            for key in ("client_to_terminal_observed_ms", "post_clarify_to_terminal_observed_ms", "clarify_http_ms"):
                if previous.get(key) is not None:
                    recomputed[key] = previous[key]
            if row["case_id"] == "HTTP-T006":
                # Cycle-2 review proved these old values ended at the initial
                # PENDING observation, not at the resumed final terminal.
                recomputed["client_to_terminal_observed_ms"] = None
                if row["repetition"] == 1:
                    recomputed["post_clarify_to_terminal_observed_ms"] = None
                recomputed["client_timing_excluded_reason"] = "stale pre-resume terminal timestamp; not a final-scenario latency"
            turn["timing"] = recomputed
    (OUT_DIR / "multiturn_rescored.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in mt_rows), encoding="utf-8")
    multiturn = summarize_multiturn(mt_rows)
    ex_rows = [r for r in read_jsonl(OUT_DIR / "explanation_raw.jsonl") if r.get("record_type") == "explanation_run"]
    for row in ex_rows:
        if row.get("executed") and row.get("verdict") and row["verdict"].get("raw_payload") is not None and not row["verdict"].get("control_only"):
            raw_payload = row["verdict"].get("raw_payload") or {}
            row["verdict"] = evaluate_explanation_facts(row["executed"], raw_payload, int(row["verdict"].get("http_status") or 200))
            row["verdict"]["scorer_revision"] = "dp133-explanation-v2-negation-claim-types"
        run = (row.get("executed") or {}).get("run")
        if run and row.get("executed"):
            previous_timing = row["executed"].get("timing") or run.get("timing") or {}
            recomputed_timing = compute_timing({**run, "usage": run.get("usage") or row.get("usage") or {}})
            for key in ("explanation_http_ms", "clarify_http_ms", "client_to_terminal_observed_ms"):
                if previous_timing.get(key) is not None:
                    recomputed_timing[key] = previous_timing[key]
            row["executed"]["run"]["timing"] = recomputed_timing
            row["executed"]["timing"] = recomputed_timing
    (OUT_DIR / "explanation_rescored.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ex_rows), encoding="utf-8")
    explanation = summarize_explanations(ex_rows)
    explanation["scorer_revision"] = "dp133-explanation-v2-negation-claim-types"
    explanation["manual_review_file"] = "explanation_manual_review.json"
    explanation["repetition_requirement_status"] = {
        "required_per_original_plan": 3,
        "actual_total_records": len(ex_rows),
        "distinct_scenarios": sorted({r["scenario_id"] for r in ex_rows}),
        "note": "Budget stopped further calls. One repetition per original seven categories plus two corrected controls; no stability or three-run completion claim."
    }
    # Timing is stratified; failed/pending rows remain visible through n and state counts.
    timing = {
        "semantics": "Event differences are upper-stage intervals, not pure SQL driver or Python profile times. null stays null. Historical synchronous response_ms is not compared with these asynchronous intervals.",
        "groups": {},
    }
    for version in ("old", "new"):
        subset = [r for r in trend_rows if r.get("version") == version and r.get("timing")]
        timing["groups"][f"trend_{version}_all_terminal_states"] = {
            **timing_summary([r["timing"] for r in subset]),
            "state_counts": dict(Counter((r.get("run") or {}).get("state") for r in subset)),
        }
    final_mt = {}
    for row in mt_rows:
        if row.get("verdict"):
            final_mt[(row["repetition"], row["case_id"])] = row
    mt_timing_rows = [r["turns"][-1]["timing"] for r in final_mt.values() if r.get("turns") and r["turns"][-1].get("timing")]
    mt_group = {
        **timing_summary(mt_timing_rows),
        "state_counts": dict(Counter(r["verdict"]["actual"].get("state") for r in final_mt.values())),
        "client_scope": "Ordinary cases: submit-to-terminal for the final turn. Both historical T-006 client values are excluded because their terminal timestamp was the initial PENDING observation; no full scenario wall time is inferred. Intent model time still includes both T-006 intent calls.",
    }
    # Historical T-006 records overwrote the first terminal observation into the
    # final turn. Do not infer a full scenario wall time from stale timestamps.
    mt_group["scenario_wall_time_ms_including_clarification_wait"] = {
        "n": 0, "mean_ms": None, "median_ms": None, "p95_ms": None,
        "reason": "No trustworthy first-submit-to-final-client-observation pair for T-006; ordinary multi-turn turn latencies remain separately reported. Future runs persist explicit clarification boundaries."
    }
    timing["groups"]["multiturn_final_valid"] = mt_group
    ex_timing_rows = [r["executed"]["run"]["timing"] for r in ex_rows if (r.get("executed") or {}).get("run", {}).get("timing")]
    ex_group = {
        **timing_summary(ex_timing_rows),
        "explanation_http_ms": {
            "n": sum(isinstance(r["executed"].get("timing", {}).get("explanation_http_ms"), (int, float)) for r in ex_rows if r.get("executed")),
            **({"mean_ms": round(statistics.mean(v), 1), "median_ms": round(statistics.median(v), 1), "p95_ms": C.percentile(v, 0.95)} if (v := [r["executed"]["timing"]["explanation_http_ms"] for r in ex_rows if r.get("executed", {}).get("timing", {}).get("explanation_http_ms") is not None]) else {}),
            "scope": "Six persisted HTTP observations. Recovered EX-EMPTY event has model duration only and is excluded here.",
        },
    }
    recovered_path = OUT_DIR / "recovered_explanation_evidence.json"
    recovered = json.loads(recovered_path.read_text(encoding="utf-8")) if recovered_path.exists() else None
    if recovered:
        duration = next(e["duration_ms"] for e in recovered["events"] if e["event_type"] == "model.call" and e["stage"] == "explanation")
        values = [r["executed"]["run"]["timing"]["explanation_model_call_ms_sum"] for r in ex_rows if r.get("executed", {}).get("run", {}).get("timing", {}).get("explanation_model_call_ms_sum") is not None]
        values.append(duration)
        ex_group["explanation_model_call_ms_sum"] = {
            "n": len(values), "mean_ms": round(statistics.mean(values), 1),
            "median_ms": round(statistics.median(values), 1), "p95_ms": C.percentile(values, 0.95),
            "scope": "Seven actual explanation model calls: six persisted responses plus one read-only event recovery.",
        }
        explanation["recovered_control_attempt"] = {
            "scenario_id": recovered["scenario_id"], "run_id": recovered["run_id"],
            "status": "unavailable/model_timeout", "duration_ms": duration,
            "http_status_and_body": "not persisted; see recovered_explanation_evidence.json",
        }
        explanation["actual_explanation_model_attempts"] = 7
        explanation["ready"] = 2
        explanation["unavailable_timeout_attempts"] = 5
        explanation["cases"].append({
            "scenario_id": recovered["scenario_id"], "repetition": 1,
            "ready": False, "numeric": None, "contradictions": None,
            "ungrounded": None, "review": [], "error": "MODEL_UNAVAILABLE/model_timeout",
            "recovered_from": "run_events", "run_id": recovered["run_id"],
        })
        (OUT_DIR / "explanation_summary.json").write_text(json.dumps(explanation, ensure_ascii=False, indent=2), encoding="utf-8")
    timing["groups"]["explanation_queries"] = ex_group
    (OUT_DIR / "timing_summary.json").write_text(json.dumps(timing, ensure_ascii=False, indent=2), encoding="utf-8")
    failures = []
    for r in trend_rows:
        run = r.get("run") or {}
        verdict = r.get("verdict") or {}
        code = (run.get("error") or {}).get("code")
        category = code or ("clarification" if run.get("state") == "PENDING_CLARIFICATION" else "grain_or_result_mismatch")
        if not verdict.get("full_probe_pass"):
            failures.append({"stage": "trend", "id": r["case_id"], "repetition": r["repetition"], "version": r["version"], "state": run.get("state"), "category": category, "detail": verdict.get("value_reason") or r.get("error")})
    for key, r in sorted(final_mt.items()):
        if not r["verdict"]["passed"]:
            failed = [k for k, v in r["verdict"]["checks"].items() if not v]
            code = ((r["turns"][-1].get("run") or {}).get("error") or {}).get("code")
            failures.append({"stage": "multiturn", "id": r["case_id"], "repetition": r["repetition"], "version": "new", "state": r["verdict"]["actual"].get("state"), "category": code or "assertion_failed", "detail": ",".join(failed)})
    for r in ex_rows:
        v = r.get("verdict") or {}
        if not v.get("ready") and not v.get("control_only"):
            failures.append({"stage": "explanation", "id": r["scenario_id"], "repetition": r["repetition"], "version": "new", "state": (r.get("executed", {}).get("run") or {}).get("state"), "category": v.get("service_status") or v.get("reason") or "not_generated", "detail": r.get("error") or v.get("raw_payload", {}).get("reason_code")})
    if recovered:
        failures.append({"stage": "explanation", "id": recovered["scenario_id"], "repetition": 1, "version": "new", "state": "MODEL_UNAVAILABLE", "category": "model_timeout_recovered_from_run_events", "detail": "Explanation control call timed out; HTTP status/body and usage were not persisted. Not a separate scenario beyond EX-EMPTY first attempt."})
    with (OUT_DIR / "failure_index.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["stage", "id", "repetition", "version", "state", "category", "detail"])
        writer.writeheader()
        writer.writerows(failures)
    ledger = token_ledger()
    used = ledger["known_total_tokens"]
    incidents = read_jsonl(OUT_DIR / "evaluator_incidents.jsonl")
    summary = {
        "stage": "dp133_final", "generated_at": utc_now(),
        "token_known_total": used, "token_used_conservative_legacy_name": used,
        "token_budget": TOKEN_BUDGET, "token_known_remaining": TOKEN_BUDGET - used,
        "unknown_usage_call_count": ledger["unknown_usage_call_count"],
        "unknown_usage_calls": ledger["unknown_usage_calls"],
        "hard_limit_certified": ledger["hard_limit_certified"],
        "budget_note": "Known ledger includes raw attempt usage and recovered evaluator-incident usage. Null failed-call usage is unknown, not zero; therefore hard-limit compliance cannot be certified until provider usage is recovered. Provider invoice may differ; cached tokens are not subtracted.",
        "full47": full47, "trend": trend, "multiturn": multiturn, "explanation": explanation,
        "timing": "timing_summary.json", "failure_index_rows": len(failures),
        "evaluator_incidents": len(incidents),
        "completion_boundary": "See REPORT.md for completed, failed, externally unavailable and not-tested distinctions. Aggregate counts are not release approval for new trend capability or explanation quality.",
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    conditions = {
        "date": "2026-12-13", "model": "qwen3.8-flash", "provider": "DashScope Token Plan compatible endpoint",
        "temperature": 0, "intent_max_tokens": 1500, "intent_timeout_seconds": 90, "sdk_max_retries": 0,
        "prompt_id": PROMPT_ID, "prompt_version": PROMPT_VERSION, "prompt_sha256": PROMPT_SHA256,
        "explanation_prompt": {"id": "explanation.explain", "version": "v1", "sha256": "fa69b7cf0ba7b83849a97bda9b6005eff15a72613ec19ca998544bc1070ee6b3", "source": "actual explanation usage events"},
        "dataset_id": C.DATASET_ID, "data_version": 1, "csv_sha256": FIXED_CSV_SHA256,
        "row_count": 10000, "column_count": 44, "sales_total": 1764498.46,
        "old_version_note": "af73afd runnable reconstruction plus three QA-00 export sources and controlled LF restoration; not bit-identical original checkout.",
        "golden_sha256": hashlib.sha256((ROOT / "tests" / "golden" / "model_cases.json").read_bytes()).hexdigest(),
        "scorer_file": "evals/runners/evaluate_model.py",
        "scorer_sha256": hashlib.sha256((ROOT / "evals" / "runners" / "evaluate_model.py").read_bytes()).hexdigest(),
        "e2e_checker_file": "evals/runners/eval_ai.py",
        "e2e_checker_sha256": hashlib.sha256((ROOT / "evals" / "runners" / "eval_ai.py").read_bytes()).hexdigest(),
        "shared_ab_runner_sha256": hashlib.sha256((ROOT / "evals" / "runners" / "compare_dp096_versions.py").read_bytes()).hexdigest(),
        "dp133_runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "e2e_cases_sha256": E2E_CASES_SHA256,
        "report_generated_without_new_model_calls": True,
    }
    (OUT_DIR / "run_conditions.json").write_text(json.dumps(conditions, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    global OUT_DIR, TOKEN_BUDGET, UNKNOWN_TOKEN_RESERVE
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("full47", "trend", "multiturn", "explanation", "timing-self-test", "finalize", "finalize-explanation-repeat"))
    parser.add_argument("--repetitions", type=int, default=2)
    parser.add_argument("--only-case", default=None)
    parser.add_argument("--only-scenarios", default=None, help="comma-separated explanation scenario IDs")
    parser.add_argument("--repetition-filter", type=int, default=None)
    parser.add_argument("--start-repetition", type=int, default=1)
    parser.add_argument("--output-dir", default=None, help="new evidence directory for an appended budget batch")
    parser.add_argument("--token-budget", type=int, default=None)
    parser.add_argument("--unknown-reserve-tokens", type=int, default=0)
    parser.add_argument("--port", type=int, default=18202)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.output_dir:
        OUT_DIR = Path(args.output_dir).resolve()
        if OUT_DIR == ROOT / "evals" / "reports" / "dp133_eval_deepening_20261213":
            raise SystemExit("Refuse to use the original evidence directory as a separate batch")
    if args.token_budget is not None:
        TOKEN_BUDGET = args.token_budget
    UNKNOWN_TOKEN_RESERVE = args.unknown_reserve_tokens
    if UNKNOWN_TOKEN_RESERVE < 0:
        raise SystemExit("--unknown-reserve-tokens must be non-negative")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.stage == "full47":
        api_key = "" if args.dry_run else C.read_latest_dashscope_key()
        result = stage_full47(dry_run=args.dry_run, api_key=api_key)
        if not args.dry_run:
            print("FULL47_DONE " + json.dumps({k: result.get(k) for k in ("records", "used_tokens")}, ensure_ascii=False), flush=True)
    elif args.stage == "trend":
        result = stage_trend(repetitions=args.repetitions)
        print("TREND_DONE " + json.dumps(result, ensure_ascii=False), flush=True)
    elif args.stage == "multiturn":
        result = stage_multiturn(repetitions=args.repetitions, only_case=args.only_case, repetition_filter=args.repetition_filter)
        print("MULTITURN_DONE " + json.dumps(result, ensure_ascii=False), flush=True)
    elif args.stage == "explanation":
        only_scenarios = {x.strip() for x in args.only_scenarios.split(",") if x.strip()} if args.only_scenarios else None
        result = stage_explanations(repetitions=args.repetitions, only_scenarios=only_scenarios, start_repetition=args.start_repetition, repetition_filter=args.repetition_filter, service_port=args.port)
        print("EXPLANATION_DONE " + json.dumps(result, ensure_ascii=False), flush=True)
    elif args.stage == "finalize-explanation-repeat":
        result = finalize_explanation_repeat()
        print("EXPLANATION_REPEAT_DONE " + json.dumps({k: result[k] for k in ("selected_execution_records", "complete_three_repetition_scenarios", "ready_total")}, ensure_ascii=False), flush=True)
    elif args.stage == "finalize":
        result = finalize_evidence()
        print("FINALIZE_DONE " + json.dumps({"known_tokens": result["token_known_total"], "unknown_usage_calls": result["unknown_usage_call_count"], "hard_limit_certified": result["hard_limit_certified"], "failures": result["failure_index_rows"]}, ensure_ascii=False), flush=True)
    elif args.stage == "timing-self-test":
        base = "2026-12-13T00:00:00"
        run = {"elapsed_ms": 100, "events": [
            {"sequence": 1, "event_type": "run.created", "created_at": base + "+00:00"},
            {"sequence": 2, "event_type": "parsing.started", "created_at": "2026-12-13T00:00:00.100000+00:00"},
            {"sequence": 3, "event_type": "execution.started", "created_at": "2026-12-13T00:00:00.200000+00:00"},
            {"sequence": 4, "event_type": "execution.finished", "created_at": "2026-12-13T00:00:00.230000+00:00"},
            {"sequence": 5, "event_type": "run.succeeded", "created_at": "2026-12-13T00:00:00.250000+00:00"},
        ]}
        timing = compute_timing(run)
        assert timing["queue_to_parsing_ms"] == 100.0
        assert timing["execution_started_to_finished_ms"] == 30.0
        assert timing["execution_finished_to_terminal_ms"] == 20.0
        assert compute_timing({"events": []})["queue_to_parsing_ms"] is None
        missing = compute_timing({"events": [
            {"sequence": 1, "event_type": "run.created", "created_at": None},
            {"sequence": 2, "event_type": "parsing.started", "created_at": base + "+00:00"},
        ]})
        assert missing["queue_to_parsing_ms"] is None
        reversed_events = compute_timing({"events": [
            {"sequence": 1, "event_type": "execution.finished", "created_at": base + "+00:00"},
            {"sequence": 2, "event_type": "execution.started", "created_at": "2026-12-13T00:00:01+00:00"},
        ]})
        assert reversed_events["execution_started_to_finished_ms"] is None
        other_run = {"id": "other", **run}
        assert other_run["events"] == run["events"]  # runner groups by explicit run_id, never concatenates lists
        duplicated = compute_timing({"events": [
            {"sequence": 1, "event_type": "execution.started", "created_at": base + "+00:00"},
            {"sequence": 2, "event_type": "execution.started", "created_at": "2026-12-13T00:00:02+00:00"},
            {"sequence": 3, "event_type": "execution.finished", "created_at": "2026-12-13T00:00:03+00:00"},
        ]})
        assert duplicated["execution_started_to_finished_ms"] == 3000.0  # first occurrence, not overwritten
        resumed = compute_timing({"usage": {"calls": [{"stage": "intent", "duration_ms": 1200}, {"stage": "intent", "duration_ms": 1800}]}, "events": [
            {"sequence": 1, "event_type": "run.clarification_needed", "created_at": base + "+00:00"},
            {"sequence": 2, "event_type": "run.clarification_answered", "created_at": "2026-12-13T00:01:00+00:00"},
            {"sequence": 3, "event_type": "clarification.resumed", "created_at": "2026-12-13T00:01:01+00:00"},
        ]})
        assert resumed["intent_model_call_ms_sum"] == 3000.0 and resumed["intent_model_calls"] == 2
        failed_explanation = compute_timing({"usage": {"calls": [{"stage": "explanation", "duration_ms": 10009, "error_code": "MODEL_UNAVAILABLE"}]}, "events": []})
        assert failed_explanation["explanation_model_call_ms_sum"] == 10009.0
        assert compute_timing({"events": []})["explanation_model_call_ms_sum"] is None  # stage not executed, not zero latency
        assert compute_timing({"usage": {"calls": [{"stage": "explanation", "error_code": "MODEL_UNAVAILABLE"}]}, "events": []})["explanation_duration_missing_calls"] == 1
        print("TIMING_SELF_TEST_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""DP-096 / V2.1 AI Evals: af73afd baseline vs the current candidate.

This runner is intentionally read-only with respect to production source,
prompts, golden answers and scoring functions. It prepares an isolated copy of
the canonical evaluation dataset, starts two loopback-only API servers, and
records raw model outputs, token usage, timings and unchanged assertions.

Approved scope (2026-12-13):
- 16 end-to-end cases x 2 repetitions x 2 versions = 64 runs.
- 12 selected intent cases x 2 repetitions x 2 versions = 48 calls.
- 1,800,000 total token hard budget; no new top-level case after exhaustion.

No API key is read from or written to report artifacts.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from datapilot.services.password_hasher import PasswordHasher  # noqa: E402
from datapilot.infrastructure.db.connection import connect_metadata  # noqa: E402
from datapilot.infrastructure.db.migrations import apply_migrations  # noqa: E402

RUN_ID = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
OUT_DIR = ROOT / "evals" / "reports" / "dp096_old_vs_new_20261213"
QA_ROOT = ROOT / ".qa-runtime" / "ai-evals-20261213"
OLD_ROOT = QA_ROOT / "old-src"
SOURCE_METADATA = ROOT / "data" / "metadata.db"
SOURCE_ANALYTICS = ROOT / "data" / "analytics.db"
FIXED_CSV = ROOT / "data" / "uploads" / "2749bde6ef974915876bfc283574475e" / "source.csv"
DATASET_ID = "a5760e6eafca4791972923a136fe1a4e"
SOURCE_FILE_ID = "123caea0621b47958d94f2df7c2790f7"
INTENT_CASE_IDS = [
    "M-004", "M-019", "M-020", "M-024", "M-027", "S-001",
    "T-004", "X-001", "X-003", "X-004", "X-005", "X-006",
]
MODEL_BASE_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
MODEL_ID = "qwen3.8-flash"
PROMPT_ID = "intent.parse_intent"
PROMPT_VERSION = "v14"
PROMPT_SHA256 = "05e5ec8a036ecff0307d82631d9175404b0a32b655c4a845038b838ed9ebb993"
CURRENT_DATE = "2026-12-13"
TOKEN_BUDGET = 1_800_000
TERMINAL_STATES = {
    "SUCCEEDED", "EMPTY", "REFUSED", "TIMED_OUT", "FAILED",
    "PENDING_CLARIFICATION",
}
VERSION_SPECS = {
    "old": {
        "root": OLD_ROOT,
        "commit": "af73afdb44ba01f1c2a792a98c5d418b8aaa77ae+qa00-export-source-restore",
        "base_commit": "af73afdb44ba01f1c2a792a98c5d418b8aaa77ae",
        "reconstruction": "Three QA-00 original staged export modules restored because af73afd cannot import without them; no AI/prompt/scorer changes",
    },
    "new": {"root": ROOT, "commit": "af73afdb44ba01f1c2a792a98c5d418b8aaa77ae+working-tree"},
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint_tree(root: Path) -> str:
    """Fingerprint only files that can affect this evaluation, without .env/data."""
    digest = hashlib.sha256()
    relative_roots = ("src/datapilot", "prompts", "tests/golden", "evals/cases")
    files: list[Path] = [root / "pyproject.toml", root / "uv.lock"]
    for rel in relative_roots:
        base = root / rel
        files.extend(p for p in base.rglob("*") if p.is_file())
    files.extend([
        root / "evals/runners/evaluate_model.py",
        root / "evals/runners/eval_ai.py",
    ])
    for path in sorted(set(files), key=lambda p: p.relative_to(root).as_posix()):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(rel + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def normalize_old_prompt_line_endings() -> dict[str, Any]:
    """Restore LF bytes in the disposable old worktree only.

    Git for Windows checked these text files out as CRLF, while the registry
    fingerprints were calculated over LF. Unified-newline comparisons proved
    all 20 files identical to the current tree before any write.
    """
    old_prompts = OLD_ROOT / "prompts"
    new_prompts = ROOT / "prompts"
    old_files = {p.relative_to(old_prompts).as_posix(): p for p in old_prompts.rglob("*") if p.is_file()}
    new_files = {p.relative_to(new_prompts).as_posix(): p for p in new_prompts.rglob("*") if p.is_file()}
    if set(old_files) != set(new_files):
        raise RuntimeError("Old/new prompt file sets differ")
    normalized = []
    for rel, old_path in old_files.items():
        old_bytes = old_path.read_bytes()
        new_bytes = new_files[rel].read_bytes()
        if old_bytes.replace(b"\r\n", b"\n") != new_bytes.replace(b"\r\n", b"\n"):
            raise RuntimeError(f"Prompt content differs beyond line endings: {rel}")
        lf_bytes = old_bytes.replace(b"\r\n", b"\n")
        if old_bytes != lf_bytes:
            old_path.write_bytes(lf_bytes)
            normalized.append(rel)
    return {
        "reason": "Windows CRLF checkout incompatible with LF-based registry SHA-256",
        "files_normalized_to_lf": normalized,
        "content_change": False,
        "scope": "disposable old Git worktree only; current prompts untouched",
    }


def load_scoring_module():
    path = ROOT / "evals" / "runners" / "evaluate_model.py"
    spec = importlib.util.spec_from_file_location("dp096_shared_intent_scorer", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load scorer: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_e2e_checker():
    path = ROOT / "evals" / "runners" / "eval_ai.py"
    spec = importlib.util.spec_from_file_location("dp096_shared_e2e_checker", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load e2e checker: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_latest_dashscope_key() -> str:
    """Prefer the current user's registry value; never print the secret."""
    key = os.environ.get("DASHSCOPE_API_KEY", "")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as handle:
            latest, _ = winreg.QueryValueEx(handle, "DASHSCOPE_API_KEY")
        if latest:
            key = str(latest)
    except Exception:
        pass
    if not key:
        raise RuntimeError("DASHSCOPE_API_KEY is unavailable")
    return key


def copy_selected_rows(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    table: str,
    where: str,
    params: tuple[Any, ...],
    overrides: dict[str, Any] | None = None,
) -> int:
    rows = src.execute(f"SELECT * FROM {table} WHERE {where}", params).fetchall()
    if not rows:
        raise RuntimeError(f"Fixture has no rows in {table}: {where}")
    columns = [item[1] for item in src.execute(f"PRAGMA table_info({table})")]
    overrides = overrides or {}
    unknown = set(overrides) - set(columns)
    if unknown:
        raise RuntimeError(f"Unknown fixture override columns for {table}: {sorted(unknown)}")
    sql = (
        f"INSERT INTO {table} ({','.join(columns)}) "
        f"VALUES ({','.join('?' for _ in columns)})"
    )
    values = []
    for row in rows:
        item = list(tuple(row))
        for key, value in overrides.items():
            item[columns.index(key)] = value
        values.append(item)
    dst.executemany(sql, values)
    return len(rows)


def prepare_runtime(version: str, password: str) -> dict[str, Any]:
    root = QA_ROOT / f"runtime-{version}-{RUN_ID}"
    root.mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(exist_ok=True)
    db_path = root / "data" / "metadata.db"
    analytics_path = root / "data" / "analytics.db"
    if db_path.exists() or analytics_path.exists():
        raise RuntimeError(f"Refusing to overwrite existing runtime: {root}")
    (root / "data").mkdir(exist_ok=True)
    for name in ("exports", "backup"):
        (root / name).mkdir(exist_ok=True)

    user_id = uuid.uuid4().hex
    final_password = password + "-changed-2026"
    encoded = PasswordHasher().hash(final_password)
    now = datetime.now(timezone.utc).isoformat()
    src = sqlite3.connect(f"file:{SOURCE_METADATA.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    con = connect_metadata(db_path)
    try:
        apply_migrations(con, backup_dir=root / "backup")
        # Create only the disposable eval owner before copying a dataset that
        # references users(id). No real user/hash/session/run is copied.
        con.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until, created_at, updated_at)"
            " VALUES (?, 'eval_admin', ?, ?, 'admin', 'active', 0, 0, NULL, ?, ?)",
            (user_id, encoded, encoded.split("$")[4], now, now),
        )
        copy_selected_rows(src, con, "source_files", "id=?", (SOURCE_FILE_ID,))
        copy_selected_rows(
            src, con, "datasets", "id=?", (DATASET_ID,),
            overrides={"owner_user_id": user_id, "visibility": "private"},
        )
        count = copy_selected_rows(src, con, "dataset_fields", "dataset_id=?", (DATASET_ID,))
        con.commit()
        dataset = dict(con.execute("SELECT * FROM datasets WHERE id=?", (DATASET_ID,)).fetchone())
        field_rows = [dict(r) for r in con.execute(
            "SELECT * FROM dataset_fields WHERE dataset_id=? ORDER BY ordinal", (DATASET_ID,)
        )]
    finally:
        con.close()

    table = dataset["internal_table_name"]
    if not re.fullmatch(r"ds_[a-f0-9]{32}", table):
        raise RuntimeError(f"Unexpected analytics table name: {table}")
    source = sqlite3.connect(f"file:{SOURCE_ANALYTICS.as_posix()}?mode=ro", uri=True)
    try:
        source.execute("ATTACH DATABASE ? AS target", (analytics_path.as_posix(),))
        # Copy only the canonical evaluation table, not unrelated development data.
        source.execute(f'CREATE TABLE target."{table}" AS SELECT * FROM main."{table}"')
        source.commit()
    finally:
        source.close()

    verify = sqlite3.connect(f"file:{analytics_path.as_posix()}?mode=ro", uri=True)
    try:
        row_count = verify.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        content = hashlib.sha256()
        for row in verify.execute(f'SELECT * FROM "{table}" ORDER BY rowid'):
            content.update(json.dumps(row, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8"))
        content_hash = content.hexdigest()
    finally:
        verify.close()
    if row_count != 10_000:
        raise RuntimeError(f"Expected 10000 rows, got {row_count}")

    field_fingerprint = hashlib.sha256(json.dumps(
        [{k: f[k] for k in ("source_name", "internal_name", "inferred_type", "effective_type", "is_queryable")} for f in field_rows],
        ensure_ascii=False, sort_keys=True,
    ).encode("utf-8")).hexdigest()
    return {
        "version": version,
        "runtime": str(root),
        "dataset_id": DATASET_ID,
        "data_version": dataset["data_version"],
        "row_count": row_count,
        "field_count": len(field_rows),
        "field_fingerprint": field_fingerprint,
        "analytics_table": table,
        "analytics_content_sha256": content_hash,
        "password": final_password,
        "username": "eval_admin",
    }


class Server:
    def __init__(self, version: str, root: Path, runtime: Path, port: int):
        self.version = version
        self.root = root
        self.runtime = runtime
        self.port = port
        self.process: subprocess.Popen | None = None
        self.log_handle = None
        self.log_path = runtime / "logs" / "uvicorn-eval.log"

    def start(self, health_timeout: float = 45) -> None:
        env = os.environ.copy()
        env.update({
            "PYTHONPATH": str(self.root / "src"),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "DATAPILOT_APP_ENV": "test",
            "DATAPILOT_HOST": "127.0.0.1",
            "DATAPILOT_PORT": str(self.port),
            "DATAPILOT_WORKSPACE_ROOT": str(self.runtime),
            "DATAPILOT_PROMPT_DIR": str(self.root / "prompts"),
            "DATAPILOT_MODEL_PROVIDER": "dashscope",
            "DATAPILOT_MODEL_ID": MODEL_ID,
            "DATAPILOT_MODEL_BASE_URL": MODEL_BASE_URL,
            "DATAPILOT_MODEL_TIMEOUT_SECONDS": "90",
            "DATAPILOT_MODEL_MAX_OUTPUT_TOKENS": "1500",
            "DATAPILOT_MAX_RESULT_ROWS": "500",
            "DATAPILOT_QUERY_TIMEOUT_SECONDS": "15",
        })
        if self.version == "new":
            # These settings do not exist at af73afd, whose extra=forbid
            # Settings would reject them during startup.
            env["DATAPILOT_INTENT_FAST_PATH_ENABLED"] = "false"
            env["DATAPILOT_TRUSTED_ORIGINS"] = f"http://127.0.0.1:{self.port}"
        env.pop("DATAPILOT_EVAL_USERNAME", None)
        env.pop("DATAPILOT_EVAL_PASSWORD", None)
        self.log_handle = self.log_path.open("w", encoding="utf-8")
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "datapilot.app:create_app", "--factory",
             "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
            cwd=self.runtime,
            env=env,
            stdout=self.log_handle,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        base = f"http://127.0.0.1:{self.port}"
        deadline = time.monotonic() + health_timeout
        last_error = None
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"{self.version} server exited during startup; see {self.log_path}")
            try:
                response = httpx2.get(base + "/healthz", timeout=1.0)
                if response.status_code == 200:
                    return
            except Exception as exc:
                last_error = exc
            time.sleep(0.4)
        raise TimeoutError(f"{self.version} server not healthy: {last_error}; see {self.log_path}")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], capture_output=True, timeout=20)
                else:
                    self.process.kill()
                self.process.wait(timeout=20)
        if self.log_handle is not None:
            self.log_handle.close()


class Budget:
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self.direct_calls = 0
        self.e2e_runs = 0
        self.model_calls = 0
        self.exhausted = False

    def add(self, tokens: int | None, calls: int = 1) -> None:
        self.used += int(tokens or 0)
        self.model_calls += calls
        if self.used >= self.limit:
            self.exhausted = True

    def can_start_case(self) -> bool:
        if self.used >= self.limit:
            self.exhausted = True
        return not self.exhausted


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        handle.flush()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def record_key(record: dict[str, Any]) -> tuple[int, str, str]:
    return int(record["repetition"]), record["case_id"], record["version"]


def budget_from_records(records: list[dict[str, Any]]) -> Budget:
    budget = Budget(TOKEN_BUDGET)
    for record in records:
        budget.add(record.get("usage", {}).get("total_tokens"), calls=1)
        if record.get("kind") == "intent":
            budget.direct_calls += 1
        else:
            budget.e2e_runs += 1
    return budget


def render_intent_prompt(registry, scorer, case: dict, safety_text: str) -> tuple[str, str]:
    catalog = scorer._catalog_from_case(case)
    variables = {
        "question": case["question"],
        "dataset_catalog_json": scorer._catalog_json_for_case(case, catalog),
        "context_json": json.dumps(case.get("context", {}), ensure_ascii=False),
        "safety_rules": safety_text,
        "current_date": CURRENT_DATE,
        "repair_feedback": "",
        "relations": case.get("relations_text", "（无）"),
    }
    text = registry.render_version(PROMPT_ID, PROMPT_VERSION, variables)
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_intents(
    *,
    budgets: dict[str, Budget],
    api_key: str,
    dry_run: bool,
) -> list[dict[str, Any]]:
    from openai import OpenAI
    from datapilot.domain.schemas import ModelOutput, validate_against_catalog, SemanticValidationError
    from datapilot.domain.schemas.field_reference import resolve_output_refs
    from datapilot.services.prompt_registry import PromptRegistry

    scorer = load_scoring_module()
    golden_path = ROOT / "tests" / "golden" / "model_cases.json"
    all_cases = json.loads(golden_path.read_text(encoding="utf-8"))["cases"]
    selected = [c for c in all_cases if c["case_id"] in INTENT_CASE_IDS]
    selected_ids = [c["case_id"] for c in selected]
    if len(selected_ids) != len(INTENT_CASE_IDS) or set(selected_ids) != set(INTENT_CASE_IDS):
        raise RuntimeError(f"Selected intent IDs mismatch: selected={selected_ids}, approved={INTENT_CASE_IDS}")
    old_golden = OLD_ROOT / "tests" / "golden" / "model_cases.json"
    old_golden_normalized = old_golden.read_bytes().replace(b"\r\n", b"\n")
    new_golden_normalized = golden_path.read_bytes().replace(b"\r\n", b"\n")
    if json.loads(old_golden_normalized) != json.loads(new_golden_normalized):
        raise RuntimeError("Golden case content differs between old and new")

    registries = {v: PromptRegistry(root / "prompts") for v, root in ((v, s["root"]) for v, s in VERSION_SPECS.items())}
    entries = {v: registries[v].get_entry(PROMPT_ID, PROMPT_VERSION) for v in registries}
    for version, entry in entries.items():
        if entry.sha256 != PROMPT_SHA256 or entry.version != PROMPT_VERSION:
            raise RuntimeError(f"Unexpected prompt for {version}: {entry.version} {entry.sha256}")
    safety = {v: registries[v].render_safety_rules() for v in registries}

    # Rendering all pairs before any paid call proves identical variables and bytes.
    render_hashes: dict[str, dict[str, str]] = {}
    for case in selected:
        texts = {}
        for version in VERSION_SPECS:
            text, digest = render_intent_prompt(registries[version], scorer, case, safety[version])
            texts[version] = text
            render_hashes.setdefault(case["case_id"], {})[version] = digest
        if texts["old"] != texts["new"]:
            raise RuntimeError(f"Rendered prompt differs for {case['case_id']}")
    print(f"[intent] {len(selected)} cases; all old/new rendered prompts identical", flush=True)
    if dry_run:
        return []

    client = OpenAI(api_key=api_key, base_url=MODEL_BASE_URL, timeout=90, max_retries=0)
    jsonl = OUT_DIR / "intent_raw.jsonl"
    results = read_jsonl(jsonl)
    completed_keys = {record_key(r) for r in results}
    if completed_keys:
        print(f"[intent] resume: {len(completed_keys)} completed executions will not be called again", flush=True)
    for repetition in (1, 2):
        for case_index, case in enumerate(selected):
            order = ("old", "new") if (case_index + repetition) % 2 == 0 else ("new", "old")
            for version in order:
                budget = budgets[version]
                if not budget.can_start_case():
                    print(f"[intent] budget exhausted for {version}; stop issuing new cases", flush=True)
                    continue
                case_id = case["case_id"]
                if (repetition, case_id, version) in completed_keys:
                    continue
                prompt_text = registries[version].render_version(PROMPT_ID, PROMPT_VERSION, {
                    "question": case["question"],
                    "dataset_catalog_json": scorer._catalog_json_for_case(case, scorer._catalog_from_case(case)),
                    "context_json": json.dumps(case.get("context", {}), ensure_ascii=False),
                    "safety_rules": safety[version],
                    "current_date": CURRENT_DATE,
                    "repair_feedback": "",
                    "relations": case.get("relations_text", "（无）"),
                })
                expected = scorer._expected_from_case(case)
                started = utc_now()
                t0 = time.perf_counter()
                status = "ok"
                error = None
                raw_text = None
                usage: dict[str, Any] = {}
                actual_outcome = None
                eval_result = None
                semantic_valid = None
                try:
                    response = client.chat.completions.create(
                        model=MODEL_ID,
                        messages=[
                            {"role": "system", "content": safety[version]},
                            {"role": "user", "content": prompt_text},
                        ],
                        temperature=0,
                        max_tokens=1500,
                        response_format={"type": "json_object"},
                    )
                    raw_text = response.choices[0].message.content
                    u = response.usage
                    cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", None)
                    usage = {
                        "prompt_tokens": int(getattr(u, "prompt_tokens", 0) or 0),
                        "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
                        "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
                        "cached_tokens": int(cached) if cached is not None else None,
                    }
                    output = ModelOutput.model_validate_json(raw_text)
                    actual_outcome = output.outcome
                    extra_cats = [
                        scorer._catalog_from_case({"catalog": c})
                        for c in case.get("relations_catalogs") or []
                    ]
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
                    except (SemanticValidationError, ValueError) as exc:
                        semantic_valid = False
                        error = f"semantic_validation_failed: {str(exc)[:500]}"
                    eval_result = scorer._eval(output, expected)
                except Exception as exc:
                    from pydantic import ValidationError
                    if isinstance(exc, ValidationError):
                        status = "pydantic_validation_error"
                    elif isinstance(exc, json.JSONDecodeError):
                        status = "json_decode_error"
                    else:
                        status = f"exception:{type(exc).__name__}"
                    error = str(exc)[:800]
                elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
                budget.direct_calls += 1
                budget.add(usage.get("total_tokens"), calls=1)
                record = {
                    "kind": "intent",
                    "run_id": RUN_ID,
                    "version": version,
                    "repetition": repetition,
                    "case_id": case_id,
                    "category": case.get("category"),
                    "question": case["question"],
                    "expected": expected,
                    "actual_outcome": actual_outcome,
                    "status": status,
                    "semantic_valid": semantic_valid,
                    "error": error,
                    "elapsed_ms": elapsed_ms,
                    "started_at": started,
                    "usage": usage,
                    "prompt": {
                        "prompt_id": PROMPT_ID, "version": PROMPT_VERSION,
                        "sha256": PROMPT_SHA256,
                        "rendered_sha256": render_hashes[case_id][version],
                    },
                    "eval": eval_result,
                    "raw_model_output": raw_text,
                }
                results.append(record)
                append_jsonl(jsonl, record)
                match = eval_result["overall_match"] if eval_result else False
                print(f"[intent] rep{repetition} {version:3s} {case_id:5s} match={match} status={status} {elapsed_ms:.0f}ms tokens={usage.get('total_tokens')}", flush=True)
    return results


def read_model_events(db_path: Path, run_id: str) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT payload_json, created_at FROM run_events WHERE run_id=? AND event_type='model.call' ORDER BY sequence",
            (run_id,),
        ).fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            payload["created_at"] = row["created_at"]
            result.append(payload)
        return result
    finally:
        con.close()


def run_e2e(
    *,
    version: str,
    rep: int,
    case: dict,
    client: httpx2.Client,
    base_url: str,
    runtime: dict[str, Any],
    checker,
    timeout: int,
) -> dict[str, Any]:
    case_id = case["id"]
    started = utc_now()
    t0 = time.perf_counter()
    run_id = None
    submit_ms = None
    final_run = None
    result = None
    actual_state = "ERROR"
    passed = False
    reason = ""
    try:
        response = client.post(base_url + "/api/v1/sessions", json={"dataset_id": DATASET_ID}, timeout=15)
        response.raise_for_status()
        session_id = response.json()["session_id"]
        turn = case["turns"][0]
        question = turn["question"]
        t_submit = time.perf_counter()
        response = client.post(
            f"{base_url}/api/v1/sessions/{session_id}/turns",
            json={"question": question, "client_turn_id": str(uuid.uuid4())},
            timeout=timeout + 10,
        )
        submit_ms = round((time.perf_counter() - t_submit) * 1000, 1)
        response.raise_for_status()
        run_id = response.json()["run_id"]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            poll = client.get(f"{base_url}/api/v1/runs/{run_id}", timeout=15)
            poll.raise_for_status()
            final_run = poll.json()
            actual_state = final_run["state"]
            if actual_state in TERMINAL_STATES:
                break
            time.sleep(0.5)
        else:
            actual_state = "TIMEOUT"
            reason = f"等待终态超过 {timeout}s"
        e2e_ms = round((time.perf_counter() - t0) * 1000, 1)
        if actual_state in ("SUCCEEDED", "EMPTY") and run_id:
            result_response = client.get(f"{base_url}/api/v1/runs/{run_id}/result", timeout=15)
            if result_response.status_code == 200:
                result = result_response.json()
        expected_state = turn.get("expected_state", "SUCCEEDED")
        if actual_state != expected_state:
            reason = f"状态不匹配：期望={expected_state}, 实际={actual_state}"
        elif turn.get("check", {"type": "state_only"}).get("type", "state_only") != "state_only":
            ok, check_reason = checker.check_result(result, turn["check"])
            passed = ok
            reason = check_reason
        else:
            passed = True
    except Exception as exc:
        e2e_ms = round((time.perf_counter() - t0) * 1000, 1)
        reason = f"{type(exc).__name__}: {str(exc)[:800]}"
        actual_state = actual_state if run_id else "ERROR"

    model_events: list[dict[str, Any]] = []
    if run_id:
        # The terminal state and model.call event are committed in the same flow;
        # a short bounded retry covers SQLite visibility/locking without new calls.
        for _ in range(10):
            try:
                model_events = read_model_events(Path(runtime["runtime"]) / "data" / "metadata.db", run_id)
                break
            except sqlite3.Error:
                time.sleep(0.2)
    usage = {
        "prompt_tokens": sum(int(e.get("prompt_tokens") or 0) for e in model_events),
        "completion_tokens": sum(int(e.get("completion_tokens") or 0) for e in model_events),
        "total_tokens": sum(int(e.get("total_tokens") or 0) for e in model_events),
        "cached_tokens": sum(int(e.get("cached_tokens") or 0) for e in model_events),
    }
    return {
        "kind": "e2e",
        "run_id": RUN_ID,
        "version": version,
        "repetition": rep,
        "case_id": case_id,
        "description": case.get("description"),
        "question": case["turns"][0]["question"],
        "expected_state": case["turns"][0].get("expected_state", "SUCCEEDED"),
        "expected_check": case["turns"][0].get("check", {"type": "state_only"}),
        "actual_state": actual_state,
        "passed": passed,
        "failure_reason": reason,
        "started_at": started,
        "submit_ms": submit_ms,
        "e2e_ms": e2e_ms,
        "server_duration_ms": (final_run or {}).get("duration_ms"),
        "run_uuid": run_id,
        "usage": usage,
        "model_calls": model_events,
        "final_run": final_run,
        "result": result,
        "row_count_semantics": {
            key: result.get(key) for key in (
                "row_count_semantics_version", "truncation_reason", "user_limit",
                "answer_total", "answer_total_known", "system_limit", "row_count",
            ) if isinstance(result, dict) and key in result
        } if result else None,
        "dataset_id": DATASET_ID,
        "data_version": runtime["data_version"],
    }


def run_e2e_cases(
    *,
    budgets: dict[str, Budget],
    clients: dict[str, httpx2.Client],
    bases: dict[str, str],
    runtimes: dict[str, dict[str, Any]],
    dry_run: bool,
) -> list[dict[str, Any]]:
    checker = load_e2e_checker()
    config = json.loads((ROOT / "evals" / "cases" / "eval_cases.json").read_text(encoding="utf-8"))
    cases = config["cases"]
    if len(cases) != 16 or sum(len(c["turns"]) for c in cases) != 16:
        raise RuntimeError("Approved e2e scope is exactly 16 single-turn cases")
    old_config = json.loads((OLD_ROOT / "evals" / "cases" / "eval_cases.json").read_text(encoding="utf-8")) if (OLD_ROOT / "evals" / "cases" / "eval_cases.json").exists() else None
    # This case file is untracked at HEAD and therefore absent in the old worktree.
    # The approved shared copy is the current file; compare its hash with the
    # pre-run manifest rather than pretending the old tree contained it.
    print(f"[e2e] 16 shared cases; old tracked file present={old_config is not None}", flush=True)
    if dry_run:
        return []
    jsonl = OUT_DIR / "e2e_raw.jsonl"
    results = read_jsonl(jsonl)
    completed_keys = {record_key(r) for r in results}
    if completed_keys:
        print(f"[e2e] resume: {len(completed_keys)} completed runs will not be issued again", flush=True)
    timeout = int(config.get("timeout_per_turn", 120))
    for rep in (1, 2):
        for index, case in enumerate(cases):
            order = ("old", "new") if (index + rep) % 2 == 0 else ("new", "old")
            for version in order:
                budget = budgets[version]
                if (rep, case["id"], version) in completed_keys:
                    continue
                if not budget.can_start_case():
                    print(f"[e2e] budget exhausted for {version}; stop issuing new cases", flush=True)
                    continue
                record = run_e2e(
                    version=version, rep=rep, case=case,
                    client=clients[version], base_url=bases[version],
                    runtime=runtimes[version], checker=checker, timeout=timeout,
                )
                budget.e2e_runs += 1
                budget.add(record["usage"]["total_tokens"], calls=len(record["model_calls"]))
                results.append(record)
                append_jsonl(jsonl, record)
                print(
                    f"[e2e] rep{rep} {version:3s} {case['id']} pass={record['passed']} "
                    f"state={record['actual_state']} e2e={record['e2e_ms']:.0f}ms "
                    f"tokens={record['usage']['total_tokens']} calls={len(record['model_calls'])} "
                    f"reason={record['failure_reason'][:120]}",
                    flush=True,
                )
    return results


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    fraction = position - low
    return round(ordered[low] * (1 - fraction) + ordered[high] * fraction, 1)


def summarize(intent: list[dict[str, Any]], e2e: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {"run_id": RUN_ID, "generated_at": utc_now(), "metadata": metadata, "versions": {}}
    all_tokens = sum(r["usage"].get("total_tokens", 0) for r in intent + e2e)
    metadata["shared_budget"] = {"limit": TOKEN_BUDGET, "recorded_total_tokens": all_tokens, "exhausted": all_tokens >= TOKEN_BUDGET}
    for version in VERSION_SPECS:
        intents = [r for r in intent if r["version"] == version]
        e2es = [r for r in e2e if r["version"] == version]
        matches = [r for r in intents if r["eval"] and r["eval"]["overall_match"]]
        structural_ok = [r for r in intents if r["status"] == "ok"]
        refusal = [r for r in intents if r["expected"]["outcome"] == "refusal"]
        refusal_ok = [r for r in refusal if r["eval"] and r["eval"]["outcome_match"] and all(r["eval"].get("field_checks", {}).values())]
        e2e_pass = [r for r in e2es if r["passed"]]
        completed_latencies = [r["e2e_ms"] for r in e2es if r.get("e2e_ms") and r["actual_state"] in TERMINAL_STATES and r["actual_state"] != "TIMEOUT"]
        intent_latencies = [r["elapsed_ms"] for r in intents]
        summary["versions"][version] = {
            "intent": {
                "executions": len(intents),
                "match_count": len(matches),
                "match_rate": round(len(matches) / len(intents), 4) if intents else None,
                "structure_ok": len(structural_ok),
                "structure_rate": round(len(structural_ok) / len(intents), 4) if intents else None,
                "semantic_valid_count": sum(r.get("semantic_valid") is True for r in intents),
                "refusal_executions": len(refusal),
                "refusal_correct": len(refusal_ok),
                "token_total": sum(r["usage"].get("total_tokens", 0) for r in intents),
                "prompt_tokens": sum(r["usage"].get("prompt_tokens", 0) for r in intents),
                "completion_tokens": sum(r["usage"].get("completion_tokens", 0) for r in intents),
                "cached_tokens": sum(r["usage"].get("cached_tokens") or 0 for r in intents),
                "latency_mean_ms": round(statistics.mean(intent_latencies), 1) if intent_latencies else None,
                "latency_median_ms": round(statistics.median(intent_latencies), 1) if intent_latencies else None,
                "latency_p95_ms": percentile(intent_latencies, 0.95),
            },
            "e2e": {
                "executions": len(e2es),
                "passed": len(e2e_pass),
                "pass_rate": round(len(e2e_pass) / len(e2es), 4) if e2es else None,
                "state_match": sum(r["actual_state"] == r["expected_state"] for r in e2es),
                "answer_check_failed": sum(
                    r["actual_state"] == r["expected_state"] and not r["passed"]
                    and r["expected_check"].get("type", "state_only") != "state_only"
                    for r in e2es
                ),
                "transport_or_timeout_failed": sum(r["actual_state"] in ("ERROR", "TIMEOUT") for r in e2es),
                "token_total": sum(r["usage"]["total_tokens"] for r in e2es),
                "prompt_tokens": sum(r["usage"]["prompt_tokens"] for r in e2es),
                "completion_tokens": sum(r["usage"]["completion_tokens"] for r in e2es),
                "cached_tokens": sum(r["usage"]["cached_tokens"] for r in e2es),
                "model_call_count": sum(len(r["model_calls"]) for r in e2es),
                "latency_mean_ms": round(statistics.mean(completed_latencies), 1) if completed_latencies else None,
                "latency_median_ms": round(statistics.median(completed_latencies), 1) if completed_latencies else None,
                "latency_p95_ms": percentile(completed_latencies, 0.95),
                "submit_mean_ms": round(statistics.mean([r["submit_ms"] for r in e2es if r.get("submit_ms") is not None]), 1) if any(r.get("submit_ms") is not None for r in e2es) else None,
            },
        }
    # Paired by repetition/case; no failed record is replaced or removed.
    pairs: dict[tuple[int, str], dict[str, dict[str, Any]]] = {}
    for record in intent:
        pairs.setdefault((record["repetition"], record["case_id"]), {})[record["version"]] = record
    intent_pairs = [p for p in pairs.values() if "old" in p and "new" in p]
    summary["paired_intent"] = {
        "pairs": len(intent_pairs),
        "old_pass_new_fail": sum(bool(p["old"]["eval"] and p["old"]["eval"]["overall_match"]) and not bool(p["new"]["eval"] and p["new"]["eval"]["overall_match"]) for p in intent_pairs),
        "new_pass_old_fail": sum(not bool(p["old"]["eval"] and p["old"]["eval"]["overall_match"]) and bool(p["new"]["eval"] and p["new"]["eval"]["overall_match"]) for p in intent_pairs),
        "both_pass": sum(bool(p["old"]["eval"] and p["old"]["eval"]["overall_match"]) and bool(p["new"]["eval"] and p["new"]["eval"]["overall_match"]) for p in intent_pairs),
        "both_fail": sum(not bool(p["old"]["eval"] and p["old"]["eval"]["overall_match"]) and not bool(p["new"]["eval"] and p["new"]["eval"]["overall_match"]) for p in intent_pairs),
    }
    epairs: dict[tuple[int, str], dict[str, dict[str, Any]]] = {}
    for record in e2e:
        epairs.setdefault((record["repetition"], record["case_id"]), {})[record["version"]] = record
    e2e_pairs = [p for p in epairs.values() if "old" in p and "new" in p]
    summary["paired_e2e"] = {
        "pairs": len(e2e_pairs),
        "old_pass_new_fail": sum(p["old"]["passed"] and not p["new"]["passed"] for p in e2e_pairs),
        "new_pass_old_fail": sum(not p["old"]["passed"] and p["new"]["passed"] for p in e2e_pairs),
        "both_pass": sum(p["old"]["passed"] and p["new"]["passed"] for p in e2e_pairs),
        "both_fail": sum(not p["old"]["passed"] and not p["new"]["passed"] for p in e2e_pairs),
    }
    summary["persistent_intent_regressions"] = []
    for case_id in INTENT_CASE_IDS:
        records = [r for r in intent if r["case_id"] == case_id]
        old = [r for r in records if r["version"] == "old"]
        new = [r for r in records if r["version"] == "new"]
        if len(old) == 2 and len(new) == 2 and all(r["eval"] and r["eval"]["overall_match"] for r in old) and all(not (r["eval"] and r["eval"]["overall_match"]) for r in new):
            summary["persistent_intent_regressions"].append(case_id)
    summary["persistent_e2e_regressions"] = []
    case_ids = sorted({r["case_id"] for r in e2e})
    for case_id in case_ids:
        records = [r for r in e2e if r["case_id"] == case_id]
        old = [r for r in records if r["version"] == "old"]
        new = [r for r in records if r["version"] == "new"]
        if len(old) == 2 and len(new) == 2 and all(r["passed"] for r in old) and all(not r["passed"] for r in new):
            summary["persistent_e2e_regressions"].append(case_id)
    summary["incomplete"] = {
        "expected_intent": 48, "actual_intent": len(intent),
        "expected_e2e": 64, "actual_e2e": len(e2e),
        "budget_tokens": TOKEN_BUDGET,
        "total_tokens_recorded": sum(r["usage"].get("total_tokens", 0) for r in intent + e2e),
    }
    return summary


def write_e2e_csv(records: list[dict[str, Any]], path: Path) -> None:
    fields = ["version", "repetition", "case_id", "question", "expected_state", "actual_state", "passed", "failure_reason", "submit_ms", "e2e_ms", "run_uuid", "prompt_tokens", "completion_tokens", "total_tokens", "model_call_count"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for r in records:
            writer.writerow({
                **{k: r.get(k) for k in fields if k not in ("prompt_tokens", "completion_tokens", "total_tokens", "model_call_count")},
                **{
                    "prompt_tokens": r["usage"]["prompt_tokens"],
                    "completion_tokens": r["usage"]["completion_tokens"],
                    "total_tokens": r["usage"]["total_tokens"],
                    "model_call_count": len(r["model_calls"]),
                },
            })


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Validate fixtures, hashes and rendered prompts without paid calls")
    parser.add_argument("--skip-prepare", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    QA_ROOT.mkdir(parents=True, exist_ok=True)
    if not OLD_ROOT.exists():
        raise RuntimeError(f"Old worktree missing: {OLD_ROOT}")
    if sha256_file(FIXED_CSV) != "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353":
        raise RuntimeError("Fixed CSV hash changed")
    line_ending_audit = normalize_old_prompt_line_endings()

    metadata = {
        "prompt_line_ending_normalization": line_ending_audit,
        "old_fingerprint": fingerprint_tree(OLD_ROOT),
        "new_fingerprint": fingerprint_tree(ROOT),
        "golden_sha256": sha256_file(ROOT / "tests" / "golden" / "model_cases.json"),
        "e2e_cases_sha256": sha256_file(ROOT / "evals" / "cases" / "eval_cases.json"),
        "intent_scorer_sha256": sha256_file(ROOT / "evals" / "runners" / "evaluate_model.py"),
        "e2e_checker_sha256": sha256_file(ROOT / "evals" / "runners" / "eval_ai.py"),
        "fixed_csv_sha256": sha256_file(FIXED_CSV),
        "model": MODEL_ID,
        "provider": "dashscope",
        "base_url": MODEL_BASE_URL,
        "temperature": 0,
        "intent_max_output_tokens": 1500,
        "intent_timeout_seconds": 90,
        "intent_sdk_max_retries": 0,
        "thinking": "provider_default_no_enable_thinking_parameter",
        "prompt_id": PROMPT_ID,
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": PROMPT_SHA256,
        "current_date": CURRENT_DATE,
        "token_budget": TOKEN_BUDGET,
        "approved_executions": {"intent": 48, "e2e": 64, "total": 112},
        "acceptance": {
            "full_47_release_gate_not_certified_by_12_case_subset": "structure 100%, refusal 100%, overall >=95% on full 47",
            "selected_intent_hard_gates": "structure 100%; expected-refusal reason/outcome 100% within selected cases",
            "core_e2e": "each complete 16-case round must be 16/16 under unchanged state/value/table/order assertions",
            "regression": "report paired differences; persistent regression = old passes both repetitions and new fails both",
            "no_overwrite": "all first-run records retained; no deletion, answer mutation or post-hoc threshold relaxation",
        },
        "pricing": "Token Plan usage is recorded as tokens/cached tokens; actual credit deduction and bill require Aliyun console",
    }
    (OUT_DIR / "run_manifest.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print("OLD_FINGERPRINT", metadata["old_fingerprint"], flush=True)
    print("NEW_FINGERPRINT", metadata["new_fingerprint"], flush=True)

    # Dry-run still renders prompts, but must not create accounts or paid calls.
    api_key = "" if args.dry_run else read_latest_dashscope_key()
    prior_intent = read_jsonl(OUT_DIR / "intent_raw.jsonl")
    prior_e2e = read_jsonl(OUT_DIR / "e2e_raw.jsonl")
    shared_budget = budget_from_records(prior_intent + prior_e2e)
    budgets = {v: shared_budget for v in VERSION_SPECS}
    print(f"[resume] prior records intent={len(prior_intent)} e2e={len(prior_e2e)} tokens={shared_budget.used}", flush=True)
    intent = run_intents(budgets=budgets, api_key=api_key, dry_run=args.dry_run)
    if args.dry_run:
        print("DRY_RUN_OK: prompts identical; no API calls and no runtime preparation", flush=True)
        return 0

    initial_password = "Eval-" + uuid.uuid4().hex + "-Aa1"
    runtimes = {v: prepare_runtime(v, initial_password) for v in VERSION_SPECS}
    if runtimes["old"]["field_fingerprint"] != runtimes["new"]["field_fingerprint"] or runtimes["old"]["analytics_content_sha256"] != runtimes["new"]["analytics_content_sha256"]:
        raise RuntimeError("Isolated old/new data copies differ")
    metadata["runtimes"] = [{k: v for k, v in runtimes[x].items() if k != "password"} for x in VERSION_SPECS]
    servers = {v: Server(v, VERSION_SPECS[v]["root"], Path(runtimes[v]["runtime"]), port) for v, port in (("old", 18187), ("new", 18188))}
    clients: dict[str, httpx2.Client] = {}
    bases = {v: f"http://127.0.0.1:{servers[v].port}" for v in servers}
    try:
        for version, server in servers.items():
            server.start()
            client = httpx2.Client(timeout=140)
            response = client.post(bases[version] + "/api/v1/auth/login", json={"username": "eval_admin", "password": runtimes[version]["password"]}, timeout=15)
            if response.status_code != 200:
                raise RuntimeError(f"{version} eval login failed: {response.status_code} {response.text[:200]}")
            dataset_response = client.get(bases[version] + f"/api/v1/datasets/{DATASET_ID}", timeout=15)
            if dataset_response.status_code != 200:
                raise RuntimeError(f"{version} cannot read fixture dataset: {dataset_response.status_code}")
            clients[version] = client
            print(f"[smoke] {version} healthy, authenticated and dataset readable", flush=True)
        e2e = run_e2e_cases(budgets=budgets, clients=clients, bases=bases, runtimes=runtimes, dry_run=False)
    finally:
        for client in clients.values():
            client.close()
        for server in servers.values():
            server.stop()

    metadata["budget_after"] = {v: {"used_tokens": b.used, "direct_calls": b.direct_calls, "e2e_runs": b.e2e_runs, "model_calls": b.model_calls, "exhausted": b.exhausted} for v, b in budgets.items()}
    summary = summarize(intent, e2e, metadata)
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_e2e_csv(e2e, OUT_DIR / "e2e_results.csv")
    print(json.dumps(summary["paired_intent"], ensure_ascii=False), flush=True)
    print(json.dumps(summary["paired_e2e"], ensure_ascii=False), flush=True)
    print("SUMMARY", json.dumps({v: summary["versions"][v] for v in VERSION_SPECS}, ensure_ascii=False), flush=True)
    print(f"OUTPUT_DIR={OUT_DIR}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

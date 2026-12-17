from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_ROWS = 100_000
QUERY_TIMEOUT_SECONDS = 15
MAX_RESULT_ROWS = 500
PREVIEW_ROWS = 20
DEFAULT_TRUSTED_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
OriginKey = tuple[str, str, int]

MAX_CLARIFICATION_ROUNDS = 2
MAX_QUESTIONS_PER_ROUND = 5
MODEL_TIMEOUT_SECONDS = 90
MODEL_MAX_OUTPUT_TOKENS = 1500
EXPLANATION_TIMEOUT_SECONDS = 90
REPORT_SUMMARY_TIMEOUT_SECONDS = 10


def parse_origin(value: str) -> OriginKey:
    """解析并严格规范化一个浏览器 Origin。

    只接受 http(s) + host + 可选端口；不接受路径、query、fragment、
    userinfo、通配符、空白或无法解析的端口。配置校验先去除整体首尾空白；
    单个末尾 "/" 作为空 path 接受，本函数不允许任何内部空白。
    """
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("Origin 不能为空或包含首尾空白")
    if any(char.isspace() for char in value):
        raise ValueError("Origin 不允许包含空白")
    if any(char in value for char in "*?#@\\"):
        raise ValueError(
            "Origin 不允许通配符、query、fragment、userinfo 或反斜杠"
        )

    # urlsplit 不会把空 query/fragment 分隔符与缺失分隔符区分开，额外拒绝，
    # 因而 http://example.com? 与 http://example.com# 也不能蒙混过关。
    if "?" in value or "#" in value:
        raise ValueError("Origin 不允许 query 或 fragment")

    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Origin 端口或 URL 格式非法") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("Origin scheme 仅允许 http 或 https")
    if not parsed.hostname:
        raise ValueError("Origin 缺少 host")
    if parsed.netloc.endswith(":"):
        raise ValueError("Origin 端口不能为空")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Origin 不允许 userinfo")
    if parsed.path not in {"", "/"}:
        raise ValueError("Origin 不允许路径")
    if parsed.query or parsed.fragment:
        raise ValueError("Origin 不允许 query 或 fragment")

    host = parsed.hostname.lower()
    if not host or host.endswith("."):
        raise ValueError("Origin host 不能为空或使用末尾点")
    if any(char in host for char in "*"):
        raise ValueError("Origin host 不允许通配符")

    # 对 IP 字面量规范化（例如 IPv6 压缩形式）；域名保持小写精确比较，
    # 不做 DNS 解析，也不把 localhost 与 127.0.0.1 合并。
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        host = ip.compressed
    if all(char.isdigit() or char == "." for char in host):
        try:
            host = str(ipaddress.IPv4Address(host))
        except ValueError as exc:
            raise ValueError("Origin host 不是合法的 IPv4 字面量") from exc

    scheme = parsed.scheme.lower()
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Origin port 必须在 1~65535 范围内")
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, host, port


class Settings(BaseSettings):
    """集中管理非敏感配置，并对已确认的硬上限做启动校验。"""

    model_config = SettingsConfigDict(
        env_prefix="DATAPILOT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        case_sensitive=False,
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    trusted_origins: str = DEFAULT_TRUSTED_ORIGINS
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    workspace_root: Path = Field(default_factory=lambda: PROJECT_ROOT)

    max_upload_bytes: int = Field(default=MAX_UPLOAD_BYTES, gt=0, le=MAX_UPLOAD_BYTES)
    max_rows: int = Field(default=MAX_ROWS, gt=0, le=MAX_ROWS)
    query_timeout_seconds: int = Field(
        default=QUERY_TIMEOUT_SECONDS, gt=0, le=QUERY_TIMEOUT_SECONDS
    )
    max_result_rows: int = Field(default=MAX_RESULT_ROWS, gt=0, le=MAX_RESULT_ROWS)
    preview_rows: int = Field(default=PREVIEW_ROWS, gt=0, le=PREVIEW_ROWS)
    max_clarification_rounds: int = Field(
        default=MAX_CLARIFICATION_ROUNDS, gt=0, le=MAX_CLARIFICATION_ROUNDS
    )
    max_questions_per_round: int = Field(
        default=MAX_QUESTIONS_PER_ROUND, gt=0, le=MAX_QUESTIONS_PER_ROUND
    )
    # DP-040：FR-033 生成段修复重试次数（Q-015 已确认 1 次；上限锁死，不允许配置放大）
    max_generation_retries: int = Field(default=1, ge=0, le=1)

    model_provider: Literal["dashscope", "deepseek"] = "dashscope"
    model_base_url: str = ""
    model_id: str = "qwen3.8-flash"
    model_timeout_seconds: int = Field(
        default=MODEL_TIMEOUT_SECONDS, ge=1, le=90
    )
    model_max_output_tokens: int = Field(
        default=MODEL_MAX_OUTPUT_TOKENS, ge=256, le=8192
    )
    explanation_timeout_seconds: int = Field(
        default=EXPLANATION_TIMEOUT_SECONDS, ge=3, le=90
    )
    report_summary_timeout_seconds: int = Field(
        default=REPORT_SUMMARY_TIMEOUT_SECONDS, ge=3, le=30
    )
    # DP-128：仅对确定性准入的简单意图在首次尝试关闭思考；默认关闭，
    # 必须通过质量/性能门禁后才可由负责人显式启用。
    intent_fast_path_enabled: bool = False
    prompt_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "prompts")

    # DP-070（FR-014 / Q5=A）：指标变更审计的"变更人"标识，本地单用户可配置
    operator: str = Field(default="本地用户")

    # DP-114（FR-069 / BR-128 / TS-20）：登录锁定与会话时长，可配置
    # （默认 5 次失败锁 10 分钟、会话 8 小时；阈值/时长随内网运维调整）
    auth_max_failed_logins: int = Field(default=5, ge=1, le=10)
    auth_lockout_minutes: int = Field(default=10, ge=1, le=60)
    auth_session_ttl_hours: int = Field(default=8, ge=1, le=24)

    # FR-067（DEC-20261210-81）：MySQL 本地数据源连接参数；密码 SecretStr 打码（BR-103）
    mysql_host: str = ""
    mysql_port: int = Field(default=3306, ge=1, le=65535)
    mysql_user: str = ""
    mysql_password: SecretStr = SecretStr("")
    mysql_database: str = ""

    @property
    def mysql_configured(self) -> bool:
        """MySQL 数据源是否已配置（host+user 均非空，BR-103 只报是否配置）。"""
        return bool(self.mysql_host.strip() and self.mysql_user.strip())

    @field_validator("mysql_host")
    @classmethod
    def validate_mysql_loopback_host(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized and normalized not in LOOPBACK_HOSTS:
            raise ValueError(
                f"MySQL 仅允许本地连接（回环地址 {sorted(LOOPBACK_HOSTS)}），收到: {value!r}"
            )
        return normalized

    @field_validator("operator")
    @classmethod
    def validate_operator(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("变更人标识不能为空（Q5：默认「本地用户」，可用 DATAPILOT_OPERATOR 配置）")
        return normalized

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        """DP-124（SEC-017，Q-D124-A 选 A）：绑定地址校验。

        默认回环（secure by default，不显式设置绝不暴露）；显式 opt-in
        允许 0.0.0.0 或合法 IPv4 做局域网绑定——启动时由 app lifespan 打
        lan_binding_http_risk 警告兜底。不支持域名（避免 DNS 劫持面），
        本期不做 IPv6 全接口（::）绑定。
        """
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("绑定地址不能为空")
        if normalized in LOOPBACK_HOSTS:
            return normalized
        try:
            ip = ipaddress.IPv4Address(normalized)
        except ValueError as exc:
            raise ValueError(
                f"绑定地址仅允许回环 {sorted(LOOPBACK_HOSTS)}、0.0.0.0 或合法 IPv4"
                f"（不支持域名，避免 DNS 劫持面），收到: {value!r}"
            ) from exc
        return str(ip)

    @field_validator("trusted_origins")
    @classmethod
    def validate_trusted_origins(cls, value: str) -> str:
        """逐项校验，错误带 1-based 序号；任何非法项都拒绝启动。"""
        if not isinstance(value, str):
            raise ValueError("必须是英文逗号分隔的 Origin 字符串")
        raw_items = value.split(",")
        normalized: list[str] = []
        for index, raw in enumerate(raw_items, start=1):
            # 仅去除配置项首尾空白；末尾单个 "/" 由 parse_origin 视为空 path
            # 接受，多个 "/" 属于路径，必须拒绝。
            item = raw.strip()
            try:
                scheme, host, port = parse_origin(item)
            except ValueError as exc:
                raise ValueError(
                    f"第 {index} 项 {raw!r} 非法：{exc}；合法格式为 "
                    "http(s)://host[:port]，不得包含路径、query、fragment、"
                    "userinfo 或通配符"
                ) from exc
            default_port = 443 if scheme == "https" else 80
            rendered_host = f"[{host}]" if ":" in host else host
            normalized.append(
                f"{scheme}://{rendered_host}"
                f"{'' if port == default_port else f':{port}'}"
            )
        return ",".join(normalized)

    @property
    def trusted_origin_keys(self) -> frozenset[OriginKey]:
        """已校验配置的精确三元组集合；不在请求期做宽松主机名比较。"""
        return frozenset(
            parse_origin(item)
            for item in self.trusted_origins.split(",")
            if item
        )

    @property
    def is_bound_to_loopback(self) -> bool:
        """是否仅绑定回环地址（不对外暴露）。供启动警告与安全判定使用。"""
        return self.host in LOOPBACK_HOSTS


@dataclass(frozen=True)
class KeyStatus:
    """只保存密钥是否存在，不保存密钥值。"""

    dashscope_configured: bool
    deepseek_configured: bool

    @classmethod
    def from_environment(
        cls, environ: Mapping[str, str] | None = None
    ) -> "KeyStatus":
        source = os.environ if environ is None else environ
        return cls(
            dashscope_configured=cls._present(source, "DASHSCOPE_API_KEY"),
            deepseek_configured=cls._present(source, "DEEPSEEK_API_KEY"),
        )

    def configured_for(self, provider: str) -> bool:
        if provider == "dashscope":
            return self.dashscope_configured
        if provider == "deepseek":
            return self.deepseek_configured
        raise ValueError(f"未知模型供应商: {provider!r}")

    @staticmethod
    def _present(environ: Mapping[str, str], name: str) -> bool:
        value = environ.get(name, "")
        return bool(value and value.strip())


# ---- DP-050：FR-061 本地运行参数配置（EX-038/039） ------------------------
# 每个参数的合法范围（含硬上限）；配置只可调小、不可突破。
PARAM_RANGES: dict[str, str] = {
    "max_upload_bytes": "1~20971520（20MB 硬上限）",
    "max_rows": "1~100000（10 万行硬上限）",
    "query_timeout_seconds": "1~15（15 秒硬上限）",
    "max_result_rows": "1~500（500 行硬上限）",
    "preview_rows": "1~20（预览行数硬上限）",
    "max_clarification_rounds": "1~2（澄清轮次硬上限）",
    "max_questions_per_round": "1~5（每轮澄清问题数硬上限）",
    "model_timeout_seconds": "1~90（意图模型调用秒数）",
    "explanation_timeout_seconds": "3~90（按需 AI 解读单次调用秒数）",
    "report_summary_timeout_seconds": "3~30（报告 AI 解读单次调用秒数）",
    "auth_max_failed_logins": "1~10（登录失败锁定阈值）",
    "auth_lockout_minutes": "1~60（锁定时长分钟）",
    "auth_session_ttl_hours": "1~24（会话有效小时）",
    # DP-124（SEC-017）：绑定地址合法范围（非法时 load_settings 提示此范围）
    "host": "回环 127.0.0.1/::1/localhost，或 0.0.0.0/合法 IPv4（不支持域名；对外暴露需知悉 HTTP 明文风险，见 deployment.md SEC-017）",
    "trusted_origins": (
        "英文逗号分隔的精确 Origin，每项格式 http(s)://host[:port]；"
        "默认 http://localhost:5173,http://127.0.0.1:5173；"
        "禁止 *、路径、query、fragment、userinfo 和空 host"
    ),
}


def load_settings() -> Settings:
    """加载本地配置（.env / 环境变量）。

    FR-061 验收 2 / EX-038、EX-039：配置值不合法时**拒绝加载并提示合法范围**，
    不静默回退、不静默使用错误值；重新加载 = 重启服务（Q5=A）。
    """
    try:
        return Settings()
    except ValidationError as exc:
        lines = ["配置加载失败，已拒绝使用错误配置启动（FR-061）："]
        for err in exc.errors():
            field = ".".join(str(part) for part in err.get("loc", ()))
            hint = PARAM_RANGES.get(field, "见 docs/03-PRD.md FR-061 参数说明")
            lines.append(f"- {field}：{err.get('msg')}；合法范围：{hint}")
        raise ValueError("\n".join(lines)) from exc

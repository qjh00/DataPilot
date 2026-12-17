from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .api.artifacts import router as artifacts_router
from .api.audit import router as audit_router
from .api.auth import router as auth_router
from .api.datasets import router as datasets_router
from .api.errors import ApiError, error_payload
from .api.evaluations import router as evaluations_router
from .api.exports import router as exports_router
from .api.metrics import router as metrics_router
from .api.mysql import router as mysql_router
from .api.reports import router as reports_router
from .api.runs import router as runs_router
from .api.sessions import router as sessions_router
from .api.uploads import router as uploads_router
from .api.users import router as users_router
from .config import KeyStatus, Settings, load_settings
from .infrastructure.db.connection import connect_metadata
from .infrastructure.db.migrations import apply_migrations, backfill_legacy_ownership
from .infrastructure.model.errors import ModelConfigurationError
from .infrastructure.model.openai_compatible_gateway import (
    OpenAICompatibleGateway,
)
from .infrastructure.storage.file_storage import FileStorage
from .logging_config import configure_logging
from .middleware import AuthMiddleware, CsrfGuardMiddleware, RequestIdMiddleware
from .security.paths import ensure_workspace_dirs
from .services.analysis_dispatcher import AnalysisTaskDispatcher
from .services.audit_service import (
    AuditService,
    AuditWriteError,
    match_audit_route,
)
from .services.prompt_registry import PromptRegistry
from .services.run_service import RunService
from .services.session_service import SessionService

_MODEL_ENV_KEYS = {
    "dashscope": "DASHSCOPE_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}


def _build_model_gateway(
    settings: Settings, prompt_registry: PromptRegistry
) -> OpenAICompatibleGateway | None:
    """按配置构造模型网关；缺少 key 或配置非法时返回 None（不阻塞启动）。"""
    env_key = _MODEL_ENV_KEYS.get(settings.model_provider)
    api_key = os.environ.get(env_key) if env_key else None
    if not api_key:
        return None
    try:
        return OpenAICompatibleGateway(
            settings, prompt_registry, api_key, settings.model_id
        )
    except ModelConfigurationError:
        return None


def create_app(
    settings: Settings | None = None,
    key_status: KeyStatus | None = None,
) -> FastAPI:
    """创建最小应用；启动时准备目录与日志，不执行模型或数据库调用。"""
    # FR-061：未显式传入时经 load_settings 加载（非法配置拒绝启动并提示合法范围）
    app_settings = settings or load_settings()
    app_key_status = key_status or KeyStatus.from_environment()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        paths = ensure_workspace_dirs(app_settings.workspace_root)
        runtime = configure_logging(paths.logs, level=app_settings.log_level)

        # DP-124（SEC-017，Q-D124-A 选 A）：非回环绑定=显式 opt-in 对外暴露，
        # 启动时明示 HTTP 明文窃听风险；回环绑定（默认）不打此警告。
        if not app_settings.is_bound_to_loopback:
            logging.getLogger("datapilot.app").warning(
                "lan_binding_http_risk: 绑定地址 %s 已对外暴露，内网 HTTP 明文传输，"
                "口令/会话令牌可被同网段嗅探（SEC-017）。建议 HTTPS 反向代理或仅限可信网络。",
                app_settings.host,
                extra={
                    "event": "lan_binding_http_risk",
                    "host": app_settings.host,
                    "sec": "SEC-017",
                },
            )

        app.state.settings = app_settings
        app.state.workspace_paths = paths
        app.state.key_status = app_key_status

        try:
            metadata_db_path = paths.data / "metadata.db"
            connection = connect_metadata(metadata_db_path)
            try:
                applied_migrations = apply_migrations(
                    connection, backup_dir=paths.backup
                )
                backfill_legacy_ownership(connection)
            finally:
                connection.close()

            app.state.metadata_db_path = metadata_db_path
            app.state.applied_migrations = applied_migrations
            app.state.file_storage = FileStorage(app_settings.workspace_root)
            app.state.analytics_db_path = paths.data / "analytics.db"
            app.state.prompt_registry = PromptRegistry(app_settings.prompt_dir)

            # 构造模型网关：无 key 则为 None，编排时降级为 MODEL_UNAVAILABLE
            app.state.model_gateway = _build_model_gateway(
                app_settings, app.state.prompt_registry
            )

            # 启动恢复：崩溃残留的非终态运行标记为 FAILED
            try:
                RunService(metadata_db_path).recover_stale_runs()
            except Exception:  # noqa: BLE001 - 恢复失败不阻塞启动
                logging.getLogger("datapilot.app").exception(
                    "recover_stale_runs_failed"
                )

            if not app_key_status.configured_for(app_settings.model_provider):
                logging.getLogger("datapilot.app").warning(
                    "model_key_missing",
                    extra={"event": "model_key_missing"},
                )

            yield
        finally:
            # 先等待已提交的分析任务完成，再关闭日志监听，避免尾部事件丢失。
            dispatcher = getattr(app.state, "analysis_dispatcher", None)
            if dispatcher is not None:
                dispatcher.shutdown()
            runtime.stop()

    app = FastAPI(title="DataPilot", version="0.1.0", lifespan=lifespan)
    # 不依赖 lifespan 也可提交；TestClient/ASGI 嵌入调用与生产共用同一执行器。
    app.state.analysis_dispatcher = AnalysisTaskDispatcher(max_concurrent=2)
    # DP-115：AuthMiddleware 先注册（内层），RequestIdMiddleware 后注册（外层），
    # 保证 401/403 拒绝响应也带 X-Request-ID；DP-118：CSRF 双保险居中（写请求校验）
    app.add_middleware(
        AuthMiddleware,
        get_session_service=lambda: SessionService(app.state.metadata_db_path),
    )
    app.add_middleware(
        CsrfGuardMiddleware,
        trusted_origins=app_settings.trusted_origin_keys,
    )
    app.add_middleware(RequestIdMiddleware)

    def _audit_request_failure(request: Request, code: str) -> None:
        """DP-117：失败留痕（FR-073 GWT1 成败均记）；补写失败仅记错误日志。"""
        try:
            spec = match_audit_route(request.method, request.url.path)
            if spec is None:
                return
            action, target_type, param = spec
            AuditService(app.state.metadata_db_path).record(
                getattr(request.state, "actor", None),
                action=action,
                result="fail",
                target_type=target_type,
                target_id=request.path_params.get(param) if param else None,
                detail={"error_code": code},
            )
        except Exception:  # noqa: BLE001 - 补写失败不得覆盖原错误响应（TC-117-14）
            logging.getLogger("datapilot.audit").exception("audit_write_failed")

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        # AuditWriteError 自身就是审计通道故障，不再补记（再写必失败）
        if not isinstance(exc, AuditWriteError):
            _audit_request_failure(request, exc.code)
        request_id = getattr(request.state, "request_id", "")
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(
                exc.code, exc.message, exc.details, request_id
            ),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        """业务级 HTTPException（如指标校验 422）同样补记 fail 审计行。"""
        _audit_request_failure(request, f"HTTP_{exc.status_code}")
        return JSONResponse(
            status_code=exc.status_code,
            content=jsonable_encoder({"detail": exc.detail}),
            headers=exc.headers,
        )

    app.include_router(uploads_router, prefix="/api/v1")
    app.include_router(datasets_router, prefix="/api/v1")
    app.include_router(mysql_router, prefix="/api/v1")
    app.include_router(metrics_router, prefix="/api/v1")
    app.include_router(sessions_router, prefix="/api/v1")
    app.include_router(runs_router, prefix="/api/v1")
    app.include_router(artifacts_router, prefix="/api/v1")
    app.include_router(exports_router, prefix="/api/v1")
    app.include_router(evaluations_router, prefix="/api/v1")
    app.include_router(reports_router, prefix="/api/v1")
    # DP-118：登录/账号管理（FR-069/070）
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(users_router, prefix="/api/v1")
    # DP-119：审计查看（FR-073，仅管理员；本期无导出）
    app.include_router(audit_router, prefix="/api/v1")

    @app.get("/healthz")
    def healthz() -> dict[str, object]:
        return {
            "status": "ok",
            "app_env": app_settings.app_env,
            "workspace_ready": True,
            "model_provider": app_settings.model_provider,
            "model_key_configured": app_key_status.configured_for(
                app_settings.model_provider
            ),
        }

    return app

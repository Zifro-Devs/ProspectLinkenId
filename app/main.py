from __future__ import annotations

import logging
import logging.handlers
import math
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ai_service import AIService
from .apify_client import ApifyClient
from .auth import (
    SESSION_COOKIE,
    LoginRateLimiter,
    check_credentials,
    create_session_token,
    verify_session_token,
)
from .config import BASE_DIR, Settings, settings as default_settings
from .errors import AppError, FilterError, NotFoundError
from .exporter import make_csv_bytes, make_xlsx_bytes
from .filters import EstimateRequest, Filters, SearchRequest
from .openrouter_client import OpenRouterClient
from .repository import Repository
from .service import SearchService

logger = logging.getLogger("prospecta")


def configure_logging(level: str = "INFO") -> None:
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    if not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers):
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / "app.log",
            maxBytes=2_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    if not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
        for h in root.handlers
    ):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)
    # Evita el ruido de cada GET/POST HTTP en consola; los errores sí se registran.
    logging.getLogger("httpx").setLevel(logging.WARNING)


class CountRequest(BaseModel):
    filters: Filters = Field(default_factory=Filters)


class AnalyzeRequest(BaseModel):
    profile_ids: list[str] | None = None
    search_id: str | None = None
    force: bool = False
    limit: int | None = Field(default=None, ge=1, le=10000)


class ClearResultsRequest(BaseModel):
    search_id: str | None = None


class PromptUpdateRequest(BaseModel):
    content: str = Field(min_length=40, max_length=60000)


class LoginRequest(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=500)


class CriteriaUpdateRequest(BaseModel):
    answers: dict[str, Any]


class ContactedRequest(BaseModel):
    contacted: bool


def _valid_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def create_app(
    app_settings: Settings | None = None,
    *,
    repo_factory: Callable[[], Repository] | None = None,
    apify_factory: Callable[[], ApifyClient] | None = None,
    openrouter_factory: Callable[[], OpenRouterClient] | None = None,
) -> FastAPI:
    cfg = app_settings or default_settings
    configure_logging(cfg.log_level)
    repo_factory = repo_factory or (lambda: Repository(cfg.database_url))

    def default_apify_factory() -> ApifyClient:
        return ApifyClient(
            token=cfg.apify_token,
            api_base=cfg.apify_api_base,
            instant_url=cfg.apify_instant_url,
            actor_slug=cfg.actor_slug,
        )

    def default_openrouter_factory() -> OpenRouterClient:
        return OpenRouterClient(
            api_key=cfg.openrouter_api_key,
            model=cfg.openrouter_model,
            base_url=cfg.openrouter_base_url,
            timeout_seconds=cfg.ai_timeout_seconds,
            reasoning_enabled=cfg.ai_reasoning_enabled,
        )

    service = SearchService(
        cfg,
        repo_factory=repo_factory,
        apify_factory=apify_factory or default_apify_factory,
    )
    ai_service = AIService(
        cfg,
        repo_factory=repo_factory,
        client_factory=openrouter_factory or default_openrouter_factory,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        static_dir = BASE_DIR / "static"
        logger.info("Prospecta iniciada (host=%s, port=%s)", cfg.host, cfg.port)
        if not static_dir.exists():
            logger.warning("Directorio static no encontrado: %s", static_dir)
        yield
        service.shutdown()
        ai_service.shutdown()

    app = FastAPI(
        title="Prospecta",
        description="Descubrimiento y organización de perfiles profesionales con Apify + PostgreSQL",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.service = service
    app.state.ai_service = ai_service

    login_limiter = LoginRateLimiter()

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        if not cfg.auth_enabled:
            return await call_next(request)
        path = request.url.path
        if (
            path in {"/healthz", "/login", "/api/auth/login", "/api/auth/logout", "/favicon.ico"}
            or path.startswith("/static/")
        ):
            return await call_next(request)
        token = request.cookies.get(SESSION_COOKIE)
        if verify_session_token(token, cfg.app_username, cfg.app_password, cfg.auth_secret):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse(status_code=401, content={"detail": "No autorizado. Inicia sesión."})
        return RedirectResponse(url="/login", status_code=303)

    @app.exception_handler(AppError)
    async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages: list[str] = []
        safe_errors: list[dict[str, Any]] = []
        for err in exc.errors():
            msg = str(err.get("msg") or "Valor inválido")
            if msg.startswith("Value error, "):
                msg = msg[len("Value error, ") :]
            loc = [str(p) for p in err.get("loc", []) if p not in ("body", "query", "path")]
            full_msg = f"{'.'.join(loc)}: {msg}" if loc else msg
            messages.append(full_msg)
            safe_errors.append(
                {
                    "loc": [str(p) for p in err.get("loc", [])],
                    "msg": msg,
                    "type": str(err.get("type") or "value_error"),
                }
            )
        detail = "; ".join(dict.fromkeys(messages)) or "Solicitud inválida"
        return JSONResponse(status_code=422, content={"detail": detail, "errors": safe_errors})

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Error no controlado en %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": f"Error interno del servidor: {exc}"})

    static_dir = BASE_DIR / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> Response:
        index_file = static_dir / "index.html"
        if not index_file.exists():
            return JSONResponse(status_code=500, content={"detail": "Falta static/index.html"})
        return FileResponse(
            index_file,
            media_type="text/html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/login", include_in_schema=False)
    def login_page(request: Request) -> Response:
        if cfg.auth_enabled and verify_session_token(
            request.cookies.get(SESSION_COOKIE),
            cfg.app_username,
            cfg.app_password,
            cfg.auth_secret,
        ):
            return RedirectResponse(url="/", status_code=303)
        login_file = static_dir / "login.html"
        if not login_file.exists():
            return JSONResponse(status_code=500, content={"detail": "Falta static/login.html"})
        return FileResponse(
            login_file,
            media_type="text/html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.post("/api/auth/login")
    def api_login(payload: LoginRequest, request: Request) -> JSONResponse:
        if not cfg.auth_enabled:
            return JSONResponse(status_code=503, content={"detail": "El login no está configurado."})
        client_ip = request.client.host if request.client else "unknown"
        if login_limiter.is_blocked(client_ip):
            return JSONResponse(
                status_code=429,
                content={"detail": "Demasiados intentos. Espera unos minutos e inténtalo de nuevo."},
            )
        if not check_credentials(payload.username, payload.password, cfg.app_username, cfg.app_password):
            login_limiter.record_failure(client_ip)
            time.sleep(0.25)
            logger.warning("auth.login_failed ip=%s", client_ip)
            return JSONResponse(status_code=401, content={"detail": "Usuario o contraseña incorrectos."})
        login_limiter.reset(client_ip)
        token, max_age = create_session_token(
            cfg.app_username,
            cfg.app_password,
            cfg.auth_secret,
            cfg.auth_session_hours,
        )
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
        response = JSONResponse({"ok": True})
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=max_age,
            httponly=True,
            samesite="lax",
            secure=secure,
            path="/",
        )
        logger.info("auth.login_ok user=%s ip=%s", cfg.app_username, client_ip)
        return response

    @app.post("/api/auth/logout")
    def api_logout() -> JSONResponse:
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # ----------------------------------------------------------------- status
    @app.get("/api/status")
    def api_status(request: Request) -> dict[str, Any]:
        return request.app.state.service.get_status()

    @app.post("/api/estimate")
    def api_estimate(payload: EstimateRequest, request: Request) -> dict[str, Any]:
        return request.app.state.service.estimate(payload)

    @app.post("/api/apify/count")
    def api_count(payload: CountRequest, request: Request) -> dict[str, Any]:
        return request.app.state.service.count_preview(payload.filters)

    # ---------------------------------------------------------------- searches
    @app.post("/api/searches", status_code=201)
    def api_create_search(payload: dict[str, Any], request: Request) -> dict[str, Any]:
        try:
            search_req = SearchRequest.model_validate(payload)
        except Exception as exc:  # pydantic ValidationError
            errors = getattr(exc, "errors", None)
            if callable(errors):
                messages = []
                for err in errors():
                    msg = str(err.get("msg") or "Valor inválido")
                    if msg.startswith("Value error, "):
                        msg = msg[len("Value error, ") :]
                    messages.append(msg)
                raise FilterError("; ".join(dict.fromkeys(messages))) from exc
            raise
        return request.app.state.service.create_search(search_req)

    @app.get("/api/searches/{search_id}")
    def api_get_search(search_id: str, request: Request) -> dict[str, Any]:
        if not _valid_uuid(search_id):
            raise NotFoundError("Búsqueda no encontrada.")
        detail = request.app.state.service.get_search_detail(search_id)
        if not detail:
            raise NotFoundError("Búsqueda no encontrada.")
        return detail

    @app.get("/api/history")
    def api_history(
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        return request.app.state.service.get_history(limit=limit)

    @app.post("/api/history/sync-costs")
    def api_sync_costs(request: Request) -> dict[str, Any]:
        svc: SearchService = request.app.state.service
        return svc.sync_search_costs(limit=100)

    @app.get("/api/stats")
    def api_stats(request: Request) -> dict[str, Any]:
        svc: SearchService = request.app.state.service
        svc._require_database()
        with svc._repo_factory() as repo:
            return repo.get_stats()

    # ---------------------------------------------------------------- profiles
    def _repo_for_request(request: Request) -> Repository:
        svc: SearchService = request.app.state.service
        svc._require_database()
        return svc._repo_factory()

    @app.get("/api/profiles")
    def api_profiles(
        request: Request,
        q: str = "",
        job_title: str = "",
        location: str = "",
        sort: str = "created_at",
        order: str = "desc",
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=200),
    ) -> dict[str, Any]:
        with _repo_for_request(request) as repo:
            rows, total = repo.list_profiles(
                q=q,
                job_title=job_title,
                location=location,
                sort=sort,
                order=order,
                page=page,
                page_size=page_size,
            )
        pages = max(1, math.ceil(total / page_size)) if total else 1
        return {
            "items": rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
        }

    @app.get("/api/profiles/{profile_id}")
    def api_profile_detail(profile_id: str, request: Request) -> dict[str, Any]:
        if not _valid_uuid(profile_id):
            raise NotFoundError("Perfil no encontrado.")
        with _repo_for_request(request) as repo:
            row = repo.get_profile(profile_id)
            if row:
                try:
                    row["ai_analysis"] = repo.get_profile_analysis(profile_id)
                except Exception:  # noqa: BLE001
                    row["ai_analysis"] = None
        if not row:
            raise NotFoundError("Perfil no encontrado.")
        return row

    @app.get("/api/results")
    def api_results(
        request: Request,
        q: str = "",
        search_id: str = "",
        all_saved: bool = False,
        sort: str = "probability",
        order: str = "desc",
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=200),
    ) -> dict[str, Any]:
        if search_id and not _valid_uuid(search_id):
            raise FilterError("search_id inválido.")
        with _repo_for_request(request) as repo:
            scope = search_id or None
            if not scope:
                latest = repo.get_latest_search()
                if latest and not latest.get("hidden_at"):
                    scope = str(latest["id"])
            if not scope and not all_saved:
                return {
                    "items": [],
                    "total": 0,
                    "page": page,
                    "page_size": page_size,
                    "pages": 1,
                    "search_id": None,
                    "summary": {"total": 0, "with_ai": 0, "failed": 0, "pending": 0},
                }
            lookup_scope = None if all_saved else scope
            rows, total = repo.list_results(
                q=q,
                search_id=lookup_scope,
                sort=sort,
                order=order,
                page=page,
                page_size=page_size,
            )
            prompt_hash = None
            try:
                prompt_hash = request.app.state.ai_service.load_prompt()["hash"]
            except Exception:  # noqa: BLE001
                prompt_hash = None
            summary = (
                repo.get_results_ai_summary(scope, prompt_hash)
                if scope
                else {"total": 0, "with_ai": 0, "failed": 0, "pending": 0}
            )
        pages = max(1, math.ceil(total / page_size)) if total else 1
        return {
            "items": rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
            "search_id": scope,
            "summary": summary,
            "all_saved": bool(all_saved),
        }

    @app.post("/api/results/clear")
    def api_clear_results(payload: ClearResultsRequest, request: Request) -> dict[str, Any]:
        search_id = payload.search_id
        if search_id and not _valid_uuid(search_id):
            raise FilterError("search_id inválido.")
        svc: SearchService = request.app.state.service
        svc._require_database()
        with svc._repo_factory() as repo:
            target = search_id or repo.get_latest_search_id()
            if not target:
                return {"cleared": False}
            repo.hide_search(target)
            return {"cleared": True, "search_id": target}

    @app.post("/api/profiles/{profile_id}/contacted")
    def api_profile_contacted(profile_id: str, payload: ContactedRequest, request: Request) -> dict[str, Any]:
        if not _valid_uuid(profile_id):
            raise NotFoundError("Perfil no encontrado.")
        with _repo_for_request(request) as repo:
            row = repo.set_profile_contacted(profile_id, payload.contacted)
        if not row:
            raise NotFoundError("Perfil no encontrado.")
        return {
            "id": str(row["id"]),
            "contacted": row.get("contacted_at") is not None,
            "contacted_at": row.get("contacted_at"),
        }

    # ---------------------------------------------------------------------- IA
    @app.get("/api/ai/status")
    def api_ai_status(request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        return ai.get_status()

    @app.get("/api/ai/criteria")
    def api_ai_get_criteria(request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        return ai.get_criteria()

    @app.put("/api/ai/criteria")
    def api_ai_save_criteria(payload: CriteriaUpdateRequest, request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        return ai.save_criteria(payload.answers)

    @app.get("/api/ai/prompt")
    def api_ai_get_prompt(request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        prompt = ai.get_prompt()
        return {
            "content": prompt["text"],
            "path": prompt["path"],
            "hash": prompt["hash"],
            "updated_at": prompt["updated_at"],
        }

    @app.put("/api/ai/prompt")
    def api_ai_save_prompt(payload: PromptUpdateRequest, request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        saved = ai.save_prompt(payload.content)
        return {
            "saved": True,
            "path": saved["path"],
            "hash": saved["hash"],
            "updated_at": saved["updated_at"],
        }

    @app.post("/api/ai/analyze")
    def api_ai_analyze(payload: AnalyzeRequest, request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        return ai.start_analysis(
            profile_ids=payload.profile_ids,
            search_id=payload.search_id,
            force=payload.force,
            limit=payload.limit,
        )

    @app.get("/api/ai/jobs/{job_id}")
    def api_ai_job(job_id: str, request: Request) -> dict[str, Any]:
        ai: AIService = request.app.state.ai_service
        job = ai.get_job(job_id)
        if not job:
            raise NotFoundError("Análisis no encontrado.")
        return job

    @app.get("/api/ai/analyses")
    def api_ai_analyses(
        request: Request,
        q: str = "",
        band: str = "",
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=200),
    ) -> dict[str, Any]:
        if band and band not in {"alta", "media", "baja"}:
            raise FilterError("El filtro de banda debe ser alta, media o baja.")
        with _repo_for_request(request) as repo:
            rows, total = repo.list_ai_analyses(q=q, band=band, page=page, page_size=page_size)
        pages = max(1, math.ceil(total / page_size)) if total else 1
        return {"items": rows, "total": total, "page": page, "page_size": page_size, "pages": pages}

    @app.get("/api/export")
    def api_export(
        request: Request,
        format: str = Query(default="csv", pattern="^(csv|xlsx)$"),
        q: str = "",
        job_title: str = "",
        location: str = "",
        search_id: str = "",
    ) -> Response:
        if search_id and not _valid_uuid(search_id):
            raise FilterError("search_id inválido.")
        with _repo_for_request(request) as repo:
            profiles = list(
                repo.iter_profiles_for_export(
                    q=q,
                    job_title=job_title,
                    location=location,
                    search_id=search_id or None,
                )
            )

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        if format == "xlsx":
            content = make_xlsx_bytes(profiles)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = f"perfiles_{stamp}.xlsx"
        else:
            content = make_csv_bytes(profiles)
            media_type = "text/csv; charset=utf-8"
            filename = f"perfiles_{stamp}.csv"
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        }
        return Response(content=content, media_type=media_type, headers=headers)

    return app


app = create_app()

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .db import SessionLocal
from .logging_setup import request_id_var, setup_logging
from .routers import analytics, auth, issues, uploads, work
from .seed import seed

settings = get_settings()
setup_logging(settings.log_level)
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_for_runtime()
    with SessionLocal() as db:
        seed(db)
    yield


app = FastAPI(title="Bulwark BI Platform", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()], allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    request_id_var.set(rid)
    t0 = time.time()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled error", extra={"extra_ctx": {"path": request.url.path}})
        response = JSONResponse({"error": {"code": "internal_error", "message": "Something went wrong. Quote the request id to support.", "request_id": rid}}, status_code=500)
    response.headers["x-request-id"] = rid
    response.headers["x-content-type-options"] = "nosniff"
    response.headers["x-frame-options"] = "DENY"
    response.headers["referrer-policy"] = "no-referrer"
    log.info("%s %s -> %s", request.method, request.url.path, response.status_code, extra={"extra_ctx": {"ms": int((time.time() - t0) * 1000)}})
    return response


@app.exception_handler(HTTPException)
async def http_exc(_r: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    return JSONResponse({"error": {"code": detail.get("code", f"http_{exc.status_code}"), **{k: v for k, v in detail.items() if k != "code"}, "request_id": request_id_var.get()}},
                        status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_exc(_r: Request, exc: RequestValidationError):
    fields = [".".join(str(p) for p in e["loc"] if p != "body") + ": " + e["msg"] for e in exc.errors()][:5]
    return JSONResponse({"error": {"code": "validation_error", "message": "Invalid request", "fields": fields, "request_id": request_id_var.get()}}, status_code=422)


for r in (auth.router, uploads.router, issues.router, analytics.router, work.router):
    app.include_router(r)

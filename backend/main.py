"""Industrial AI backend. Start with `python run.py`, or `python run.py --backend-only` without the web pages."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles

from backend.api import analysis, anomalies, batches, dashboard, datasets, demo, explain, models, predictions, reports, sensors, session, settings
from backend.api.answers import Answers
from backend.core import config, security
from backend.core.logs import setup_logging
from backend.database.session import SessionLocal, active_scope, init_db, stop_watching
from backend.demo.simulator import simulator
from backend.ingestion.reader import IngestionError
from backend.ml.jobs import sync_jobs
from backend.prediction.engine import PredictionUnavailable, warm_up

log = logging.getLogger("industrial_ai")
VERSION = "1.2.0"


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    if problem := security.setup_problem():
        raise RuntimeError(problem)
    init_db()
    with SessionLocal() as db:
        sync_jobs(db)
        scope = active_scope(db)
    if type(asyncio.get_running_loop()).__name__ == "ProactorEventLoop":  # see make_api() in run.py
        log.warning("This way of starting can lose the API port when a client disconnects at the wrong moment. Use: python run.py --backend-only")
    log.info("started, version %s, %s, data in %s", VERSION, "access key required" if config.API_KEY else "this computer only", config.DATA_DIR)
    threading.Thread(target=warm_up, args=(scope,), daemon=True).start()
    yield
    await simulator.stop()
    stop_watching()
    log.info("stopped")


app = FastAPI(title="Industrial AI", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None,
              description="Industrial quality intelligence. Read-only towards the plant: data comes in, no command ever goes out to a PLC, DCS or machine.")


app.add_middleware(Answers)  # added first, so it is the innermost layer: _guard below has checked the access before


@app.exception_handler(IngestionError)
async def _ingestion(_: Request, exc: IngestionError):
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(PredictionUnavailable)
async def _prediction(_: Request, exc: PredictionUnavailable):
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, exc: RequestValidationError):
    """Names the wrong fields without repeating what was sent: that may be a key, or a number JSON cannot express."""
    return JSONResponse({"detail": [{k: e[k] for k in ("loc", "msg", "type")} for e in exc.errors()]}, 422)


@app.exception_handler(OverflowError)
async def _overflow(_: Request, __: OverflowError):
    return JSONResponse({"detail": "A number in this request is too large."}, 422)


@app.middleware("http")
async def _guard(request: Request, call_next):
    """Checks access, turns unexpected errors into JSON the browser can show, and logs changes and errors."""
    start, what = time.perf_counter(), f"{request.method} {quote(request.url.path)}"
    try:
        if refusal := await security.check(request):
            return JSONResponse({"detail": refusal[1]}, refusal[0])
        if int(request.headers.get("content-length") or 0) > (config.MAX_UPLOAD_MB + 1) * 1024 * 1024:
            return JSONResponse({"detail": f"This request is larger than the limit of {config.MAX_UPLOAD_MB} MB."}, 413)
        response = await call_next(request)
    except Exception:
        ref = uuid4().hex[:8]
        log.exception("%s failed (reference %s)", what, ref)
        return JSONResponse({"detail": f"Unexpected server error. Details are in data/logs/industrial_ai.log under reference {ref}."}, 500)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        log.info("%s %s, %.0f ms", what, response.status_code, (time.perf_counter() - start) * 1000)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# Added last, so it is the outermost layer and error responses carry CORS headers too.
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Disposition"])


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")


# The default page loads its viewer from the internet, which plant networks often block.
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(openapi_url="/openapi.json", title="Industrial AI API", swagger_js_url="/static/docs/swagger-ui-bundle.js",
                               swagger_css_url="/static/docs/swagger-ui.css", swagger_favicon_url="/static/docs/favicon.svg")


# The check itself happens in _guard; this line gives the documentation page its "Authorize" button.
_key = Security(APIKeyHeader(name=security.HEADER, auto_error=False, description="Only needed when INDUSTRIAL_AI_API_KEY is set."))
app.include_router(session.router)
for module in (dashboard, datasets, batches, sensors, models, predictions, anomalies, explain, analysis, reports, settings, demo):
    app.include_router(module.router, dependencies=[_key])

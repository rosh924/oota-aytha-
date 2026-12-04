"""FastAPI app. Run (PowerShell, from the project root):

    python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000

then open http://127.0.0.1:8000 (web app) or /docs (OpenAPI).

Endpoints are plain ``def`` (FastAPI runs them in a thread pool); ``FoodService`` serialises
access to the shared agent. ``/ask/stream`` streams trace events as NDJSON while the agent
works, so the UI can show progress during a ~20 s answer.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Iterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.agent.llm import LLMError
from app.api.schemas import AskRequest, AskResponse, Campus, Health, MenuSaved, MenuSubmission
from app.api.service import FoodService
from app.config import PROJECT_ROOT
from app.core.schemas import PlaceFilters, PlaceSearchResult
from app.data.importers.menu_ocr import INSTALL_HINT, MAX_IMAGE_BYTES, OcrPreview, ocr_available, ocr_menu
from app.memory.profile import UserProfile

log = logging.getLogger(__name__)
USER_ID = r"^[A-Za-z0-9_.\-]{1,40}$"
WEB_DIR = PROJECT_ROOT / "web"


def _response(answer, tracer) -> AskResponse:
    path = str(tracer.path) if tracer.path else None
    answer.trace_path = path
    return AskResponse(answer=answer, trace=tracer.events, session_id=tracer.session_id, trace_file=path)


def create_app(service: FoodService | None = None) -> FastAPI:
    """``service`` is injected by tests; by default it is built from settings at startup."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if service is None and not logging.getLogger().handlers:  # real server: show agent steps
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        app.state.service = service or FoodService.from_settings()
        yield
        if service is None:
            app.state.service.close()

    app = FastAPI(title="Oota Aytha? API", version="0.4.1", lifespan=lifespan,
                  description="Food, messes and tiffins near S.G. Palya for CHRIST University students. "
                              "Agentic RAG over student reviews. Demo data is synthetic.")

    def svc(request: Request) -> FoodService:
        return request.app.state.service

    api = APIRouter(prefix="/api")

    @api.get("/health", response_model=Health)
    def health(s: FoodService = Depends(svc)) -> Health:
        return s.health()

    @api.get("/campuses", response_model=list[Campus])
    def campuses(s: FoodService = Depends(svc)):
        return s.campuses()

    @api.post("/ask", response_model=AskResponse)
    def ask(req: AskRequest, s: FoodService = Depends(svc)) -> AskResponse:
        try:
            return _response(*s.ask(req.message, req.user_id))
        except LLMError as e:
            raise HTTPException(503, f"Language model unavailable: {e}") from e

    @api.post("/ask/stream")
    def ask_stream(req: AskRequest, s: FoodService = Depends(svc)) -> StreamingResponse:
        """NDJSON lines: ``{"type": "status"|"event"|"answer"|"error", ...}``; the last line is
        ``answer`` or ``error``."""
        q: queue.Queue[dict | None] = queue.Queue()

        def work() -> None:
            try:
                if s.busy():
                    q.put({"type": "status", "detail": "Waiting for another question to finish..."})
                ans, tr = s.ask(req.message, req.user_id,
                                on_event=lambda ev: q.put({"type": "event", "event": ev.model_dump(mode="json")}))
                q.put({"type": "answer", **_response(ans, tr).model_dump(mode="json")})
            except Exception as e:  # report to the client instead of dropping the stream
                log.exception("ask/stream failed")
                q.put({"type": "error", "detail": f"{type(e).__name__}: {e}"})
            finally:
                q.put(None)

        threading.Thread(target=work, daemon=True, name="agent-ask").start()

        def lines() -> Iterator[str]:
            while (item := q.get()) is not None:
                yield json.dumps(item, ensure_ascii=False) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    @api.post("/places/search", response_model=PlaceSearchResult)
    def search(filters: PlaceFilters, s: FoodService = Depends(svc)) -> PlaceSearchResult:
        """Hard-constraint place search only (no LLM): the same gate the agent uses."""
        return s.search(filters)

    @api.get("/places/{place_id}")
    def place(place_id: int, s: FoodService = Depends(svc)) -> dict:
        detail = s.place(place_id)
        if detail is None:
            raise HTTPException(404, f"place {place_id} not found")
        return detail

    @api.post("/places/{place_id}/menu", response_model=MenuSaved, status_code=201)
    def add_menu(place_id: int, sub: MenuSubmission, s: FoodService = Depends(svc)) -> MenuSaved:
        try:
            return s.add_menu(place_id, sub)
        except KeyError as e:
            raise HTTPException(404, f"place {place_id} not found") from e

    @api.post("/ocr/menu", response_model=OcrPreview)
    def ocr(file: UploadFile = File(...)) -> OcrPreview:
        """Preview only: nothing is saved. Confirm with ``POST /places/{id}/menu``."""
        if not ocr_available():
            raise HTTPException(503, f"OCR is optional and not installed. Install: {INSTALL_HINT}")
        if not (file.content_type or "").startswith("image/"):
            raise HTTPException(415, "upload an image (jpg/png)")
        data = file.file.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, f"image too large (max {MAX_IMAGE_BYTES // (1024 * 1024)} MB)")
        try:
            return ocr_menu(data)
        except Exception as e:  # unreadable image etc.
            raise HTTPException(422, f"could not read the image: {e}") from e

    @api.get("/profile/{user_id}", response_model=UserProfile)
    def profile(user_id: str, s: FoodService = Depends(svc)) -> UserProfile:
        _check_user(user_id)
        return s.profile(user_id)

    @api.delete("/profile/{user_id}", status_code=204)
    def delete_profile(user_id: str, s: FoodService = Depends(svc)) -> None:
        _check_user(user_id)
        s.reset_profile(user_id)

    app.include_router(api)

    @app.middleware("http")
    async def revalidate_web_files(request: Request, call_next):
        """Static UI files: always revalidate (ETag -> cheap 304), so a browser never runs a
        stale app.js against a newer API."""
        response = await call_next(request)
        if not request.url.path.startswith("/api"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    if WEB_DIR.is_dir():  # the web UI (static files, no build step); API docs stay at /docs
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")

    return app


def _check_user(user_id: str) -> None:
    import re

    if not re.match(USER_ID, user_id):
        raise HTTPException(422, "invalid user_id")


app = create_app()

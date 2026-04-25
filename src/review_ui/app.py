"""人机协同审核界面 FastAPI 应用。"""
import os
from pathlib import Path
from typing import Annotated, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

load_dotenv(override=True)

DB_PATH = Path(os.getenv("REVIEW_DB_PATH", os.getenv("EVIDENCE_DB_PATH", "data/evidence/doc_index.db")))

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

app = FastAPI(title="人机协同审核界面")

from . import db as _db  # noqa: E402


def _call_llm_for_repair(system: str, user: str) -> str:
    from src.pipeline.llm_client import call_llm
    return call_llm(system, user)


@app.get("/review/stats")
def stats_endpoint() -> JSONResponse:
    data = _db.get_stats(DB_PATH)
    return JSONResponse(data)


@app.get("/review", response_class=HTMLResponse)
def review_queue(request: Request, filter: str = "pending"):
    rows = _db.get_queue(DB_PATH, filter)
    stats = _db.get_stats(DB_PATH)
    return templates.TemplateResponse(
        request, "list.html", context={"rows": rows, "filter": filter, "stats": stats}
    )


@app.get("/review/{result_id}", response_class=HTMLResponse)
def review_detail(request: Request, result_id: int):
    detail = _db.get_detail(DB_PATH, result_id)
    if detail is None:
        return HTMLResponse("Not found", status_code=404)
    return templates.TemplateResponse(
        request, "detail.html", context={"detail": detail}
    )


@app.post("/review/{result_id}/decide")
def submit_decide(
    result_id: int,
    decision: Annotated[str, Form()],
    turtle_text: Annotated[Optional[str], Form()] = None,
    note: Annotated[Optional[str], Form()] = None,
    reviewer_id: Annotated[str, Form()] = "default",
):
    turtle = turtle_text if decision in ("accept", "repair") else None
    _db.upsert_review(DB_PATH, result_id, decision, turtle, note or None, reviewer_id)
    return RedirectResponse(url=f"/review/{result_id}", status_code=303)


@app.post("/review/{result_id}/ask_llm")
def ask_llm(result_id: int):
    detail = _db.get_detail(DB_PATH, result_id)
    if detail is None:
        return JSONResponse({"error": "not found"}, status_code=404)

    from src.pipeline.arbitrate_agent import _ARB_SYSTEM, render_arb_prompt, _flag_reason
    flag = _flag_reason(detail.get("has_evidence_uri", 0), detail.get("has_confidence", 0))
    system, user = render_arb_prompt(detail["chunk_uri"], detail["turtle_text"], flag)
    suggestion = _call_llm_for_repair(system, user)
    return JSONResponse({"suggestion": suggestion})

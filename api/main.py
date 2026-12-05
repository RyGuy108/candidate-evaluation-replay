"""Local-only API for the synthetic evaluation replay demo."""

import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.quality import build_report


ROOT = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ.get("REPLAY_ENGINE", ROOT / "core" / "build" / "replay"))
DB = Path(os.environ.get("REPLAY_DB", ROOT / "data" / "evaluations.sqlite"))
DB.parent.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Candidate evaluation replay", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        return JSONResponse(status_code=403, content={"detail": "This demo is available only locally"})
    return await call_next(request)


def engine(*args: str, payload: dict | None = None):
    if not ENGINE.is_file():
        raise HTTPException(status_code=503, detail="Build the C++ replay engine first")
    result = subprocess.run(
        [str(ENGINE), str(DB), *args],
        input=json.dumps(payload) if payload is not None else None,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if result.returncode:
        raise HTTPException(status_code=400, detail=result.stderr.strip() or "Replay failed")
    return json.loads(result.stdout)


class Override(BaseModel):
    expectedSequence: int = Field(ge=1)
    criterionId: str = Field(min_length=1, max_length=120)
    status: str = Field(pattern="^(strong|partial|weak|unknown|needs_review)$")
    reason: str = Field(min_length=1, max_length=2000)
    evidenceRefs: list[str] = Field(max_length=60)
    reviewer: str = Field(min_length=1, max_length=200)


@app.get("/health")
def health():
    return {"ok": ENGINE.is_file()}


@app.get("/jobs/{job_id}/candidates")
def candidates(job_id: str):
    return engine("candidates", job_id)


@app.get("/jobs/{job_id}/quality")
def quality(job_id: str):
    benchmark = json.loads((ROOT / "sample" / "benchmark.json").read_text())
    if benchmark.get("jobId") != job_id:
        raise HTTPException(status_code=404, detail="No benchmark labels exist for this job")
    try:
        return build_report(job_id, benchmark, engine)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.get("/jobs/{job_id}/candidates/{candidate_id}/events")
def events(job_id: str, candidate_id: str):
    return engine("history", job_id, candidate_id)


@app.get("/jobs/{job_id}/candidates/{candidate_id}/state")
def state(job_id: str, candidate_id: str, until: int | None = Query(default=None, ge=0)):
    result = engine("state", job_id, candidate_id, *([str(until)] if until is not None else []))
    if result is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return result


@app.post("/jobs/{job_id}/candidates/{candidate_id}/overrides")
def override(job_id: str, candidate_id: str, change: Override):
    current = engine("state", job_id, candidate_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    event = {
        "eventId": str(uuid4()),
        "candidateId": candidate_id,
        "jobId": job_id,
        "type": "reviewer_override",
        "expectedSequence": change.expectedSequence,
        "payload": change.model_dump(exclude={"expectedSequence"}),
    }
    return engine("append", payload=event)

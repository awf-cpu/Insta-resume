"""Servidor: API + app web (PWA)."""
import hmac
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, pipeline, store

app = FastAPI(title="Insta Resume", docs_url=None, redoc_url=None)
workers = ThreadPoolExecutor(max_workers=2)
store.fail_unfinished()


def auth(authorization: str = Header(default="")) -> None:
    if not config.APP_TOKEN:
        return
    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token.encode(), config.APP_TOKEN.encode()):
        raise HTTPException(401, "Senha incorreta.")


class JobRequest(BaseModel):
    url: str
    summary: bool = True
    frames: bool = False


def _start(req: JobRequest) -> dict:
    url = pipeline.extract_url(req.url)
    if not url:
        raise HTTPException(400, "Não encontrei um link nesse texto.")
    try:
        pipeline.check_url(url)
    except pipeline.PipelineError as e:
        raise HTTPException(400, str(e)) from e
    job = store.create(url, {"summary": req.summary, "frames": req.frames})
    workers.submit(pipeline.process, job["id"])
    return job


@app.get("/api/config")
def get_config():
    return {"auth_required": bool(config.APP_TOKEN)}


@app.get("/api/check", dependencies=[Depends(auth)])
def check():
    return {"ok": True}


@app.post("/api/jobs", dependencies=[Depends(auth)])
def create_job(req: JobRequest):
    return _start(req)


@app.get("/api/jobs", dependencies=[Depends(auth)])
def list_jobs():
    return store.recent()


@app.get("/api/jobs/{job_id}", dependencies=[Depends(auth)])
def get_job(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(404, "Não encontrado.")
    if job["status"] == "done":
        job["text"] = pipeline.as_text(job)
    return job


@app.delete("/api/jobs/{job_id}", dependencies=[Depends(auth)])
def delete_job(job_id: str):
    store.delete(job_id)
    return {"ok": True}


@app.post("/api/quick", dependencies=[Depends(auth)], response_class=PlainTextResponse)
def quick(req: JobRequest):
    """Para o app Atalhos (iOS) e automações: espera terminar e devolve o texto pronto."""
    job = _start(req)
    deadline = time.time() + 280
    while time.time() < deadline:
        job = store.get(job["id"])
        if job["status"] == "done":
            return pipeline.as_text(job)
        if job["status"] == "error":
            raise HTTPException(502, job["error"])
        time.sleep(1)
    raise HTTPException(504, "Demorou demais; abra o app para ver o resultado.")


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")

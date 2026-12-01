"""Testa o caminho completo com vídeo sintético; rede (download, Whisper, Claude) é simulada."""
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from app import config, main, pipeline

    video = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=12:size=640x360:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=12", "-shortest", "-pix_fmt", "yuv420p", str(video)],
        check=True, capture_output=True,
    )
    calls = {}

    def fake_download(url, workdir):
        dst = workdir / "video.mp4"
        shutil.copy(video, dst)
        return dst, {"title": "Vídeo teste", "caption": "github.com/org/repo", "author": "alguem", "duration": 12}

    def fake_transcribe(audio):
        assert audio.stat().st_size > 0
        return "fala transcrita"

    def fake_analyze(meta, transcript, frames, want_summary):
        calls["frames"] = len(frames)
        calls["summary"] = want_summary
        assert all(p.stat().st_size > 0 for _, p in frames)
        return "## Resumo\nok"

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "APP_TOKEN", "segredo")
    monkeypatch.setattr(pipeline, "download", fake_download)
    monkeypatch.setattr(pipeline, "transcribe", fake_transcribe)
    monkeypatch.setattr(pipeline, "analyze", fake_analyze)
    c = TestClient(main.app)
    c.headers["Authorization"] = "Bearer segredo"
    c.calls = calls
    return c


def wait(client, job_id):
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.1)
    raise AssertionError("não terminou")


def test_auth_required(client):
    assert client.get("/api/jobs", headers={"Authorization": "Bearer errada"}).status_code == 401


def test_summary_with_frames(client):
    r = client.post("/api/jobs", json={"url": "olha isso https://www.instagram.com/reel/abc/ top", "frames": True})
    assert r.status_code == 200 and r.json()["url"] == "https://www.instagram.com/reel/abc/"
    job = wait(client, r.json()["id"])
    assert job["status"] == "done", job
    assert job["result"]["transcript"] == "fala transcrita"
    assert job["result"]["frames_used"] == 4 and client.calls == {"frames": 4, "summary": True}
    assert "## Transcrição" in job["text"] and "github.com/org/repo" in job["text"]
    assert client.get("/api/jobs").json()[0]["title"] == "Vídeo teste"


def test_transcript_only_skips_claude(client):
    r = client.post("/api/jobs", json={"url": "https://instagram.com/reel/x", "summary": False})
    job = wait(client, r.json()["id"])
    assert job["status"] == "done" and job["result"]["analysis"] == "" and client.calls == {}


def test_rejects_other_hosts_and_garbage(client):
    assert client.post("/api/jobs", json={"url": "http://169.254.169.254/latest"}).status_code == 400
    assert client.post("/api/jobs", json={"url": "https://instagram.com.evil.io/x"}).status_code == 400
    assert client.post("/api/jobs", json={"url": "sem link"}).status_code == 400


def test_quick_returns_text(client):
    r = client.post("/api/quick", json={"url": "https://instagram.com/reel/x"})
    assert r.status_code == 200 and r.text.startswith("## Resumo")

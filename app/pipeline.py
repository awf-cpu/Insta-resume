"""Link -> vídeo -> áudio/frames -> transcrição -> resumo."""
import base64
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import anthropic
import httpx
import yt_dlp

from . import config, store


class PipelineError(Exception):
    """Erro com mensagem pronta para mostrar ao usuário."""


URL_RE = re.compile(r"https?://[^\s<>\"']+")


def extract_url(text: str) -> str | None:
    """O Instagram às vezes compartilha 'texto + link'; pega só o link."""
    m = URL_RE.search(text or "")
    return m.group(0).rstrip(".,)") if m else None


def check_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        raise PipelineError("Link inválido.")
    if "*" not in config.ALLOWED_HOSTS and not any(
        host == h or host.endswith("." + h) for h in config.ALLOWED_HOSTS
    ):
        raise PipelineError(f"Site não permitido: {host}")
    return url


# ---------- download ----------

def download(url: str, workdir: Path) -> tuple[Path, dict]:
    def too_long(info, *, incomplete):
        dur = info.get("duration")
        if dur and dur > config.MAX_DURATION_SEC:
            return f"Vídeo longo demais ({int(dur)}s; limite {config.MAX_DURATION_SEC}s)"
        return None

    opts = {
        "outtmpl": str(workdir / "video.%(ext)s"),
        "format": "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "match_filter": too_long,
    }
    if config.COOKIES_FILE:
        opts["cookiefile"] = config.COOKIES_FILE
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if any(s in msg.lower() for s in ("login", "cookies", "rate-limit", "not available", "empty media")):
            raise PipelineError(
                "O Instagram bloqueou o download (pede login). Configure COOKIES_FILE no servidor "
                "com os cookies de uma conta logada — veja o README."
            ) from e
        raise PipelineError(f"Não consegui baixar o vídeo: {msg[:300]}") from e

    if info.get("_type") == "playlist":
        entries = [e for e in info.get("entries") or [] if e]
        if not entries:
            raise PipelineError("Esse link não tem vídeo.")
        info = entries[0]
    files = sorted(workdir.glob("video.*"))
    if not files:
        raise PipelineError("Esse link não tem vídeo (ou passou do limite de duração).")
    meta = {
        "title": info.get("title") or "",
        "caption": info.get("description") or "",
        "author": info.get("uploader") or info.get("channel") or "",
        "duration": info.get("duration"),
    }
    return files[0], meta


# ---------- ffmpeg ----------

def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=600)


def probe(video: Path) -> tuple[float, bool]:
    """(duração em segundos, tem áudio?)"""
    out = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)])
    if out.returncode != 0:
        raise PipelineError("Arquivo de vídeo inválido.")
    data = json.loads(out.stdout)
    duration = float(data.get("format", {}).get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    return duration, has_audio


def extract_audio(video: Path, workdir: Path) -> Path:
    audio = workdir / "audio.mp3"
    out = _run(["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(audio)])
    if out.returncode != 0:
        raise PipelineError("Falha ao extrair o áudio.")
    return audio


def extract_frames(video: Path, workdir: Path, duration: float) -> list[tuple[float, Path]]:
    """Frames espaçados uniformemente: [(segundo, arquivo jpg)]."""
    n = max(4, min(config.MAX_FRAMES, math.ceil(duration / config.SECONDS_PER_FRAME))) if duration else 4
    step = duration / n if duration else 1
    frames = []
    for i in range(n):
        t = step * (i + 0.5)
        path = workdir / f"frame_{i:02d}.jpg"
        out = _run([
            "ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
            "-vf", "scale='min(768,iw)':-2", "-q:v", "4", str(path),
        ])
        if out.returncode == 0 and path.exists() and path.stat().st_size > 0:
            frames.append((t, path))
    return frames


# ---------- transcrição ----------

def transcribe(audio: Path) -> str:
    if not config.TRANSCRIBE_API_KEY:
        raise PipelineError("Falta configurar TRANSCRIBE_API_KEY (ou GROQ_API_KEY) no servidor.")
    try:
        with audio.open("rb") as f:
            r = httpx.post(
                f"{config.TRANSCRIBE_BASE_URL}/audio/transcriptions",
                headers={"Authorization": f"Bearer {config.TRANSCRIBE_API_KEY}"},
                data={"model": config.TRANSCRIBE_MODEL, "response_format": "json"},
                files={"file": (audio.name, f, "audio/mpeg")},
                timeout=300,
            )
    except httpx.HTTPError as e:
        raise PipelineError(f"Erro de rede na transcrição: {e}") from e
    if r.status_code == 401:
        raise PipelineError("Chave de transcrição inválida (TRANSCRIBE_API_KEY).")
    if r.status_code >= 400:
        raise PipelineError(f"Erro na transcrição ({r.status_code}): {r.text[:200]}")
    return (r.json().get("text") or "").strip()


# ---------- Claude ----------

SYSTEM = """Você transforma vídeos curtos (Reels, TikToks, Shorts) em notas que a pessoa vai copiar e colar.

Recebe a legenda do post, a transcrição do áudio e, às vezes, frames do vídeo. A transcrição é automática: \
nomes de ferramentas, repositórios e comandos podem estar grafados errado — corrija quando a legenda ou os \
frames mostrarem a grafia certa, e quando não tiver certeza, diga que a grafia é incerta.

Escreva em Markdown, no idioma do vídeo, direto ao conteúdo, sem introdução nem despedida. \
Não invente links, nomes ou passos que não estejam no material."""


def _fmt_time(sec: float) -> str:
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def _instructions(want_summary: bool, has_frames: bool) -> str:
    parts = []
    if want_summary:
        parts.append(
            "Faça um resumo com estas seções (omita as que não se aplicam):\n"
            "## Resumo — 2 a 4 frases sobre o que o vídeo ensina ou informa.\n"
            "## Pontos principais — lista.\n"
            "## Passo a passo — se for um tutorial, os passos numerados.\n"
            "## Links, repositórios e ferramentas — tudo que foi citado ou mostrado (repositórios do GitHub, "
            "sites, apps, comandos), cada item com uma linha dizendo para que serve. Comandos em bloco de código."
        )
    if has_frames:
        parts.append(
            "## O que aparece na tela — transcreva o texto relevante visível nos frames (títulos, URLs, nomes de "
            "repositórios, código, comandos, números) e descreva o que for informação visual que não está no áudio. "
            "Ignore elementos da interface do app e legendas que só repetem a fala."
        )
    return "\n\n".join(parts)


def analyze(meta: dict, transcript: str, frames: list[tuple[float, Path]], want_summary: bool) -> str:
    content: list[dict] = []
    for t, path in frames:
        content.append({"type": "text", "text": f"Frame em {_fmt_time(t)}:"})
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.standard_b64encode(path.read_bytes()).decode(),
            },
        })
    content.append({
        "type": "text",
        "text": (
            f"<autor>{meta.get('author') or 'desconhecido'}</autor>\n"
            f"<legenda>\n{meta.get('caption') or '(sem legenda)'}\n</legenda>\n"
            f"<transcricao>\n{transcript or '(vídeo sem fala)'}\n</transcricao>\n\n"
            + _instructions(want_summary, bool(frames))
        ),
    })

    params = dict(
        model=config.CLAUDE_MODEL,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": config.CLAUDE_EFFORT},
        messages=[{"role": "user", "content": content}],
    )
    try:
        client = anthropic.Anthropic()
        if config.CLAUDE_MODEL == "claude-opus-5-5":
            # Se o modelo recusar por filtro de segurança, a API tenta de novo em outro modelo.
            response = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
            )
        else:
            response = client.messages.create(**params)
    except anthropic.AuthenticationError as e:
        raise PipelineError("Chave da Anthropic inválida (ANTHROPIC_API_KEY).") from e
    except anthropic.RateLimitError as e:
        raise PipelineError("Limite de uso da API do Claude atingido. Tente de novo em instantes.") from e
    except anthropic.APIStatusError as e:
        raise PipelineError(f"Erro da API do Claude ({e.status_code}): {e.message[:200]}") from e
    except anthropic.APIConnectionError as e:
        raise PipelineError("Sem conexão com a API do Claude.") from e
    except (anthropic.AnthropicError, TypeError) as e:  # o SDK lança TypeError quando não há credencial
        raise PipelineError("Falta configurar ANTHROPIC_API_KEY no servidor (necessária para resumo e frames).") from e

    if response.stop_reason == "refusal":
        raise PipelineError("O Claude se recusou a analisar este vídeo.")
    return "".join(b.text for b in response.content if b.type == "text").strip()


# ---------- orquestração ----------

def process(job_id: str) -> None:
    job = store.get(job_id)
    opts = job["options"]
    want_summary, want_frames = bool(opts.get("summary")), bool(opts.get("frames"))

    def stage(text: str) -> None:
        store.update(job_id, status="running", stage=text)

    try:
        with tempfile.TemporaryDirectory(prefix="insta-") as tmp:
            work = Path(tmp)
            stage("Baixando o vídeo")
            video, meta = download(check_url(job["url"]), work)
            duration, has_audio = probe(video)

            transcript = ""
            if has_audio:
                stage("Transcrevendo o áudio")
                transcript = transcribe(extract_audio(video, work))

            frames = []
            if want_frames:
                stage("Capturando frames")
                frames = extract_frames(video, work, duration)

            analysis = ""
            if want_summary or frames:
                stage("Analisando os frames e resumindo" if frames else "Resumindo")
                analysis = analyze(meta, transcript, frames, want_summary)

        store.update(
            job_id,
            status="done",
            stage="Pronto",
            result={
                "title": (meta["title"] or meta["caption"] or job["url"])[:120],
                "author": meta["author"],
                "caption": meta["caption"],
                "duration": duration,
                "transcript": transcript,
                "analysis": analysis,
                "frames_used": len(frames),
            },
        )
    except PipelineError as e:
        store.update(job_id, status="error", error=str(e))
    except Exception as e:  # noqa: BLE001 - o job precisa terminar com um estado
        store.update(job_id, status="error", error=f"Erro inesperado: {type(e).__name__}: {str(e)[:200]}")


def as_text(job: dict) -> str:
    """Tudo em um texto só (usado pelo botão 'Copiar tudo' e pelo endpoint do Atalhos)."""
    r = job.get("result") or {}
    parts = []
    if r.get("analysis"):
        parts.append(r["analysis"])
    if r.get("transcript"):
        parts.append("## Transcrição\n" + r["transcript"])
    if r.get("caption"):
        parts.append("## Legenda do post\n" + r["caption"])
    parts.append(f"Fonte: {job['url']}")
    return "\n\n".join(parts)

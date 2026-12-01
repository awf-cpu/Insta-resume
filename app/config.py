"""Configuração lida de variáveis de ambiente."""
import os
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# Senha simples do app. Sem ela, qualquer pessoa com o link gasta suas chaves de API.
APP_TOKEN = os.environ.get("APP_TOKEN", "")

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))

# Transcrição: qualquer API compatível com OpenAI (/audio/transcriptions).
# Padrão: Groq (rápido e com camada gratuita). Para OpenAI, troque a URL e o modelo.
TRANSCRIBE_API_KEY = os.environ.get("TRANSCRIBE_API_KEY") or os.environ.get("GROQ_API_KEY", "")
TRANSCRIBE_BASE_URL = os.environ.get("TRANSCRIBE_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
TRANSCRIBE_MODEL = os.environ.get("TRANSCRIBE_MODEL", "whisper-large-v3-turbo")

# Resumo e leitura dos frames: Claude.
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.environ.get("CLAUDE_EFFORT", "medium")

# Instagram costuma bloquear IPs de datacenter; um cookies.txt de uma conta logada resolve.
COOKIES_FILE = os.environ.get("COOKIES_FILE", "")

MAX_DURATION_SEC = _int("MAX_DURATION_SEC", 1200)
MAX_FRAMES = _int("MAX_FRAMES", 12)
SECONDS_PER_FRAME = _int("SECONDS_PER_FRAME", 5)

# Domínios aceitos (evita usar o servidor para baixar URLs arbitrárias). "*" libera tudo.
ALLOWED_HOSTS = [
    h.strip().lower()
    for h in os.environ.get(
        "ALLOWED_HOSTS",
        "instagram.com,instagr.am,tiktok.com,youtube.com,youtu.be,x.com,twitter.com,facebook.com,fb.watch,threads.net,threads.com",
    ).split(",")
    if h.strip()
]

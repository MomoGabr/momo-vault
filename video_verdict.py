"""Verdetto delle recensioni YouTube: il recensore consiglia l'opera o no?

Ordine delle fonti:
1. sottotitoli del video letti da un modello AI:
   - se `GEMINI_API_KEY` è presente: Gemini Flash;
   - altrimenti (default senza chiavi): Qwen2.5-3B-Instruct locale via `llama-server` (scaricato e messo in cache in `~/.cache/momo-vault-llm`);
2. se YouTube blocca i sottotitoli e `GEMINI_API_KEY` è presente: Gemini guarda direttamente il finale del video;
3. senza verdetto (es. sottotitoli bloccati temporaneamente e nessuna chiave video): il video resta `pending` e si riprova nei giorni successivi.
I commenti dei fan non decidono mai.
"""

import atexit
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import urllib.request
from datetime import datetime, timezone

import requests

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-flash-latest")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

LLAMA_TAG = os.environ.get("MOMO_LLAMA_TAG", "b13751")
LOCAL_GGUF_NAME = os.environ.get("MOMO_GGUF_NAME", "qwen2.5-3b-instruct-q4_k_m.gguf")
LOCAL_GGUF_URL = os.environ.get(
    "MOMO_GGUF_URL",
    f"https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/{LOCAL_GGUF_NAME}",
)
LLM_CACHE_DIR = os.path.expanduser(os.environ.get("MOMO_LLM_CACHE", "~/.cache/momo-vault-llm"))

MAX_ATTEMPTS = 4
MAX_TRANSCRIPT_CHARS = 60000
LOCAL_TRANSCRIPT_CHARS = 6500
VERDICTS = ("positive", "mixed", "negative", "not_a_review")

CTX = {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "it", "gl": "IT"}}

PROMPT = """Sei un analista di recensioni cinematografiche italiane su YouTube.
Creator: {creator}
Titolo del video: {title}
Pubblicato il: {published}

Stabilisci il giudizio COMPLESSIVO del creator sull'opera principale del video (film o serie).
- Conta il verdetto finale del recensore, non i singoli pregi o difetti citati lungo l'analisi.
- Ignora insulti, parolacce o lodi rivolti ad altri film, al pubblico, all'industria, agli hater o ai saluti finali ("vi voglio tanto bene", "bellissimo talk").
- positive: il creator consiglia l'opera o ne parla chiaramente bene nel bilancio complessivo (anche segnalando qualche sbavatura o difetto).
- mixed: giudizio tiepido, "non eccelso", "fa il suo", "occasione sprecata a metà", "senza troppa voce", oppure pareri spaccati senza consiglio netto; il creator NON spinge davvero a recuperarla, anche se augura buona fortuna al regista.
- negative: stroncatura, bocciatura o forte delusione ("è un grosso no", "brutto", "crollo", "buttato tutto").
- not_a_review: vlog, annuncio del canale, dibattito/scontro su un fenomeno senza recensione dell'opera, oppure più opere senza una principale.
Indica anche titolo originale, anno di uscita e regista se li ricavi con sicurezza, altrimenti null.
Nel campo `evidence` scrivi UNA SOLA frase sintetica (massimo 20 parole).
Rispondi solo con il JSON richiesto."""

GEMINI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "verdict": {"type": "STRING", "enum": list(VERDICTS)},
        "work_title": {"type": "STRING", "nullable": True},
        "original_title": {"type": "STRING", "nullable": True},
        "year": {"type": "INTEGER", "nullable": True},
        "director": {"type": "STRING", "nullable": True},
        "kind": {"type": "STRING", "enum": ["movie", "show", "other"]},
        "evidence": {"type": "STRING"},
    },
    "required": ["verdict", "kind", "evidence"],
}

OPENAI_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "work_title": {"type": ["string", "null"]},
        "original_title": {"type": ["string", "null"]},
        "year": {"type": ["integer", "null"]},
        "director": {"type": ["string", "null"]},
        "kind": {"type": "string", "enum": ["movie", "show", "other"]},
        "evidence": {"type": "string"},
    },
    "required": ["verdict", "work_title", "original_title", "year", "director", "kind", "evidence"],
}

_gemini_lock = threading.Lock()
_last_call = [0.0]
MIN_INTERVAL = float(os.environ.get("GEMINI_MIN_INTERVAL", "4.5"))

_local_lock = threading.Lock()
_local_proc = None
_local_url = None


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_video_facts(video_id):
    """Durata e data di pubblicazione dal player (disponibili anche quando i sottotitoli sono bloccati)."""
    try:
        r = requests.post(
            "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
            json={"videoId": video_id, "context": CTX},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        j = r.json() if r.status_code == 200 else {}
    except Exception:
        j = {}
    published = (j.get("microformat", {}).get("playerMicroformatRenderer", {}).get("publishDate") or "")[:10]
    length = int(j.get("videoDetails", {}).get("lengthSeconds") or 0)
    return {"published": published, "length_seconds": length}


def fetch_transcript(video_id):
    """Ritorna (testo, stato): stato è ok, blocked, unavailable."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi

        tr = YouTubeTranscriptApi().fetch(video_id, languages=["it", "en"])
        text = " ".join(s.text for s in tr).strip()
        return (text, "ok") if text else ("", "unavailable")
    except Exception as e:
        name = type(e).__name__
        if name in ("IpBlocked", "RequestBlocked", "PoTokenRequired", "YouTubeRequestFailed"):
            return "", "blocked"
        return "", "unavailable"


def trim_transcript(text, limit=MAX_TRANSCRIPT_CHARS):
    if len(text) <= limit:
        return text
    head = limit // 5
    return text[:head] + " […] " + text[-(limit - head) :]


def trim_for_local_llm(text, limit=LOCAL_TRANSCRIPT_CHARS):
    """Conserva l'apertura (titolo/contesto) e l'ampia coda dove il creator tira le somme."""
    if len(text) <= limit:
        return text
    head = 900
    tail = limit - head
    return text[:head] + "\n[...parte centrale omessa...]\n" + text[-tail:]


def _llama_asset_name():
    sys_name = platform.system().lower()
    mach = platform.machine().lower()
    if sys_name == "darwin" and mach in ("arm64", "aarch64"):
        return f"llama-{LLAMA_TAG}-bin-macos-arm64.tar.gz"
    if sys_name == "linux" and mach in ("x86_64", "amd64"):
        return f"llama-{LLAMA_TAG}-bin-ubuntu-x64.tar.gz"
    if sys_name == "linux" and mach in ("arm64", "aarch64"):
        return f"llama-{LLAMA_TAG}-bin-ubuntu-arm64.tar.gz"
    return ""


def _find_llama_server_bin():
    direct = os.path.join(LLM_CACHE_DIR, f"llama-{LLAMA_TAG}", "llama-server")
    if os.path.isfile(direct) and os.access(direct, os.X_OK):
        return direct
    for root, _, files in os.walk(LLM_CACHE_DIR):
        if "llama-server" in files:
            cand = os.path.join(root, "llama-server")
            if os.access(cand, os.X_OK):
                return cand
    return shutil.which("llama-server") or ""


def ensure_local_llm_assets():
    """Scarica in `~/.cache/momo-vault-llm` il binario `llama-server` e il modello GGUF se assenti."""
    os.makedirs(LLM_CACHE_DIR, exist_ok=True)
    server_bin = _find_llama_server_bin()
    if not server_bin:
        asset = _llama_asset_name()
        if not asset:
            return "", "", f"piattaforma non supportata per llama.cpp: {platform.system()}/{platform.machine()}"
        tar_path = os.path.join(LLM_CACHE_DIR, asset)
        url = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}/{asset}"
        try:
            urllib.request.urlretrieve(url, tar_path)
            with tarfile.open(tar_path, "r:gz") as tf:
                tf.extractall(LLM_CACHE_DIR)
            os.remove(tar_path)
        except Exception as e:
            return "", "", f"download llama-server fallito: {type(e).__name__}"
        server_bin = _find_llama_server_bin()
        if not server_bin:
            return "", "", "llama-server non trovato dopo estrazione"

    model_path = os.path.join(LLM_CACHE_DIR, LOCAL_GGUF_NAME)
    if not os.path.isfile(model_path) or os.path.getsize(model_path) < 500_000_000:
        tmp_path = model_path + ".part"
        try:
            urllib.request.urlretrieve(LOCAL_GGUF_URL, tmp_path)
            os.replace(tmp_path, model_path)
        except Exception as e:
            return "", "", f"download modello GGUF fallito: {type(e).__name__}"

    return server_bin, model_path, ""


def _stop_local_server():
    global _local_proc, _local_url
    if _local_proc is not None:
        try:
            _local_proc.terminate()
            _local_proc.wait(timeout=5)
        except Exception:
            try:
                _local_proc.kill()
            except Exception:
                pass
        _local_proc = None
        _local_url = None


atexit.register(_stop_local_server)


def _ensure_local_server():
    global _local_proc, _local_url
    ext_url = os.environ.get("LOCAL_LLM_URL", "").strip()
    if ext_url:
        return ext_url.rstrip("/"), ""

    with _local_lock:
        if _local_proc is not None and _local_proc.poll() is None and _local_url:
            return _local_url, ""

        server_bin, model_path, err = ensure_local_llm_assets()
        if err:
            return "", err

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        cmd = [
            server_bin,
            "-m",
            model_path,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-c",
            "8192",
            "-ngl",
            "99",
            "-np",
            "1",
            "--log-disable",
        ]
        lib_dir = os.path.dirname(server_bin)
        env = dict(os.environ)
        env["DYLD_LIBRARY_PATH"] = f"{lib_dir}:{env.get('DYLD_LIBRARY_PATH', '')}".strip(":")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env.get('LD_LIBRARY_PATH', '')}".strip(":")

        _local_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        base_url = f"http://127.0.0.1:{port}"
        deadline = time.time() + 45
        while time.time() < deadline:
            if _local_proc.poll() is not None:
                _local_proc = None
                return "", "llama-server terminato all'avvio"
            try:
                r = requests.get(f"{base_url}/health", timeout=1.5)
                if r.status_code == 200:
                    _local_url = base_url
                    return _local_url, ""
            except Exception:
                pass
            time.sleep(0.4)

        _stop_local_server()
        return "", "timeout avvio llama-server"


def _local_llm_judge(prompt_text, transcript_text):
    base_url, err = _ensure_local_server()
    if not base_url:
        return None, err
    payload = {
        "messages": [
            {
                "role": "system",
                "content": "Rispondi esclusivamente in JSON valido seguendo lo schema richiesto.",
            },
            {
                "role": "user",
                "content": prompt_text + "\n\nESTRATTO TRASCRIZIONE (apertura + parte finale):\n" + trim_for_local_llm(transcript_text),
            },
        ],
        "temperature": 0.0,
        "max_tokens": 512,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "verdict",
                "strict": True,
                "schema": OPENAI_JSON_SCHEMA,
            },
        },
    }
    try:
        r = requests.post(f"{base_url}/v1/chat/completions", json=payload, timeout=120)
        if r.status_code != 200:
            return None, f"local HTTP {r.status_code}"
        content = r.json()["choices"][0]["message"]["content"]
        out = json.loads(content)
        if out.get("verdict") in VERDICTS:
            return out, ""
        return None, "verdetto locale non valido"
    except Exception as e:
        return None, f"local llm error: {type(e).__name__}"


def _gemini(parts, api_key, has_video=False):
    gen_cfg = {
        "temperature": 0,
        "responseMimeType": "application/json",
        "responseSchema": GEMINI_SCHEMA,
    }
    if has_video:
        gen_cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": gen_cfg,
    }
    models = list(dict.fromkeys([GEMINI_MODEL, *FALLBACK_MODELS]))
    model_idx = 0
    last = ""
    for attempt in range(4):
        model_name = models[min(model_idx, len(models) - 1)]
        with _gemini_lock:
            wait = MIN_INTERVAL - (time.time() - _last_call[0])
            if wait > 0:
                time.sleep(wait)
            _last_call[0] = time.time()
        try:
            r = requests.post(
                GEMINI_URL.format(model=model_name),
                params={"key": api_key},
                json=body,
                timeout=180,
            )
        except Exception as e:
            last = type(e).__name__
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 200:
            try:
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                out = json.loads(text)
            except Exception:
                last = "risposta non leggibile"
                continue
            if out.get("verdict") in VERDICTS:
                return out, ""
            last = "verdetto non valido"
            continue
        last = f"HTTP {r.status_code}: {r.text[:160]}"
        if r.status_code == 404 and model_idx + 1 < len(models):
            model_idx += 1
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(15 * (attempt + 1))
            continue
        break
    return None, last


def judge(
    video_id,
    title,
    creator,
    api_key=None,
    transcript_fn=fetch_transcript,
    facts_fn=fetch_video_facts,
    use_local_llm=None,
):
    """Ritorna un dict con verdict (o None se ancora indeciso), source, reason e i metadati dell'opera."""
    api_key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
    if use_local_llm is None:
        use_local_llm = os.environ.get("MOMO_DISABLE_LOCAL_LLM", "") != "1"

    facts = facts_fn(video_id)
    length = facts.get("length_seconds") or 0
    base = {
        "at": now_iso(),
        "published": facts.get("published", ""),
        "length_seconds": length,
    }
    if 0 < length <= 65:
        return {
            **base,
            "verdict": "not_a_review",
            "kind": "other",
            "source": "duration:short",
            "evidence": f"YouTube Short ({length}s)",
        }

    prompt = PROMPT.format(creator=creator, title=title, published=facts.get("published") or "sconosciuta")
    text, tr_status = transcript_fn(video_id)

    if text and api_key:
        out, err = _gemini(
            [{"text": prompt + "\n\nTRASCRIZIONE AUTOMATICA:\n" + trim_transcript(text)}],
            api_key,
            has_video=False,
        )
        if out:
            return {**base, **out, "source": "gemini:transcript"}
        base["reason"] = f"gemini transcript: {err}"

    if text and use_local_llm:
        out, err = _local_llm_judge(prompt, text)
        if out:
            return {**base, **out, "source": "local:qwen2.5-3b"}
        base["reason"] = f"local llm: {err}"

    if api_key and tr_status in ("blocked", "unavailable"):
        part = {
            "fileData": {
                "mimeType": "video/mp4",
                "fileUri": f"https://www.youtube.com/watch?v={video_id}",
            }
        }
        if length > 240:
            start_sec = max(int(length * 0.55), length - 900)
            part["videoMetadata"] = {"startOffset": f"{start_sec}s"}
        out, err = _gemini(
            [part, {"text": prompt + "\n\nGuarda la parte finale del video, dove arriva il verdetto."}],
            api_key,
            has_video=True,
        )
        if out:
            return {**base, **out, "source": "gemini:video"}
        base["reason"] = f"gemini video ({tr_status}): {err}"

    base.setdefault("reason", f"sottotitoli {tr_status}")
    return {**base, "verdict": None, "source": None}


def is_recommended(record):
    return bool(record) and record.get("verdict") == "positive" and record.get("kind", "movie") in ("movie", "show")


def year_hint(record, fallback=None):
    y = (record or {}).get("year")
    return y if isinstance(y, int) and 1890 <= y <= 2100 else fallback


def published_year(record):
    m = re.match(r"(\d{4})", (record or {}).get("published") or "")
    return int(m.group(1)) if m else None

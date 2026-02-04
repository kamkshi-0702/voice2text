from __future__ import annotations

import os
import threading
from functools import lru_cache
from pathlib import Path
from shutil import which
from typing import Optional
import wave
import array
import math
import sys


_load_lock = threading.Lock()

CACHE_DIR = Path(__file__).resolve().parent / ".cache"
WHISPER_CACHE_DIR = CACHE_DIR / "whisper"
_BAD_PROXY_MARKERS = ("127.0.0.1:9", "localhost:9")

def _ensure_ffmpeg_on_path() -> None:
    # Whisper uses a subprocess call to `ffmpeg` to decode audio. Ensure it's discoverable.
    if which("ffmpeg") or which("ffmpeg.exe"):
        return

    env_path = os.getenv("FFMPEG_PATH")
    if env_path and Path(env_path).exists():
        ffmpeg_dir = str(Path(env_path).resolve().parent)
        os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")
        return

    # Common locations (including Gyan zip extraction).
    candidates = []
    try:
        candidates.extend([str(p) for p in Path("C:/").glob("ffmpeg-*-essentials_build/bin/ffmpeg.exe")])
    except Exception:
        pass
    candidates.extend(
        [
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
        ]
    )

    for c in candidates:
        p = Path(c)
        if p.exists():
            ffmpeg_dir = str(p.resolve().parent)
            os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")
            return


def _is_probably_silent_wav(wav_path: str, *, seconds_to_check: float = 1.0) -> bool:
    # Prevent Whisper hallucinations on near-silence/empty audio.
    # Assumes input is PCM WAV (we normalize to this in the backend).
    try:
        with wave.open(wav_path, "rb") as wf:
            nch = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            fr = wf.getframerate()
            if fr <= 0:
                return True
            frames_to_read = int(min(wf.getnframes(), fr * seconds_to_check))
            if frames_to_read <= 0:
                return True
            raw = wf.readframes(frames_to_read)
            if not raw:
                return True
            # We normalize to 16-bit PCM; if not, skip silence heuristic.
            if sampwidth != 2:
                return False

            samples = array.array("h")
            # Ensure even number of bytes.
            raw = raw[: len(raw) - (len(raw) % 2)]
            samples.frombytes(raw)
            if sys.byteorder != "little":
                samples.byteswap()
            if len(samples) == 0:
                return True

            sumsq = 0.0
            for s in samples:
                sumsq += float(s) * float(s)
            rms = math.sqrt(sumsq / float(len(samples)))

            # Threshold tuned for 16-bit PCM. Low enough to not reject quiet speech, high enough
            # to catch silent/empty blobs.
            return rms < 80.0 and nch >= 1
    except Exception:
        return False


@lru_cache(maxsize=1)
def _get_model(model_name: str):
    with _load_lock:
        # Avoid writing to user profile (e.g. C:\Users\<you>\.cache) which can be blocked by policy/AV.
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        WHISPER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("XDG_CACHE_HOME", str(CACHE_DIR))
        os.environ.setdefault("TORCH_HOME", str(CACHE_DIR / "torch"))
        _ensure_ffmpeg_on_path()

        try:
            import whisper  # type: ignore
        except Exception as e:  # pragma: no cover
            raise RuntimeError(
                "Failed to import Whisper. Ensure dependencies are installed (pip install -r requirements.txt). "
                f"Import error: {e}"
            ) from e

        proxy_keys = [
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        ]
        saved: dict[str, str] = {}
        try:
            # Some environments set a broken localhost proxy (e.g. 127.0.0.1:9) which makes model downloads fail
            # with WinError 10061 (connection refused). Whisper downloads via urllib and respects these vars.
            for k in proxy_keys:
                v = os.environ.get(k)
                if v and any(m in v for m in _BAD_PROXY_MARKERS):
                    saved[k] = v
                    os.environ.pop(k, None)

            return whisper.load_model(model_name, download_root=str(WHISPER_CACHE_DIR))
        except Exception as e:  # pragma: no cover
            # Help users fix offline/proxy environments: allow manual placement of the .pt file.
            expected = WHISPER_CACHE_DIR / f"{model_name}.pt"
            raise RuntimeError(
                f"Whisper model load/download failed: {e}. "
                f"If you are offline or behind a blocked proxy, download the model file '{model_name}.pt' "
                f"and place it at: {expected}"
            ) from e
        finally:
            for k, v in saved.items():
                os.environ[k] = v


def transcribe_file(
    audio_path: str,
    *,
    model_name: str = "small.en",  # Upgraded from base.en for better accuracy
    language: str = "en",
) -> str:
    _ensure_ffmpeg_on_path()
    if audio_path.lower().endswith(".wav") and _is_probably_silent_wav(audio_path):
        return ""
    model = _get_model(model_name)

    # Force English-only transcription with optimized parameters for accuracy.
    result = model.transcribe(
        audio_path,
        task="transcribe",
        language=language,
        fp16=False,  # safer default on Windows/CPU
        temperature=0,  # Greedy decoding for consistency
        best_of=5,  # Increased for better accuracy
        beam_size=5,  # Beam search for better results
        patience=1.0,  # Wait for better decoding
        condition_on_previous_text=True,  # Better context awareness
        no_speech_threshold=0.5,  # Lower threshold to catch more speech
        logprob_threshold=-0.5,  # Stricter confidence threshold
        compression_ratio_threshold=2.4,
        verbose=False,
        initial_prompt="This is a clear English speech recording.",  # Helps with context
    )
    text: Optional[str] = result.get("text") if isinstance(result, dict) else None
    return (text or "").strip()

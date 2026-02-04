from __future__ import annotations

import os
import re
import subprocess
import sys
import uuid
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from shutil import which

sys.dont_write_bytecode = True

from flask import Flask, jsonify, request, send_from_directory, url_for
from flask_cors import CORS

from whisper_service import transcribe_file


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_SECONDS = 60.0


def _find_ffprobe() -> str:
    # 1) Explicit env var
    env_path = os.getenv("FFPROBE_PATH")
    if env_path and Path(env_path).exists():
        return env_path

    # 2) PATH lookup
    found = which("ffprobe") or which("ffprobe.exe")
    if found:
        return found

    # 3) Common Windows binary-extract locations (best-effort)
    try:
        for p in Path("C:/").glob("ffmpeg-*-essentials_build/bin/ffprobe.exe"):
            if p.exists():
                return str(p)
    except Exception:
        pass

    # 4) Common Windows install locations (best-effort)
    candidates = [
        r"C:\ffmpeg\bin\ffprobe.exe",
        r"C:\Program Files\ffmpeg\bin\ffprobe.exe",
        r"C:\Program Files (x86)\ffmpeg\bin\ffprobe.exe",
    ]
    scoop = os.getenv("SCOOP")
    if scoop:
        candidates.append(str(Path(scoop) / "apps" / "ffmpeg" / "current" / "bin" / "ffprobe.exe"))

    for c in candidates:
        if Path(c).exists():
            return c

    raise RuntimeError(
        "ffprobe not found. Install FFmpeg and ensure ffprobe is on PATH, or set FFPROBE_PATH to ffprobe.exe. "
        "Verify in a terminal with: ffprobe -version"
    )


def _find_ffmpeg() -> str:
    env_path = os.getenv("FFMPEG_PATH")
    if env_path and Path(env_path).exists():
        return env_path

    found = which("ffmpeg") or which("ffmpeg.exe")
    if found:
        return found

    # 3) Python-provided FFmpeg (no system install required)
    proxy_keys = [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ]
    saved_proxies: dict[str, str] = {}
    try:
        # Some dev environments set broken localhost proxies (e.g. 127.0.0.1:9) which prevents
        # imageio-ffmpeg from downloading its ffmpeg binary on first use.
        for k in proxy_keys:
            v = os.environ.get(k)
            if v and ("127.0.0.1:9" in v or "localhost:9" in v):
                saved_proxies[k] = v
                os.environ.pop(k, None)

        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    finally:
        for k, v in saved_proxies.items():
            os.environ[k] = v

    # 4) Common Windows binary-extract locations (best-effort)
    try:
        for p in Path("C:/").glob("ffmpeg-*-essentials_build/bin/ffmpeg.exe"):
            if p.exists():
                return str(p)
    except Exception:
        pass

    # 5) Common Windows install locations (best-effort)
    candidates = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
    ]
    scoop = os.getenv("SCOOP")
    if scoop:
        candidates.append(str(Path(scoop) / "apps" / "ffmpeg" / "current" / "bin" / "ffmpeg.exe"))

    for c in candidates:
        if Path(c).exists():
            return c

    raise RuntimeError(
        "ffmpeg not found. Install FFmpeg and ensure ffmpeg is on PATH, or set FFMPEG_PATH to ffmpeg.exe "
        "(or install imageio-ffmpeg via pip). Verify in a terminal with: ffmpeg -version"
    )


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")


def _ffmpeg_duration_seconds(file_path: Path) -> float:
    ffmpeg = _find_ffmpeg()

    # Robust duration probe: decode to null for up to 61s and read machine-parsable progress.
    # This works even when container metadata reports "Duration: N/A".
    probe_seconds = MAX_SECONDS + 1.0
    completed = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(file_path),
            "-t",
            str(probe_seconds),
            "-f",
            "null",
            "-",
            "-progress",
            "pipe:1",
            "-nostats",
        ],
        capture_output=True,
        text=True,
    )

    out = (completed.stdout or "").splitlines()
    last_out_time_seconds: float | None = None
    for line in out:
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            _, raw = line.split("=", 1)
            raw = raw.strip()
            if not raw or raw.upper() == "N/A":
                continue
            try:
                n = int(raw)
            except ValueError:
                continue
            # ffmpeg progress uses microseconds for out_time_us; some builds may emit out_time_ms but still
            # represent microseconds. Use magnitude to infer units.
            if n > 10_000_000:  # >10 seconds if microseconds
                last_out_time_seconds = n / 1_000_000.0
            else:
                last_out_time_seconds = float(n) / 1_000.0
        elif line.startswith("out_time="):
            _, raw = line.split("=", 1)
            raw = raw.strip()
            m = _DURATION_RE.search("Duration: " + raw)
            if m:
                hh = int(m.group(1))
                mm = int(m.group(2))
                ss = float(m.group(3))
                last_out_time_seconds = hh * 3600 + mm * 60 + ss

    if last_out_time_seconds is not None and last_out_time_seconds > 0:
        return last_out_time_seconds

    # Fallback: parse human-readable logs for either Duration or last reported time=...
    blob = (completed.stderr or "") + "\n" + (completed.stdout or "")
    m = _DURATION_RE.search(blob)
    if m:
        hh = int(m.group(1))
        mm = int(m.group(2))
        ss = float(m.group(3))
        return hh * 3600 + mm * 60 + ss

    last_time: float | None = None
    for m2 in _TIME_RE.finditer(blob):
        hh = int(m2.group(1))
        mm = int(m2.group(2))
        ss = float(m2.group(3))
        last_time = hh * 3600 + mm * 60 + ss
    if last_time is not None and last_time > 0:
        return last_time

    raise RuntimeError("Could not determine duration (ffprobe returned N/A and ffmpeg progress had no out_time)")


def _normalize_audio_to_wav16k(input_path: Path) -> Path:
    # Whisper is much more reliable with 16kHz mono PCM WAV.
    ffmpeg = _find_ffmpeg()
    out_path = input_path.with_suffix("")
    out_path = out_path.parent / f"{out_path.name}_16k_mono.wav"

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out_path),
    ]
    completed = subprocess.run(cmd, capture_output=True, text=True)
    if completed.returncode != 0 or not out_path.exists():
        raise RuntimeError((completed.stderr or completed.stdout or "").strip() or "ffmpeg normalization failed")
    return out_path


def _ffprobe_duration_seconds(file_path: Path) -> float:
    # Prefer ffprobe (accurate), fallback to parsing ffmpeg output.
    try:
        ffprobe = _find_ffprobe()
    except Exception:
        return _ffmpeg_duration_seconds(file_path)

    def _parse_duration(value: str) -> float | None:
        value = (value or "").strip()
        if not value or value.upper() == "N/A":
            return None
        try:
            seconds = float(value)
        except ValueError:
            return None
        if not math.isfinite(seconds) or seconds <= 0:
            return None
        return seconds

    # 1) Try container/format duration (may be N/A for some files)
    cmd_format = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(file_path),
    ]
    completed = subprocess.run(cmd_format, capture_output=True, text=True)
    if completed.returncode == 0:
        parsed = _parse_duration(completed.stdout)
        if parsed is not None:
            return parsed

    # 2) Try first audio stream duration
    cmd_stream = [
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(file_path),
    ]
    completed2 = subprocess.run(cmd_stream, capture_output=True, text=True)
    if completed2.returncode == 0:
        parsed = _parse_duration(completed2.stdout)
        if parsed is not None:
            return parsed

    # 3) Fallback: parse ffmpeg stderr ("Duration: HH:MM:SS.xx")
    return _ffmpeg_duration_seconds(file_path)


def _safe_ext(content_type: str | None, filename: str | None) -> str:
    # Prefer extension from filename if present; fallback to a conservative guess.
    if filename:
        ext = Path(filename).suffix.lower()
        if ext in {".webm", ".wav", ".mp3", ".m4a", ".mp4", ".ogg"}:
            return ext
    if content_type == "audio/wav":
        return ".wav"
    if content_type == "audio/mpeg":
        return ".mp3"
    if content_type in {"audio/mp4", "audio/x-m4a"}:
        return ".m4a"
    if content_type in {"audio/ogg", "audio/opus"}:
        return ".ogg"
    return ".webm"


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB
CORS(app)


@app.get("/health")
def health():
    return jsonify({"ok": True})


@app.get("/uploads/<path:filename>")
def get_upload(filename: str):
    return send_from_directory(UPLOAD_DIR, filename, as_attachment=False)


@app.post("/transcribe")
def transcribe():
    started = time.perf_counter()
    if "audio" not in request.files:
        return jsonify({"error": "Missing form file field 'audio'."}), 400

    f = request.files["audio"]
    if not f or not f.filename:
        return jsonify({"error": "No audio file provided."}), 400

    ext = _safe_ext(f.mimetype, f.filename)
    unique = uuid.uuid4().hex
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"{ts}_{unique}{ext}"
    save_path = UPLOAD_DIR / filename

    f.save(save_path)

    try:
        duration = _ffprobe_duration_seconds(save_path)
    except Exception as e:
        audio_url = request.host_url.rstrip("/") + url_for("get_upload", filename=filename)
        return (
            jsonify(
                {
                    "error": f"Failed to validate audio duration via FFmpeg/ffprobe: {e}",
                    "filename": filename,
                    "audio_url": audio_url,
                }
            ),
            500,
        )

    if duration > MAX_SECONDS:
        try:
            save_path.unlink(missing_ok=True)
        except Exception:
            pass
        return jsonify({"error": f"Audio is too long ({duration:.2f}s). Max is {MAX_SECONDS:.0f}s."}), 413

    normalized_path: Path | None = None
    try:
        normalized_path = _normalize_audio_to_wav16k(save_path)
        # Re-check duration on normalized audio (more likely to be parseable).
        duration_norm = _ffprobe_duration_seconds(normalized_path)
        if duration_norm > MAX_SECONDS:
            return (
                jsonify({"error": f"Audio is too long ({duration_norm:.2f}s). Max is {MAX_SECONDS:.0f}s."}),
                413,
            )

        model_name = os.getenv("WHISPER_MODEL", "small.en")  # small.en for better accuracy
        t0 = time.perf_counter()
        text = transcribe_file(
            str(normalized_path),
            model_name=model_name,
            language="en",
        )
        t_ms = int((time.perf_counter() - t0) * 1000)
    except Exception as e:
        return jsonify({"error": f"Transcription failed: {e}"}), 500
    finally:
        if normalized_path is not None:
            try:
                normalized_path.unlink(missing_ok=True)
            except Exception:
                pass

    audio_url = request.host_url.rstrip("/") + url_for("get_upload", filename=filename)
    total_ms = int((time.perf_counter() - started) * 1000)
    return jsonify(
        {
            "text": text,
            "filename": filename,
            "duration_seconds": duration,
            "audio_url": audio_url,
            "model": model_name,
            "transcription_ms": t_ms,
            "total_ms": total_ms,
            "warning": "no_speech_detected" if not text else None,
        }
    )


if __name__ == "__main__":
    # Windows-friendly dev server (use a proper WSGI server in production).
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=True)

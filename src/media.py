"""YouTube ingestion: metadata, chapters, and timestamped transcript."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
import unicodedata
import wave
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import PROJECT_DIR, VALID_TRANSCRIPTION_MODES, WHISPER_MODELS
from .schema import fmt_ts
from .utils import notify, now_iso, write_json_atomic, write_text_atomic

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
PREFERRED_LANGUAGES = ("en", "es")
RATE_LIMIT_COOLDOWN_SECONDS = 10 * 60
RATE_LIMIT_FILE = "youtube_rate_limit.json"


class IngestError(RuntimeError):
    """Could not get the video transcript or metadata."""


class YouTubeRateLimitError(IngestError):
    """YouTube returned 429; requests are paused to avoid worsening the block."""

    def __init__(self, message: str, *, scope: str, retry_after: int) -> None:
        super().__init__(message)
        self.scope = scope
        self.retry_after = max(1, int(retry_after))


class _RateLimited(Exception):
    def __init__(self, scope: str) -> None:
        super().__init__(scope)
        self.scope = scope


@dataclass
class TranscriptLine:
    start: float
    text: str


@dataclass
class Source:
    video_id: str
    title: str
    url: str
    channel: str
    duration: float
    language: str
    chapters: list[dict[str, Any]]
    caption_language: str
    caption_kind: str
    caption_ext: str
    lines: list[TranscriptLine]
    fetched_at: str = field(default_factory=now_iso)

    @property
    def folder_name(self) -> str:
        return report_folder_name(self.title, self.video_id)


def slugify_title(title: str, max_length: int = 80) -> str:
    """Turns a title into a readable folder name: lowercase, hyphens, and no accents."""
    normalized = unicodedata.normalize("NFKD", title or "")
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    if len(slug) > max_length:
        cut = slug[:max_length]
        if "-" in cut:
            cut = cut.rsplit("-", 1)[0]
        slug = cut.rstrip("-")
    return slug or "video"


def report_folder_name(title: str, video_id: str) -> str:
    """Readable, unique folder: video-title__YouTubeID."""
    return f"{slugify_title(title)}__{video_id}"


def normalize_video_id(url_or_id: str) -> tuple[str, str]:
    """Accepts a YouTube URL or an 11-character ID and returns (id, canonical URL)."""
    raw = (url_or_id or "").strip()
    if VIDEO_ID_RE.match(raw):
        return raw, f"https://www.youtube.com/watch?v={raw}"
    if re.match(r"^(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/", raw, re.IGNORECASE):
        raw = "https://" + raw
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be", "www.youtu.be"}:
        candidate = parsed.path.strip("/").split("/")[0]
    elif host == "youtube.com" or host.endswith(".youtube.com") or host.endswith(".youtube-nocookie.com"):
        if parsed.path.rstrip("/") == "/watch":
            candidate = (parse_qs(parsed.query).get("v") or [""])[0]
        else:
            parts = [part for part in parsed.path.split("/") if part]
            candidate = parts[1] if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"} else ""
    else:
        raise IngestError(f"Unrecognized YouTube URL: {url_or_id}")
    if not VIDEO_ID_RE.match(candidate):
        raise IngestError(f"Could not extract a valid video ID from: {url_or_id}")
    return candidate, f"https://www.youtube.com/watch?v={candidate}"


_SUPPORTED_CAPTION_EXTS = ("json3", "vtt", "srt")


def _format_priority(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    order = {ext: index for index, ext in enumerate(_SUPPORTED_CAPTION_EXTS)}
    return sorted(
        (
            entry
            for entry in entries
            if isinstance(entry, dict)
            and entry.get("url")
            and str(entry.get("ext", "")).lower() in order
        ),
        key=lambda entry: order[str(entry.get("ext", "")).lower()],
    )


def _language_order(language: str, *, automatic: bool) -> list[str]:
    lang = (language or "").lower()[:2]
    order: list[str] = []
    if lang:
        order.extend([f"{lang}-orig", lang] if automatic else [lang, f"{lang}-orig"])
    for preferred in PREFERRED_LANGUAGES:
        order.extend([f"{preferred}-orig", preferred] if automatic else [preferred])
    order.extend(["en-US", "en-GB", "es-ES", "es-419"])
    return list(dict.fromkeys(order))


def choose_caption(info: dict[str, Any]) -> dict[str, Any] | None:
    """Chooses a caption track: manual first, automatic as fallback."""
    language = str(info.get("language") or "")
    manual = info.get("subtitles") if isinstance(info.get("subtitles"), dict) else {}
    automatic = info.get("automatic_captions") if isinstance(info.get("automatic_captions"), dict) else {}
    for kind, tracks, is_auto in (("manual", manual, False), ("automatic", automatic, True)):
        ordered = _language_order(language, automatic=is_auto)
        ordered += sorted(code for code in tracks if code not in ordered)
        for code in ordered:
            entries = _format_priority(tracks.get(code) or [])
            if entries:
                chosen = entries[0]
                return {
                    "language": code,
                    "kind": kind,
                    "ext": str(chosen.get("ext") or "vtt").lower(),
                    "url": str(chosen["url"]),
                }
    return None


def _clean_caption_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", "", value)
    value = value.replace("\\n", " ").replace("\n", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _dedupe_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", normalized))


def parse_json3(raw: str) -> list[TranscriptLine]:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise IngestError(f"Invalid json3 caption: {exc}") from exc
    if not isinstance(data, dict):
        raise IngestError("Invalid json3 caption: expected a JSON object.")
    lines: list[TranscriptLine] = []
    for event in data.get("events") or []:
        if not isinstance(event, dict):
            continue
        segments = event.get("segs") or []
        if not isinstance(segments, list):
            segments = []
        value = "".join(
            str(segment.get("utf8") or "") for segment in segments if isinstance(segment, dict)
        )
        value = _clean_caption_text(value)
        if not value:
            continue
        try:
            start = float(event.get("tStartMs") or 0) / 1000.0
        except (TypeError, ValueError):
            start = 0.0
        if lines and _dedupe_key(value) == _dedupe_key(lines[-1].text):
            continue
        lines.append(TranscriptLine(start=start, text=value))
    if not lines:
        raise IngestError("The json3 track contains no text.")
    return lines


_VTT_TIME = re.compile(
    r"(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})"
)


def _vtt_seconds(hours: str | None, minutes: str, seconds: str, millis: str) -> float:
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000.0


def parse_vtt(raw: str) -> list[TranscriptLine]:
    """Tolerant VTT parser for manual and automatic captions."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[TranscriptLine] = []
    recent_keys: deque[str] = deque(maxlen=5)
    current_start: float | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_start, current_lines
        if current_start is None:
            current_lines = []
            return
        for value in current_lines:
            cleaned = _clean_caption_text(value)
            if not cleaned:
                continue
            key = _dedupe_key(cleaned)
            if not key or key in recent_keys:
                continue
            recent_keys.append(key)
            lines.append(TranscriptLine(start=current_start, text=cleaned))
        current_start = None
        current_lines = []

    for raw_line in text.split("\n"):
        line = raw_line.strip()
        match = _VTT_TIME.search(line)
        if match:
            flush()
            current_start = _vtt_seconds(match.group(1), match.group(2), match.group(3), match.group(4))
            continue
        if not line:
            flush()
            continue
        if current_start is None:
            continue  # WEBVTT header, NOTE, styles...
        if line.startswith(("NOTE", "STYLE", "REGION")):
            continue
        current_lines.append(line)
    flush()
    if not lines:
        raise IngestError("The VTT track contains no readable text.")
    return lines


def parse_caption(raw: str, ext: str) -> list[TranscriptLine]:
    normalized_ext = str(ext or "").lower()
    if normalized_ext == "json3":
        return parse_json3(raw)
    if normalized_ext in {"vtt", "srt"}:
        return parse_vtt(raw)
    raise IngestError(f"Unsupported caption format: {ext}")


def write_transcript(path: str | Path, lines: list[TranscriptLine]) -> None:
    content = "\n".join(f"[{fmt_ts(line.start, force_hours=True)}] {line.text}" for line in lines) + "\n"
    write_text_atomic(Path(path), content)


def _caption_from_cache(folder: Path) -> tuple[dict[str, Any], str, str] | None:
    metadata_path = folder / "metadata.json"
    if not metadata_path.exists():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            return None
        ext = metadata.get("caption_ext")
        if ext not in _SUPPORTED_CAPTION_EXTS:
            return None
        caption_path = folder / f"caption.{ext}"
        if not caption_path.exists():
            return None
        raw = caption_path.read_text(encoding="utf-8-sig")
        return metadata, raw, ext
    except (OSError, ValueError, TypeError):
        return None


def _is_rate_limit_error(exc: BaseException) -> bool:
    value = str(exc).lower()
    return (
        "429" in value
        or "too many requests" in value
        or "rate limit" in value
        or "rate-limit" in value
        or "ipblocked" in value
        or "ip blocked" in value
    )


def _youtube_settings() -> tuple[str, str, Path | None]:
    """Optional cookies/proxy from the environment or config.json, without exposing secrets."""
    try:
        from .config import load_config

        cfg = load_config()
    except Exception:
        cfg = None
    browser = (
        os.environ.get("YOUTUBE_COOKIES_FROM_BROWSER", "").strip()
        or str(getattr(cfg, "youtube_cookies_from_browser", "") or "").strip()
    )
    proxy = (
        os.environ.get("YOUTUBE_PROXY", "").strip()
        or str(getattr(cfg, "youtube_proxy", "") or "").strip()
    )
    raw_cookie_file = (
        os.environ.get("YOUTUBE_COOKIES_FILE", "").strip()
        or str(getattr(cfg, "youtube_cookies_file", "") or "").strip()
    )
    if not raw_cookie_file:
        default_cookie = PROJECT_DIR / "cookies.txt"
        if default_cookie.is_file():
            raw_cookie_file = str(default_cookie)
    cookie_path: Path | None = None
    if raw_cookie_file:
        candidate = Path(raw_cookie_file).expanduser()
        if candidate.is_file():
            cookie_path = candidate
    return browser, proxy, cookie_path


def _route_signature() -> str:
    browser, proxy, cookie_path = _youtube_settings()
    payload = [browser, proxy, cookie_path.name if cookie_path else ""]
    return hashlib.sha1(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def _rate_limit_path(cache_root: str | Path) -> Path:
    return Path(cache_root).parent / RATE_LIMIT_FILE


def _read_rate_limit(cache_root: str | Path) -> dict[str, Any] | None:
    path = _rate_limit_path(cache_root)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("route") != _route_signature():
        return None
    try:
        blocked_until = float(data.get("blocked_until") or 0)
    except (TypeError, ValueError):
        return None
    if blocked_until <= time.time():
        return None
    return {"blocked_until": blocked_until, "scope": str(data.get("scope") or "subtitles")}


def _write_rate_limit(cache_root: str | Path, scope: str, retry_after: int) -> None:
    write_json_atomic(
        _rate_limit_path(cache_root),
        {
            "blocked_until": time.time() + retry_after,
            "scope": scope,
            "route": _route_signature(),
            "updated_at": now_iso(),
        },
    )


def _clear_rate_limit(cache_root: str | Path) -> None:
    try:
        _rate_limit_path(cache_root).unlink()
    except OSError:
        pass


def _rate_limit_error(scope: str, retry_after: int) -> YouTubeRateLimitError:
    what = {"subtitles": "subtitles", "audio": "audio"}.get(scope, "metadata")
    minutes = max(1, math.ceil(retry_after / 60))
    message = (
        f"YouTube temporarily rate-limited downloading {what} from this connection (HTTP 429). "
        f"To avoid worsening the block, requests are paused for {minutes} min; "
        "the persistent queue will retry automatically once that time passes. "
        "If the problem persists, configure YouTube cookies or a proxy in Settings → YouTube."
    )
    return YouTubeRateLimitError(message, scope=scope, retry_after=retry_after)


def _ytdlp_options() -> dict[str, Any]:
    browser, proxy, cookie_path = _youtube_settings()
    options: dict[str, Any] = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
        "retries": 2,
        "extractor_retries": 1,
    }
    if proxy:
        options["proxy"] = proxy
    if cookie_path is not None:
        options["cookiefile"] = str(cookie_path)
    if browser:
        parts = [part.strip() for part in browser.split(":") if part.strip()]
        if parts:
            options["cookiesfrombrowser"] = tuple(parts)
    return options


def _extract_info(ydl: Any, canonical: str) -> dict[str, Any]:
    try:
        info = ydl.extract_info(canonical, download=False)
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise _RateLimited("metadata") from exc
        raise IngestError(f"Could not fetch the video metadata with yt-dlp: {exc}") from exc
    if isinstance(info, dict) and info.get("_type") == "playlist":
        entries = [entry for entry in (info.get("entries") or []) if isinstance(entry, dict)]
        if not entries:
            raise IngestError("The URL is a playlist with no videos.")
        info = entries[0]
    if not isinstance(info, dict):
        raise IngestError("yt-dlp did not return metadata.")
    return info


CAPTION_SKIP_SECONDS = 30 * 60
_WHISPER_MODEL_CACHE: dict[tuple[str, str], Any] = {}


def _transcription_mode() -> str:
    raw = os.environ.get("YOUTUBE_TRANSCRIPTION_MODE", "").strip().lower()
    if raw not in VALID_TRANSCRIPTION_MODES:
        try:
            from .config import load_config

            raw = str(load_config().youtube_transcription_mode or "auto").strip().lower()
        except Exception:
            raw = "auto"
    return raw if raw in VALID_TRANSCRIPTION_MODES else "auto"


def _whisper_model_name() -> str:
    raw = os.environ.get("WHISPER_MODEL", "").strip().lower()
    if raw in WHISPER_MODELS:
        return raw
    try:
        from .config import load_config

        value = str(load_config().whisper_model or "base").strip().lower()
    except Exception:
        value = "base"
    return value if value in WHISPER_MODELS else "base"


def _caption_skip_path(cache_root: str | Path) -> Path:
    return Path(cache_root).parent / "youtube_caption_skip.json"


def _caption_skip_active(cache_root: str | Path) -> bool:
    path = _caption_skip_path(cache_root)
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or data.get("route") != _route_signature():
        return False
    try:
        return float(data.get("until") or 0) > time.time()
    except (TypeError, ValueError):
        return False


def _write_caption_skip(cache_root: str | Path, seconds: int) -> None:
    write_json_atomic(
        _caption_skip_path(cache_root),
        {
            "until": time.time() + seconds,
            "route": _route_signature(),
            "updated_at": now_iso(),
        },
    )


def _clear_caption_skip(cache_root: str | Path) -> None:
    try:
        _caption_skip_path(cache_root).unlink()
    except OSError:
        pass


def _extract_metadata(canonical: str, options: dict[str, Any]) -> dict[str, Any]:
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            return _extract_info(ydl, canonical)
    except _RateLimited:
        time.sleep(2)
        with yt_dlp.YoutubeDL(options) as ydl:
            return _extract_info(ydl, canonical)


def _download_caption(caption: dict[str, Any], options: dict[str, Any]) -> bytes:
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            return ydl.urlopen(caption["url"]).read()
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise _RateLimited("subtitles") from exc
        raise IngestError(f"Could not download the captions with yt-dlp: {exc}") from exc


def _find_audio_file(folder: Path) -> Path | None:
    candidates = [
        path
        for path in folder.glob("audio.*")
        if path.is_file() and path.suffix.lower() not in {".wav", ".part", ".ytdl"}
    ]
    return max(candidates, key=lambda path: path.stat().st_size) if candidates else None


def _download_audio(canonical: str, folder: Path, options: dict[str, Any], progress: Any = None) -> Path:
    existing = _find_audio_file(folder)
    if existing is not None and existing.stat().st_size > 0:
        return existing
    import yt_dlp

    notify(progress, "audio", "Downloading audio for local transcription…")
    audio_options = dict(options)
    audio_options.update(
        {
            "skip_download": False,
            "format": "bestaudio[ext=m4a]/bestaudio/best",
            "outtmpl": str(folder / "audio.%(ext)s"),
            "overwrites": True,
            "noprogress": True,
        }
    )
    try:
        with yt_dlp.YoutubeDL(audio_options) as ydl:
            ydl.download([canonical])
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise _RateLimited("audio") from exc
        raise IngestError(f"Could not download the video audio with yt-dlp: {exc}") from exc
    audio_path = _find_audio_file(folder)
    if audio_path is None:
        raise IngestError("yt-dlp did not leave any audio file to transcribe.")
    return audio_path


def find_video_file(folder: str | Path) -> Path | None:
    base = Path(folder)
    candidates = [
        path
        for path in base.glob("video.*")
        if path.is_file() and path.suffix.lower() not in {".part", ".ytdl", ".wav"}
    ]
    return max(candidates, key=lambda path: path.stat().st_size) if candidates else None


def ensure_video(canonical: str, folder: str | Path, progress: Any = None) -> Path:
    """Downloads a temporary low-resolution copy of the video to extract frames."""
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    existing = find_video_file(target)
    if existing is not None and existing.stat().st_size > 0:
        return existing
    import yt_dlp

    notify(progress, "visual_video", "Downloading low-resolution video to extract frames…")
    options = _ytdlp_options()
    options.update(
        {
            "skip_download": False,
            "format": "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
            "outtmpl": str(target / "video.%(ext)s"),
            "overwrites": True,
            "noprogress": True,
        }
    )
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([canonical])
    except Exception as exc:
        raise IngestError(f"Could not download the low-resolution video: {exc}") from exc
    path = find_video_file(target)
    if path is None:
        raise IngestError("yt-dlp did not leave any video file to extract frames.")
    return path


def _audio_to_array(audio_path: Path, folder: Path, progress: Any = None) -> Any:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise IngestError(
            "ffmpeg is missing from PATH; it is required to convert audio before Whisper. "
            "Install it or add it to PATH and try again."
        )
    wav_path = folder / "audio.wav"
    notify(progress, "transcribe", "Preparing audio for Whisper…")
    try:
        try:
            result = subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", str(audio_path), "-ar", "16000", "-ac", "1", "-f", "wav", str(wav_path)],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError as exc:
            raise IngestError(f"Could not run ffmpeg: {exc}") from exc
        if result.returncode != 0 or not wav_path.exists():
            detail = (result.stderr or "").strip()[-400:]
            raise IngestError(f"ffmpeg could not convert the video audio: {detail or 'unknown error'}")
        try:
            import numpy as np
        except ImportError as exc:
            raise IngestError("numpy is missing to process audio with Whisper.") from exc
        try:
            with wave.open(str(wav_path), "rb") as wav_file:
                frames = wav_file.readframes(wav_file.getnframes())
            return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        except Exception as exc:
            raise IngestError(f"Could not read the converted audio: {exc}") from exc
    finally:
        try:
            wav_path.unlink(missing_ok=True)
        except OSError:
            pass


def _get_whisper_model(model_name: str, cache_root: str | Path) -> Any:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise IngestError(
            "faster-whisper is missing for local transcription. "
            "Install the dependencies: python -m pip install -r requirements.txt"
        ) from exc
    model_root = Path(cache_root).parent / "whisper_models"
    key = (model_name, str(model_root))
    if key not in _WHISPER_MODEL_CACHE:
        model_root.mkdir(parents=True, exist_ok=True)
        threads = max(2, min(8, (os.cpu_count() or 4) - 1))
        try:
            _WHISPER_MODEL_CACHE[key] = WhisperModel(
                model_name,
                device="cpu",
                compute_type="int8",
                download_root=str(model_root),
                cpu_threads=threads,
            )
        except Exception as exc:
            raise IngestError(
                f"Could not load the Whisper model '{model_name}' (downloaded from Hugging Face the first time): {exc}"
            ) from exc
    return _WHISPER_MODEL_CACHE[key]


def _vtt_time(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def _segments_to_vtt(segments: list[tuple[float, float, str]]) -> str:
    lines = ["WEBVTT", ""]
    for start, end, text_value in segments:
        cleaned = re.sub(r"\s+", " ", str(text_value or "")).strip()
        if not cleaned:
            continue
        lines.append(f"{_vtt_time(start)} --> {_vtt_time(end)}")
        lines.append(cleaned)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _cleanup_audio(folder: Path) -> None:
    for path in folder.glob("audio.*"):
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass


def _transcribe_audio(
    canonical: str,
    info: dict[str, Any],
    options: dict[str, Any],
    cache_root: str | Path,
    folder: Path,
    progress: Any = None,
    video_path: Path | None = None,
) -> dict[str, Any]:
    """Transcribes locally with Whisper using the downloaded audio or the already downloaded video."""
    source_media = video_path if video_path is not None else _download_audio(canonical, folder, options, progress)
    audio = _audio_to_array(source_media, folder, progress)
    model_name = _whisper_model_name()
    model = _get_whisper_model(model_name, cache_root)
    notify(progress, "transcribe", f"Transcribing locally with Whisper ({model_name})…")
    raw_language = str(info.get("language") or "").strip().lower()
    language_hint = raw_language[:2] if raw_language[:2] in {"en", "es"} else None
    prompt = (
        "Technical video about algorithmic trading, quantitative finance, backtesting, statistics, "
        "Python, risk management, walk-forward analysis, overfitting, Sharpe ratio, drawdown and market data."
    )
    transcribe_options: dict[str, Any] = {
        "beam_size": 1,
        "vad_filter": True,
        "condition_on_previous_text": False,
        "initial_prompt": prompt,
    }
    if language_hint:
        transcribe_options["language"] = language_hint
    try:
        segment_iter, whisper_info = model.transcribe(audio, **transcribe_options)
        segments: list[tuple[float, float, str]] = []
        duration = float(info.get("duration") or 0.0)
        last_notice = time.monotonic()
        started = last_notice
        for segment in segment_iter:
            text_value = str(segment.text or "").strip()
            if not text_value:
                continue
            start = float(segment.start)
            end = float(segment.end)
            if end <= start:
                end = start + 1.0
            segments.append((start, end, text_value))
            now = time.monotonic()
            if progress is not None and now - last_notice >= 4.0:
                pct = int(min(99, (end / duration) * 100)) if duration > 0 else 0
                elapsed = int(now - started)
                notify(
                    progress,
                    "transcribe",
                    f"Transcribing locally with Whisper ({model_name}): {pct}% · {elapsed // 60}m {elapsed % 60:02d}s",
                )
                last_notice = now
    except Exception as exc:
        raise IngestError(f"Whisper failed during local transcription: {exc}") from exc
    if not segments:
        raise IngestError("Whisper did not detect speech in the video audio.")
    vtt = _segments_to_vtt(segments)
    language = str(getattr(whisper_info, "language", "") or "")
    _cleanup_audio(folder)  # deletes temporary audio/video.wav; keeps the video if it came from there
    return {
        "raw": vtt,
        "ext": "vtt",
        "caption_language": language,
        "caption_kind": f"whisper-{model_name}",
        "lines": [TranscriptLine(start=start, text=text_value) for start, _, text_value in segments],
    }


def _subtitle_result(caption: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    raw = raw_bytes.decode("utf-8-sig", errors="replace")
    ext = caption["ext"]
    return {
        "raw": raw,
        "ext": ext,
        "caption_language": caption["language"],
        "caption_kind": caption["kind"],
        "lines": parse_caption(raw, ext),
    }


def fetch_source(
    url_or_id: str,
    cache_root: str | Path,
    *,
    refresh: bool = False,
    progress: Any = None,
    need_video: bool = False,
) -> Source:
    """Fetches metadata and transcript; caches the result on disk.

    Transcription strategy (configurable in Settings → YouTube and ingestion):
    - `auto`: tries YouTube captions; if none exist or YouTube returns 429,
      downloads the audio and transcribes it locally with Whisper.
    - `subtitles`: YouTube captions only (with retry and circuit breaker).
    - `audio`: always downloads audio and transcribes locally with Whisper.
    """
    video_id, canonical = normalize_video_id(url_or_id)
    folder = Path(cache_root) / video_id
    folder.mkdir(parents=True, exist_ok=True)

    if not refresh:
        cached = _caption_from_cache(folder)
        if cached is not None:
            metadata, raw, ext = cached
            try:
                lines = parse_caption(raw, ext)
            except IngestError:
                lines = []
            if lines:
                raw_chapters = metadata.get("chapters") or []
                chapters = raw_chapters if isinstance(raw_chapters, list) else []
                try:
                    duration = float(metadata.get("duration") or (lines[-1].start + 1))
                except (TypeError, ValueError):
                    duration = float(lines[-1].start + 1)
                return Source(
                    video_id=video_id,
                    title=str(metadata.get("title") or video_id),
                    url=str(metadata.get("url") or canonical),
                    channel=str(metadata.get("channel") or ""),
                    duration=duration,
                    language=str(metadata.get("language") or ""),
                    chapters=[chapter for chapter in chapters if isinstance(chapter, dict)],
                    caption_language=str(metadata.get("caption_language") or ""),
                    caption_kind=str(metadata.get("caption_kind") or ""),
                    caption_ext=ext,
                    lines=lines,
                    fetched_at=str(metadata.get("fetched_at") or ""),
                )

    blocked = _read_rate_limit(cache_root)
    if blocked:
        remaining = max(1, int(math.ceil(blocked["blocked_until"] - time.time())))
        raise _rate_limit_error(blocked["scope"], remaining)

    try:
        import yt_dlp  # noqa: F401
    except ImportError as exc:
        raise IngestError("yt-dlp is missing. Install with: pip install -r requirements.txt") from exc

    options = _ytdlp_options()
    mode = _transcription_mode()
    try:
        try:
            info = _extract_metadata(canonical, options)
        except _RateLimited as exc:
            _write_rate_limit(cache_root, "metadata", RATE_LIMIT_COOLDOWN_SECONDS)
            raise _rate_limit_error("metadata", RATE_LIMIT_COOLDOWN_SECONDS) from exc
        _clear_rate_limit(cache_root)

        video_path: Path | None = None
        if need_video:
            try:
                video_path = ensure_video(canonical, folder, progress)
            except IngestError:
                video_path = None

        caption = choose_caption(info)
        skip_caption = mode == "auto" and _caption_skip_active(cache_root)
        result: dict[str, Any] | None = None

        if mode == "audio" or skip_caption:
            if mode == "audio":
                notify(progress, "transcribe", "Transcribing audio locally with Whisper (audio mode)…")
            else:
                notify(progress, "transcribe", "YouTube rate-limited captions recently; using local Whisper…")
            result = _transcribe_audio(canonical, info, options, cache_root, folder, progress, video_path=video_path)
        elif caption is None:
            if mode == "subtitles":
                raise IngestError(
                    "The video has no manual or automatic captions available; "
                    "change the transcription mode to auto or audio in Settings → YouTube."
                )
            notify(progress, "transcribe", "No captions available; transcribing audio with local Whisper…")
            result = _transcribe_audio(canonical, info, options, cache_root, folder, progress, video_path=video_path)
        else:
            notify(progress, "fetch", "Downloading video captions…")
            try:
                result = _subtitle_result(caption, _download_caption(caption, options))
                _clear_caption_skip(cache_root)
            except _RateLimited as first:
                if mode == "subtitles":
                    time.sleep(2)
                    try:
                        result = _subtitle_result(caption, _download_caption(caption, options))
                    except _RateLimited as second:
                        _write_rate_limit(cache_root, "subtitles", RATE_LIMIT_COOLDOWN_SECONDS)
                        raise _rate_limit_error("subtitles", RATE_LIMIT_COOLDOWN_SECONDS) from second
                else:
                    _write_caption_skip(cache_root, CAPTION_SKIP_SECONDS)
                    notify(
                        progress,
                        "fetch",
                        "YouTube rate-limited captions (429); audio will be transcribed locally with Whisper…",
                    )
                    result = _transcribe_audio(canonical, info, options, cache_root, folder, progress, video_path=video_path)
            except IngestError:
                if mode == "subtitles":
                    raise
                notify(progress, "fetch", "Could not download captions; using local Whisper…")
                result = _transcribe_audio(canonical, info, options, cache_root, folder, progress, video_path=video_path)

        if result is None:
            raise IngestError("Could not get the video transcript.")
        ext = str(result["ext"])
        raw = str(result["raw"])
        result_lines = result.get("lines")
        lines = result_lines if isinstance(result_lines, list) and result_lines else parse_caption(raw, ext)
        caption_language = str(result.get("caption_language") or "")
        caption_kind = str(result.get("caption_kind") or "")
        _clear_rate_limit(cache_root)
    except YouTubeRateLimitError:
        raise
    except _RateLimited as exc:
        if exc.scope in {"subtitles", "metadata", "audio"}:
            _write_rate_limit(cache_root, exc.scope, RATE_LIMIT_COOLDOWN_SECONDS)
            raise _rate_limit_error(exc.scope, RATE_LIMIT_COOLDOWN_SECONDS) from exc
        raise IngestError(f"YouTube rate-limited requests ({exc.scope}).") from exc
    except IngestError:
        raise
    except Exception as exc:  # yt-dlp raises many different exceptions
        raise IngestError(f"Could not fetch metadata/captions with yt-dlp: {exc}") from exc

    chapters: list[dict[str, Any]] = []
    for chapter in info.get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        try:
            start = float(chapter.get("start_time"))
            end = float(chapter.get("end_time"))
        except (TypeError, ValueError):
            continue
        title = str(chapter.get("title") or "").strip()
        if title and end > start >= 0:
            chapters.append({"start": start, "end": end, "title": title})
    chapters.sort(key=lambda chapter: chapter["start"])

    metadata = {
        "video_id": video_id,
        "title": str(info.get("title") or video_id),
        "url": canonical,
        "channel": str(info.get("channel") or info.get("uploader") or ""),
        "duration": float(info.get("duration") or (lines[-1].start + 1)),
        "language": str(info.get("language") or ""),
        "chapters": chapters,
        "caption_language": caption_language,
        "caption_kind": caption_kind,
        "caption_ext": ext,
        "fetched_at": now_iso(),
    }
    write_text_atomic(folder / f"caption.{ext}", raw)
    write_json_atomic(folder / "metadata.json", metadata)
    return Source(
        video_id=video_id,
        title=metadata["title"],
        url=canonical,
        channel=metadata["channel"],
        duration=metadata["duration"],
        language=metadata["language"],
        chapters=chapters,
        caption_language=caption_language,
        caption_kind=caption_kind,
        caption_ext=ext,
        lines=lines,
        fetched_at=metadata["fetched_at"],
    )

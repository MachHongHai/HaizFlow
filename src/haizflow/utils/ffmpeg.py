import json
import math
import shutil
import subprocess
import tempfile
from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock, local
from time import monotonic

from haizflow.config import BIN_DIR


_PROBE_BATCH = local()
_SOURCE_VALIDATION: OrderedDict[tuple, bool] = OrderedDict()
_SOURCE_VALIDATION_LOCK = Lock()


@contextmanager
def ffmpeg_filtergraph_args(command, directory):
    """Put unusually large overlay graphs in a file, below Windows' command limit."""
    if "-filter_complex" not in command or len(subprocess.list2cmdline(command).encode("utf-16-le")) < 56_000:
        yield command
        return
    index = command.index("-filter_complex")
    path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".filtergraph-",
                                         suffix=".txt", dir=directory, delete=False) as script:
            path = Path(script.name).resolve()
            script.write(command[index + 1])
        yield [*command[:index], "-/filter_complex", str(path), *command[index + 2:]]
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


@contextmanager
def media_probe_batch():
    """Share successful probes only inside one worker's render transaction."""
    previous = getattr(_PROBE_BATCH, "values", None)
    _PROBE_BATCH.values = {} if previous is None else previous
    try:
        yield
    finally:
        _PROBE_BATCH.values = previous


def _probe_key(kind, path, timeout):
    values = getattr(_PROBE_BATCH, "values", None)
    if values is None:
        return None, None
    try:
        candidate = Path(path).resolve()
        info = candidate.stat()
        # Atomic publication renames the very file just validated by render.
        # Keep that successful probe across the rename, not across a content
        # change. Filesystems without file IDs remain strictly path-bound.
        identity = (info.st_dev, info.st_ino) if info.st_ino else str(candidate)
        key = (kind, identity, info.st_size,
               info.st_mtime_ns, info.st_ctime_ns, timeout)
        return values, key
    except OSError:
        return None, None


def _binary(name: str) -> str:
    resolved = shutil.which(name)
    if resolved:
        return resolved
    return str(Path(BIN_DIR) / f"{name}.exe")


@lru_cache(maxsize=1)
def available_video_encoders() -> set[str]:
    try:
        result = subprocess.run(
            [_binary("ffmpeg"), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    encoders = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            encoders.add(parts[1])
    return encoders


_ENCODER_FAILURE_RETRY_SECONDS = 30.0
_ENCODER_PROBE_LOCK = Lock()
_ENCODER_PROBES: dict[str, tuple[bool, float]] = {}


def _clear_encoder_probes() -> None:
    with _ENCODER_PROBE_LOCK:
        _ENCODER_PROBES.clear()


def mark_video_encoder_failed(encoder: str) -> None:
    """Cool down a temporarily busy/broken hardware backend, not the whole app."""
    if encoder in {"h264_nvenc", "h264_qsv", "h264_amf"}:
        with _ENCODER_PROBE_LOCK:
            _ENCODER_PROBES[encoder] = (False, monotonic())


def _encoder_works(encoder: str) -> bool:
    now = monotonic()
    with _ENCODER_PROBE_LOCK:
        cached = _ENCODER_PROBES.get(encoder)
        if cached and (cached[0] or now - cached[1] < _ENCODER_FAILURE_RETRY_SECONDS):
            return cached[0]
    works = _probe_video_encoder(encoder)
    with _ENCODER_PROBE_LOCK:
        _ENCODER_PROBES[encoder] = (works, monotonic())
    return works


# Keep the existing cache-reset hook used by diagnostics and tests.
_encoder_works.cache_clear = _clear_encoder_probes


def _probe_video_encoder(encoder: str) -> bool:
    if encoder not in available_video_encoders():
        return False
    try:
        result = subprocess.run(
            [
                _binary("ffmpeg"), "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
                "-frames:v", "1", "-c:v", encoder, "-f", "null", "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def preferred_video_encoder(quality: int = 23) -> tuple[str, list[str]]:
    """Return a verified hardware encoder, with a universal CPU fallback.

    Video encoding support is independent from the device selected for AI
    inference.  A CPU inference profile can still use Intel Quick Sync, AMD
    AMF, or an NVIDIA encoder, so probe every supported backend directly.
    """
    candidates = ["h264_nvenc", "h264_qsv", "h264_amf"]
    quality_value = str(max(0, min(51, int(quality))))
    for encoder in candidates:
        if not _encoder_works(encoder):
            continue
        if encoder == "h264_nvenc":
            return encoder, ["-preset", "p4", "-cq", quality_value]
        if encoder == "h264_qsv":
            return encoder, ["-preset", "faster", "-global_quality", quality_value]
        return encoder, ["-quality", "speed", "-qp_i", quality_value, "-qp_p", quality_value]
    return "libx264", ["-preset", "veryfast", "-crf", quality_value]


def preferred_export_encoder(quality: int, *, dimensions: tuple[int, int] | None = None,
                             duration: float = 0) -> tuple[str, list[str]]:
    """Avoid hardware setup overhead for small, short finishing/cut passes.

    Full HD, vertical HD and long segments retain hardware acceleration. This
    does not change the main renderer or the device selected for AI models.
    """
    if dimensions and 0 < duration <= 30 and dimensions[0] * dimensions[1] <= 1280 * 720:
        return "libx264", ["-preset", "veryfast", "-crf", str(max(0, min(51, int(quality))))]
    return preferred_video_encoder(quality)


def is_ffmpeg_available() -> bool:
    """Checks if both ffmpeg and ffprobe are available in the PATH."""
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None

def get_ffmpeg_version(*, timeout_seconds: float = 15.0) -> str:
    """Retrieves the first line of ffmpeg's version details."""
    try:
        result = subprocess.run(
            [_binary("ffmpeg"), "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, float(timeout_seconds)),
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.stdout:
            return result.stdout.splitlines()[0]
        return "Unknown version"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Unknown (Error: {exc})"


def get_video_duration(video_path: str, *, timeout_seconds: float = 15.0) -> float:
    """Calculates the duration of a video file using ffprobe."""
    observations, key = _probe_key("duration", video_path, timeout_seconds)
    if observations is not None and key in observations:
        return observations[key]
    try:
        cmd = [
            _binary("ffprobe"), "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, float(timeout_seconds)),
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        duration = float(result.stdout.strip())
        if observations is not None and duration > 0:
            observations[key] = duration
        return duration
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return 0.0


def inspect_preview_media(media_path: str, *, timeout_seconds: float = 15.0) -> tuple[float, set[str]]:
    """Validate a generated proxy's duration and streams in one bounded probe."""
    result = subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-show_entries", "format=duration:stream=codec_type",
         "-of", "json", media_path], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=max(1.0, float(timeout_seconds)), check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    payload = json.loads(result.stdout)
    duration = float(payload.get("format", {}).get("duration", 0))
    streams = {str(stream.get("codec_type", "")) for stream in payload.get("streams", [])}
    if not math.isfinite(duration) or duration <= 0:
        return 0.0, streams
    if duration > 0:
        observations, key = _probe_key("duration", media_path, timeout_seconds)
        if observations is not None:
            observations[key] = duration
    return duration, streams


def prime_video_probe(media_path: str, *, timeout_seconds: float = 15.0) -> None:
    """Fill the existing per-render probe cache with one ffprobe invocation."""
    observations, key = _probe_key("dimensions", media_path, timeout_seconds)
    if observations is None or (key is not None and key in observations
                                and ("duration", *key[1:]) in observations
                                and ("streams", *key[1:]) in observations):
        return
    try:
        raw = subprocess.run(
            [_binary("ffprobe"), "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height", "-of", "json", media_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=max(1.0, float(timeout_seconds)), check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        payload = json.loads(raw.stdout)
        streams = payload.get("streams", [])
        video = next((row for row in streams if row.get("codec_type") == "video"), {})
        dimensions = int(video.get("width", 0)), int(video.get("height", 0))
        duration = float(payload.get("format", {}).get("duration", 0))
        types = {str(row.get("codec_type", "")) for row in streams if row.get("codec_type")}
    except (OSError, subprocess.SubprocessError, AttributeError, TypeError, ValueError):
        return  # The normal consumer reports its existing diagnostic.
    if key is None or key != _probe_key("dimensions", media_path, timeout_seconds)[1]:
        return
    if min(dimensions) > 0:
        observations[key] = dimensions
    if math.isfinite(duration) and duration > 0:
        observations[("duration", *key[1:])] = duration
    if types:
        observations[("streams", *key[1:])] = frozenset(types)


def get_video_dimensions(video_path: str, *, timeout_seconds: float = 15.0) -> tuple[int, int]:
    """Return the first video stream dimensions for subtitle positioning and crop math."""
    observations, key = _probe_key("dimensions", video_path, timeout_seconds)
    if observations is not None and key in observations:
        return observations[key]
    try:
        result = subprocess.run(
            [
                _binary("ffprobe"), "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=p=0", video_path,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=max(1.0, float(timeout_seconds)),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        # MPEG-TS may list the same stream once in its program and once in
        # the global stream table; MPEG side data can add a trailing comma.
        width, height = result.stdout.strip().splitlines()[0].split(",")[:2]
        dimensions = int(width), int(height)
        if observations is not None and min(dimensions) > 0:
            observations[key] = dimensions
        return dimensions
    except Exception as exc:
        raise RuntimeError(f"Cannot read video dimensions: {exc}") from exc


def get_media_stream_types(media_path: str, *, timeout_seconds: float = 15.0) -> set[str]:
    """Return codec stream types from a bounded ffprobe call."""
    observations, key = _probe_key("streams", media_path, timeout_seconds)
    if observations is not None and key in observations:
        return set(observations[key])
    try:
        result = subprocess.run(
            [
                _binary("ffprobe"),
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "json",
                media_path,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, float(timeout_seconds)),
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        payload = json.loads(result.stdout)
        return {
            str(stream.get("codec_type") or "")
            for stream in payload.get("streams", [])
            if isinstance(stream, dict) and stream.get("codec_type")
        }
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, TypeError, ValueError):
        return set()


def validate_video_integrity(video_path: str, *, timeout_seconds: float = 900.0, reuse_source: bool = False) -> None:
    """Scan every input packet so truncated videos cannot produce frozen-tail exports.

    Container metadata can advertise the original duration even when a file was
    interrupted halfway through. FFprobe alone therefore accepted work5 as a
    152-second video although its final valid video packet ended at 57 seconds.
    Stream-copying to the null muxer is fast, does not re-encode, and still makes
    FFmpeg validate the complete packet stream.
    """
    path = str(Path(video_path).resolve())
    if not Path(path).is_file() or Path(path).stat().st_size <= 0:
        raise RuntimeError(f"The source video is missing or empty: {path}")
    if reuse_source:
        from haizflow.utils.file_observation import change_identity

        identity = change_identity(path)
        cache_key = (path, identity, _binary("ffmpeg")) if identity is not None else None
        if cache_key is not None:
            with _SOURCE_VALIDATION_LOCK:
                if cache_key in _SOURCE_VALIDATION:
                    _SOURCE_VALIDATION.move_to_end(cache_key)
                    return
    try:
        result = subprocess.run(
            [
                _binary("ffmpeg"),
                "-hide_banner",
                "-v",
                "error",
                "-xerror",
                "-i",
                path,
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c",
                "copy",
                "-f",
                "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(30.0, float(timeout_seconds)),
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "The source video integrity scan timed out. Try copying or downloading the source again."
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"FFmpeg could not validate the source video: {exc}") from exc
    if result.returncode != 0:
        detail = " ".join((result.stderr or "").split())[-900:]
        raise RuntimeError(
            "The source video is incomplete or corrupted. Import or download it again before processing."
            + (f" FFmpeg: {detail}" if detail else "")
        )
    if reuse_source and cache_key is not None:
        if change_identity(path) != identity:
            raise RuntimeError("The source video changed during validation. Try processing it again.")
        with _SOURCE_VALIDATION_LOCK:
            _SOURCE_VALIDATION[cache_key] = True
            _SOURCE_VALIDATION.move_to_end(cache_key)
            while len(_SOURCE_VALIDATION) > 64:
                _SOURCE_VALIDATION.popitem(last=False)

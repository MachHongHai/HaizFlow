"""Install checksum-pinned model payloads into HaizFlow's portable runtime.

This module is the only production code allowed to download inference models.
Pipeline loaders deliberately remain local-only so a long network transfer can
never begin unexpectedly after the user starts processing a video.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import certifi

from haizflow.core.model_integrity import (
    ALIGNMENT_MODEL_BASE_URL,
    ALIGNMENT_MODELS,
    DEMUCS_MODEL_FILE,
    DEMUCS_MODEL_SHA256,
    DEMUCS_MODEL_SIZE,
    DEMUCS_MODEL_URL,
    HYMT2_CPU_FILE,
    HYMT2_CPU_REPO,
    HYMT2_CPU_REVISION,
    HYMT2_CPU_SHA256,
    HYMT2_GPU_FILES,
    HYMT2_GPU_REPO,
    HYMT2_GPU_REVISION,
    OMNIVOICE_FILES,
    OMNIVOICE_HTTP_RUNTIME_ASSETS,
    OMNIVOICE_HUB_FILE,
    OMNIVOICE_HUB_SHA256,
    OMNIVOICE_HUB_SIZE,
    OMNIVOICE_HUB_URL,
    OMNIVOICE_REPO,
    OMNIVOICE_REVISION,
    OMNIVOICE_SDK_FILE,
    OMNIVOICE_SDK_SHA256,
    OMNIVOICE_SDK_SIZE,
    OMNIVOICE_SDK_URL,
    OMNIVOICE_TRANSFORMERS_FILE,
    OMNIVOICE_TRANSFORMERS_SHA256,
    OMNIVOICE_TRANSFORMERS_SIZE,
    OMNIVOICE_TRANSFORMERS_URL,
    SUBTITLE_OCR_BASE_URL,
    SUBTITLE_OCR_FILES,
    WHISPER_FILES,
    WHISPER_REPO,
    WHISPER_REVISION,
    WHISPER_TURBO_FILES,
    WHISPER_TURBO_REPO,
    WHISPER_TURBO_REVISION,
    WHISPERX_VAD_FILE,
    WHISPERX_VAD_SHA256,
    WHISPERX_VAD_SIZE,
    WHISPERX_VAD_URL,
    verify_alignment_models,
    verify_cpu_model,
    verify_demucs_model,
    verify_gpu_model,
    verify_omnivoice_model,
    verify_omnivoice_sdk,
    verify_subtitle_ocr_models,
    verify_whisper_model,
    verify_whisper_turbo_model,
    verify_whisperx_vad_model,
)

DOWNLOAD_HEADROOM_BYTES = 1024**3
DOWNLOAD_CHUNK_BYTES = 256 * 1024
DOWNLOAD_RETRIES = 3
DOWNLOAD_TIMEOUT_SECONDS = 10
USER_AGENT = "HaizFlow resource manager/1"

# PyTorch redirects its Torchaudio model downloads to this CDN. Only allow
# the alignment files already pinned in the manifest, not the whole host.
_ALIGNMENT_DOWNLOAD_PATHS = frozenset(
    urllib.parse.urlparse(ALIGNMENT_MODEL_BASE_URL + filename).path
    for _bundle, filename, _size, _digest in ALIGNMENT_MODELS.values()
)


class ModelBootstrapError(RuntimeError):
    """The required local model set could not be installed safely."""


class ModelBootstrapCancelled(ModelBootstrapError):
    """The user or application shutdown cancelled model installation."""


@dataclass(frozen=True)
class ModelAsset:
    component: str
    label: str
    url: str
    relative_path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class ModelProgress:
    state: str
    component: str
    detail: str
    completed_bytes: int
    total_bytes: int
    phase: str = ""


ProgressCallback = Callable[[ModelProgress], None]


def _hub_url(repo: str, revision: str, filename: str) -> str:
    quoted_filename = urllib.parse.quote(filename, safe="/")
    return f"https://huggingface.co/{repo}/resolve/{revision}/{quoted_filename}?download=true"


def required_assets(device: str) -> tuple[ModelAsset, ...]:
    """Return the first-run payload for the selected processing backend.

    Common speech, separation, and subtitle-alignment models are always
    installed. Only the active HY-MT2 backend is downloaded; switching device
    later invokes this same bootstrap and adds the other backend on demand.
    """
    normalized_device = "gpu" if device == "gpu" else "cpu"
    assets: list[ModelAsset] = [
        ModelAsset(
            "whisper",
            "Whisper speech recognition",
            _hub_url(WHISPER_REPO, WHISPER_REVISION, filename),
            f"whisper/small/{filename}",
            size,
            digest,
        )
        for filename, (size, digest) in WHISPER_FILES.items()
    ]
    assets.append(
        ModelAsset(
            "whisperx-vad",
            "WhisperX voice activity detection",
            WHISPERX_VAD_URL,
            f"whisperx-vad/{WHISPERX_VAD_FILE}",
            WHISPERX_VAD_SIZE,
            WHISPERX_VAD_SHA256,
        )
    )
    if normalized_device == "gpu":
        assets.extend(
            ModelAsset(
                "whisper-turbo",
                "Whisper large-v3-turbo speech recognition",
                _hub_url(WHISPER_TURBO_REPO, WHISPER_TURBO_REVISION, filename),
                f"whisper/large-v3-turbo/{filename}",
                size,
                digest,
            )
            for filename, (size, digest) in WHISPER_TURBO_FILES.items()
        )
        assets.extend(
            ModelAsset(
                "hymt2-gpu",
                "HY-MT2 GPU translation",
                _hub_url(HYMT2_GPU_REPO, HYMT2_GPU_REVISION, filename),
                f"hymt2-transformers/{filename}",
                size,
                digest,
            )
            for filename, (size, digest) in HYMT2_GPU_FILES.items()
        )
    else:
        assets.append(
            ModelAsset(
                "hymt2-cpu",
                "HY-MT2 CPU translation",
                _hub_url(HYMT2_CPU_REPO, HYMT2_CPU_REVISION, HYMT2_CPU_FILE),
                f"hymt2-gguf/{HYMT2_CPU_FILE}",
                1_133_080_448,
                HYMT2_CPU_SHA256,
            )
        )
    assets.append(
        ModelAsset(
            "demucs",
            "Demucs audio separation",
            DEMUCS_MODEL_URL,
            f"demucs/{DEMUCS_MODEL_FILE}",
            DEMUCS_MODEL_SIZE,
            DEMUCS_MODEL_SHA256,
        )
    )
    assets.extend(
        ModelAsset(
            "alignment",
            "Subtitle alignment",
            ALIGNMENT_MODEL_BASE_URL + filename,
            f"alignment/{filename}",
            size,
            digest,
        )
        for _language, (_bundle, filename, size, digest) in ALIGNMENT_MODELS.items()
    )
    ocr_paths = {
        "subtitle-det.onnx": "det/ch_PP-OCRv5_det_mobile.onnx",
        "subtitle-rec.onnx": "rec/ch_PP-OCRv5_rec_mobile.onnx",
        "subtitle-cls.onnx": "cls/ch_PP-LCNet_x0_25_textline_ori_cls_mobile.onnx",
    }
    assets.extend(
        ModelAsset(
            "subtitle-ocr",
            "Original subtitle detection",
            SUBTITLE_OCR_BASE_URL + ocr_paths[filename],
            f"subtitle-ocr/{filename}",
            size,
            digest,
        )
        for filename, (size, digest) in SUBTITLE_OCR_FILES.items()
    )
    assets.extend(
        ModelAsset(
            "omnivoice",
            "OmniVoice multilingual local speech",
            _hub_url(OMNIVOICE_REPO, OMNIVOICE_REVISION, filename),
            f"omnivoice/{filename}",
            size,
            digest,
        )
        for filename, (size, digest) in OMNIVOICE_FILES.items()
    )
    assets.append(
        ModelAsset(
            "omnivoice-sdk",
            "OmniVoice local inference runtime",
            OMNIVOICE_SDK_URL,
            f"omnivoice/sdk/{OMNIVOICE_SDK_FILE}",
            OMNIVOICE_SDK_SIZE,
            OMNIVOICE_SDK_SHA256,
        )
    )
    assets.extend(
        (
            ModelAsset(
                "omnivoice-runtime",
                "OmniVoice isolated Transformers runtime",
                OMNIVOICE_TRANSFORMERS_URL,
                f"omnivoice/sdk/{OMNIVOICE_TRANSFORMERS_FILE}",
                OMNIVOICE_TRANSFORMERS_SIZE,
                OMNIVOICE_TRANSFORMERS_SHA256,
            ),
            ModelAsset(
                "omnivoice-runtime",
                "OmniVoice isolated model hub runtime",
                OMNIVOICE_HUB_URL,
                f"omnivoice/sdk/{OMNIVOICE_HUB_FILE}",
                OMNIVOICE_HUB_SIZE,
                OMNIVOICE_HUB_SHA256,
            ),
        )
    )
    assets.extend(
        ModelAsset(
            "omnivoice-runtime",
            "OmniVoice isolated HTTP runtime",
            url,
            f"omnivoice/sdk/{filename}",
            size,
            digest,
        )
        for filename, (url, size, digest) in OMNIVOICE_HTTP_RUNTIME_ASSETS.items()
    )
    return tuple(assets)


def vieneu_assets() -> tuple[ModelAsset, ...]:
    from haizflow.core.vieneu_assets import MANIFEST

    return tuple(ModelAsset("vieneu", "VieNeu CPU / GPU", item["url"],
                            "vieneu/" + item["path"], item["size"], item["sha256"])
                 for item in MANIFEST["assets"])


def required_download_bytes(device: str) -> int:
    return sum(asset.size for asset in required_assets(device))


def _sha256(path: Path, *, cancel_event=None, progress=lambda _done, _total: None) -> str:
    digest = hashlib.sha256()
    completed = 0
    total = path.stat().st_size
    with path.open("rb") as stream:
        while True:
            _check_cancelled(cancel_event)
            chunk = stream.read(4 * 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            completed += len(chunk)
            progress(completed, total)
    return digest.hexdigest()


def _asset_is_valid(path: Path, asset: ModelAsset, *, cancel_event=None, progress=lambda _done, _total: None) -> bool:
    try:
        return path.is_file() and path.stat().st_size == asset.size and _sha256(
            path, cancel_event=cancel_event, progress=progress) == asset.sha256
    except OSError:
        return False


def _prepare_partial(destination: Path, asset: ModelAsset, *, cancel_event=None) -> int:
    """Return a safe resumable offset, promoting a complete verified part."""
    partial = destination.with_name(destination.name + ".part")
    try:
        partial_size = partial.stat().st_size
    except FileNotFoundError:
        return 0
    except OSError:
        partial.unlink(missing_ok=True)
        return 0

    if partial_size > asset.size:
        partial.unlink(missing_ok=True)
        return 0
    if partial_size == asset.size:
        if _sha256(partial, cancel_event=cancel_event) == asset.sha256:
            os.replace(partial, destination)
            return asset.size
        partial.unlink(missing_ok=True)
        return 0
    return partial_size


def _approved_download_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme.lower() == "https" and (
        host == "huggingface.co"
        or host.endswith(".huggingface.co")
        or host.endswith(".hf.co")
        or host == "raw.githubusercontent.com"
        or host == "download.pytorch.org"
        or (parsed.netloc.lower() in {"download-r2.pytorch.org", "download-r2.pytorch.org:443"}
            and parsed.path in _ALIGNMENT_DOWNLOAD_PATHS)
        or host == "dl.fbaipublicfiles.com"
        or host == "modelscope.cn"
        or host.endswith(".modelscope.cn")
        or host == "files.pythonhosted.org"
        or host == "github.com"
        or host == "objects.githubusercontent.com"
        or host.endswith(".githubusercontent.com")
        or (host == "storage.googleapis.com"
            and parsed.path.startswith("/chromium-browser-snapshots/Win_x64/"))
    )


def _check_cancelled(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ModelBootstrapCancelled("Model download was cancelled.")


def _open_download(asset: ModelAsset, offset: int):
    headers = {"User-Agent": USER_AGENT}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(asset.url, headers=headers)
    response = urllib.request.urlopen(  # nosec B310 - URL and redirect are validated below.
        request,
        timeout=DOWNLOAD_TIMEOUT_SECONDS,
        context=_download_tls_context(),
    )
    if not _approved_download_url(response.geturl()):
        response.close()
        raise ModelBootstrapError("Model download redirected to an unapproved host.")
    return response


def _download_tls_context():
    # Keep the OS trust store (including approved corporate roots), and add
    # the packaged public CA bundle. Never replace verification with a retry
    # that accepts untrusted certificates.
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


def _download_asset(
    root: Path,
    asset: ModelAsset,
    *,
    base_completed: int,
    total_bytes: int,
    progress: ProgressCallback,
    cancel_event,
    checked_missing: bool = False,
) -> None:
    destination = root / Path(asset.relative_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not checked_missing and _asset_is_valid(destination, asset, cancel_event=cancel_event):
        progress(
            ModelProgress(
                "downloading",
                asset.label,
                f"Đã có tệp · {asset.label}",
                base_completed + asset.size,
                total_bytes,
            )
        )
        return
    if destination.exists():
        destination.unlink(missing_ok=True)

    partial = destination.with_name(destination.name + ".part")
    if _prepare_partial(destination, asset, cancel_event=cancel_event) == asset.size:
        progress(
            ModelProgress(
                "downloading",
                asset.label,
                f"Đã có tệp · {asset.label}",
                base_completed + asset.size,
                total_bytes,
            )
        )
        return

    last_error: Exception | None = None
    for attempt in range(1, DOWNLOAD_RETRIES + 1):
        _check_cancelled(cancel_event)
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            with _open_download(asset, offset) as response:
                status = getattr(response, "status", response.getcode())
                resume = offset > 0 and status == 206
                if offset and not resume:
                    offset = 0
                mode = "ab" if resume else "wb"
                advertised = response.headers.get("Content-Length")
                expected_response_size = asset.size - offset
                if advertised is not None and int(advertised) != expected_response_size:
                    raise ModelBootstrapError(f"{asset.label} returned an unexpected download size.")
                written = offset
                digest = hashlib.sha256()
                if offset:
                    # Hash the preserved prefix once, then hash incoming bytes
                    # while writing. A fresh download never needs a second
                    # multi-gigabyte disk read just to verify its checksum.
                    with partial.open("rb") as prefix:
                        while block := prefix.read(4 * 1024 * 1024):
                            _check_cancelled(cancel_event)
                            digest.update(block)
                            progress(ModelProgress("verifying", asset.label, "", base_completed + offset, total_bytes))
                read_chunk = getattr(response, "read1", response.read)
                with partial.open(mode) as output:
                    while True:
                        _check_cancelled(cancel_event)
                        chunk = read_chunk(DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > asset.size:
                            raise ModelBootstrapError(f"{asset.label} exceeded its pinned size.")
                        output.write(chunk)
                        digest.update(chunk)
                        progress(
                            ModelProgress(
                                "downloading",
                                asset.label,
                                f"Đang tải · {asset.label}",
                                base_completed + written,
                                total_bytes,
                            )
                        )
                    output.flush()
                    os.fsync(output.fileno())
            if partial.stat().st_size != asset.size:
                raise ModelBootstrapError(f"{asset.label} download ended before the expected size.")
            progress(
                ModelProgress(
                    "verifying",
                    asset.label,
                    f"Đang kiểm tra tệp · {asset.label}",
                    base_completed + asset.size,
                    total_bytes,
                )
            )
            _check_cancelled(cancel_event)
            if digest.hexdigest() != asset.sha256:
                partial.unlink(missing_ok=True)
                raise ModelBootstrapError(f"{asset.label} failed SHA-256 verification.")
            os.replace(partial, destination)
            return
        except ModelBootstrapCancelled:
            # Pausing is intentionally resumable. The final destination is
            # still untouched until the complete payload passes SHA-256.
            raise
        except (OSError, ValueError, urllib.error.URLError, ModelBootstrapError) as exc:
            last_error = exc
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise ModelBootstrapError(
                    f"Không thể xác minh kết nối an toàn để tải {asset.label}. "
                    "Hãy kiểm tra ngày giờ Windows, cập nhật chứng chỉ hệ thống "
                    "hoặc nhờ quản trị mạng kiểm tra chứng chỉ của proxy/phần mềm bảo mật."
                ) from exc
            if attempt == DOWNLOAD_RETRIES:
                break
            _check_cancelled(cancel_event)
            delay = min(2**attempt, 5)
            if cancel_event is None:
                time.sleep(delay)
            else:
                cancel_event.wait(delay)
                _check_cancelled(cancel_event)
    raise ModelBootstrapError(
        f"Could not download {asset.label} after {DOWNLOAD_RETRIES} attempts: {last_error}"
    ) from last_error


def _verify_installed_components(root: Path, device: str) -> None:
    verify_whisper_model(root / "whisper" / "small")
    if device == "gpu":
        verify_whisper_turbo_model(root / "whisper" / "large-v3-turbo")
    verify_whisperx_vad_model(root / "whisperx-vad")
    if device == "gpu":
        verify_gpu_model(root / "hymt2-transformers")
    else:
        verify_cpu_model(root / "hymt2-gguf" / HYMT2_CPU_FILE)
    verify_demucs_model(root / "demucs")
    verify_alignment_models(root / "alignment")
    verify_subtitle_ocr_models(root / "subtitle-ocr")
    verify_omnivoice_model(root / "omnivoice")
    verify_omnivoice_sdk(root / "omnivoice")


def models_ready(root: Path, device: str) -> bool:
    try:
        _verify_installed_components(root.expanduser().resolve(), "gpu" if device == "gpu" else "cpu")
        return True
    except (OSError, RuntimeError):
        return False


def install_model_assets(
    root: Path,
    assets: Iterable[ModelAsset],
    *,
    progress: ProgressCallback,
    cancel_event=None,
    verify_complete: Callable[[Path], object] | None = None,
) -> Path:
    """Install one resource pack without pulling unrelated model families.

    Downloads remain resumable and are only promoted after their pinned hash
    matches. ``verify_complete`` lets each independent pack publish its own
    integrity marker after all files are present.
    """
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    unique_assets: dict[str, ModelAsset] = {}
    for asset in assets:
        previous = unique_assets.get(asset.relative_path)
        if previous is not None and (previous.size, previous.sha256) != (asset.size, asset.sha256):
            raise ModelBootstrapError(f"Conflicting resource manifest entry: {asset.relative_path}")
        unique_assets[asset.relative_path] = asset
    assets = tuple(unique_assets.values())
    total_bytes = sum(asset.size for asset in assets)
    progress(ModelProgress("checking", "", "Đang kiểm tra các tệp đã cài", 0, total_bytes))

    valid: set[str] = set()
    completed = 0
    for position, asset in enumerate(assets, 1):
        _check_cancelled(cancel_event)
        if _asset_is_valid(root / Path(asset.relative_path), asset, cancel_event=cancel_event,
                progress=lambda done, total, position=position: progress(ModelProgress(
                    "checking", asset.label, f"Kiểm tra {position}/{len(assets)}", done, total))):
            valid.add(asset.relative_path)
            completed += asset.size
        progress(
            ModelProgress(
                "checking",
                asset.label,
                f"Kiểm tra {position}/{len(assets)} · {asset.label}",
                completed,
                total_bytes,
            )
        )

    missing_bytes = 0
    for asset in assets:
        if asset.relative_path in valid:
            continue
        destination = root / Path(asset.relative_path)
        resumable_bytes = _prepare_partial(destination, asset, cancel_event=cancel_event)
        if resumable_bytes == asset.size:
            valid.add(asset.relative_path)
            completed += asset.size
            continue
        missing_bytes += asset.size - resumable_bytes
    required_free = missing_bytes + DOWNLOAD_HEADROOM_BYTES
    if missing_bytes and shutil.disk_usage(root).free < required_free:
        required_gib = required_free / 1024**3
        available_gib = shutil.disk_usage(root).free / 1024**3
        raise ModelBootstrapError(
            f"Not enough free space. Required {required_gib:.1f} GiB; "
            f"available {available_gib:.1f} GiB in {root}."
        )

    for position, asset in enumerate(assets, 1):
        _check_cancelled(cancel_event)
        if asset.relative_path in valid:
            continue
        _download_asset(
            root,
            asset,
            base_completed=completed,
            total_bytes=total_bytes,
            progress=lambda event, position=position: progress(ModelProgress(
                event.state, event.component, f"Tệp {position}/{len(assets)} · {event.detail}",
                event.completed_bytes, event.total_bytes,
                "transfer",
            )),
            cancel_event=cancel_event,
            checked_missing=True,
        )
        completed += asset.size

    _check_cancelled(cancel_event)
    progress(ModelProgress("verifying", "", "Đang xác minh toàn bộ gói", total_bytes, total_bytes, "finalizing"))
    if verify_complete is not None:
        verify_complete(root)
    progress(ModelProgress("ready", "", "Gói đã sẵn sàng", total_bytes, total_bytes))
    return root


def install_required_models(
    root: Path,
    device: str,
    *,
    progress: ProgressCallback,
    cancel_event=None,
) -> Path:
    """Install and verify the selected legacy-compatible model set."""
    normalized_device = "gpu" if device == "gpu" else "cpu"
    assets = required_assets(normalized_device)
    return install_model_assets(
        root,
        assets,
        progress=progress,
        cancel_event=cancel_event,
        verify_complete=lambda resolved_root: _verify_installed_components(resolved_root, normalized_device),
    )


def model_payload_paths(root: Path, device: str) -> Iterable[Path]:
    """Expose the pinned expected paths for diagnostics and tests."""
    return tuple(root / Path(asset.relative_path) for asset in required_assets(device))

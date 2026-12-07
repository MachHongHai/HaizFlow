"""File formats shared by local source import, replacement, Batch and MCP."""

import os
import subprocess
import tempfile
from pathlib import Path
from time import monotonic


SOURCE_VIDEO_EXTENSIONS = frozenset({
    ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mpeg", ".mpg", ".ts", ".mts", ".m2ts", ".wmv",
})
SOURCE_AUDIO_EXTENSIONS = frozenset({
    ".m4a", ".mp3", ".wav", ".flac", ".aac", ".ogg", ".opus", ".wma",
})
SOURCE_MEDIA_EXTENSIONS = SOURCE_VIDEO_EXTENSIONS | SOURCE_AUDIO_EXTENSIONS
SOURCE_MEDIA_FILTER = ";;".join((
    "Supported media (" + " ".join(f"*{suffix}" for suffix in sorted(SOURCE_MEDIA_EXTENSIONS)) + ")",
    "Video files (" + " ".join(f"*{suffix}" for suffix in sorted(SOURCE_VIDEO_EXTENSIONS)) + ")",
    "Audio files (" + " ".join(f"*{suffix}" for suffix in sorted(SOURCE_AUDIO_EXTENSIONS)) + ")",
    "All files (*.*)",
))
UNSUPPORTED_SOURCE = "Choose a supported video or audio file."


def is_audio_source(path) -> bool:
    return Path(path).suffix.lower() in SOURCE_AUDIO_EXTENSIONS


def make_audio_source_video(source_path: str, destination: str, *, cancel_event=None) -> None:
    """Wrap local audio in a seekable MP4; never edit the user's input file."""
    from haizflow.utils.ffmpeg import _binary, get_video_duration

    def check_cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Source import was cancelled.")

    deadline = monotonic() + 900

    def run(*args):
        check_cancelled()
        command = [_binary("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y", *args]
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            try:
                while True:
                    check_cancelled()
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise RuntimeError("Audio import timed out. Try a shorter file.")
                    try:
                        _, error = process.communicate(timeout=min(remaining, .25 if cancel_event else remaining))
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            if process.returncode != 0:
                detail = error.decode("utf-8", errors="replace").strip()[-700:]
                raise RuntimeError("The audio file could not be decoded or converted.") from RuntimeError(detail)

    check_cancelled()
    target = Path(destination)
    # Write only under the owned destination. A failed decode never publishes
    # a partial source. Decode the audio first: raw AAC and some containers
    # report approximate durations, and -shortest can leave extra video frames
    # after an infinite lavfi input. The finished AAC track has a precise end.
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".audio-import-") as work:
        audio = str(Path(work) / "track.m4a")
        staged = Path(work) / "source.mp4"
        run("-protocol_whitelist", "file", "-i", os.path.abspath(source_path), "-map", "0:a:0", "-map_metadata", "-1",
            "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
            "-abort_on", "empty_output_stream", audio)
        check_cancelled()
        duration = get_video_duration(audio)
        if not 0 < duration < float("inf"):
            raise RuntimeError("The audio file has no playable duration.")
        run("-f", "lavfi", "-i", f"color=c=black:s=1280x720:r=15:d={duration:.6f}", "-i", audio,
            "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1",
            "-c:v", "libx264", "-preset", "ultrafast", "-threads:v", "2", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-abort_on", "empty_output_stream", "-movflags", "+faststart", str(staged))
        check_cancelled()
        os.replace(staged, target)

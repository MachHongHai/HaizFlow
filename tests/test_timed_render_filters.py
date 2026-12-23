"""Compare skipped blur work against the unoptimized filter frames."""

import re
import shutil
import subprocess

import pytest

from haizflow.pipeline.render import _ordered_subtitle_removal_prefix
from haizflow.utils.ffmpeg import _binary

_WORK_CONDITION = re.compile(r"(gblur=sigma=[^:]+:steps=4|blend=all_expr='[^']+')(?::enable='[^']+')")


@pytest.mark.parametrize("kind", ["blur", "live", "moving", "moving-patch"])
@pytest.mark.parametrize("offset", [0.0, 0.43])
def test_timed_mask_bypass_preserves_frames_and_timestamps(kind, offset):
    ffmpeg = _binary("ffmpeg")
    if not shutil.which(ffmpeg):
        pytest.skip("FFmpeg is required for the timed-mask render comparison")
    moving_patch = kind == "moving-patch"
    mask = {
        "region": {
            "x_percent": 13, "y_percent": 49, "width_percent": 64,
            "height_percent": 41 if moving_patch else 19,
        },
        "start_ms": 318, "duration_ms": 977,
        "mode": "patch" if moving_patch else "blur",
        "live_blur": kind == "live", "blur_strength": 137,
    }
    if kind in ("moving", "moving-patch"):
        mask["motion_points"] = [
            {"time_ms": 0, "x_percent": 8, "y_percent": 10},
            {"time_ms": 512, "x_percent": 34, "y_percent": 38},
            {"time_ms": 943, "x_percent": 19, "y_percent": 52},
        ]
    graph = _ordered_subtitle_removal_prefix(
        {"treatment_layers": [mask]}, 192, 120, "blur", offset, static_mask=True,
    )
    old_graph, changed = _WORK_CONDITION.subn(r"\1", graph)
    assert changed == (1 if moving_patch else 2)
    assert "overlay=" in old_graph and ":enable=" in old_graph

    def frames(filters):
        return subprocess.run([
            ffmpeg, "-nostdin", "-v", "error", "-filter_complex_threads", "2",
            "-f", "lavfi", "-i", "testsrc2=size=192x120:rate=30000/1001:duration=2",
            "-filter_complex", filters, "-map", "[source_without_original]",
            "-threads", "1", "-fps_mode", "passthrough", "-f", "framehash", "-",
        ], check=True, capture_output=True, timeout=20).stdout

    old = frames(old_graph)
    assert sum(row.startswith(b"0,") for row in old.splitlines()) == 60
    assert frames(graph) == old

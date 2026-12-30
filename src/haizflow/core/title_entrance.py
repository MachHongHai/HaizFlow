"""Timeline-relative visual layer effects shared by preview and export."""

from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import BaseModel, Field

EntranceEffect = Literal[
    "none", "fade", "rise", "drift", "fall", "drift_right", "diagonal", "diagonal_right",
    "sweep_left", "sweep_right", "sweep_up", "sweep_down", "zoom_in", "zoom_out", "pop",
    "tilt_left", "tilt_right", "cinematic",
]
DEFAULT_MS = 600
MIN_MS = 150
MAX_MS = 1500
TITLE_TRACK_PREFIX = "manual-title-"


@dataclass(frozen=True)
class Motion:
    # Position is relative to the output canvas, scale is relative to the
    # authored layer transform, and angle is in degrees.
    dx: float = 0
    dy: float = 0
    zoom: float = 0
    overshoot: float = 0
    angle: float = 0


EFFECTS: dict[EntranceEffect, Motion] = {
    "none": Motion(), "fade": Motion(), "rise": Motion(dy=2.4), "drift": Motion(dx=-2.4),
    "fall": Motion(dy=-2.4), "drift_right": Motion(dx=2.4), "diagonal": Motion(-2.1, 2.1),
    "diagonal_right": Motion(2.1, 2.1),
    "sweep_left": Motion(dx=-18), "sweep_right": Motion(dx=18),
    "sweep_up": Motion(dy=14), "sweep_down": Motion(dy=-14),
    "zoom_in": Motion(zoom=-0.36), "zoom_out": Motion(zoom=0.48),
    "pop": Motion(zoom=-0.30, overshoot=0.10),
    "tilt_left": Motion(dx=-3, angle=-28), "tilt_right": Motion(dx=3, angle=28),
    "cinematic": Motion(dy=5, zoom=-0.17),
}


def draft_motion_catalog():
    return {name: asdict(motion) for name, motion in EFFECTS.items()}


class LayerEffects(BaseModel):
    entrance: EntranceEffect = "none"
    entrance_ms: int = Field(default=DEFAULT_MS, ge=MIN_MS, le=MAX_MS)
    exit: EntranceEffect = "none"
    exit_ms: int = Field(default=DEFAULT_MS, ge=MIN_MS, le=MAX_MS)


def is_title_track(track_id):
    return track_id == "titles" or track_id.startswith(TITLE_TRACK_PREFIX)


def is_title(clip):
    return bool(clip and clip.kind == "text" and is_title_track(clip.track_id))


def supports_effects(clip):
    return is_title(clip) or bool(clip and (
        (clip.kind == "image" and clip.track_id.startswith("manual-image-"))
        or (clip.kind == "video" and clip.track_id.startswith("manual-video-"))))


def profile(clip):
    metadata = clip.metadata if supports_effects(clip) else {}
    values = {}
    for phase in ("entrance", "exit"):
        effect = metadata.get(f"layer_{phase}", metadata.get("title_entrance") if phase == "entrance" else None)
        duration = metadata.get(f"layer_{phase}_ms", metadata.get("title_entrance_ms") if phase == "entrance" else None)
        values[phase] = effect if isinstance(effect, str) and effect in EFFECTS else "none"
        values[f"{phase}_ms"] = duration if type(duration) is int and MIN_MS <= duration <= MAX_MS else DEFAULT_MS
    return LayerEffects(**values)


def settings(clip):
    effects = profile(clip)
    return effects.entrance, effects.entrance_ms


def store(clip, effects):
    for key in ("title_entrance", "title_entrance_ms"):
        clip.metadata.pop(key, None)
    for phase in ("entrance", "exit"):
        effect, duration = getattr(effects, phase), getattr(effects, f"{phase}_ms")
        if effect == "none":
            clip.metadata.pop(f"layer_{phase}", None)
            clip.metadata.pop(f"layer_{phase}_ms", None)
        else:
            clip.metadata[f"layer_{phase}"] = effect
            clip.metadata[f"layer_{phase}_ms"] = duration


def windows(clip):
    if not supports_effects(clip) or not any(
        key in clip.metadata for key in ("title_entrance", "layer_entrance", "layer_exit")
    ):
        return ()
    effects = profile(clip)
    duration = clip.duration_ms
    if duration <= 0:
        return ()
    entering = effects.entrance_ms if effects.entrance != "none" else 0
    leaving = effects.exit_ms if effects.exit != "none" else 0
    if entering and leaving and entering + leaving > duration:
        entering = max(1, int(duration * entering / (entering + leaving))) if duration > 1 else 0
        leaving = duration - entering
    entering, leaving = min(entering, duration), min(leaving, duration)
    return tuple(
        (effect, start, size, ending)
        for effect, start, size, ending in (
            (effects.entrance, clip.start_ms, entering, False),
            (effects.exit, clip.start_ms + duration - leaving, leaving, True),
        )
        if size
    )


def sample(effect, elapsed_ms, duration_ms, *, ending=False):
    if effect == "none":
        return {"alpha": 1, "dx": 0, "dy": 0}
    p = min(1, max(0, elapsed_ms / max(1, duration_ms)))
    if ending:
        p = 1 - p
    motion = EFFECTS[effect]
    direction = -1 if ending else 1
    q = 1 - p
    result = {"alpha": p * p * (3 - 2 * p),
              "dx": direction * motion.dx * q * q, "dy": direction * motion.dy * q * q}
    if motion.zoom or motion.overshoot:
        result["scale"] = 1 + motion.zoom * q * q + motion.overshoot * 4 * p * q
    if motion.angle:
        result["rotation"] = direction * motion.angle * q * q
    return result


def pose(windows, time_ms):
    result = {"alpha": 1, "dx": 0, "dy": 0}
    for effect, start, duration, ending in windows:
        frame = sample(effect, time_ms - start, duration, ending=ending)
        result["alpha"] *= frame["alpha"]
        result["dx"] += frame["dx"]
        result["dy"] += frame["dy"]
        if "scale" in frame:
            result["scale"] = result.get("scale", 1) * frame["scale"]
        if "rotation" in frame:
            result["rotation"] = result.get("rotation", 0) + frame["rotation"]
    return result


def ffmpeg_progress(clock, start_ms, duration_ms):
    return f"clip(({clock}-{start_ms / 1000:.6f})/{max(1, duration_ms) / 1000:.6f},0,1)"


def ffmpeg_pose(effect, start_ms, duration_ms, *, ending=False):
    motion = EFFECTS[effect]
    direction = -1 if ending else 1
    alpha_time = ffmpeg_progress("T", start_ms, duration_ms)
    alpha = f"(1-{alpha_time})" if ending else alpha_time
    time = ffmpeg_progress("t", start_ms, duration_ms)
    p, q = (f"(1-{time})", time) if ending else (time, f"(1-{time})")
    result = {"alpha": f"({alpha}*{alpha}*(3-2*{alpha}))"}
    for axis in ("dx", "dy", "angle"):
        coefficient = getattr(motion, axis)
        if coefficient:
            result[axis] = f"({direction * coefficient:g})*{q}*{q}"
    if motion.zoom or motion.overshoot:
        result["scale"] = f"(1+({motion.zoom:g})*{q}*{q}+{4 * motion.overshoot:g}*{p}*{q})"
    return result

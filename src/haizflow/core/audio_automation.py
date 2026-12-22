"""Sample-accurate linear gain for both the editor and the export mix."""

import numpy as np


def gain_curve(points, offset_frames, count, rate):
    frame_times = [point["time_ms"] * rate / 1000 for point in points]
    gains = [point["volume_percent"] / 100 for point in points]
    return np.interp(np.arange(count) + offset_frames, frame_times, gains)


def apply_fades(gain, offset, length, fade_in, fade_out):
    if not (fade_in or fade_out):
        return
    local = offset + np.arange(len(gain))
    if fade_in:
        gain *= np.clip(local / fade_in, 0, 1)
    if fade_out:
        gain *= np.clip((length - local) / fade_out, 0, 1)

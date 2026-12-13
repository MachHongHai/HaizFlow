"""Sample-clock attenuation for imported audio in preview and render."""

import numpy as np


def envelope(start, count, speech, reduction, attack, release):
    attack, release = max(1, attack), max(1, release)
    gains = np.ones(count, dtype=np.float32)
    for left, right in speech:
        low = max(start, left - attack)
        high = min(start + count, right + release)
        if high <= low:
            continue
        clock = np.arange(low, high) - left
        down = 1 - (1 - reduction) * np.clip((clock + attack) / attack, 0, 1)
        up = reduction + (1 - reduction) * np.clip((clock - (right - left)) / release, 0, 1)
        section = gains[low - start:high - start]
        np.minimum(section, np.where(clock < 0, down, up), out=section)
    return gains

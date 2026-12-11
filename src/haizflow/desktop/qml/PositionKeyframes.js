.pragma library

function times(clip) {
    const unique = new Set();
    for (const point of clip.keyframes || []) {
        if (["position_x", "position_y", "scale", "rotation", "opacity"].indexOf(point.property_name) >= 0)
            unique.add(Number(point.time_ms));
    }
    return Array.from(unique).sort((a, b) => a - b);
}

function near(points, localMs) {
    let closest = -1;
    let gap = 25;
    for (const time of points) {
        const distance = Math.abs(time - localMs);
        if (distance < gap) {
            closest = time;
            gap = distance;
        }
    }
    return closest;
}

function moveTarget(points, durationMs, originalMs, proposedMs) {
    const index = points.indexOf(originalMs);
    if (index < 0 || originalMs < 0 || originalMs > durationMs)
        return originalMs;
    // Match manual_position.move_point; the preview and committed point agree.
    const gap = 25;
    const lower = index > 0 ? Math.max(0, Math.min(originalMs, points[index - 1] + gap)) : 0;
    let upper = durationMs - 1;
    if (index + 1 < points.length)
        upper = Math.min(upper, Math.max(originalMs, points[index + 1] - gap));
    return lower <= upper ? Math.max(lower, Math.min(upper, proposedMs)) : originalMs;
}

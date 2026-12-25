.pragma library

function times(clip) {
    const unique = new Set();
    for (const point of clip.keyframes || []) {
        if (["position_x", "position_y", "scale", "rotation", "opacity"].indexOf(point.property_name) >= 0)
            unique.add(Number(point.time_ms));
    }
    for (const point of (clip.metadata || {}).automation_points || [])
        unique.add(Number(point.time_ms));
    return Array.from(unique).sort((a, b) => a - b);
}

function automationKind(clip) {
    const trackId = String(clip.track_id || "");
    const metadata = clip.metadata || {};
    if (clip.kind === "audio" && trackId.startsWith("manual-audio-"))
        return "volume";
    return clip.kind === "ocr" && trackId !== "ocr-source" && !metadata.primary_ocr
        && !metadata.pending && clip.enabled ? "mask" : "";
}

function valueAt(points, field, localMs, fallback) {
    if (!points || !points.length)
        return fallback;
    if (localMs <= points[0].time_ms)
        return Number(points[0][field] ?? fallback);
    for (let i = 1; i < points.length; ++i) {
        const a = points[i - 1], b = points[i];
        if (b.time_ms >= localMs)
            return Number(a[field] ?? fallback) + (Number(b[field] ?? fallback) - Number(a[field] ?? fallback))
                * (localMs - a.time_ms) / Math.max(1, b.time_ms - a.time_ms);
    }
    return Number(points[points.length - 1][field] ?? fallback);
}

function volumeAt(clip, absoluteMs) {
    return Math.round(valueAt((clip.metadata || {}).automation_points, "volume_percent",
        absoluteMs - Number(clip.start_ms || 0), Number(clip.volume_percent ?? 100)));
}

function maskRegionAt(layer, absoluteMs) {
    const region = layer.region || {};
    if (!layer.motion_points || !layer.motion_points.length)
        return region;
    const local = absoluteMs - Number(layer.start_ms || 0);
    const geometry = {};
    for (const field of ["x_percent", "y_percent", "width_percent", "height_percent"])
        geometry[field] = valueAt(layer.motion_points, field, local, region[field]);
    return geometry;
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

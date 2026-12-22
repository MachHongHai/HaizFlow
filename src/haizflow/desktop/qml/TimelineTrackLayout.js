.pragma library

function groupFor(track) {
    const id = String(track.track_id);
    if (id === "result" || id === "source-video")
        return "picture";
    if (id === "subtitles" || id === "voice")
        return "dialogue";
    if (track.kind === "ocr" || id.startsWith("ocr-"))
        return "mask";
    if (id === "source-audio" || id === "music" || id.startsWith("manual-audio-"))
        return "audio";
    return "visual";
}

function pinFirst(items, match) {
    return items.filter(match).concat(items.filter(item => !match(item)));
}

function project(tracks, grouped, folded, compact) {
    const positions = {};
    const groups = [];
    const result = tracks.some(track => track.track_id === "result");
    let y = 30;
    if (compact && !grouped) {
        if (result) {
            positions.result = y;
            y += 36;
        }
        positions["source-video"] = y;
        y += 44;
        const addRows = (category, first) => {
            const rows = pinFirst(tracks.filter(track => groupFor(track) === category), first);
            for (const track of rows) {
                positions[track.track_id] = y;
                y += 36;
            }
            if (rows.length)
                y += 4;
        };
        addRows("visual", track => track.track_id === "overlays");
        positions.subtitles = y;
        positions.voice = y + 30;
        y += 54;
        addRows("mask", track => track.track_id !== "ocr-source");
        addRows("audio", track => track.track_id === "source-audio");
        return {positions, groups, height: y + 4};
    }
    if (!grouped) {
        const offset = result ? 36 : 0;
        if (result)
            positions.result = 30;
        positions["source-video"] = 30 + offset;
        positions.subtitles = 74 + offset;
        positions.voice = positions.subtitles + 30;
        y = 128 + offset;
        const isExtraAudio = track => track.track_id === "music" || String(track.track_id).startsWith("manual-audio-");
        const rows = tracks.filter(track => !isExtraAudio(track));
        const sourceAudioIndex = rows.findIndex(track => track.track_id === "source-audio");
        rows.splice(sourceAudioIndex < 0 ? rows.length : sourceAudioIndex + 1, 0, ...tracks.filter(isExtraAudio));
        for (const track of rows) {
            const id = String(track.track_id);
            if (id === "result" || id === "voice")
                continue;
            positions[id] = y;
            y += 36;
        }
        return {positions, groups, height: y + 8};
    }

    const byGroup = {
        picture: result ? ["result", "source-video"] : ["source-video"],
        visual: [], dialogue: ["subtitles"], audio: [], mask: []
    };
    for (const track of tracks) {
        const id = String(track.track_id);
        if (id !== "result" && id !== "voice")
            byGroup[groupFor(track)].push(id);
    }
    byGroup.visual = pinFirst(byGroup.visual, id => id !== "overlays");
    byGroup.audio = pinFirst(pinFirst(byGroup.audio, id => id === "music"), id => id === "source-audio");

    for (const id of ["picture", "visual", "dialogue", "audio", "mask"]) {
        const rows = byGroup[id];
        if (!rows.length)
            continue;
        groups.push({id, y, folded: !!folded[id]});
        y += 28;
        if (folded[id])
            continue;
        for (const row of rows) {
            positions[row] = y;
            if (row === "subtitles")
                positions.voice = y + 30;
            y += row === "source-video" ? 44 : row === "subtitles" ? 54 : 36;
        }
    }
    return {positions, groups, height: y + 8};
}

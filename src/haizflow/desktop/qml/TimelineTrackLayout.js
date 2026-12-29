.pragma library

function groupFor(track) {
    const id = String(track.track_id);
    if (id === "result" || id === "source-video")
        return "picture";
    if (track.kind === "ocr" || id.startsWith("ocr-"))
        return "mask";
    if (id === "voice" || id === "source-audio" || id === "music" || id.startsWith("manual-audio-"))
        return "audio";
    return "visual";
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
        const addRows = category => {
            const rows = tracks.filter(track => groupFor(track) === category);
            if (category === "visual" && !rows.some(row => row.track_id === "subtitles"))
                rows.push({track_id: "subtitles"});
            for (const track of rows) {
                positions[track.track_id] = y;
                y += 36;
            }
            if (rows.length)
                y += 4;
        };
        addRows("visual");
        addRows("mask");
        addRows("audio");
        return {positions, groups, height: y + 4};
    }
    if (!grouped) {
        const offset = result ? 36 : 0;
        if (result)
            positions.result = 30;
        positions["source-video"] = 30 + offset;
        positions.subtitles = 74 + offset;
        y = 110 + offset;
        const isExtraAudio = track => track.track_id === "music" || String(track.track_id).startsWith("manual-audio-");
        const rows = tracks.filter(track => track.track_id !== "subtitles" && !isExtraAudio(track));
        const sourceAudioIndex = rows.findIndex(track => track.track_id === "source-audio");
        rows.splice(sourceAudioIndex < 0 ? rows.length : sourceAudioIndex + 1, 0, ...tracks.filter(isExtraAudio));
        for (const track of rows) {
            const id = String(track.track_id);
            if (id === "result")
                continue;
            positions[id] = y;
            y += 36;
        }
        return {positions, groups, height: y + 8};
    }

    const byGroup = {
        picture: result ? ["result", "source-video"] : ["source-video"],
        visual: [], audio: [], mask: []
    };
    for (const track of tracks) {
        const id = String(track.track_id);
        if (id !== "result")
            byGroup[groupFor(track)].push(id);
    }
    if (!byGroup.visual.includes("subtitles"))
        byGroup.visual.push("subtitles");
    for (const id of ["picture", "visual", "audio", "mask"]) {
        const rows = byGroup[id];
        if (!rows.length)
            continue;
        groups.push({id, y, folded: !!folded[id]});
        y += 28;
        if (folded[id])
            continue;
        for (const row of rows) {
            positions[row] = y;
            y += row === "source-video" ? 44 : 36;
        }
    }
    return {positions, groups, height: y + 8};
}

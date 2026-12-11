.pragma library

function label(ms) {
    if (ms < 0)
        return "—";
    const seconds = Math.floor(ms / 1000);
    return String(Math.floor(seconds / 60)).padStart(2, "0") + ":"
        + String(seconds % 60).padStart(2, "0") + "." + String(ms % 1000).padStart(3, "0");
}

function parse(value, maximumMs) {
    const match = /^(\d{1,5}):([0-5]\d)(?:[.,](\d{1,3}))?$/.exec(value.trim());
    if (!match)
        return -1;
    const milliseconds = (Number(match[1]) * 60 + Number(match[2])) * 1000
        + Number((match[3] || "").padEnd(3, "0"));
    return milliseconds <= Math.min(2147483647, maximumMs) ? milliseconds : -1;
}

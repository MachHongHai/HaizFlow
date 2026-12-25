"""Curated text-translation models; verified against Google docs on 2026-12-23.

https://aistudio.google.com/docs/models
https://aistudio.google.com/docs/thinking#thinking-levels
https://aistudio.google.com/docs/pricing
Keep retired IDs for reading existing projects, not for new requests.
"""

# Order is shared by project pickers and MCP. Keep economical models first.
MODEL_LABELS = {
    "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
    "gemini-helium": "Gemini Helium",
    "gemini-3.6-flash": "Gemini 3.6 Flash",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "gemini-4-argon": "Gemini 4 Argon",
    "gemini-4-neon": "Gemini 4 Neon",
    "gemini-4-carbon": "Gemini 4 Carbon",
    "gemini-3-flash-preview": "Gemini 3 Flash Preview",
    "gemini-3.1-pro-preview": "Gemini 3.1 Pro Preview",
}

_LEVELS = ("low", "medium", "high")
RETIRED_MODELS = frozenset({"gemini-4-argon"})
FREE_TIER_MODELS = frozenset({
    "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash",
    "gemini-3.8-flash", "gemini-4-hydrogen", "gemini-3-flash-preview", "gemini-helium",
})
PAID_ONLY_MODELS = frozenset({"gemini-4-neon", "gemini-4-carbon", "gemini-3.1-pro-preview"})
THINKING_LEVELS = {
    model: (
        (("minimal",) if model in {
            "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3-flash-preview", "gemini-helium",
        } else ()) + _LEVELS + (("xhigh",) if model in {"gemini-4-hydrogen", "gemini-4-neon", "gemini-helium"} else ())
    )
    for model in MODEL_LABELS
}


def model_options() -> list[dict[str, str]]:
    # "free" means a free tier exists, not that a billing-enabled key is unbilled.
    return [{"value": model, "label": label,
             "pricing_kind": "free" if model in FREE_TIER_MODELS else "paid" if model in PAID_ONLY_MODELS else "unknown"}
            for model, label in MODEL_LABELS.items() if model not in RETIRED_MODELS]

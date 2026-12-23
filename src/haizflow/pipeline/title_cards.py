"""Opening-card designs. The gallery, editor, and export share these presets."""

from PIL import ImageDraw


INTRO_TEMPLATES = {
    "chapter_gold": dict(background="#221C27", foreground="#FFF1D6", accent="#DBAB65",
                         font="Be Vietnam Pro", size=98, y=42, padding=34, radius=14, opacity=94),
    "film_open": dict(background="#0B1523", foreground="#F7EBDD", accent="#CBA789",
                      font="Judson", size=116, y=44, padding=39, radius=5, opacity=90),
    "retro_ticket": dict(background="#F7E0AF", foreground="#43292D", accent="#9C4D46",
                         font="Barlow Condensed", size=110, y=43, padding=39, radius=14, opacity=100),
    "chapter_bold": dict(background="#DCF67D", foreground="#171E11", accent="#121D15",
                         font="Anton", size=114, y=40, padding=32, radius=4, opacity=100),
    "neon_frame": dict(background="#1F1536", foreground="#F8F1FF", accent="#BA9BFF",
                       font="Chakra Petch", size=100, y=44, padding=38, radius=8, opacity=95),
    "editorial": dict(background="#172D3F", foreground="#F2F7FF", accent="#FF9179",
                      font="Be Vietnam Pro", size=96, y=58, padding=33, radius=4, opacity=95),
}


def draw_card(image, design, box, *, fill, opacity, radius, padding):
    """Paint decorations inside the card or the reserved outside margin."""
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = box
    w, h = right - x, bottom - y
    cx = (x + right) // 2
    unit = max(1, padding // 9)
    edge = max(2, padding // 3)
    accent_rgb = bytes.fromhex(INTRO_TEMPLATES[design]["accent"][1:])
    accent = (*accent_rgb, round(opacity * 2.55))

    def line(points, width=unit, color=accent):
        draw.line(points, fill=color, width=width)

    def frame(inset, color=accent):
        draw.rounded_rectangle((x + inset, y + inset, right - inset, bottom - inset),
                               radius=max(0, radius - inset), outline=color, width=unit)

    if design == "chapter_bold":
        offset = max(2, padding // 4)
        draw.rounded_rectangle((x + offset, y + offset, right + offset, bottom + offset),
                               radius=radius, fill=accent)
    draw.rounded_rectangle(box, radius=radius, fill=fill)

    if design == "chapter_gold":
        frame(edge)
        half = max(1, edge // 2)
        draw.polygon([(cx - half, y + edge), (cx, y + edge - half),
                      (cx + half, y + edge), (cx, y + edge + half)], fill=accent)
    elif design == "film_open":
        length = max(edge, w // 5)
        line((cx - length, y + edge, cx + length, y + edge))
        line((cx - length // 2, bottom - edge, cx + length // 2, bottom - edge))
        line((x + edge, y + 2 * edge, x + edge, bottom - 2 * edge))
        line((right - edge, y + 2 * edge, right - edge, bottom - 2 * edge))
    elif design == "retro_ticket":
        cy = (y + bottom) // 2
        draw.ellipse((x - edge, cy - edge, x + edge, cy + edge), fill=(0, 0, 0, 0))
        draw.ellipse((right - edge, cy - edge, right + edge, cy + edge), fill=(0, 0, 0, 0))
        for dash_x in range(x + 2 * edge, right - 2 * edge, 2 * unit + edge):
            for rail_y in (y + edge, bottom - edge):
                line((dash_x, rail_y, min(dash_x + edge, right - edge), rail_y))
    elif design == "chapter_bold":
        line((x + edge, y + edge, right - edge, y + edge), max(1, unit // 2))
        line((x + edge, bottom - edge, x + edge + w // 5, bottom - edge), 2 * unit)
    elif design == "neon_frame":
        frame(edge, (*accent_rgb, accent[3] // 2))
        for corner_x, direction_x in ((x, 1), (right, -1)):
            for corner_y, direction_y in ((y, 1), (bottom, -1)):
                a, b = corner_x + direction_x * edge, corner_y + direction_y * edge
                line((a, b + direction_y * edge, a, b, a + direction_x * 2 * edge, b), 2 * unit)
    elif design == "editorial":
        line((x + edge, y + edge, x + edge, bottom - edge), 2 * unit)
        line((x + 3 * edge, bottom - edge, min(right - edge, x + 3 * edge + w // 4), bottom - edge))

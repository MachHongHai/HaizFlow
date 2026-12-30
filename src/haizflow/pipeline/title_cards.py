"""Opening-card designs. The gallery, editor, and export share these presets."""

from PIL import ImageDraw

from haizflow.pipeline.layered_title_cards import LAYERED_TEMPLATES


INTRO_TEMPLATES = {
    "chapter_gold": dict(background="#221C27", foreground="#FFF1D6", accent="#DBAB65",
                         font="Be Vietnam Pro", size=98, y=42, padding=34, radius=14, opacity=94),
    "chapter_book": dict(background="#F3EBDD", foreground="#22372E", accent="#627866",
                         font="Judson", size=116, y=44, padding=45, radius=5, opacity=100),
    "chapter_filmstrip": dict(background="#132528", foreground="#F0FAF5", accent="#81CDBB",
                              font="Barlow Condensed", size=114, y=43, padding=45, radius=9, opacity=98),
    "chapter_poster": dict(background="#263C8B", foreground="#FFF8EB", accent="#FFC488",
                           font="Barlow Condensed", size=118, y=42, padding=44, radius=5, opacity=100),
    "chapter_minimal": dict(background="#111820", foreground="#F5F5EE", accent="#DFE6EA",
                            font="Be Vietnam Pro", size=100, y=43, padding=36, radius=3, opacity=93),
    "film_open": dict(background="#0B1523", foreground="#F7EBDD", accent="#CBA789",
                      font="Judson", size=116, y=44, padding=39, radius=5, opacity=90, group="opening"),
    "retro_ticket": dict(background="#F7E0AF", foreground="#43292D", accent="#9C4D46",
                         font="Barlow Condensed", size=110, y=43, padding=39, radius=14, opacity=100, group="opening"),
    "chapter_bold": dict(background="#DCF67D", foreground="#171E11", accent="#121D15",
                         font="Anton", size=114, y=40, padding=32, radius=4, opacity=100),
    "neon_frame": dict(background="#1F1536", foreground="#F8F1FF", accent="#BA9BFF",
                       font="Chakra Petch", size=100, y=44, padding=38, radius=8, opacity=95, group="opening"),
    "editorial": dict(background="#172D3F", foreground="#F2F7FF", accent="#FF9179",
                      font="Be Vietnam Pro", size=96, y=58, padding=33, radius=4, opacity=95, group="opening"),
    "portrait_marquee": dict(background="#912F24", foreground="#FFF2DA", accent="#FFC77F",
                             font="Barlow Condensed", size=145, y=49, padding=27, radius=5, opacity=100, group="tall"),
    "portrait_seal": dict(background="#291E2D", foreground="#FFF0DD", accent="#D8A983",
                          font="Judson", size=144, y=49, padding=25, radius=10, opacity=98, group="tall"),
    "portrait_beam": dict(background="#14292C", foreground="#F1FFF8", accent="#8ADFC2",
                          font="Be Vietnam Pro", size=137, y=48, padding=24, radius=5, opacity=98, group="tall"),
    "portrait_index": dict(background="#F6EBDD", foreground="#25342F", accent="#945140",
                           font="Judson", size=145, y=49, padding=23, radius=4, opacity=100, group="tall"),
    **LAYERED_TEMPLATES,
}


def draw_card(image, design, box, *, fill, opacity, radius, padding):
    """Paint decorations inside the card or the reserved outside margin."""
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = box
    w = right - x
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

    if design in {"chapter_bold", "chapter_poster"}:
        offset = max(2, padding // 4)
        draw.rounded_rectangle((x + offset, y + offset, right + offset, bottom + offset),
                               radius=radius, fill=accent)
    draw.rounded_rectangle(box, radius=radius, fill=fill)

    if design == "chapter_gold":
        frame(edge)
        half = max(1, edge // 2)
        draw.polygon([(cx - half, y + edge), (cx, y + edge - half),
                      (cx + half, y + edge), (cx, y + edge + half)], fill=accent)
    elif design == "chapter_book":
        fine = max(1, unit // 2)
        spine = x + edge
        line((spine, y + edge, spine, bottom - edge), fine)
        line((spine + unit, y + edge, spine + unit, bottom - edge), fine)
        notch = max(2, edge // 2)
        line((x + 2 * edge, y + edge, cx - edge, y + edge), fine)
        line((cx + edge, y + edge, right - edge, y + edge), fine)
        draw.polygon(((cx - notch, y + edge), (cx, y + edge - notch),
                      (cx + notch, y + edge), (cx, y + edge + notch)), fill=accent)
        line((cx - w // 6, bottom - edge, cx + w // 6, bottom - edge), fine)
    elif design == "chapter_filmstrip":
        rail_depth = max(edge + 2, padding * 2 // 3)
        hole_height = max(1, edge // 2)
        pitch = max(6, round(padding * 1.15))
        half = max(2, pitch // 5)
        slots = max(0, w - 4 * edge) // (2 * pitch)
        stations = range(-slots, slots + 1)
        rail = (*(round((base * 2 + tint) / 3) for base, tint in zip(fill[:3], accent_rgb)), fill[3])
        for rail_y, rule_y in ((y + edge, y + rail_depth), (bottom - edge - hole_height, bottom - rail_depth)):
            draw.rounded_rectangle((x + edge, rail_y - unit, right - edge, rail_y + hole_height + unit),
                                   radius=unit, fill=rail)
            line((x + edge, rule_y, right - edge, rule_y), max(1, unit // 2), (*accent_rgb, accent[3] * 2 // 3))
            for i in stations:
                vx = cx + i * pitch
                draw.rounded_rectangle((vx - half, rail_y, vx + half, rail_y + hole_height),
                                       radius=max(1, hole_height // 3), fill=(0, 0, 0, 0))
    elif design == "chapter_poster":
        length = max(edge + 1, min(padding, w // 5))
        draw.polygon(((right - length, y), (right, y), (right, y + length)), fill=accent)
        for dy in (0, unit * 2):
            ly = bottom - edge - dy
            line((x + edge, ly, x + edge + length - dy, ly), max(1, unit // 2))
    elif design == "chapter_minimal":
        length = max(edge, min(padding, w // 5))
        for vx, vy, dx, dy in ((x, y, 1, 1), (right, bottom, -1, -1)):
            vx, vy = vx + dx * edge, vy + dy * edge
            line((vx, vy + dy * length, vx, vy, vx + dx * length, vy), max(1, unit // 2))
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
    elif design == "portrait_marquee":
        notch = max(edge * 2, padding)
        draw.polygon(((right - notch, y), (right, y), (right, y + notch)), fill=accent)
        line((x + edge * 2, y + 2 * edge, cx - edge, y + 2 * edge), unit)
        line((x + edge * 2, bottom - 2 * edge, right - edge * 2, bottom - 2 * edge), unit)
        line((cx - edge, bottom - 2 * edge, cx + edge, bottom - 2 * edge), unit * 3)
    elif design == "portrait_seal":
        frame(edge)
        frame(edge + 2 * unit, (*accent_rgb, accent[3] * 2 // 3))
        for vy in (y + 3 * edge, bottom - 3 * edge):
            half = max(1, edge // 2)
            draw.polygon(((cx - half, vy), (cx, vy - half), (cx + half, vy), (cx, vy + half)), fill=accent)
    elif design == "portrait_beam":
        line((x + edge, y + 2 * edge, x + edge, bottom - 2 * edge), 2 * unit)
        line((right - edge, y + 4 * edge, right - edge, y + 2 * edge, right - 4 * edge, y + 2 * edge))
        line((right - edge, bottom - 4 * edge, right - edge, bottom - 2 * edge,
              right - 4 * edge, bottom - 2 * edge))
    elif design == "portrait_index":
        half = max(2, edge // 2)
        for vy in (y + 2 * edge, bottom - 2 * edge):
            line((x + 2 * edge, vy, right - 2 * edge, vy))
            draw.rectangle((cx - half, vy - half, cx + half, vy + half), fill=accent)

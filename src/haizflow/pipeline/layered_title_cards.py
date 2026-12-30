"""Original opening cards composed from plates, ornaments and editable type."""

from __future__ import annotations

import re
import unicodedata

from PIL import Image, ImageColor, ImageDraw, ImageFont


def _template(group, label, label_en, background, foreground, accent, font, size, aspect, span):
    return dict(group=group, label_vi=label, label_en=label_en, background=background,
                foreground=foreground, accent=accent, font=font, size=size, aspect=aspect,
                span=span, y=47, padding=30, radius=8, opacity=96)


LAYERED_TEMPLATES = {
    "layered_scope": _template("chapter", "Khung đồng", "Copper frame", "#182330", "#FFF0D8", "#D6A266",
                               "Be Vietnam Pro", 112, .43, 6.15),
    "layered_ticket": _template("chapter", "Cuống vé", "Ticket stub", "#4B282F", "#FFF0D9", "#EFBA7E",
                                "Barlow Condensed", 112, .44, 5.75),
    "layered_spine": _template("chapter", "Bìa chương", "Chapter cover", "#E8DDD0", "#263832", "#A26448",
                               "Judson", 116, .49, 5.65),
    "layered_archive": _template("tall", "Hồ sơ phim", "Film archive", "#E8DCC7", "#263831", "#88513B",
                                 "Be Vietnam Pro", 136, 1.49, 2.85),
    "layered_noir": _template("tall", "Bóng đêm", "Noir", "#211A28", "#FFEEE9", "#D58B8C",
                              "Judson", 140, 1.54, 2.8),
    "layered_orbit": _template("tall", "Quỹ đạo", "Orbit", "#142E2C", "#EDF6E1", "#94D3AB",
                               "Chakra Petch", 136, 1.47, 2.92),
    "layered_slates": _template("opening", "Bản chiếu", "Screening slate", "#321D29", "#FDEEE3", "#DF9B84",
                                "Judson", 114, .47, 6.6),
    "layered_duotone": _template("opening", "Lát cắt màu", "Colour split", "#123538", "#FFF4D7", "#C5DE8D",
                                 "Barlow Condensed", 118, .50, 6.25),
}

_EPISODE = re.compile(r"^(phần|tập|chương|part|episode|chapter)\s+(\d{1,5})(?=\s|[:.\-–—]|$)(.*)$",
                      re.IGNORECASE)


def split_title(text):
    """One line for the heading, additional lines for optional credits/subtitle."""
    lines = [line.strip() for line in unicodedata.normalize("NFC", text).splitlines() if line.strip()]
    if not lines:
        return "", "", "", ""
    first, *rest = lines
    if match := _EPISODE.match(first):
        label, number, inline = match.groups()
        title_lines = [part for part in (inline.lstrip(" :.–—-"), *rest) if part]
        return label.upper(), number.zfill(2), title_lines[0] if title_lines else "", "\n".join(title_lines[1:])
    return "", "", first, "\n".join(rest)


def _mix(first, last, amount):
    return tuple(round(a + (b - a) * amount) for a, b in zip(first, last))


class _Board:
    """Coordinates are normalized so the same artwork fits preview and output."""

    def __init__(self, image):
        self.image = image
        self.draw = ImageDraw.Draw(image)
        self.width, self.height = image.size
        self.unit = max(1, round(min(self.width, self.height) / 265))

    def point(self, point):
        x, y = point
        return round(self.width * x / 1000), round(self.height * y / 1000)

    def box(self, bounds):
        left, top, right, bottom = bounds
        return (*self.point((left, top)), *self.point((right, bottom)))

    def plate(self, bounds, color, *, radius=4, edge=None):
        self.draw.rounded_rectangle(self.box(bounds), radius=radius * self.unit,
                                    fill=color, outline=edge, width=self.unit)

    def cut(self, points, color):
        self.draw.polygon([self.point(point) for point in points], fill=color)

    def rule(self, points, color, weight=1):
        self.draw.line([self.point(point) for point in points], fill=color, width=self.unit * weight)

    def circle(self, center, radius, color, *, fill=False):
        cx, cy = self.point(center)
        r = round(radius * self.width / 1000)
        self.draw.ellipse((cx - r, cy - r, cx + r, cy + r), width=self.unit,
                          outline=None if fill else color, fill=color if fill else None)


def _paint_plates(board, key, background, accent):
    shadow = _mix(background, (12, 12, 18), .65)
    back = _mix(background, accent, .34)
    line = _mix(background, accent, .70)
    inset = _mix(background, accent, .12)
    plate, rule, cut = board.plate, board.rule, board.cut

    if key == "layered_scope":
        plate((106, 143, 956, 902), shadow)
        plate((74, 100, 938, 865), back, edge=line)
        plate((48, 68, 904, 828), background, edge=line)
        plate((78, 122, 316, 773), inset, edge=line)
        rule([(344, 127), (868, 127)], accent, 2)
        rule([(344, 761), (505, 761)], line)
        rule([(855, 726), (872, 726), (872, 686)], accent)
    elif key == "layered_ticket":
        plate((104, 147, 959, 896), shadow)
        plate((79, 105, 945, 858), back)
        plate((49, 63, 914, 816), background, radius=9, edge=line)
        plate((71, 102, 312, 775), inset, radius=7)
        for y in range(169, 743, 64):
            rule([(327, y), (327, y + 22)], line)
        for y in (65, 816):
            board.circle((327, y), 16, (0, 0, 0, 0), fill=True)
        cut([(855, 62), (915, 62), (915, 230)], accent)
        rule([(357, 750), (873, 750)], line)
    elif key == "layered_spine":
        plate((106, 144, 951, 910), shadow)
        plate((70, 106, 933, 867), accent)
        plate((44, 65, 911, 826), background, edge=line)
        plate((77, 100, 878, 787), None, edge=line)
        cut([(70, 69), (111, 69), (111, 852), (91, 920), (70, 852)], accent)
        for x in (127, 854):
            rule([(x, 176), (x, 120), (x + (20 if x < 500 else -20), 120)], accent, 2)
    elif key == "layered_archive":
        plate((127, 157, 934, 946), shadow, radius=6)
        plate((95, 111, 902, 914), back, radius=6, edge=line)
        plate((71, 77, 876, 879), background, radius=5)
        plate((106, 55, 471, 127), accent, radius=5)
        plate((109, 149, 839, 852), None, edge=line)
        rule([(146, 567), (799, 567)], line)
        rule([(146, 800), (438, 800)], accent, 2)
        for x in range(718, 815, 16):
            rule([(x, 788), (x, 812)], line)
    elif key == "layered_noir":
        plate((132, 130, 946, 937), shadow, radius=7)
        plate((102, 98, 916, 906), None, radius=7, edge=accent)
        plate((56, 53, 867, 870), background, radius=5, edge=line)
        cut([(58, 585), (865, 169), (865, 264), (58, 688)], inset)
        rule([(100, 686), (822, 306)], back)
        plate((118, 120, 810, 814), None, edge=line)
        rule([(421, 839), (584, 839)], accent, 2)
    elif key == "layered_orbit":
        plate((141, 143, 936, 935), shadow, radius=10)
        plate((106, 105, 894, 908), back, radius=9)
        plate((65, 67, 858, 875), background, radius=8, edge=line)
        board.circle((462, 436), 292, inset, fill=True)
        board.circle((462, 436), 292, line)
        board.circle((462, 436), 253, back)
        board.circle((713, 309), 20, accent, fill=True)
        board.circle((214, 522), 9, line, fill=True)
        plate((115, 577, 808, 819), background, edge=line)
    elif key == "layered_slates":
        plate((104, 152, 957, 910), shadow)
        plate((91, 109, 940, 865), back)
        plate((45, 67, 905, 825), background, edge=line)
        cut([(46, 67), (426, 67), (359, 177), (46, 177)], accent)
        for x in (73, 125, 177, 229, 281, 333):
            cut([(x, 79), (x + 28, 79), (x + 5, 167), (x - 23, 167)], shadow)
        rule([(111, 755), (842, 755)], line)
        rule([(772, 131), (854, 131), (854, 230)], accent, 2)
    elif key == "layered_duotone":
        plate((110, 136, 954, 910), shadow, radius=6)
        cut([(83, 95), (950, 95), (893, 855), (45, 855)], accent)
        cut([(50, 62), (885, 62), (925, 805), (50, 805)], background)
        cut([(50, 62), (698, 62), (626, 804), (50, 804)], inset)
        cut([(800, 62), (889, 62), (911, 277), (773, 277)], accent)
        rule([(103, 720), (603, 720)], line)
        rule([(824, 608), (858, 608), (866, 727)], line, 2)


def _wrap(draw, text, face, width):
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            joined = f"{line} {word}" if line else word
            if draw.textlength(joined, font=face) <= width:
                line = joined
                continue
            if line:
                lines.append(line)
            line = ""
            for letter in word:
                if line and not unicodedata.combining(letter) and draw.textlength(line + letter, font=face) > width:
                    lines.append(line)
                    line = ""
                line += letter
        if line:
            lines.append(line)
    return "\n".join(lines)


def _type(board, value, rect, size, font_path, ink, align="center"):
    if not value:
        return
    x, y, right, bottom = board.box(rect)
    width, height = max(1, right - x), max(1, bottom - y)
    size = max(6, round(size))
    while True:
        face = ImageFont.truetype(str(font_path), size)
        text = _wrap(board.draw, value, face, width)
        spacing = max(1, round(size * .14))
        a, b, c, d = board.draw.multiline_textbbox((0, 0), text, font=face, spacing=spacing, align=align)
        if (c - a <= width and d - b <= height) or size == 6:
            break
        size = max(6, size * 9 // 10)
    offset = 0 if align == "left" else width - (c - a) if align == "right" else (width - c + a) / 2
    board.draw.multiline_text((x + offset - a, y + (height - d + b) / 2 - b), text,
                              font=face, fill=ink, spacing=spacing, align=align)


def paint_layered_title(text, style, width, height, key, font_path):
    preset = LAYERED_TEMPLATES[key]
    aspect = preset["aspect"]
    frame_width = max(1, round(min(style.font_size * preset["span"], width * .89, height * .83 / aspect)))
    size = (frame_width, max(1, round(frame_width * aspect)))
    image = Image.new("RGBA", size)
    background = ImageColor.getrgb(style.background_color)[:3]
    accent = ImageColor.getrgb(preset["accent"])
    opacity = style.background_opacity_percent
    if opacity:
        _paint_plates(_Board(image), key, background, accent)
        image.putalpha(image.getchannel("A").point(lambda value: round(value * opacity / 100)))

    label, number, heading, subheading = split_title(text.upper() if style.uppercase else text)
    script = Image.new("RGBA", size)
    board = _Board(script)
    ink = ImageColor.getrgb(style.text_color)[:3]
    supporting = (*ink, 222)
    em = style.font_size

    def place(value, region, factor, color=ink, align="center"):
        _type(board, value, region, em * factor, font_path, color, align)

    if key in {"layered_scope", "layered_ticket"} and number:
        place(number, (96, 171, 300, 697), 1.24)
        if not heading:
            place(label, (358, 235, 852, 679), .96, ink, style.alignment)
        else:
            place(label, (359, 157, 844, 274), .31, supporting, style.alignment)
            place(heading, (357, 294, 855, 625 if subheading else 704), .82, ink, style.alignment)
            place(subheading, (357, 622, 855, 730), .35, supporting, style.alignment)
    elif preset["group"] == "tall" and number:
        place(label, (137, 157, 802, 264), .37, supporting)
        place(number, (135, 273, 791, 558 if heading else 647), 1.36)
        place(heading, (150, 603 if key == "layered_orbit" else 581, 787, 735 if subheading else 791),
              .76, ink, style.alignment)
        place(subheading, (154, 742, 783, 804), .31, supporting, style.alignment)
    elif preset["group"] == "tall":
        place(heading, (145, 223, 787, 642 if subheading else 736), .93, ink, style.alignment)
        place(subheading, (154, 668, 778, 789), .34, supporting, style.alignment)
    else:
        left = 132 if key not in {"layered_scope", "layered_ticket"} else 101
        if key == "layered_duotone":
            left = 112
        if number and heading:
            # The episode marker is deliberately separate from the typographic
            # focus of the main card, including on multiline titles.
            place(f"{label}  /  {number}", (left, 184, 837, 306), .32, supporting, style.alignment)
        place(heading or f"{label} {number}", (left, 312 if (number and heading) else 235,
              838, 634 if subheading else 728), .90, ink, style.alignment)
        place(subheading, (left, 634, 830, 735), .36, supporting, style.alignment)
    image.alpha_composite(script)
    return image

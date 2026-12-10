"""Compose one static ad from one source photo: three layouts, chosen by aspect ratio.

  square  (≈1:1)    full-bleed photo, product placed right of centre, brand gradient from
                    the left carrying a left-aligned headline and a solid button
  story   (tall)    product in the middle third; headline in the top and button in the bottom,
                    both kept inside the zones Stories/Reels leave clear of their own UI
  split   (wide)    solid brand panel on the left with logo, headline and button; photo right

The source is assumed to be a product shot with the product centred (the prompt asks for
that; supplied photos are briefed the same way). Where the photo does not cover the frame,
its own edge colours are extended so the background stays seamless: no blur, no pasted box.
"""
from __future__ import annotations

import itertools
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageStat

# (path, face index) per role and script; first one that exists wins. macOS first, then Linux.
FONTS = {
    ("headline", "latin"): [("/System/Library/Fonts/Avenir Next.ttc", 8), ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0)],
    ("button", "latin"): [("/System/Library/Fonts/Avenir Next.ttc", 2), ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0)],
    ("small", "latin"): [("/System/Library/Fonts/Avenir Next.ttc", 5), ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0)],
    ("headline", "cjk"): [("/System/Library/Fonts/ヒラギノ角ゴシック W7.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0)],
    ("button", "cjk"): [("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0)],
    ("small", "cjk"): [("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0)],
}
FALLBACK = ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0)


def hex_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))


def _is_cjk(text: str) -> bool:
    return any("　" <= ch <= "鿿" or "가" <= ch <= "힯" for ch in text)


def font(role: str, text: str, size: int, brand_font: str | None = None) -> ImageFont.ImageFont:
    script = "cjk" if _is_cjk(text) else "latin"
    candidates = ([(brand_font, 0)] if brand_font and script == "latin" and role == "headline" else []) + FONTS[(role, script)] + [FALLBACK]
    for path, index in candidates:
        if path and Path(path).exists():
            return ImageFont.truetype(path, size, index=index)
    return ImageFont.load_default(size)


NO_LINE_START = set("、。，．！？」』）〕ーぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ")


def _units(draw, text: str, f, max_w: int, split: bool = True) -> tuple[list[str], str]:
    """Breakable units. Latin: words. Japanese: phrases ending at 、。！？ (split into single
    characters only if a phrase is wider than the line), never starting a line with 、 or small kana."""
    if not _is_cjk(text):
        return text.split(), " "
    units = []
    for phrase in re.findall(r"[^、。！？]+[、。！？]?|[、。！？]", text):
        units += [phrase] if not split or draw.textlength(phrase, font=f) <= max_w else list(phrase)
    glued: list[str] = []
    for u in units:
        if glued and u[0] in NO_LINE_START:
            glued[-1] += u
        else:
            glued.append(u)
    return glued, ""


def wrap(draw: ImageDraw.ImageDraw, text: str, f, max_w: int, split: bool = True) -> list[str]:
    """Fewest lines that fit, then the most even split of those lines (no orphan words)."""
    units, joiner = _units(draw, text, f, max_w, split)
    width = lambda group: draw.textlength(joiner.join(group), font=f)
    greedy, line = [], []
    for u in units:
        if line and width(line + [u]) > max_w:
            greedy.append(line)
            line = []
        line.append(u)
    greedy += [line] if line else []
    n, best = len(greedy), None
    if 1 < n <= len(units) <= 14:                    # tiny search space: headlines are short
        for cuts in itertools.combinations(range(1, len(units)), n - 1):
            groups = [units[a:b] for a, b in zip((0,) + cuts, cuts + (len(units),))]
            widest = max(width(g) for g in groups)
            if widest <= max_w and (best is None or widest < best[0]):
                best = (widest, groups)
    return [joiner.join(g) for g in (best[1] if best else greedy)]


def fit(draw, text, role, box_w, box_h, start, minimum, brand_font=None, max_lines=3):
    """Largest size whose wrapped text fits the box. Returns (font, lines, size, line_height).
    Japanese phrases are kept whole if any size allows it; only then are they split by character."""
    for split in (False, True):
        for size in range(start, minimum - 1, -2):
            f = font(role, text, size, brand_font)
            lines, lh = wrap(draw, text, f, box_w, split), round(size * 1.08)
            fits = all(draw.textlength(l, font=f) <= box_w for l in lines)
            if fits and len(lines) <= max_lines and len(lines) * lh <= box_h:
                return f, lines, size, lh
    f = font(role, text, minimum, brand_font)
    return f, wrap(draw, text, f, box_w)[:max_lines], minimum, round(minimum * 1.08)


# ------------------------------------------------------------------ photo placement
def edge_colour(img: Image.Image, side: str) -> tuple[int, int, int]:
    w, h = img.size
    strip = {"top": (0, 0, w, 6), "bottom": (0, h - 6, w, h), "left": (0, 0, 6, h), "right": (w - 6, 0, w, h)}[side]
    return tuple(round(c) for c in ImageStat.Stat(img.crop(strip)).median)


def place(src: Image.Image, W: int, H: int, cx: float, cy: float, scale: float) -> Image.Image:
    """Put the (centred) product at (cx, cy) of a W×H frame, scaled so the source is `scale`×H tall.
    Uncovered frame is filled with the photo's own edge colours, blended vertically."""
    s = scale * H / src.height
    img = src.resize((round(src.width * s), round(src.height * s)), Image.LANCZOS)
    x, y = round(cx * W - img.width / 2), round(cy * H - img.height / 2)
    top, bottom = edge_colour(img, "top"), edge_colour(img, "bottom")
    canvas = Image.new("RGB", (W, H))
    for row in range(H):  # seamless ground: top colour above the photo, bottom colour below
        t = min(1, max(0, (row - y) / max(img.height, 1)))
        canvas.paste(tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)), (0, row, W, row + 1))
    edge = max(2, round(min(img.size) * 0.04))       # feather the photo's edges into the ground
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rectangle((edge, edge, img.width - edge, img.height - edge), fill=255)
    canvas.paste(img, (x, y), mask.filter(ImageFilter.GaussianBlur(edge / 2)))
    return canvas


def gradient(canvas: Image.Image, colour, box, axis: str, a0: float, a1: float, solid_until: float = 0.0) -> None:
    """Brand-colour scrim over `box`, opacity a0 → a1 along `axis` ('x' or 'y'); fully solid for
    the first `solid_until` of the run, so the brand colour exists un-blended somewhere."""
    x0, y0, x1, y1 = box
    n = (x1 - x0) if axis == "x" else (y1 - y0)
    alpha = Image.new("L", (x1 - x0, y1 - y0))
    d = ImageDraw.Draw(alpha)
    for i in range(n):
        t = i / max(n - 1, 1)
        a = a0 if t <= solid_until else a0 + (a1 - a0) * ((t - solid_until) / max(1 - solid_until, 1e-6)) ** 1.4
        if axis == "x":
            d.line([(i, 0), (i, y1 - y0)], fill=round(255 * a))
        else:
            d.line([(0, i), (x1 - x0, i)], fill=round(255 * a))
    canvas.paste(Image.new("RGB", alpha.size, colour), (x0, y0), alpha)


# ------------------------------------------------------------------ pieces
def paste_logo(canvas, path: Path, height: int, x: int, y: int):
    logo = Image.open(path).convert("RGBA")
    logo = logo.resize((round(logo.width * height / logo.height), height), Image.LANCZOS)
    canvas.paste(logo, (x, y), logo)
    return (x, y, logo.width, logo.height), logo


def draw_lines(draw, lines, f, lh, x, y, colour, align="left", box_w=0):
    for line in lines:
        lx = x + (box_w - draw.textlength(line, font=f)) / 2 if align == "center" else x
        draw.text((lx, y), line, font=f, fill=colour)
        y += lh
    return y


def button(draw, text, x, y, size, bg, fg, align="left", box_w=0):
    f = font("button", text, size)
    w = draw.textlength(text, font=f)
    pad_x, h = size * 1.1, size * 2.3
    bx = x + (box_w - (w + 2 * pad_x)) / 2 if align == "center" else x
    draw.rounded_rectangle((bx, y, bx + w + 2 * pad_x, y + h), radius=h / 2, fill=bg)
    draw.text((bx + pad_x, y + h / 2), text, font=f, fill=fg, anchor="lm")
    return y + h


def mean_colour(img: Image.Image, box) -> tuple[int, int, int]:
    x0, y0, x1, y1 = (max(0, round(v)) for v in box)
    return tuple(round(c) for c in ImageStat.Stat(img.crop((x0, y0, max(x0 + 1, x1), max(y0 + 1, y1))).convert("RGB")).mean)


def layout_for(w: int, h: int) -> str:
    r = w / h
    return "split" if r >= 1.3 else "story" if r <= 0.75 else "square"


def cover(src: Image.Image, W: int, H: int, fy: float = 0.42) -> Image.Image:
    """Fill the frame, cropping evenly left/right and keeping faces (upper part) when cropping height."""
    s = max(W / src.width, H / src.height)
    img = src.resize((round(src.width * s), round(src.height * s)), Image.LANCZOS)
    x, y = (img.width - W) // 2, round((img.height - H) * fy)
    return img.crop((x, y, x + W, y + H))


def pill(canvas, text, x, y, size, bg, fg, right=False):
    """A small label (disclosure, AI-generated). Returns its text so checks know what was drawn."""
    draw = ImageDraw.Draw(canvas)
    f = font("small", text, size)
    w, h = draw.textlength(text, font=f) + size * 1.2, size * 1.9
    x0 = x - w if right else x
    draw.rounded_rectangle((x0, y, x0 + w, y + h), radius=h / 2, fill=bg)
    draw.text((x0 + size * 0.6, y + h / 2), text, font=f, fill=fg, anchor="lm")
    return text


# ------------------------------------------------------------------ the ad
def render_static(source: Image.Image, fmt: dict, brand: dict, partner: dict | None,
                  message: str, cta: str | None, disclaimers: list[str], root: Path,
                  safe_zone: float = 0.06, standard: dict | None = None,
                  meta: dict | None = None) -> tuple[Image.Image, dict, Image.Image | None]:
    """Returns (creative, layout, logo). layout + logo let brand_check verify the pixels.
    `standard` is the creative type from creative_standards.yaml; its treatment picks the finish.
    `meta` (kicker, sub-label, tag) is only read by the editorial finish."""
    if (standard or {}).get("treatment", {}).get("layout") == "editorial":
        return render_editorial(source, fmt, brand, partner, message, cta, disclaimers, root, safe_zone, standard, meta or {})
    W, H = fmt["width"], fmt["height"]
    treatment = (standard or {}).get("treatment", {})
    family = treatment.get("layout", "brand")
    colors = brand["assets"]["colors"]
    primary, text_rgb = hex_rgb(colors["primary"]), hex_rgb(colors["text"])
    brand_font = brand["assets"].get("font")
    kind, m = layout_for(W, H), round(min(W, H) * max(safe_zone, 0.06))
    unit = min(W, H)
    brand_sample, centre_in = None, None

    # ── 1. the picture, and where the words go (x, y, w, h)
    if family == "native":                        # UGC: the photo is the post; no brand panel
        canvas = cover(source, W, H)
        cap_w = round(W * (0.78 if kind == "story" else 0.62 if kind == "square" else 0.40))
        text_box = (m + round(unit * 0.03), round(H * (0.66 if kind == "story" else 0.68)), cap_w - round(unit * 0.06), round(H * 0.16))
        align = "left"
    elif family == "photo":                       # influencer: photo-led, brand only at the bottom
        # a landscape portrait cropped to a tall frame loses the product held beside the face:
        # in that case fit the whole photo across the width instead, and let the brand area sit below
        loses = 1 - (source.height / source.width) * (W / H)
        band = 0.40 if kind != "split" else 0.46
        if loses > 0.3:
            fit_scale = (W / source.width) * source.height / H
            canvas = place(source, W, H, cx=0.5, cy=0.13 + fit_scale / 2, scale=fit_scale)
            band = 1 - (0.13 + fit_scale) + 0.06       # brand area starts where the photo ends (short fade)
        else:
            canvas = cover(source, W, H)
        gradient(canvas, primary, (0, round(H * (1 - band)), W, H), "y", 0.0, 1.0)
        canvas.paste(primary, (0, H - round(H * (band - 0.06 if loses > 0.3 else band * 0.64)), W, H))   # solid under the text
        text_top = 1 - band + 0.09 if loses > 0.3 else 1 - band * 0.62
        text_box = (m, round(H * text_top), round(W * (0.86 if kind == "story" else 0.62)), round(H * min(band * 0.36, 0.14)))
        centre_in = (round(H * text_top), round(H * 0.80)) if loses > 0.3 else None   # headline + button, centred
        align, brand_sample = ("center" if kind == "story" else "left"), (3, H - 3)
        if kind == "story":
            text_box = (m, text_box[1], W - 2 * m, text_box[3])
    elif family == "poster":                      # the message is the hero
        if kind == "split":
            canvas = place(source, W, H, cx=0.78, cy=0.55, scale=0.86)
            gradient(canvas, primary, (0, 0, round(W * 0.66), H), "x", 1.0, 0.0, solid_until=0.86)
            text_box = (m, round(H * 0.22), round(W * 0.56) - m, round(H * 0.50))
        else:
            canvas = place(source, W, H, cx=0.5, cy=0.80 if kind == "story" else 0.82, scale=0.46 if kind == "story" else 0.52)
            top = round(H * (0.52 if kind == "story" else 0.50))
            canvas.paste(primary, (0, 0, W, top))
            gradient(canvas, primary, (0, top, W, top + round(H * 0.10)), "y", 1.0, 0.0)
            text_box = (m, round(H * (0.17 if kind == "story" else 0.15)), W - 2 * m, round(H * (0.24 if kind == "story" else 0.26)))
        align, brand_sample = "left", (3, 3)
    elif kind == "square":
        canvas = place(source, W, H, cx=0.73, cy=0.54, scale=1.12)
        # solid behind the whole text column (white on brand colour must clear 4.5:1), then fade
        gradient(canvas, primary, (0, 0, round(W * 0.70), H), "x", 1.0, 0.0, solid_until=0.68)
        text_box = (m, round(H * 0.30), round(W * 0.46) - m, round(H * 0.42))
        align, brand_sample = "left", (3, H // 2)
    elif kind == "story":
        canvas = place(source, W, H, cx=0.5, cy=0.57, scale=0.62)
        gradient(canvas, primary, (0, 0, W, round(H * 0.42)), "y", 1.0, 0.0, solid_until=0.80)
        gradient(canvas, primary, (0, round(H * 0.70), W, H), "y", 0.0, 1.0)
        top = round(H * 0.13)                     # Stories UI covers ~13% at the top
        text_box = (m, top + round(H * 0.06), W - 2 * m, round(H * 0.15))
        align, brand_sample = "center", (W - 3, 3)
    else:  # split
        panel = round(W * 0.42)
        canvas = place(source, W, H, cx=0.71, cy=0.52, scale=1.0)
        gradient(canvas, primary, (0, 0, panel + round(W * 0.10), H), "x", 1.0, 0.0, solid_until=panel / (panel + W * 0.10))
        text_box = (m, round(H * 0.30), panel - 2 * m, round(H * 0.36))
        align = "left"
        brand_sample = (3, H - 3)

    canvas = canvas.convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    top_y = round(H * 0.13) - round(unit * 0.06) - round(H * 0.015) if kind == "story" else m

    # ── 2. logo (+ "× partner"), except on an organic post
    logo_box = logo_img = partner_box = None
    logo_h = round(unit * (0.075 if kind != "story" else 0.06))
    if family != "native":
        logo_box, logo_img = paste_logo(canvas, root / brand["assets"]["logo"], logo_h, m, top_y)
        if partner and partner.get("assets", {}).get("logo"):
            xf = font("small", "×", round(logo_h * 0.55))
            xx = m + logo_box[2] + round(logo_h * 0.35)
            draw.text((xx, top_y + logo_h / 2), "×", font=xf, fill=(255, 255, 255) if family == "photo" else text_rgb, anchor="lm")
            partner_box, _ = paste_logo(canvas, root / partner["assets"]["logo"], round(logo_h * 0.72),
                                        xx + round(logo_h * 0.55), top_y + round(logo_h * 0.14))

    # ── 3. labels the standard requires: disclosure, and AI-generated for a generated person
    label = synthetic = None
    lsize = max(13, round(unit * 0.024))
    if treatment.get("label"):
        ly = top_y if family == "native" else top_y + logo_h + round(unit * 0.02)
        label = pill(canvas, treatment["label"], m, ly, lsize, (17, 17, 17), (255, 255, 255))
    if (standard or {}).get("rules", {}).get("people"):
        synthetic = pill(canvas, "AI-generated", W - m, top_y, lsize, (255, 255, 255), (17, 17, 17), right=True)

    # ── 4. headline (a caption sticker on a native post)
    x, y, bw, bh = text_box
    if family == "native":
        start, minimum, role, colour = round(unit * 0.052), round(unit * 0.03), "button", (17, 17, 17)
    elif family == "poster":
        start, minimum, role, colour = round(unit * 0.16), round(unit * 0.06), "headline", text_rgb
    else:
        start = round(unit * (0.115 if kind == "square" else 0.10 if kind == "split" else 0.105))
        if family == "photo":
            start = round(unit * 0.085)
        minimum, role, colour = round(unit * 0.045), "headline", text_rgb
    f, lines, size, lh = fit(draw, message, role, bw, bh, start, minimum, brand_font)
    block_h = len(lines) * lh
    bsize = max(16, round(unit * (0.046 if kind == "story" else 0.034)))
    if kind == "story" and family == "brand":
        y = y + (bh - block_h) // 2
    elif centre_in:                               # centre headline + button in the space below the photo
        group = block_h + (round(size * 0.55) + bsize * 2.3 if cta and treatment.get("cta", True) else 0)
        y = centre_in[0] + max(0, (centre_in[1] - centre_in[0] - group) // 2)
    if family == "native":                        # white caption card behind the words
        pad = round(size * 0.55)
        card_w = max(draw.textlength(l, font=f) for l in lines) + 2 * pad
        draw.rounded_rectangle((x - pad, y - pad, x - pad + card_w, y + block_h + pad * 0.6), radius=round(size * 0.45), fill=(255, 255, 255))
    text_bg = mean_colour(canvas, (x, y, x + bw if family != "native" else x + 4, y + block_h))
    end = draw_lines(draw, lines, f, lh, x, y, colour, align, bw)

    # ── 5. button
    if cta and treatment.get("cta", True):
        by = round(H * 0.80) if (kind == "story" and family == "brand") else end + round(size * 0.55)
        button(draw, cta, x, by, bsize, text_rgb, primary, align, bw)

    # ── 6. disclaimers, small, at the bottom of the text side
    if disclaimers and family != "native":
        dsize = max(13, round(unit * 0.02))
        dy = H - m - dsize * 1.3 * len(disclaimers)
        for d in disclaimers:
            df = font("small", d, dsize)
            dx = x + (bw - draw.textlength(d, font=df)) / 2 if align == "center" else x
            draw.text((dx, dy), d, font=df, fill=text_rgb)
            dy += dsize * 1.3

    layout = {
        "kind": kind, "family": family, "size": (W, H), "logo_box": logo_box, "partner_box": partner_box,
        "band_color": primary, "brand_sample": brand_sample, "text_color": colour, "text_bg": text_bg,
        "headline_font_size": size, "headline_lines": len(lines), "min_headline": minimum,
        "label": label, "synthetic_label": synthetic,
    }
    return canvas.convert("RGB"), layout, logo_img


# ------------------------------------------------------------------ editorial
# A quieter, premium finish: deep brand-tinted ground, the photo standing as a print on a
# perspective line-grid floor, a serif headline whose last line is italic, mono labels.
# Every colour comes from the brand config (primary → ground + floor, accent → rule + italic).
EDITORIAL_FONTS = {
    ("serif", "latin"): [("/System/Library/Fonts/Supplemental/Georgia.ttf", 0), ("/usr/share/fonts/truetype/freefont/FreeSerif.ttf", 0),
                         ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", 0)],
    ("italic", "latin"): [("/System/Library/Fonts/Supplemental/Georgia Italic.ttf", 0), ("/usr/share/fonts/truetype/freefont/FreeSerifItalic.ttf", 0),
                          ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", 0)],
    ("serif", "cjk"): [("/System/Library/Fonts/ヒラギノ明朝 ProN.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 0)],
    ("italic", "cjk"): [("/System/Library/Fonts/ヒラギノ明朝 ProN.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 0)],
    ("mono", "latin"): [("/System/Library/Fonts/Menlo.ttc", 0), ("/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf", 0),
                        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0)],
    ("mono", "cjk"): [("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0)],
}


def efont(role: str, text: str, size: int) -> ImageFont.ImageFont:
    for path, index in EDITORIAL_FONTS[(role, "cjk" if _is_cjk(text) else "latin")] + [FALLBACK]:
        if Path(path).exists():
            return ImageFont.truetype(path, size, index=index)
    return ImageFont.load_default(size)


def _mix(a, b, t: float):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def spaced(draw, xy, text: str, f, fill, tracking: float) -> float:
    """Letterspaced text (mono labels). Returns the x where it ends."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=f, fill=fill)
        x += draw.textlength(ch, font=f) + tracking
    return x - tracking


def headline_lines(draw, message: str, size: int, box_w: int) -> list[str]:
    """Two (or more) lines; the last is set in italic. Latin gets a closing full stop."""
    text = message.strip()
    if not _is_cjk(text) and text[-1].isalnum():
        text += "."
    f = efont("serif", text, size)
    lines = wrap(draw, text, f, box_w)
    if len(lines) == 1:                          # force the editorial two-line rhythm
        units, joiner = _units(draw, text, f, box_w, split=False)
        if len(units) > 1:
            best = min(range(1, len(units)), key=lambda k: abs(draw.textlength(joiner.join(units[:k]), font=f)
                                                               - draw.textlength(joiner.join(units[k:]), font=f)))
            lines = [joiner.join(units[:best]), joiner.join(units[best:])]
    return lines


def _stand_cutout(canvas, rgba, W, H, unit, kind, cx, card_h, base):
    """Composite a cut-out product (RGBA) standing at `base` on the floor: contact shadow, faint
    reflection, then the product. Sized from the card slot so the text column stays clear."""
    # edge clean-up at source resolution: the model's matte is upsampled from ~320 px, so its
    # contour is stair-stepped and carries a fringe of studio colour. Blur it, then re-cut the
    # contour steeply a little inside the 50% line: smooth edge, no halo.
    r = max(rgba.size) / 300
    alpha = rgba.getchannel("A").filter(ImageFilter.GaussianBlur(r)).point(lambda v: max(0, min(255, round((v - 150) * 255 / 50))))
    box = alpha.getbbox()
    rgba = rgba.copy()
    rgba.putalpha(alpha)
    obj = rgba.crop(box)
    max_h = card_h * (1.0 if kind == "story" else 0.90)
    max_w = W * (0.62 if kind == "story" else 0.40 if kind == "square" else 0.36)
    s = min(max_h / obj.height, max_w / obj.width)
    obj = obj.resize((max(1, round(obj.width * s)), max(1, round(obj.height * s))), Image.LANCZOS)
    a = obj.getchannel("A")
    ow, oh = obj.size
    x0, y0 = round(cx * W - ow / 2), base - oh
    x0 = min(x0, W - ow - round(unit * 0.04))
    # contact shadow: a wide soft pool plus a tight dark line where the product meets the floor
    foot = a.crop((0, round(oh * 0.94), ow, oh)).getbbox() or (0, 0, ow, 1)
    fx0, fx1 = x0 + foot[0], x0 + foot[2]
    fw = fx1 - fx0
    pool = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(pool).ellipse((fx0 - fw * 0.22, base - unit * 0.020, fx1 + fw * 0.30, base + unit * 0.034), fill=(0, 0, 0, 150))
    canvas.alpha_composite(pool.filter(ImageFilter.GaussianBlur(unit * 0.024)))
    tight = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(tight).ellipse((fx0 - fw * 0.02, base - unit * 0.011, fx1 + fw * 0.02, base + unit * 0.010), fill=(0, 0, 0, 235))
    canvas.alpha_composite(tight.filter(ImageFilter.GaussianBlur(unit * 0.006)))
    refl_h = min(round(oh * 0.26), H - base - 2)                  # faint reflection in the glossy floor
    if refl_h > 4:
        refl = obj.crop((0, oh - refl_h, ow, oh)).transpose(Image.FLIP_TOP_BOTTOM)
        fade = Image.linear_gradient("L").resize((ow, refl_h)).point(lambda v: round((255 - v) * 0.20))
        refl.putalpha(ImageChops.multiply(refl.getchannel("A"), fade))
        canvas.alpha_composite(refl.filter(ImageFilter.GaussianBlur(unit * 0.002)), (x0, base + 1))
    canvas.alpha_composite(obj, (x0, y0))


def render_editorial(source, fmt, brand, partner, message, cta, disclaimers, root, safe_zone, standard, meta):
    W, H = fmt["width"], fmt["height"]
    colors = brand["assets"]["colors"]
    primary, accent, text_rgb = hex_rgb(colors["primary"]), hex_rgb(colors.get("accent", colors["text"])), hex_rgb(colors["text"])
    kind, unit = layout_for(W, H), min(W, H)
    m = round(unit * max(safe_zone, 0.085))
    ground = _mix((0, 0, 0), primary, 0.30)                      # deep, hue-biased brand ground
    muted = _mix(ground, text_rgb, 0.58)
    S = 2                                                         # supersample the drawing layer

    # ── geometry per ratio: horizon, the print (card) and the text column
    if kind == "story":
        horizon, card_h, card_cx, base_t = 0.71, 0.33, 0.5, 0.26
        col = (m, round(H * 0.155), W - 2 * m)
        logo_y = round(H * 0.075)
    elif kind == "split":
        horizon, card_h, card_cx, base_t = 0.60, 0.70, 0.70, 0.42
        col = (round(m * 1.2), round(H * 0.25), round(W * 0.47) - m)
        logo_y = round(m * 0.9)
    else:
        horizon, card_h, card_cx, base_t = 0.64, 0.54, 0.735, 0.40
        col = (m, round(H * 0.235), round(W * 0.52) - m)
        logo_y = m
    yh = round(H * horizon)

    # ── 1. ground + floor
    canvas = Image.new("RGB", (W, H), ground)
    d0 = ImageDraw.Draw(canvas)
    top = _mix(ground, (0, 0, 0), 0.25)
    for row in range(yh):                                         # sky: a touch darker at the top
        d0.line([(0, row), (W, row)], fill=_mix(top, ground, row / max(yh - 1, 1)))
    solid = 0.06                                                  # last 6% of the floor is pure brand colour
    for row in range(yh, H):
        t = (row - yh) / max(H - yh - 1, 1)
        d0.line([(0, row), (W, row)], fill=_mix(ground, primary, min(1.0, (t / (1 - solid)) ** 1.6)))

    # ── 2. perspective line grid on the floor (vanishing point above the print)
    grid = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    vx, vy = card_cx * W * S, (yh - H * 0.10) * S
    step = unit * 0.085 * S
    lw = max(1, round(unit / 1080 * S * 1.2))
    n = int(3 * W * S / step)
    for i in range(-n, n + 1):                                    # rays to the bottom edge
        bx = vx + i * step * 1.9
        gd.line([(vx, vy), (bx, H * S)], fill=accent + (52,), width=lw)
    depth = H - yh
    for k in range(1, 14):                                        # cross lines, closer together far away
        y = (yh + depth * (k / 13) ** 1.9) * S
        gd.line([(0, y), (W * S, y)], fill=accent + (round(14 + 26 * k / 13),), width=lw)
    gd.rectangle((0, 0, W * S, yh * S), fill=(0, 0, 0, 0))          # nothing above the horizon
    gd.line([(0, yh * S), (W * S, yh * S)], fill=accent + (60,), width=lw)
    grid = grid.resize((W, H), Image.LANCZOS)
    fade = Image.linear_gradient("L").resize((W, H - yh))          # lines fade in toward the viewer
    gmask = Image.new("L", (W, H), 255)
    gmask.paste(fade.point(lambda v: round(90 + 165 * v / 255)), (0, yh))
    grid.putalpha(ImageChops.multiply(grid.getchannel("A"), gmask))
    canvas = canvas.convert("RGBA")
    canvas.alpha_composite(grid)

    # ── 3. the product: cut out and standing on the floor (treatment.cutout), else the photo as a print
    base = yh + round((H - yh) * base_t)
    cut_note = None
    if (standard or {}).get("treatment", {}).get("cutout"):
        from .cutout import cutout
        rgba, info = cutout(source, root)
        if info["ok"]:
            cut_note = info["backend"]
            _stand_cutout(canvas, rgba, W, H, unit, kind, card_cx, round(H * card_h), base)
        else:
            cut_note = f"fallback ({info['backend']}: {info['reason']})"
    draw = ImageDraw.Draw(canvas)
    if cut_note is None or cut_note.startswith("fallback"):
        # the print: the product photo cropped to a portrait card, standing on the floor
        ch = round(H * card_h)
        cw = round(ch * 0.66)
        s = ch / source.height
        crop_w = round(cw / s)
        sx = (source.width - crop_w) // 2
        card = source.crop((sx, 0, sx + crop_w, source.height)).resize((cw, ch), Image.LANCZOS)
        cx0, cy0 = round(card_cx * W - cw / 2), base - ch
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        sd.ellipse((cx0 - cw * 0.10, base - unit * 0.018, cx0 + cw * 1.10, base + unit * 0.035), fill=(0, 0, 0, 150))
        sd.rectangle((cx0 + unit * 0.02, cy0 + unit * 0.04, cx0 + cw + unit * 0.02, base), fill=(0, 0, 0, 90))
        canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(unit * 0.022)))
        refl_h = min(round(ch * 0.22), H - base - 2)                  # faint reflection in the glossy floor
        if refl_h > 4:
            refl = card.crop((0, ch - refl_h, cw, ch)).transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA")
            ra = Image.linear_gradient("L").resize((cw, refl_h)).point(lambda v: round((255 - v) * 0.16))
            refl.putalpha(ra)
            canvas.alpha_composite(refl, (cx0, base + 2))
        canvas.paste(card, (cx0, cy0))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((cx0, cy0, cx0 + cw - 1, ch + cy0 - 1), outline=_mix(ground, accent, 0.45), width=max(1, round(unit / 1080)))

    # ── 4. masthead: logo (+ × partner) and a small mono tag
    x0 = col[0]
    logo_h = round(unit * (0.050 if kind == "story" else 0.056))
    logo_box, logo_img = paste_logo(canvas, root / brand["assets"]["logo"], logo_h, x0, logo_y)
    tx, partner_box = x0 + logo_box[2], None
    if partner and partner.get("assets", {}).get("logo"):
        xf = efont("mono", "×", round(logo_h * 0.5))
        draw.text((tx + logo_h * 0.35, logo_y + logo_h / 2), "×", font=xf, fill=muted, anchor="lm")
        partner_box, _ = paste_logo(canvas, root / partner["assets"]["logo"], round(logo_h * 0.72),
                                    round(tx + logo_h * 0.85), logo_y + round(logo_h * 0.14))
        tx = partner_box[0] + partner_box[2]
    msize = max(12, round(unit * 0.019))
    mf = efont("mono", "A", msize)
    tag = (meta.get("tag") or brand.get("name", "")).upper()
    draw.line([(tx + logo_h * 0.45, logo_y + logo_h * 0.2), (tx + logo_h * 0.45, logo_y + logo_h * 0.8)], fill=muted, width=1)
    spaced(draw, (tx + logo_h * 0.75, logo_y + logo_h / 2 - msize * 0.62), tag, mf, muted, msize * 0.22)

    # ── 5. accent rule + kicker
    x, y, bw = col
    rule_w = round(unit * 0.06)
    draw.rectangle((x, y, x + rule_w, y + max(2, round(unit * 0.003))), fill=accent)
    y += round(unit * 0.03)
    kicker = meta.get("kicker", "").upper()
    if kicker:
        spaced(draw, (x, y), kicker, mf, accent, msize * 0.32)
        y += round(msize * 2.4)

    # ── 6. headline: serif, last line italic in the accent colour
    start = round(unit * (0.105 if kind == "story" else 0.112 if kind == "square" else 0.10))
    minimum = round(unit * 0.045)
    for max_lines in (2, 3):                                      # two lines if any size allows it
        size = start
        while size > minimum:
            lines = headline_lines(draw, message, size, bw)
            fonts = [efont("italic" if i == len(lines) - 1 and len(lines) > 1 else "serif", l, size) for i, l in enumerate(lines)]
            if len(lines) <= max_lines and all(draw.textlength(l, font=f) <= bw for l, f in zip(lines, fonts)):
                break
            size -= 2
        if size > minimum:
            break
    lh = round(size * (1.18 if _is_cjk(message) else 1.04))
    head_top = y
    for i, (line, f) in enumerate(zip(lines, fonts)):
        italic = i == len(lines) - 1 and len(lines) > 1
        draw.text((x - round(size * 0.04), y), line, font=f, fill=accent if italic else text_rgb)
        y += lh
    text_bg = mean_colour(canvas, (x, head_top, x + bw, y))
    worst = min((text_rgb, accent) if len(lines) > 1 else (text_rgb,), key=lambda c: _contrast(c, text_bg))

    # ── 7. sub-label: product · market, muted letterspaced mono
    y += round(size * 0.30)
    sub = meta.get("sub", "").upper()
    if sub:
        ssize = msize
        while ssize > 11 and draw.textlength(sub, font=efont("mono", sub, ssize)) + len(sub) * ssize * 0.28 > bw:
            ssize -= 1
        spaced(draw, (x, y), sub, efont("mono", sub, ssize), muted, ssize * 0.28)
        y += round(ssize * 1.2)

    # ── 8. call to action: words and a hairline, not a button
    if cta and (standard or {}).get("treatment", {}).get("cta", True):
        csize = max(16, round(unit * 0.030))
        cf = efont("serif", cta, csize)
        label = f"{cta}  →"
        cy = y + round(unit * 0.07) if kind == "story" else H - m - round(csize * 1.6) - (round(msize * 1.5) * len(disclaimers))
        draw.text((x, cy), label, font=cf, fill=text_rgb)
        uw = draw.textlength(label, font=cf)
        draw.line([(x, cy + csize * 1.35), (x + uw, cy + csize * 1.35)], fill=accent, width=max(1, round(unit / 700)))

    # ── 9. disclaimers, small, muted, bottom of the text side
    if disclaimers:
        dy = H - m - round(msize * 1.5) * len(disclaimers) + (round(msize * 0.3) if kind != "story" else 0)
        for dtext in disclaimers:
            draw.text((x, dy), dtext, font=efont("mono", dtext, msize), fill=_mix(ground, text_rgb, 0.85))
            dy += round(msize * 1.5)

    # a pixel the layout guarantees is pure brand colour: the floor's solid foreground
    out = canvas.convert("RGB")
    sample = None
    for sxp in range(W - 3, 2, -7):
        p = out.getpixel((sxp, H - 3))
        if max(abs(a - b) for a, b in zip(p, primary)) <= 2:
            sample = (sxp, H - 3)
            break

    layout = {
        "kind": kind, "family": "editorial", "size": (W, H), "logo_box": logo_box, "partner_box": partner_box,
        "band_color": primary, "brand_sample": sample or (W - 3, H - 3), "text_color": worst, "text_bg": text_bg,
        "headline_font_size": size, "headline_lines": len(lines), "min_headline": minimum,
        "label": None, "synthetic_label": None,
    }
    if cut_note:
        layout["cutout"] = cut_note
    return out, layout, logo_img


def _contrast(a, b) -> float:
    def lum(rgb):
        c = [v / 255 for v in rgb]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)

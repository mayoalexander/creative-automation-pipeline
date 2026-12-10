"""Background removal ("cutout"): lift the product off its studio background as an RGBA image.

Pluggable like the image providers (providers.py). A backend is anything with a `name` and
`remove(img) -> RGBA`:

    rembg    u2net salient-object model, local (optional: `pip install rembg onnxruntime`)
    border   no dependencies beyond Pillow. Models the background from the photo's own border
             colours, keeps what differs, takes the largest piece, feathers the edge. Good for
             an opaque product on a plain or softly graded studio ground; it cannot tell a prop
             that touches the product (a plinth, a lime) from the product.
    api      stub for a hosted service (Photoshop/Firefly "remove background", remove.bg).
             The HTTP shape is documented on the class; it is never called by the tests.

`cutout(img, root)` picks a backend (CUTOUT_BACKEND env, else rembg if importable, else border),
caches the result next to the generated-image cache keyed by a hash of the pixels + backend, and
judges the mask. A poor mask is reported (`ok: False` + reason) so the caller can fall back to
the uncut photo and say so, never silently.
"""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

log = logging.getLogger(__name__)

CACHE_DIR = "assets/generated/_cutouts"
MIN_COVER, MAX_COVER, MAX_BORDER = 0.08, 0.85, 0.50     # the "is this mask usable" rule


# ------------------------------------------------------------------ backends
class BorderBackend:
    """Dependency-free. Background = what looks like the border and is connected to it."""
    name = "border"

    def __init__(self, threshold: int = 26, work: int = 420):
        self.threshold, self.work = threshold, work

    def remove(self, img: Image.Image) -> Image.Image:
        rgb = img.convert("RGB")
        s = min(1.0, self.work / max(rgb.size))
        small = rgb.resize((max(8, round(rgb.width * s)), max(8, round(rgb.height * s))), Image.LANCZOS)
        small = small.filter(ImageFilter.GaussianBlur(1))
        w, h = small.size
        # two background models: each row interpolated between its left and right border
        # colour, each column between its top and bottom. A pixel is background if it is
        # close to either (handles horizontal and vertical studio gradients).
        k = max(2, w // 60)
        lr = Image.new("RGB", (2, h))
        lr.paste(small.crop((0, 0, k, h)).resize((1, h), Image.BOX), (0, 0))
        lr.paste(small.crop((w - k, 0, w, h)).resize((1, h), Image.BOX), (1, 0))
        tb = Image.new("RGB", (w, 2))
        tb.paste(small.crop((0, 0, w, k)).resize((w, 1), Image.BOX), (0, 0))
        tb.paste(small.crop((0, h - k, w, h)).resize((w, 1), Image.BOX), (0, 1))

        def dist(model: Image.Image) -> Image.Image:
            r, g, b = ImageChops.difference(small, model.resize((w, h), Image.BILINEAR)).split()
            return ImageChops.lighter(ImageChops.lighter(r, g), b)

        d = ImageChops.darker(dist(lr), dist(tb))
        t = self.threshold
        fg = d.point(lambda v: 255 if v > t else 0)
        fg = fg.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))      # drop specks
        # background = not-foreground reachable from the border (so holes inside stay product)
        pad = Image.new("L", (w + 2, h + 2), 0)
        pad.paste(fg, (1, 1))
        ImageDraw.floodfill(pad, (0, 0), 128)
        fg = pad.crop((1, 1, w + 1, h + 1)).point(lambda v: 0 if v == 128 else 255)
        fg = _largest_component(fg)
        mask = fg.resize(rgb.size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(max(1.0, 0.8 / s)))
        mask = mask.point(lambda v: max(0, min(255, round((v - 110) * 255 / 110))))    # pull the edge inward
        out = rgb.convert("RGBA")
        out.putalpha(mask)
        return out


def _largest_component(mask: Image.Image, limit: int = 200) -> Image.Image:
    """Keep the biggest connected white region of an L mask (Pillow only: label by flood fill)."""
    work, best, n = mask.copy(), (0, None), 0
    px = work.load()
    w, h = work.size
    for y in range(h):
        for x in range(w):
            if px[x, y] == 255 and n < limit:
                n += 1
                ImageDraw.floodfill(work, (x, y), 100)          # visit this component
                comp = work.point(lambda v: 255 if v == 100 else 0)
                area = comp.histogram()[255]
                if area > best[0]:
                    best = (area, comp)
                work = work.point(lambda v: 50 if v == 100 else v)   # mark as seen
                px = work.load()
    return best[1] if best[1] is not None else mask


class RembgBackend:
    """u2net through rembg. The model (~170 MB) downloads to ~/.u2net on first use."""
    name = "rembg"
    _session = None

    @staticmethod
    def available() -> bool:
        try:
            import rembg  # noqa: F401
            return True
        except Exception:
            return False

    def remove(self, img: Image.Image) -> Image.Image:
        from rembg import new_session, remove
        if RembgBackend._session is None:
            RembgBackend._session = new_session("u2net")
        return remove(img.convert("RGB"), session=RembgBackend._session, post_process_mask=True).convert("RGBA")


class ApiBackend:
    """Stub slot for a hosted remover. Not wired, never called in tests. Two known shapes:

    remove.bg
        POST https://api.remove.bg/v1.0/removebg
        headers  X-Api-Key: $REMOVE_BG_API_KEY
        form     image_file=@photo.png  size=auto  format=png
        200      body is the PNG with alpha.  402 = out of credits, 429 = rate limited.

    Adobe Photoshop API (Firefly Services) "remove background"  (async job)
        POST https://ims-na1.adobelogin.com/ims/token/v3     client_credentials -> access_token
        POST https://image.adobe.io/v2/remove-background
        headers  Authorization: Bearer <token>   x-api-key: $FIREFLY_CLIENT_ID
        json     {"image": {"source": {"url": "<pre-signed GET url>"}}, "mode": "cutout",
                  "output": {"mediaType": "image/png"}}
        202      {"jobId": ..., "statusUrl": ...}; poll statusUrl until status == "succeeded",
                 then GET the result image url. Input and output live in cloud storage, so this
                 needs a bucket with pre-signed URLs. Check the current API reference before wiring.
    """
    name = "api"

    def remove(self, img: Image.Image) -> Image.Image:
        raise NotImplementedError("the API cutout backend is a documented stub; use rembg or border")


BACKENDS = {"border": BorderBackend, "rembg": RembgBackend, "api": ApiBackend}


def get_backend(name: str | None = None):
    name = name or os.environ.get("CUTOUT_BACKEND") or "auto"
    if name == "auto":
        name = "rembg" if RembgBackend.available() else "border"
    if name not in BACKENDS:
        raise ValueError(f"unknown cutout backend {name!r}; choose from {sorted(BACKENDS)}")
    return BACKENDS[name]()


# ------------------------------------------------------------------ public
def remove_background(img: Image.Image, backend=None) -> Image.Image:
    """The product on a transparent background (RGBA, same size as `img`)."""
    backend = backend if hasattr(backend, "remove") else get_backend(backend)
    try:
        return backend.remove(img)
    except Exception as e:                       # a model that fails to load must not stop a run
        if backend.name == "border":
            raise
        log.warning("cutout backend %s failed (%s); using border", backend.name, e)
        return BorderBackend().remove(img)


def mask_quality(rgba: Image.Image) -> dict:
    """Is this mask a product? Coverage of the frame and how much of the border it touches."""
    a = rgba.getchannel("A").point(lambda v: 255 if v > 128 else 0)
    w, h = a.size
    cover = a.histogram()[255] / (w * h)
    edge = sum(a.crop(box).histogram()[255] for box in ((0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h), (w - 1, 0, w, h)))
    border = edge / (2 * (w + h))
    reason = (f"covers {cover:.0%} of the frame (under {MIN_COVER:.0%})" if cover < MIN_COVER else
              f"covers {cover:.0%} of the frame (over {MAX_COVER:.0%})" if cover > MAX_COVER else
              f"touches {border:.0%} of the border" if border > MAX_BORDER else None)
    return {"ok": reason is None, "cover": round(cover, 3), "border": round(border, 3), "reason": reason}


def cutout(img: Image.Image, root: Path | None = None, backend=None) -> tuple[Image.Image, dict]:
    """(rgba, info). Cached under <root>/assets/generated/_cutouts by pixels + backend.
    info = {backend, cached, ok, cover, border, reason}."""
    backend = backend if hasattr(backend, "remove") else get_backend(backend)
    key = hashlib.sha256(img.convert("RGB").tobytes() + repr(img.size).encode()).hexdigest()[:16]
    path = Path(root) / CACHE_DIR / f"{key}-{backend.name}.png" if root else None
    if path and path.exists():
        rgba, cached = Image.open(path).convert("RGBA"), True
    else:
        rgba, cached = remove_background(img, backend), False
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            rgba.save(path)
    return rgba, {"backend": backend.name, "cached": cached, **mask_quality(rgba)}

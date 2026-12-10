"""Video: the `video` asset type. Opt-in (org.yaml#generators.video.enabled, or `run --video`).

    static creative ──► split into two layers
                          clean plate  (picture + brand panels, no type, no logo)
                          brand layer  (logo, partner logo, labels, headline, button, disclaimers)
    clean plate ──► VideoProvider.generate(image_path, prompt, seconds, ratio) ──► raw.mp4
    raw.mp4 + brand layer ──► brand_lock (ffmpeg overlay, pixel-exact) ──► <format>.mp4
    <format>.mp4 ──► video_checks (first/last frame logo, brand layer intact, duration, disclosure)
                          pass ─► built       fail ─► failed (the file is deleted, never shipped)

The model never sees the type or the logo, so it cannot redraw them wrong: they are composited back
on top of whatever it returns. The static frame already passed brand_check; the video checks prove the
composite kept it.

Providers mirror the image ones: `mock` (offline, ffmpeg slow push-in, free) and `fal` (any fal.ai
image-to-video model, key FAL_KEY), chained per creative type like image models.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageStat

from .checks import brand_check
from .providers import ProviderError, _post_json

log = logging.getLogger("video")

DEFAULTS = {"enabled": False, "provider": "mock", "seconds": 6, "fps": 24, "cost_usd_per_second": 0.0,
            "models": [], "models_by_creative": {}}
DEFAULT_LIMITS = {"min_seconds": 1, "max_seconds": 60}


def settings(cfg, enabled: bool | None = None) -> dict:
    """org.yaml#generators.video with defaults. `enabled` (the --video flag) overrides the file when given."""
    s = {**DEFAULTS, **((cfg.org.get("generators") or {}).get("video") or {})}
    if enabled:
        s["enabled"] = True
    return s


def options(cfg, campaign: dict, enabled: bool | None = None) -> dict:
    """What produce() needs for video in this run: the settings, the products, each channel's duration limits."""
    s = settings(cfg, enabled)
    return {**s, "products": {p["id"]: p for p in campaign["products"]},
            "limits_by_channel": {cid: {**DEFAULT_LIMITS, **(ch.get("video") or {})} for cid, ch in cfg.channels.items()}}


def video_deliverables(cfg, campaign: dict, plans) -> list:
    """Every video clip a run would make: one per (market, product, creative type, channel, format) whose
    channel asks for video. Legally blocked markets make none."""
    from .pipeline import deliverables
    return [d for p in plans if not p.blocked for prod in campaign["products"]
            for d in deliverables(cfg, campaign, p.ctx.id, prod) if d.asset_type == "video"]


def clip_cost(s: dict) -> float:
    """What one clip costs: seconds x the per-second price. The offline mock is free."""
    return 0.0 if s["provider"] == "mock" else round(float(s["seconds"]) * float(s.get("cost_usd_per_second") or 0), 4)


def has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _ff(*args: str) -> None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, text=True)
    if r.returncode:
        raise ProviderError(f"ffmpeg: {r.stderr.strip()[:300]}")


# ─────────────────────────────────────────────────────────── providers
class MockVideoProvider:
    """Offline and free: a slow push-in (Ken Burns) on the image. Same inputs, same clip."""
    name = "mock"

    def for_models(self, preferred: list[str]):
        return self

    def generate(self, image_path: Path, prompt: str, seconds: float, ratio: tuple[int, int], out: Path,
                 fps: int = 24) -> Path:
        w, h = ratio
        frames = max(1, round(seconds * fps))
        # zoom 1.00 -> 1.08 about the centre; render at 2x and scale down so the motion does not jitter
        zoom = f"1+0.08*on/{max(frames - 1, 1)}"
        vf = (f"scale={w * 2}:{h * 2},zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
              f":d={frames}:s={w}x{h}:fps={fps},format=yuv420p")
        _ff("-i", str(image_path), "-vf", vf, "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "18", str(out))
        return out


class FalVideoProvider:
    """Any fal.ai image-to-video model (Kling, Veo, ...) through its queue API. Key: FAL_KEY.
    Never called in tests. The image goes up as a data URI; the clip comes back as a URL we download."""
    name = "fal"
    QUEUE = "https://queue.fal.run"

    def __init__(self, model: str, api_key: str | None = None, poll_seconds: float = 3, timeout: float = 600):
        self.model, self.label = model, f"fal:{model}"
        self.api_key = api_key or os.environ.get("FAL_KEY", "")
        self.poll_seconds, self.timeout = poll_seconds, timeout
        if not self.api_key:
            raise ProviderError("FAL_KEY is not set (add it to .env or use the mock video provider)")

    def for_models(self, preferred: list[str]):
        chain = list(dict.fromkeys([*preferred, self.model]))
        return ChainVideoProvider([FalVideoProvider(m, self.api_key) for m in chain])

    def _req(self, url: str) -> dict:
        req = urllib.request.Request(url, headers={"Authorization": f"Key {self.api_key}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def generate(self, image_path: Path, prompt: str, seconds: float, ratio: tuple[int, int], out: Path,
                 fps: int = 24) -> Path:
        w, h = ratio
        aspect = "9:16" if h > w else "16:9" if w > h else "1:1"
        data_uri = "data:image/png;base64," + base64.b64encode(Path(image_path).read_bytes()).decode()
        job = _post_json(f"{self.QUEUE}/{self.model}",
                         {"prompt": prompt, "image_url": data_uri, "duration": str(round(seconds)), "aspect_ratio": aspect},
                         self.api_key, auth_scheme="Key")
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            status = self._req(job["status_url"]).get("status")
            if status == "COMPLETED":
                video_url = self._req(job["response_url"])["video"]["url"]
                urllib.request.urlretrieve(video_url, out)
                return out
            if status not in ("IN_QUEUE", "IN_PROGRESS"):
                raise ProviderError(f"{self.label}: {status}")
            time.sleep(self.poll_seconds)
        raise ProviderError(f"{self.label}: timed out after {self.timeout}s")


class ChainVideoProvider:
    """Try models in order; a refusal or error falls through to the next."""

    def __init__(self, providers: list):
        self.providers = providers
        self.name = getattr(providers[0], "label", providers[0].name)

    def generate(self, *args, **kw) -> Path:
        errors = []
        for p in self.providers:
            try:
                path = p.generate(*args, **kw)
                self.used = getattr(p, "label", p.name)
                return path
            except (ProviderError, OSError, KeyError) as e:
                errors.append(f"{getattr(p, 'label', p.name)}: {e}")
        raise ProviderError(" | ".join(errors))


def build_video_provider(s: dict, creative: str = "product", api_key: str | None = None):
    if s["provider"] == "mock":
        return MockVideoProvider()
    if s["provider"] == "fal":
        models = s.get("models") or ["fal-ai/kling-video/v2.1/standard/image-to-video"]
        preferred = (s.get("models_by_creative") or {}).get(creative, [])
        return FalVideoProvider(models[0], api_key).for_models([*preferred, *models[1:]]) \
            if preferred or len(models) > 1 else FalVideoProvider(models[0], api_key)
    raise ValueError(f"unknown video provider '{s['provider']}' (use mock or fal)")


# ─────────────────────────────────────────────────────────── prompt, layers, lock
def build_video_prompt(product: dict, ctx, creative: str = "product") -> str:
    """Like the image prompt: product + this market's audience + the brand's tone. Motion only; no type."""
    aud = ctx.market.get("audience", {})
    tone = ctx.brand.get("marketing", {}).get("tone", "")
    who = ", ".join(x for x in (aud.get("age", ""), ", ".join(aud.get("traits", []))) if x)
    motion = {"product": "slow push-in on the product, gentle light sweep across it",
              "influencer": "the creator turns the product slightly toward camera, natural small movement",
              "ugc": "handheld phone feel, slight natural sway",
              "poster": "slow push-in, background softly drifting"}.get(creative, "slow push-in")
    return (f"{product['name']} ({product.get('description', '')}). For {who} in {ctx.market['name']}. "
            f"Camera: {motion}. Mood: {tone}. Keep the product unchanged in shape, colour and label. "
            "No text, no letters, no logos, no watermarks, no new people.").strip()


def brand_layer(creative: Image.Image, base: Image.Image) -> Image.Image:
    """RGBA: the creative's pixels wherever it differs from the clean plate (logo, labels, type), else clear."""
    diff = ImageChops.difference(creative, base).convert("L").point(lambda v: 255 if v > 3 else 0)
    mask = diff.filter(ImageFilter.MaxFilter(5))               # keep anti-aliased edges
    layer = creative.convert("RGBA")
    layer.putalpha(mask)
    return layer


def brand_lock(raw: Path, layer_png: Path, size: tuple[int, int], out: Path) -> Path:
    w, h = size
    _ff("-i", str(raw), "-i", str(layer_png), "-filter_complex",
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[v];[v][1:v]overlay=0:0,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-an", str(out))
    return out


def probe_seconds(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return round(float(r.stdout.strip() or 0), 2)


def frame(path: Path, which: str, out: Path) -> Image.Image:
    """The first or last frame as an image."""
    if which == "last":                                  # decode the final second, keep overwriting: the last one stays
        _ff("-sseof", "-1", "-i", str(path), "-update", "1", "-q:v", "1", str(out))
    else:
        _ff("-i", str(path), "-frames:v", "1", str(out))
    return Image.open(out).convert("RGB")


# ─────────────────────────────────────────────────────────── checks
def video_checks(first: Image.Image, last: Image.Image, creative: Image.Image, layer: Image.Image, layout: dict,
                 logo, rules: dict, seconds: float, limits: dict) -> dict:
    results = {}
    for name, f in (("first", first), ("last", last)):
        if layout.get("logo_box"):                              # the same pixel check the static passed
            results[f"logo_{name}_frame"] = brand_check(f, layout, logo)["logo_present"]
        mask = layer.split()[-1]
        if mask.getbbox():                                      # every brand-layer pixel still where it was
            d = sum(ImageStat.Stat(ImageChops.difference(f, creative), mask).mean) / 3
            results[f"brand_layer_{name}_frame"] = {"pass": d < 10, "mean_pixel_diff": round(d, 1)}
    lo, hi = limits.get("min_seconds", 1), limits.get("max_seconds", 60)
    results["duration"] = {"pass": lo <= seconds <= hi, "seconds": seconds, "min": lo, "max": hi}
    if rules.get("disclosure"):                                 # drawn on the static, kept by the lock
        kept = results.get("brand_layer_last_frame", {"pass": False})["pass"]
        results["disclosure"] = {"pass": layout.get("label") == rules["disclosure"] and kept, "drawn": layout.get("label")}
    results["pass"] = all(v["pass"] for v in results.values() if isinstance(v, dict))
    return results


# ─────────────────────────────────────────────────────────── the generator
def generate_video(d, image: Image.Image, plan, root: Path, out: Path, opts: dict) -> dict:
    """Registered in pipeline.GENERATORS. Returns the fields to add to the deliverable's record."""
    from .pipeline import generate_static                         # the static this clip is made from
    if not has_ffmpeg():
        return {"status": "planned", "reason": "ffmpeg is not installed; video needs it to composite and check"}
    creative, layout, logo = generate_static(d, image, plan, root)
    base = layout.get("base") or creative
    product = opts["products"][d.product]
    prompt = build_video_prompt(product, plan.ctx, d.creative)
    provider = opts.get("provider_obj") or build_video_provider(opts, d.creative)
    size = (d.format["width"], d.format["height"])
    dest = out / d.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        base.save(tmp / "plate.png")
        layer = brand_layer(creative, base)
        layer.save(tmp / "layer.png")
        try:
            raw = provider.generate(tmp / "plate.png", prompt, float(opts["seconds"]), size, tmp / "raw.mp4",
                                    fps=int(opts.get("fps", 24)))
            brand_lock(raw, tmp / "layer.png", size, dest)
            first, last = frame(dest, "first", tmp / "first.png"), frame(dest, "last", tmp / "last.png")
        except ProviderError as e:
            dest.unlink(missing_ok=True)
            return {"status": "error", "error": str(e)}
        seconds = probe_seconds(dest)
        checks = video_checks(first, last, creative, layer, layout, logo, d.standard.get("rules", {}), seconds,
                              opts.get("limits_by_channel", {}).get(d.channel, DEFAULT_LIMITS))
    rec = {"prompt": prompt, "model": getattr(provider, "used", provider.name), "seconds": seconds,
           "cost_usd": clip_cost(opts), "render_seconds": round(time.time() - t0, 1), "brand_checks": checks}
    if not checks["pass"]:
        dest.unlink(missing_ok=True)                            # a failed clip is never shipped
        log.warning("[%s] video check failed: %s", d.path, {k: v for k, v in checks.items() if isinstance(v, dict) and not v["pass"]})
        return {"status": "failed", **rec}
    return {"status": "built", **rec}

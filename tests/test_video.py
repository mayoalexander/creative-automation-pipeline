"""Video generation: opt-in, priced against the budget, checked on its own frames. Offline (mock provider + ffmpeg)."""
import json
import shutil
from pathlib import Path

import pytest
import yaml

from engines.vanilla.costs import OverBudget
from engines.vanilla.ops import OPS, Context
from engines.vanilla.video import has_ffmpeg

ROOT = Path(__file__).resolve().parent.parent
CARLA = "carla@example.com"
needs_ffmpeg = pytest.mark.skipif(not has_ffmpeg(), reason="ffmpeg is not installed")


@pytest.fixture
def repo(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    shutil.copytree(ROOT / "assets", tmp_path / "assets", ignore=shutil.ignore_patterns("generated"))
    return tmp_path


def set_video(repo, **kw):
    f = repo / "config/org.yaml"
    org = yaml.safe_load(f.read_text())
    org["generators"]["video"].update(kw)
    f.write_text(yaml.safe_dump(org, allow_unicode=True, sort_keys=False))


def plan(repo):
    return json.loads((repo / "output/vanilla/spring-launch/plan.json").read_text())


def test_video_is_off_by_default_and_changes_nothing(repo):
    r = OPS["run"](Context(repo / "config", repo / "output", CARLA), campaign="spring-launch", provider="mock")
    t = r["totals"]
    assert t["built"] == 96 and t["planned"] == {"video": 96, "gif": 96} and "video" not in t
    assert not list((repo / "output").rglob("*.mp4"))
    e = OPS["estimate"](Context(repo / "config", repo / "output"), campaign="spring-launch", provider="mock")
    assert "video" not in e


@needs_ffmpeg
def test_video_on_builds_checked_clips_per_market_product_format(repo):
    set_video(repo, seconds=3, fps=6)                    # short and low frame rate: the checks are what is under test
    r = OPS["run"](Context(repo / "config", repo / "output", CARLA), campaign="spring-launch", provider="mock",
                   markets="us", video=True)
    t = r["totals"]
    assert t["planned"] == {"gif": 24} and t["video"]["built"] == 24 and t["video"]["failed"] == 0
    assert t["built"] == 48 and t["brand_checks_passed"] == 48
    clips = [i for i in plan(repo) if i["asset_type"] == "video"]
    for i in clips:
        assert (repo / "output/vanilla/spring-launch" / i["path"]).exists() and i["path"].endswith(".mp4")
        c = i["brand_checks"]
        assert c["pass"] and c["duration"]["seconds"] == pytest.approx(3, abs=0.2)
        if i["creative"] != "ugc":                       # an organic post carries no logo
            assert c["logo_first_frame"]["pass"] and c["logo_last_frame"]["pass"]
        if i["creative"] in ("influencer", "ugc"):
            assert c["disclosure"]["pass"]
    assert {(i["product"], i["creative"], i["format"]) for i in clips} == {
        (p, c, f) for p in ("shampoo", "lotion") for c in ("product", "influencer", "ugc", "poster") for f in ("1x1", "9x16", "16x9")}
    lines = [json.loads(l) for l in (repo / "spend.jsonl").read_text().splitlines()]
    assert sum(l.get("asset_type") == "video" for l in lines) == 24 and sum(l["cost_usd"] for l in lines) == 0


@needs_ffmpeg
def test_a_clip_outside_the_channel_limits_fails_and_is_not_shipped(repo):
    set_video(repo, seconds=2, fps=6)                    # social allows 3-60 s
    r = OPS["run"](Context(repo / "config", repo / "output", CARLA), campaign="spring-launch", provider="mock",
                   markets="us", video=True)
    assert r["totals"]["video"]["failed"] == 24 and r["totals"]["video"]["built"] == 0
    failed = [i for i in plan(repo) if i["asset_type"] == "video"]
    assert all(i["status"] == "failed" and not i["brand_checks"]["duration"]["pass"] for i in failed)
    assert not list((repo / "output").rglob("*.mp4"))


def test_estimate_prices_video_seconds(repo):
    set_video(repo, provider="fal", seconds=6, cost_usd_per_second=0.10)
    e = OPS["estimate"](Context(repo / "config", repo / "output"), campaign="spring-launch", markets="us",
                        provider="mock", video=True)
    assert e["video"] == {"provider": "fal", "clips": 24, "seconds_each": 6, "seconds": 144, "usd_per_second": 0.1,
                          "cost_usd": 14.4}
    assert e["cost_usd"] == 14.4 and e["by_market"]["us"]["video_clips"] == 24   # mock images are free; video is not


def test_a_run_whose_video_goes_over_a_cap_is_refused_before_any_clip(repo, monkeypatch):
    monkeypatch.delenv("FAL_KEY", raising=False)
    set_video(repo, provider="fal", seconds=6, cost_usd_per_second=0.10)
    f = repo / "config/org.yaml"
    org = yaml.safe_load(f.read_text())
    org["budget"]["per_campaign_usd"] = {"spring-launch": 5}
    f.write_text(yaml.safe_dump(org, allow_unicode=True, sort_keys=False))
    with pytest.raises(OverBudget, match="spring-launch"):
        OPS["run"](Context(repo / "config", repo / "output", CARLA), campaign="spring-launch", provider="mock",
                   markets="us", video=True)
    assert not list((repo / "output").rglob("*.mp4")) and not (repo / "spend.jsonl").exists()

"""Without the large icon models the screen is still read: icons only lose their names (L-275)."""

import logging
from pathlib import Path

import pytest

pytest.importorskip("cv2")
from artemis.core.diagnostics.probes import icon_model_probe  # noqa: E402
from artemis.core.diagnostics.schema import ProbeStatus  # noqa: E402
from artemis.vision.svg_convert import icon_dekho, icon_models, icon_names  # noqa: E402
from artemis.vision.svg_convert.img_to_svg import convert  # noqa: E402

SCREEN = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "contacts_detail_edit_icon_f6af3753.jpg"


@pytest.fixture
def no_models(monkeypatch, tmp_path):
    monkeypatch.setattr(icon_models, "model_dir", lambda name: tmp_path / name)
    monkeypatch.setattr(icon_dekho, "model_dir", lambda name: tmp_path / name)
    monkeypatch.setattr(icon_model_probe, "model_dir", lambda name: tmp_path / name)
    monkeypatch.setattr(icon_names, "_models", {})
    icon_dekho._session.cache_clear()
    yield tmp_path
    icon_dekho._session.cache_clear()


def test_screen_is_read_and_the_missing_models_are_reported(no_models, caplog):
    with caplog.at_level(logging.WARNING):
        els = convert(SCREEN.read_bytes(), output="wire")["elements"]
    icons = [e for e in els if e["kind"] == "icon" and e["i"] >= 0]
    assert icons and not any(e["icon"] for e in icons)
    assert "dekho" in caplog.text and "siglip2" in caplog.text and icon_models.INSTALL_COMMAND in caplog.text


@pytest.mark.asyncio
async def test_probe_warns_until_the_models_are_installed(no_models, tmp_path):
    source = tmp_path / "source"
    for name, files in icon_models.FILES.items():
        (source / name).mkdir(parents=True)
        for f in files:
            (source / name / f).write_bytes(b"x")
    probe = icon_model_probe.IconModelProbe()
    before = await probe.probe()
    assert before.status is ProbeStatus.WARN and not before.is_blocker
    assert set(before.metadata["missing"]) == {"dekho", "siglip2"}

    assert len(icon_models.install(source)) == 6
    assert icon_models.install(source) == []
    assert (await probe.probe()).status is ProbeStatus.PASS


def test_install_refuses_an_incomplete_folder(no_models, tmp_path):
    with pytest.raises(FileNotFoundError):
        icon_models.install(tmp_path / "nothing")

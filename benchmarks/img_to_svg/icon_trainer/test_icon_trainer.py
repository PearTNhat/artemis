"""Unit tests for icon_trainer (library, cli_labeler, and studio HTTP server)."""

from __future__ import annotations

import json
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

IMG_TO_SVG_DIR = Path(__file__).resolve().parent.parent
if str(IMG_TO_SVG_DIR) not in sys.path:
    sys.path.insert(0, str(IMG_TO_SVG_DIR))

from icon_trainer import cli_labeler
from icon_trainer import library as lib
from icon_trainer import studio


def _make_plus_icon(bg=255, fg=20, size=48) -> Image.Image:
    arr = np.full((size, size, 3), bg, dtype=np.uint8)
    mid = size // 2
    t = max(2, size // 12)
    m = size // 5
    arr[mid - t: mid + t, m: size - m] = fg
    arr[m: size - m, mid - t: mid + t] = fg
    return Image.fromarray(arr)


def test_capture_dedup_approve_and_fast_lookup(tmp_path):
    lib_dir = tmp_path / "icon_lib"
    img_bgr = np.full((400, 300, 3), 240, dtype=np.uint8)
    icon_light = _make_plus_icon(bg=255, fg=10)
    icon_dark = _make_plus_icon(bg=20, fg=245)

    item1, is_new1 = lib.capture_icon(
        icon_light, img_bgr, (100, 120, 148, 168),
        source_screen="screen_a.png", model_guess="", model_source="siglip_low", model_score=0.11,
        lib_dir=lib_dir, trigger_cli=False,
    )
    assert is_new1 is True
    assert item1["status"] == "pending"
    assert (lib_dir / item1["crop_file"]).is_file()
    assert (lib_dir / item1["context_file"]).is_file()

    item2, is_new2 = lib.capture_icon(
        icon_dark, img_bgr, (100, 120, 148, 168),
        source_screen="screen_b.png", lib_dir=lib_dir, trigger_cli=False,
    )
    assert is_new2 is False
    assert item2["id"] == item1["id"]
    assert item2["seen_count"] == 2

    assert lib.lookup_fast(icon_light, lib_dir=lib_dir)[0] is None

    lib.update_icon(item1["id"], label="Add_Plus", status="approved", rebuild=False, lib_dir=lib_dir)
    stats = lib.rebuild_prototypes(lib_dir=lib_dir, compute_siglip=False)
    assert stats["active"] == 1

    name_light, score_light = lib.lookup_fast(icon_light, lib_dir=lib_dir)
    name_dark, score_dark = lib.lookup_fast(icon_dark, lib_dir=lib_dir)
    assert name_light == "add plus" and score_light >= 0.98
    assert name_dark == "add plus" and score_dark >= 0.98

    exp = lib.export_for_cnn(lib_dir=lib_dir)
    assert exp["count"] == 1
    assert exp["classes"] == 1
    assert (Path(exp["export_dir"]) / "add_plus" / f"{item1['id']}.png").is_file()

    marked = lib.mark_trained(lib_dir=lib_dir)
    assert marked == 1
    assert lib.load_index(lib_dir)[item1["id"]]["status"] == "trained"


def test_cli_json_parser_and_composite(tmp_path):
    r1 = cli_labeler.parse_llm_json('```json\n{"label": "YouTube_Shorts", "is_noise": false, "reason": "Biểu tượng Shorts"}\n```')
    assert r1["label"] == "youtube shorts"
    assert r1["is_noise"] is False

    r2 = cli_labeler.parse_llm_json('{"label": "", "is_noise": true, "reason": "mảnh ảnh nền"}')
    assert r2["label"] == ""
    assert r2["is_noise"] is True

    crop_p = tmp_path / "crop.png"
    ctx_p = tmp_path / "ctx.jpg"
    out_p = tmp_path / "comp.png"
    _make_plus_icon().save(crop_p)
    cv2.imwrite(str(ctx_p), np.full((180, 220, 3), 200, dtype=np.uint8))
    cli_labeler.make_composite_image(crop_p, ctx_p, out_p)
    comp = Image.open(out_p)
    assert comp.width > 160 and comp.height >= 160


def test_icon_studio_http_endpoints(tmp_path):
    lib_dir = tmp_path / "studio_lib"
    item, _ = lib.capture_icon(_make_plus_icon(), source_screen="s1.png", lib_dir=lib_dir, trigger_cli=False)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), studio.make_handler(lib_dir))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        html = urllib.request.urlopen(f"{base}/").read().decode("utf-8")
        assert "ARTEMIS Icon Studio" in html

        state = json.loads(urllib.request.urlopen(f"{base}/api/state").read().decode("utf-8"))
        assert len(state["items"]) == 1
        assert state["items"][0]["id"] == item["id"]

        req = urllib.request.Request(
            f"{base}/api/config",
            data=json.dumps({"auto_capture": True, "auto_label_cli": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        cfg = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
        assert cfg["auto_capture"] is True and cfg["auto_label_cli"] is True

        png = urllib.request.urlopen(f"{base}/files/{item['crop_file']}").read()
        assert png.startswith(b"\x89PNG")

        req2 = urllib.request.Request(
            f"{base}/api/update",
            data=json.dumps({"id": item["id"], "label": "add", "status": "approved"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        upd = json.loads(urllib.request.urlopen(req2).read().decode("utf-8"))
        assert upd["status"] == "approved" and upd["label"] == "add"
    finally:
        srv.shutdown()
        srv.server_close()


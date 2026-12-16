"""Disk cache of OCR for the benchmark scripts only (never at runtime).

A bench run converts the same screenshots again after each rule change, and most of each conversion is OCR, which
depends only on the picture: line detection (``recognize_screenshot``) on the image bytes, and line reading
(``viet_ocr.read_lines``) on the image bytes and the line boxes. Both are cached on disk under a key made of
those inputs, the OCR settings, and a hash of the OCR source files: edit the OCR code or settings and the old
entries are simply not found any more (OCR runs again).

Use: ``import ocr_disk_cache; ocr_disk_cache.install()`` at the top of a bench script.
``ARTEMIS_OCR_DISK_CACHE=0`` turns it off; ``ARTEMIS_OCR_DISK_CACHE=<dir>`` moves it (default ``.ocr_cache/``).
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SOURCES = ["artemis/utils/local_ocr.py", "artemis/utils/viet_ocr.py"]
_installed = False
stats = {"hit": 0, "miss": 0}


def _code_hash() -> str:
    h = hashlib.sha256()
    for rel in _SOURCES:
        h.update((ROOT / rel).read_bytes())
    return h.hexdigest()[:16]


def _cfg_key(cfg) -> str:
    try:
        d = {k: v for k, v in vars(cfg).items() if not k.startswith("_")}
    except TypeError:
        d = {k: getattr(cfg, k) for k in dir(cfg) if not k.startswith("_") and not callable(getattr(cfg, k))}
    return json.dumps(d, sort_keys=True, default=str)


def install(directory: str | None = None) -> bool:
    """Wraps the two OCR calls with the disk cache. Returns False when turned off."""
    global _installed
    env = os.environ.get("ARTEMIS_OCR_DISK_CACHE", "")
    if env == "0" or _installed:
        return _installed
    base = Path(directory or env or Path(__file__).parent / ".ocr_cache") / _code_hash()
    base.mkdir(parents=True, exist_ok=True)

    import artemis.utils.local_ocr as lo
    import artemis.utils.viet_ocr as vo

    def cached(name, fn, key_parts):
        h = hashlib.sha256()
        for p in key_parts:
            h.update(p if isinstance(p, bytes) else str(p).encode())
        path = base / f"{name}_{h.hexdigest()}.pkl"
        if path.exists():
            try:
                stats["hit"] += 1
                return pickle.loads(path.read_bytes())
            except Exception:
                pass
        stats["miss"] += 1
        out = fn()
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(out))
        tmp.replace(path)
        return out

    orig_rec, orig_read = lo.recognize_screenshot, vo.read_lines

    def recognize_screenshot(image_bytes, nodes, cfg, region=None):
        if nodes:  # status-bar height comes from the nodes: not part of the key, do not cache
            return orig_rec(image_bytes, nodes, cfg, region)
        # a copy each time: callers fill the lines in place (read_unread)
        return [dict(r) for r in cached("det", lambda: orig_rec(image_bytes, nodes, cfg, region),
                                         [image_bytes, _cfg_key(cfg), region])]

    def read_lines(image_bytes, boxes, cfg):
        return cached("read", lambda: orig_read(image_bytes, boxes, cfg),
                      [image_bytes, json.dumps([list(map(int, b)) for b in boxes]), _cfg_key(cfg)])

    lo.recognize_screenshot, vo.read_lines = recognize_screenshot, read_lines
    _installed = True
    return True

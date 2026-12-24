"""Freeze what the screenshot reader produces, then compare after a change that must not alter it.

    python benchmarks/svg_snapshot.py save out_dir --images list.txt [--shard 0/3]
    python benchmarks/svg_snapshot.py diff before_dir after_dir

One JSON per picture: both SVGs, the element list, and the tap point of every index. Caches and the typed-text
memory are emptied before each picture, so the result does not depend on the order. Keep the same shards on both sides.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

KEYBOARD_EVERY = 6  # every 6th picture is also read with a keyboard over its lower part


def _reset() -> None:
    from artemis.vision import caret, svg_observation

    svg_observation._cache.clear()
    caret.sticky.__init__()
    for name, mod in list(sys.modules.items()):
        if name.rsplit(".", 1)[-1] == "img_to_svg" and hasattr(mod, "_LINE_CACHE"):
            mod._LINE_CACHE.clear()


def _read(data: bytes, kb_top: int | None) -> dict:
    from artemis.vision.svg_observation import build_svg_observation

    _reset()
    r = build_svg_observation(data, kb_top)
    return {
        "svg": r["svg"],
        "svg_full": r["svg_full"],
        "text": r["text"],
        "elements": r["elements"],
        "taps": {str(e["index"]): e["center"] for e in r["elements"]},
        "seconds": r["timings"]["svg_total"],
    }


def save(out: Path, images: list[Path], shard: tuple[int, int]) -> None:
    import cv2

    out.mkdir(parents=True, exist_ok=True)
    for n, path in enumerate(images):
        if n % shard[1] != shard[0]:
            continue
        data = path.read_bytes()
        name = f"{path.stem}-{hashlib.sha1(data).hexdigest()[:10]}"
        runs = {"": None}
        if n % KEYBOARD_EVERY == 0:
            runs[".kb"] = int(cv2.imread(str(path)).shape[0] * 0.62)
        for suffix, kb_top in runs.items():
            (out / f"{name}{suffix}.json").write_text(
                json.dumps(_read(data, kb_top), ensure_ascii=False, indent=1), encoding="utf-8")


def diff(before: Path, after: Path) -> int:
    a, b = ({p.name: json.loads(p.read_text(encoding="utf-8")) for p in d.glob("*.json")} for d in (before, after))
    bad = 0
    for name in sorted(set(a) | set(b)):
        if name not in a or name not in b:
            bad += 1
            print(f"{name}: only in {'before' if name in a else 'after'}")
            continue
        parts = [k for k in ("svg", "svg_full", "text", "elements", "taps") if a[name][k] != b[name][k]]
        if parts:
            bad += 1
            print(f"{name}: {', '.join(parts)} changed")
    seconds = [sum(v["seconds"] for v in d.values()) for d in (a, b)]
    print(f"{len(a)} before, {len(b)} after, {bad} different; total {seconds[0]:.1f} s -> {seconds[1]:.1f} s")
    return 1 if bad or not a else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save")
    s.add_argument("out", type=Path)
    s.add_argument("--images", type=Path, required=True, help="text file, one picture path per line")
    s.add_argument("--shard", default="0/1")
    d = sub.add_parser("diff")
    d.add_argument("before", type=Path)
    d.add_argument("after", type=Path)
    args = ap.parse_args()
    if args.cmd == "diff":
        return diff(args.before, args.after)
    k, n = (int(v) for v in args.shard.split("/"))
    save(args.out, [Path(x) for x in args.images.read_text().split("\n") if x.strip()], (k, n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

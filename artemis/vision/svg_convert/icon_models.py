"""Where the two large icon-naming models live: ``<app dir>/models/icons/<name>``, too big for the wheel (~460 MB).

    python -m artemis.vision.svg_convert.icon_models --from <folder holding dekho/ and siglip2/>

Without them the screen is still read, but icons without text get no name.
"""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

FILES = {
    "dekho": ("dekho-ui-classify-small.onnx", "labels.json", "preprocessing.json"),
    "siglip2": ("siglip2-base-patch32-256-vision.onnx", "names.json", "names_emb.npy"),
}
INSTALL_COMMAND = "python -m artemis.vision.svg_convert.icon_models --from <folder holding dekho/ and siglip2/>"


def model_dir(name: str) -> Path:
    from artemis.config.paths import get_app_dir

    return get_app_dir() / "models" / "icons" / name


def missing_files(name: str) -> list[Path]:
    return [p for p in (model_dir(name) / f for f in FILES[name]) if not p.is_file()]


def install(source: Path) -> list[Path]:
    """Put the model files of ``source`` in the app directory (hard link when possible, else a copy)."""
    absent = [p for name, files in FILES.items() for p in (source / name / f for f in files) if not p.is_file()]
    if absent:
        raise FileNotFoundError("Missing model files: " + ", ".join(str(p) for p in absent))
    done = []
    for name, files in FILES.items():
        target = model_dir(name)
        target.mkdir(parents=True, exist_ok=True)
        for f in files:
            if (target / f).exists():
                continue
            part = target / f"{f}.part"
            part.unlink(missing_ok=True)
            try:
                os.link(source / name / f, part)
            except OSError:  # another file system
                shutil.copyfile(source / name / f, part)
            part.replace(target / f)
            done.append(target / f)
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="source", type=Path, required=True)
    done = install(ap.parse_args().source)
    print("\n".join(f"installed {p}" for p in done) or "Icon models already installed.")


if __name__ == "__main__":
    main()

"""SigLIP 2 (google/siglip2-base-patch32-256, Apache-2.0) icon naming on a real screenshot crop.

Only the vision tower runs (ONNX, onnxruntime); the text vectors of ~9.4k icon names (Material, tabler, lucide,
ionicons) were computed once with the prompt "an icon of <name>" and stored in names_emb.npy beside the model.
The name is the one whose vector is closest to the crop's vector (zero-shot, no threshold).

Cost: ~40-50 ms per icon on CPU (4 threads), ~380 MB file, ~0.6 GB RAM. Results are cached by a hash of the
crop downscaled to 32x32, so icons that repeat across screens (back, more, search...) are named once.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from pathlib import Path

import numpy as np

from .icon_models import model_dir

ONNX = "siglip2-base-patch32-256-vision.onnx"


class IconSiglip:
    def __init__(self, folder: Path | None = None, threads: int = 4, cache_size: int = 4096):
        import onnxruntime as ort
        folder = folder or model_dir("siglip2")
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(str(folder / ONNX), so, providers=["CPUExecutionProvider"])
        self.names = json.loads((folder / "names.json").read_text(encoding="utf-8"))
        self.T = np.load(folder / "names_emb.npy").astype(np.float32)  # (N, D), unit length
        self.cache: OrderedDict[str, tuple[str, float]] = OrderedDict()
        self.cache_size = cache_size

    @staticmethod
    def preprocess(rgb) -> np.ndarray:
        """PIL RGB -> (3, 256, 256) float32, same as SiglipImageProcessor (bilinear, mean=std=0.5)."""
        from PIL import Image
        x = np.asarray(rgb.convert("RGB").resize((256, 256), Image.BILINEAR), np.float32) / 255.0
        return ((x - 0.5) / 0.5).transpose(2, 0, 1)

    @staticmethod
    def _key(rgb) -> str:
        return hashlib.md5(np.asarray(rgb.convert("RGB").resize((32, 32))).tobytes()).hexdigest()

    def predict_many(self, crops: list) -> list[tuple[str, float]]:
        """[(name, cosine)] for PIL RGB crops; one ONNX run for the crops not in the cache."""
        keys = [self._key(c) for c in crops]
        todo = [i for i, k in enumerate(keys) if k not in self.cache]
        if todo:
            emb = self.sess.run(None, {"pixel_values": np.stack([self.preprocess(crops[i]) for i in todo])})[0]
            sims = emb @ self.T.T
            for i, row in zip(todo, sims):
                j = int(row.argmax())
                self.cache[keys[i]] = (self.names[j], float(row[j]))
                if len(self.cache) > self.cache_size:
                    self.cache.popitem(last=False)
        return [self.cache[k] for k in keys]

    def predict(self, rgb) -> tuple[str, float]:
        return self.predict_many([rgb])[0]

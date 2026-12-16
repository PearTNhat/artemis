
## OCR cache
`run_bench.py` (and `styles/score.py`, `choice_cnn/make_report.py`, which import it) keep the OCR of each picture
in `benchmarks/img_to_svg/.ocr_cache/` (`ocr_disk_cache.py`). The first run is as slow as before; later runs only
redo the rules and models. The key holds the image bytes, the OCR settings and a hash of `local_ocr.py` /
`viet_ocr.py`, so a change to the OCR code makes it read again. `ARTEMIS_OCR_DISK_CACHE=0` turns it off.

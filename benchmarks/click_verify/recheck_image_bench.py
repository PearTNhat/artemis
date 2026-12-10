"""Pre-tap re-check with images only (no OCR/SVG): full-frame 64x64 diff + whole-width row band and title strip matched with cv2.matchTemplate (slide +-8px). Same cases as recheck_bench.py. Run from repo root: uv run python benchmarks/click_verify/recheck_image_bench.py"""
import sys, json, time, collections
sys.path.insert(0, 'benchmarks/click_verify'); sys.path.insert(0, 'benchmarks/img_to_svg')
import cv2, numpy as np
import recheck_bench as rb

svg = {}
for l in open('benchmarks/click_verify/results/recheck_nonav.jsonl'):
    r = json.loads(l); svg[(r['a'], r['b'], tuple(round(v, 1) for v in r['pt']))] = r['pred']

def load(p, size=None):
    im = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
    return cv2.resize(im, size) if size else im

def tier1(a, b):
    h = a.shape[0]; sb = int(h * 0.035)  # status bar
    x, y = (cv2.resize(i[sb:], (64, 64), interpolation=cv2.INTER_AREA).astype(np.int16) for i in (a, b))
    return float(np.abs(x - y).mean())

def tier2(a, b, pt, slide=8):
    H, W = a.shape
    sb = int(H * 0.035)
    def match(y1, y2, x1=0, x2=None):
        x2 = W if x2 is None else x2
        tpl = a[y1:y2, x1:x2]
        ys, ye = max(0, y1 - slide), min(H, y2 + slide); xs, xe = max(0, x1 - slide), min(W, x2 + slide)
        res = cv2.matchTemplate(b[ys:ye, xs:xe], tpl, cv2.TM_CCOEFF_NORMED)
        return float(res.max()) if res.size else 0.0
    band = max(40, int(H * 0.035))
    py = int(pt[1])
    row = match(max(sb, py - band), min(H, py + band))            # whole-width row around tap
    title = match(sb, sb + int(H * 0.07))                         # title bar strip
    btn = match(max(sb, py - band), min(H, py + band), max(0, int(pt[0]) - band * 2), min(W, int(pt[0]) + band * 2))
    return row, title, btn

cases = rb.bench_cases() + rb.trace_cases(40)
rows = []
for c in cases:
    a = load(c['a']); b = load(c['b'], (a.shape[1], a.shape[0]))
    pt = c['pt']
    if 'S' in c: pt = (pt[0] * a.shape[1] / c['S'][0], pt[1] * a.shape[0] / c['S'][1])
    t = time.perf_counter(); d = tier1(a, b); t1 = time.perf_counter()
    row, title, btn = tier2(a, b, pt); t2 = time.perf_counter()
    key = (c['a'], c['b'], tuple(round(v, 1) for v in c['pt']))
    rows.append(dict(src=c['src'], kind=c['kind'], expect=c['expect'], d=d, row=row, title=title, btn=btn,
                     svg=svg.get(key), ms1=1000*(t1-t), ms2=1000*(t2-t1)))
json.dump(rows, open('benchmarks/click_verify/results/recheck_image.json', 'w'))
print(len(rows), 'cases; svg matched', sum(r['svg'] is not None for r in rows))
print('ms tier1 median %.1f, tier2 median %.1f' % tuple(sorted(r[k] for r in rows)[len(rows)//2] for k in ('ms1', 'ms2')))

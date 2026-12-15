"""CSS-pixel boxes of the visible control of every radio / checkbox / switch on the style pages (pages/*.html),
in DOM order (= truth_pages.json order). Headless Chrome runs a small script and the DOM is dumped.
    python3 rects.py   -> rects.json {page: [[x1, y1, x2, y2], ...]}"""
import glob, json, os, re, subprocess
D = os.path.dirname(os.path.abspath(__file__))
# --dump-dom lays the page out at >= 500 px wide; the screenshots are 412 px: measure inside a 412 x 960 iframe
WRAP = """<!DOCTYPE html><html><body style="margin:0"><iframe id="F" src="PAGE" style="border:0;width:412px;height:960px">
</iframe><script>document.getElementById('F').addEventListener('load',()=>{const d=document.getElementById('F').contentDocument;
const getComputedStyle=(e)=>d.defaultView.getComputedStyle(e);const out=[];
d.querySelectorAll('input[type=radio],input[type=checkbox]').forEach(i=>{
 let el=i, r=i.getBoundingClientRect(), cs=getComputedStyle(i);
 if(r.width<2||cs.opacity==='0'||cs.visibility==='hidden'||r.left<-100){
   const sib=i.parentElement.querySelector('i.form-icon,span.lever');
   if(sib){r=sib.getBoundingClientRect();}
   else{const sp=i.nextElementSibling||i.parentElement.querySelector('span');const s=sp.getBoundingClientRect();
        const lh=parseFloat(getComputedStyle(sp).lineHeight)||25;
        const sz=i.type==='radio'?16:18; r={left:s.left,top:s.top+(Math.min(lh,s.height)-sz)/2,width:sz,height:sz,guess:1};}
 }
 out.push([r.left,r.top,r.left+r.width,r.top+r.height,r.guess?1:0]);});
const p=document.createElement('pre');p.id='RECTS';p.textContent=JSON.stringify(out);document.body.appendChild(p);});</script>
</body></html>"""
res = {}
for f in sorted(glob.glob(os.path.join(D, "pages", "*.html"))):
    n = os.path.basename(f)[:-5]
    if n.startswith("fields_"):
        continue
    tmp = os.path.join(D, "pages", "_r.html")
    open(tmp, "w").write(WRAP.replace("PAGE", os.path.basename(f)))
    dom = subprocess.run(["google-chrome", "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=412,960",
                          "--allow-file-access-from-files",
                          "--virtual-time-budget=3000", "--dump-dom", f"file://{tmp}"], capture_output=True, text=True).stdout
    m = re.search(r'<pre id="RECTS">(.*?)</pre>', dom)
    res[n] = json.loads(m.group(1)) if m else []
    os.remove(tmp)
    print(n, len(res[n]))


def refine(page: str, rect: list) -> list:
    """A control drawn by a ::before pseudo-element (Materialize hides the real input) has no DOM box: the guess
    (a fixed 16/18 px square at the label's start) is snapped to the ink actually drawn there on the 2.625 shot,
    e.g. a checked box turned into a tall rotated tick."""
    import cv2, numpy as np
    img = cv2.imread(os.path.join(D, "shots", f"{page}_2.625.png"))
    k = 2.625
    x1, y1, x2, y2 = rect[:4]
    w = x2 - x1
    X1, Y1, X2, Y2 = int((x1 - 0.4 * w) * k), int((y1 - 0.6 * w) * k), int((x2 + 0.3 * w) * k), int((y2 + 0.4 * w) * k)
    win = cv2.cvtColor(img[Y1:Y2, X1:X2], cv2.COLOR_BGR2GRAY).astype(int)
    bg = np.median(np.concatenate([win[0], win[-1], win[:, 0], win[:, -1]]))
    ys, xs = np.where(np.abs(win - bg) > 30)
    if len(xs) < 10:
        return rect[:4]
    return [(X1 + xs.min()) / k, (Y1 + ys.min()) / k, (X1 + xs.max() + 1) / k, (Y1 + ys.max() + 1) / k]


res = {n: [refine(n, r) if len(r) > 4 and r[4] else r[:4] for r in rs] for n, rs in res.items()}
json.dump(res, open(os.path.join(D, "rects.json"), "w"))

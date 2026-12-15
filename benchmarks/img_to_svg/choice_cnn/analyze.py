"""Per-set accuracy of a checkpoint, with the mistakes listed (and a picture of them)."""
import sys, collections
import cv2, numpy as np, torch, torch.nn.functional as F
from train import Net, CLASSES, load_eval
ck = sys.argv[1]
net = Net(); net.load_state_dict(torch.load(ck)); net.eval()
for n in ("real", "styles", "realneg"):
    ev = load_eval(n)
    with torch.no_grad():
        p = F.softmax(net(torch.from_numpy(ev[0])), 1).numpy()
    pred = p.argmax(1)
    bad = np.where(pred != ev[1])[0]
    print(f"== {n}: {len(ev[1]) - len(bad)}/{len(ev[1])}")
    c = collections.Counter((CLASSES[ev[1][i]], CLASSES[pred[i]]) for i in bad)
    print("  ", dict(c.most_common(12)))
    if n == "styles":
        per = collections.Counter(str(ev[2][i]).split("|")[0].rsplit("_", 1)[0] for i in bad)
        print("   per page:", dict(per))
    if len(sys.argv) > 2 and bad.size:
        d = np.load(f"data/eval_{n}.npz")
        tiles = [cv2.resize(d["x"][i], (64, 64)) for i in bad[:40]]
        tiles += [np.full((64, 64, 3), 255, np.uint8)] * ((-len(tiles)) % 10)
        cv2.imwrite(f"/tmp/claude-1000/s/414534113957/scratchpad/bad_{n}.png",
                    np.vstack([np.hstack(tiles[k:k + 10]) for k in range(0, len(tiles), 10)]))

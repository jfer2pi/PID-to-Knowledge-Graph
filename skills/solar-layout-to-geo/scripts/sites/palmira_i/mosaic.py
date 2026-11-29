"""Mosaic the registered photos on the sheet frame at 4 px/mm (about 0.41 m/px on this print), finest source first."""
import cv2, numpy as np, json
from PIL import Image, ImageOps
import os
SRC = os.environ.get("PALMIRA_SRC", "src")
WORK = os.environ.get("PALMIRA_WORK", "work")
R = json.load(open(f"{WORK}/rectify.json"))
OUT = 4.0; S = OUT / R["px_per_mm"]
FW, FH = R["frame_mm"]; W, H = int(FW * OUT), int(FH * OUT)
Sm = np.diag([S, S, 1.0])
load = lambda n: cv2.cvtColor(np.array(ImageOps.exif_transpose(Image.open(f"{SRC}/{n}.jpg")).convert("RGB")), cv2.COLOR_RGB2BGR)
# native resolution: detail px per sheet mm at the image centre
cands = []
for n, d in R["details"].items():
    if d["inliers"] < 500:
        continue
    Hd = np.array(d["H"]); im = load(n)
    h, w = im.shape[:2]
    p = np.float32([[[w / 2, h / 2], [w / 2 + 10, h / 2]]])
    q = cv2.perspectiveTransform(p, Hd)[0]
    res = 10 / (np.linalg.norm(q[1] - q[0]) / R["px_per_mm"])     # detail px per mm
    cands.append((res, n, Hd, im))
cands.sort(key=lambda c: -c[0])
mos = np.full((H, W, 3), 255, np.uint8); filled = np.zeros((H, W), bool); src_id = np.full((H, W), -1, np.int8)
Hf = cv2.getPerspectiveTransform(np.float32(R["frame_corners_px"]), np.float32([[0, 0], [FW * OUT, 0], [FW * OUT, FH * OUT], [0, FH * OUT]]))
for k, (res, n, Hd, im) in enumerate(cands):
    Hs = Sm @ Hd
    warp = cv2.warpPerspective(im, Hs, (W, H), flags=cv2.INTER_CUBIC, borderValue=(0, 0, 0))
    mask = cv2.warpPerspective(np.full(im.shape[:2], 255, np.uint8), Hs, (W, H)) > 0
    mask = cv2.erode(mask.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)
    glare = (warp.min(axis=2) > 235)            # laminate glare and blank paper both pass; blank paper is filled by others anyway
    take = mask & ~filled
    mos[take] = warp[take]; filled |= take; src_id[take] = k
    print(f"{n}: {res:.2f} px/mm, filled {take.mean() * 100:.1f}%")
full = cv2.warpPerspective(load("IMG_0600"), Hf, (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
mos[~filled] = full[~filled]
cv2.imwrite(f"{WORK}/mosaic_4pxmm.png", mos)
np.save(f"{WORK}/mosaic_src.npy", src_id)
cv2.imwrite(f"{WORK}/mosaic_preview.jpg", cv2.resize(mos, (W // 3, H // 3)))
print("sources", [c[1] for c in cands], W, H)

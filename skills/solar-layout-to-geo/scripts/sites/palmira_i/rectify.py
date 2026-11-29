"""Rectify the full-sheet photo onto the drawing frame, then register each detail photo onto it (SIFT + RANSAC homography)."""
import cv2, numpy as np, json, sys
from PIL import Image, ImageOps
import os
SRC = os.environ.get("PALMIRA_SRC", "src")
WORK = os.environ.get("PALMIRA_WORK", "work"); os.makedirs(WORK, exist_ok=True)
PXMM = 2.0                      # sheet raster: px per mm
FW, FH = 1159.0, 821.0          # nominal frame size (mm), only a raster grid: the metric scale comes from the tracker pitch and module width
def load(n):
    return cv2.cvtColor(np.array(ImageOps.exif_transpose(Image.open(f"{SRC}/{n}.jpg")).convert("RGB")), cv2.COLOR_RGB2BGR)
full = load("IMG_0600")
# Frame corners of the laminated sheet in IMG_0600 (TL, TR, BR, BL), found by a black-hat scan of the frame border
# and a RANSAC/total-least-squares line fit per edge; intersections of the four lines.
C = np.float32([[197.42, 132.31], [2507.76, 145.60], [2455.85, 1762.10], [204.72, 1727.29]])
dst = np.float32([[0, 0], [FW * PXMM, 0], [FW * PXMM, FH * PXMM], [0, FH * PXMM]])
Hf = cv2.getPerspectiveTransform(C, dst)
W, H = int(FW * PXMM), int(FH * PXMM)
sheet = cv2.warpPerspective(full, Hf, (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
cv2.imwrite(f"{WORK}/sheet_from_0600.png", sheet)
sift = cv2.SIFT_create(nfeatures=40000)
g = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
ks, ds = sift.detectAndCompute(g(sheet), None)
res = {"frame_corners_px": C.tolist(), "frame_mm": [FW, FH], "px_per_mm": PXMM, "details": {}}
for n in ["IMG_0601", "IMG_0602", "IMG_0603", "IMG_0604", "IMG_0605", "IMG_0606", "IMG_0607"]:
    im = load(n)
    k, d = sift.detectAndCompute(g(im), None)
    m = cv2.BFMatcher().knnMatch(d, ds, k=2)
    good = [a for a, b in m if a.distance < 0.75 * b.distance]
    if len(good) < 30:
        print(n, "too few matches", len(good)); continue
    A = np.float32([k[a.queryIdx].pt for a in good]); B = np.float32([ks[a.trainIdx].pt for a in good])
    Hd, inl = cv2.findHomography(A, B, cv2.RANSAC, 4.0)
    ni = int(inl.sum())
    err = np.linalg.norm(cv2.perspectiveTransform(A[inl.ravel() == 1][None], Hd)[0] - B[inl.ravel() == 1], axis=1)
    # detail resolution on the sheet: px of the detail per sheet px
    J = Hd[:2, :2]
    print(n, "matches", len(good), "inliers", ni, "rms %.2f sheet px" % np.sqrt((err ** 2).mean()))
    res["details"][n] = {"H": Hd.tolist(), "inliers": ni, "rms_sheet_px": float(np.sqrt((err ** 2).mean()))}
json.dump(res, open(f"{WORK}/rectify.json", "w"), indent=1)

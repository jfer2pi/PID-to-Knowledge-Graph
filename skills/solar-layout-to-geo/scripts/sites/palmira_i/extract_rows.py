"""Tracker rows and tables from the photo mosaic (Palmira I, laminated print photographed on a wall).

Steps, all on work/mosaic_4pxmm.png:
1. Row lattice. Inter-row gaps are bright, narrow and vertically continuous (white top-hat 9x1, blurred 1x21).
   Demodulating that image at the nominal pitch (10.9 px) gives a local phase; row centres are where
   cos(2*pi*x/p + phase) is at its minimum. This follows the slow pitch drift (+-2.5 %) left by the photo warp.
2. Row tracks: connected row-centre pixels inside the field mask, one x per y.
3. Presence along each track: darkness of the row centre against the local paper white (labels sitting in the
   gaps between rows do not break it). Runs of presence (gaps under 9 px closed) are continuous tracker runs.
4. Tables inside a run: the drawing gives no reliable break between tables at this resolution, so a run is split by
   dynamic programming over table lengths L(n) = A + B*n (n = 30/60/90/120 modules, A and B fitted on the
   single-table length peaks), with a small reward for a bright line at a proposed break (pooled over neighbouring
   rows that start and end at the same place) and a small preference for longer tables (design practice: 120-module
   tables first, short ones fill edges). Modules and strings per run are well determined; the split between table
   sizes is not (see the QA report).
Writes work/rows.json.
"""
import os, json, pickle
import numpy as np, cv2
from scipy import ndimage as ndi

WORK = os.environ.get("PALMIRA_WORK", "work")
P0 = 10.9                         # nominal row pitch in mosaic px (refined locally by the phase)
A_PX, B_PX = 7.5, 2.7467          # table length model, px: A + B * modules (fitted on single-table peaks)
NS = (30, 60, 90, 120)
DRAW_X1 = 3150                    # mosaic x where the drawing area ends (legend and title block to the right)


def lattice(g):
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 1))).astype(np.float32)
    G = cv2.blur(th, (1, 21))
    W = g.shape[1]
    x = np.arange(W, dtype=np.float32)[None, :]
    c, s = np.cos(2 * np.pi * x / P0), np.sin(2 * np.pi * x / P0)
    re_ = cv2.GaussianBlur(G * c, (0, 0), 20); im_ = cv2.GaussianBlur(-G * s, (0, 0), 20)
    amp = np.hypot(re_, im_); phi = np.arctan2(im_, re_)
    sv = np.cos(2 * np.pi * x / P0 + phi)
    cen = (sv < np.roll(sv, 1, 1)) & (sv <= np.roll(sv, -1, 1)) & (sv < -0.8) & (amp > 4)
    cen[:, DRAW_X1:] = False
    # local pitch (for the QA report)
    dphi = np.angle(np.exp(1j * (phi[:, 1:] - phi[:, :-1])))
    f = 1 / P0 + dphi / (2 * np.pi)
    strong = amp[:, 1:] > np.percentile(amp, 90)
    pitch = float(1 / np.median(cv2.GaussianBlur(f.astype(np.float32), (0, 0), 40)[strong]))
    return G, cen, pitch


def field_mask(g):
    inv = 255 - g
    bh = cv2.morphologyEx(inv, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 1)))
    bv = cv2.morphologyEx(inv, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5)))
    e = cv2.blur(bh.astype(np.float32), (15, 15)) * cv2.blur(bv.astype(np.float32), (15, 15))
    f = (e > 60).astype(np.uint8); f[:, DRAW_X1:] = 0
    f = cv2.morphologyEx(f, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    lab, n = ndi.label(f); sz = ndi.sum(f, lab, range(1, n + 1))
    f = np.isin(lab, 1 + np.where(sz > 20000)[0]).astype(np.uint8)
    f = cv2.morphologyEx(f, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8))
    return cv2.dilate(f, np.ones((31, 31), np.uint8)) > 0


def tracks_of(cen, field):
    c = (cen & field).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(c, connectivity=8)
    out = []
    ys_all, xs_all = np.nonzero(lab)
    ids = lab[ys_all, xs_all]
    order = np.lexsort((ys_all, ids))
    ys_all, xs_all, ids = ys_all[order], xs_all[order], ids[order]
    bounds = np.searchsorted(ids, np.arange(1, n + 1))
    for i in range(1, n):
        if st[i, cv2.CC_STAT_HEIGHT] < 30:
            continue
        a, b = bounds[i - 1], bounds[i]
        ys, xs = ys_all[a:b], xs_all[a:b].astype(float)
        uy, inv = np.unique(ys, return_inverse=True)
        xm = np.bincount(inv, xs) / np.bincount(inv)
        out.append((uy, xm))
    return out


def runs1d(b):
    d = np.diff(np.r_[0, b.astype(int), 0])
    return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]))


def decompose(ev_s, L, sig=5.0, tc=6.0, ev0=40.0, evs=8.0, gmax=25, pg=0.15, lp=0.5):
    """Split a run of L px into tables; returns [(start, end, n)] or None."""
    INF = 1e18
    ev = np.array([ev_s[max(0, i - 3):i + 4].max() if 0 < i < L else 0.0 for i in range(L + 1)])
    rew = np.minimum(np.maximum(ev - ev0, 0) / evs, 4)
    cost = np.full(L + 1, INF); prev = np.full((L + 1, 3), -1, int); cost[0] = 0
    LQ = {n: A_PX + B_PX * n for n in NS}
    for i in range(L + 1):
        if cost[i] >= INF:
            continue
        for gap in (range(0, gmax + 1) if i > 0 else [0]):
            s = i + gap
            if s >= L:
                break
            gc = cost[i] + gap * pg - (rew[i] if i > 0 else 0)
            for n in NS:
                lo, hi = int(LQ[n] - 2.5 * sig), int(LQ[n] + 2.5 * sig)
                j = np.arange(s + lo, min(s + hi, L + 6) + 1)
                if not len(j):
                    continue
                c = gc + ((j - s - LQ[n]) / sig) ** 2 + tc + lp * (120 - n) / 30
                jj = np.minimum(j, L)
                for jv, cv in zip(jj, c):   # small (<=25 items)
                    if cv < cost[jv]:
                        cost[jv] = cv; prev[jv] = (i, s, n)
    if cost[L] >= INF:
        return None
    seq, j = [], L
    while j > 0:
        i, s, n = prev[j]; seq.append((int(s), int(j), int(n))); j = i
    return seq[::-1]


def main():
    m = cv2.imread(f"{WORK}/mosaic_4pxmm.png"); g = cv2.cvtColor(m, cv2.COLOR_BGR2GRAY)
    G, cen, pitch = lattice(g)
    field = field_mask(g)
    white = cv2.blur(cv2.dilate(g, np.ones((41, 41), np.uint8)).astype(np.float32), (61, 61))
    D = (white - cv2.blur(g.astype(np.float32), (5, 3))) / np.maximum(white, 1)
    gf = g.astype(np.float32)
    tracks = tracks_of(cen, field)
    R = []
    for ti, (ys, xs) in enumerate(tracks):
        xi = np.round(xs).astype(int)
        d = ndi.median_filter(D[ys, xi], 5)
        p = ndi.binary_closing(d > 0.22, np.ones(9))
        for a, b in runs1d(p):
            if b - a < 40:
                continue
            r = np.array([gf[ys[i], max(0, xi[i] - 2):xi[i] + 3].mean() for i in range(a, b)])
            rel = r - ndi.median_filter(r, 15)
            R.append(dict(track=ti, y0=int(ys[a]), y1=int(ys[b - 1]), L=int(b - a), x=float(xs[a:b].mean()),
                          xs=[float(v) for v in xs[a:b]], ys=[int(v) for v in ys[a:b]], rel=rel))
    # pooled break evidence over neighbouring rows with the same extent
    X = np.array([r["x"] for r in R]); Y0 = np.array([r["y0"] for r in R]); Y1 = np.array([r["y1"] for r in R])
    for k, r in enumerate(R):
        nb = np.nonzero((np.abs(X - r["x"]) < 25) & (np.abs(Y0 - r["y0"]) <= 8) & (np.abs(Y1 - r["y1"]) <= 8))[0]
        acc = np.zeros(r["L"]); cnt = np.zeros(r["L"])
        for q in nb:
            off = R[q]["y0"] - r["y0"]; v = R[q]["rel"]
            i0, i1 = max(0, -off), min(len(v), r["L"] - off)
            if i1 > i0:
                acc[i0 + off:i1 + off] += v[i0:i1]; cnt[i0 + off:i1 + off] += 1
        ev = acc / np.maximum(cnt, 1) if len(nb) > 1 else r["rel"]
        r["seq"] = decompose(ev, r["L"]); r["n_neigh"] = int(len(nb))
        r["modules_est"] = round((r["L"] - A_PX) / B_PX)
    for r in R:
        del r["rel"]
    json.dump(dict(pitch_px=pitch, A_px=A_PX, B_px=B_PX, runs=R), open(f"{WORK}/rows.json", "w"))
    tabs = [n for r in R if r["seq"] for _, _, n in r["seq"]]
    print(f"pitch {pitch:.3f} px, runs {len(R)}, tables {len(tabs)}, modules {sum(tabs)}, "
          f"unresolved runs {sum(r['seq'] is None for r in R)}")


if __name__ == "__main__":
    main()

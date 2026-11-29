# Palmira I: layout from phone photos (route E)

Fernando's first site built from photographs of a printed sheet instead of a PDF. Made with Claude's help.

Order, with `PALMIRA_SRC` (the photos), `PALMIRA_WORK` (scratch) and `PALMIRA_OUT` (site folder):

1. `rectify.py`: rectify the whole-sheet photo onto the frame; register the close-ups (SIFT + RANSAC homography) -> `rectify.json`
2. `mosaic.py`: mosaic at 4 px per frame mm, sharpest photo first -> `mosaic_4pxmm.png`
3. `extract_rows.py`: row lattice by demodulation, row tracks, runs, split into tables -> `rows.json` (about 1 minute)
4. `build_palmira.py`: scale from row pitch and module width, CT skids, strings, one-point placement -> gis/shp/hierarchy/qa/config
5. `../../pvc_export.py $PALMIRA_OUT`: PVCollada 2.0

What is reliable and what is not: `references/lessons.md` section 5e and the site's `qa/qa_report.md`.

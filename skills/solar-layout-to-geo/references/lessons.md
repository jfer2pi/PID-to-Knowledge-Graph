# Lessons from real documents

Read this before starting on a new site. It holds what the first nine sites taught, as rules to apply and as checks for what went wrong.

## Contents
1. Triage: which route a document needs
2. General rules
3. Route A lessons (one layered sheet)
4. Route B lessons (labelled multi-sheet packages)
5. Route C notes (flattened sheets)
5b. Route D lessons (per-station cabling sheets with leaders and a key plan)
5c. Rolling the hierarchy up from its children
5d. Colour-fill groups (Bufali-Palomar) and labelled boxes on a flattened sheet (Huévar II)
5e. Photographed prints (Palmira I)
6. Georeferencing lessons
7. Performance and environment
8. Site log
9. Exchange formats and hierarchy questions (PVCollada, outage scope, tag gaps, revision diff)

---

## 1. Triage: which route a document needs

Spend the first ten minutes here. The wrong route wastes hours.

1. **Find the drawing pages.** Project PDFs bury drawings inside 100 to 340 pages of memoria. Ask the user for the page range, or probe with `pid-to-kg/scripts/probe_pdf.py --pages`.
2. **Count the PDF layers.** `len(doc.get_ocgs())`. Plotters and even Word exports keep CAD layers. A PDF assembled with PDFsam or a print driver usually has none.
3. **Find the measured viewports.** Look for `/VP` with `/Measure` in the page object. The model-space viewport's `/X /C` is metres per point. The paper viewport is 0.3528 (mm per point): ignore it.
4. **Find where the hierarchy lives.**

| Where the hierarchy lives | Route |
|---|---|
| In layer names (`PVE_INV10-1-Combiner-Box-5`) | **A** |
| In printed text labels (`14-2-3`, `DCB 14-2`) on layered sheets | **B** |
| Nowhere in layers or labels: only colours, outlines and schematics | **C** (by drawing style) |
| In leader labels and a circuit table, one sheet per station, a shared key plan | **D** (leaders + key plan) |
| Only a photo of a printed sheet | **E** (photo mosaic, section 5e): rows and totals yes, table splits and fields only with sharp close-ups |

5. **Look for printed coordinates before asking the user for GCPs.** Grep the whole document for 6- and 7-digit numbers with decimals ("COORDENADAS", "UTM", "ETRS89", "X/Y"). Coordinate sheets often sit 10 to 30 pages after the layouts.
6. **Render one sheet and zoom in on one tracker or table.** Ten seconds of looking saves a wrong assumption about how strings are drawn.
7. **A zip of sheets can mix producers.** Check `creator` and the OCG count per file: on the route D site six sheets were AutoCAD plots with 41 layers and four were Acrobat Distiller re-prints with no layers, no viewports and text turned into outlines.

## 2. General rules

- **Read the printed totals first** ("Total No of Modules", "Nº seguidores", "SUBCAMPO FORMADO POR 180 TRACKERS", data blocks). They are the acceptance test. An extraction that does not reproduce them is not finished.
- **Confirm every automatic fix on the drawing's own labels before applying it.** Reassign rules, station overrides and GCP matches all count.
- **Say what is read and what is derived.** Labels and layer names are read. Geometric string chunking, station points from tags, and a one-point georeference are derived. Every output row should say which.
- **Render overlays** (`preview.py`, `register/overlay_*.png`) **and look at them.** Every bug in the first three sites was visible in an overlay before it was visible in the numbers.
- **Generalise only from evidence.** A pattern seen on one site goes into the layer map for that site. It goes into code defaults only after a second site confirms it.

## 3. Route A lessons (one layered sheet)

- **CAD teams colour arrays by combiner**, so the combiner layers *are* the module geometry. Each quad on such a layer is one module. Table quads are a whole number of modules long.
- **Tags are often drawn as glyph outlines, not text.** The text layer then holds only the title block. Station tags can still be found from glyph positions. INVxx-01 over INVxx-02 share a left edge, so pair the tags *across the two inverter layers*. Pairing within one layer picks up stacked combiner tags. This happened on the route A site ST21 and ST22 until fixed.
- **Layer mix-ups happen.** On the route A site, one inverter's CB02 and CB06 modules were on the next inverter's layers. Look for a combiner drawn in two separate areas together with another inverter missing that combiner number. Decide which inverter a stray part belongs to by **centroid distance**. Edge distance ties when rows touch.
- **Trailing missing combiners count too.** The gap check must look up to the usual combiner count, not just inside each inverter's own range.
- **Irregular rows near stations and roads** give partial strings and modules outside table outlines. Leave them flagged; do not force them into a string.
- **Scale.** Prefer the model viewport measure, then check it against the scale bar. Title-block text can say "1:3.000" with a thousands dot, so parse it with separators.

## 4. Route B lessons (labelled multi-sheet packages)

- **PVcase packages** print one "DETALLE BLOQUE INVERSOR n" sheet per inverter. Each is a separate zoomed viewport (1:1500 or 1:1750 at Arcos 2), so sheets share no frame.
- **Register sheets onto the general layout**, even a flattened one. Rasterise the colour classes both draw (streams, roads, module strokes, fence) at 1 m per pixel and cross-correlate per channel. With scale from the viewports and north-up sheets, only a translation is unknown. Peak ratios of 1.2 to 2.1 were all correct; check the overlays anyway.
- **Labels can be merged in one PDF text run** ("DCB 14-12DCB 14-6"). Split them with regex matches on character boxes (`get_texttrace` chars), never on whitespace.
- **One string can be several polylines.** At Arcos 2 a string was the full-length wiring zigzag plus a shorter return line in the same module column. Join unlabelled polylines to the labelled one when *either* line lies mostly along the other. A one-sided test failed at 49.5% overlap.
- **Three module columns per tracker means one string per column** ("3H"). Assign modules to the nearest string polyline within 0.6 module widths. The result was 3,616 strings × 26 modules = 94,016, equal to the printed total.
- **Station location**: the inverter-symbol blob with the most home-run cable vertices.
- **Memory**: do not hold all sheets' drawings at once. Stream page by page. A 1.45M-path key sheet plus 14 sheets went over 7 GB.

## 5. Route C lessons (flattened sheets)

Learned at Huévar I (PAL project, pp. 197–207, PDFsam-assembled, no layers, no viewports):

- **Run a style census before anything else.** One `(type, colour, size)` class held exactly the printed tracker total (2,448 black quads at 4.3 × 25.2 pt). That is how you know you have the trackers.
- **Block outlines are thick strokes converted to fills**, one object per block in a colour of its own. Polygonise each object's own segments separately; mixing objects joins neighbouring blocks. Choose the face that holds exactly one block label and the **most trackers**, then the smallest area. Do not exclude by colour: red and light-blue block outlines were lost to an exclusion list meant for the fence and streams.
- **Combiner boxes are on the grounding plan**, not the layout: small symbols on the earth conductor. Two symbol styles meant two box types, black for 20-input and red for 18-input. The string schematics give their capacity (10 or 9 trackers), and the count per style checks the design: 180 = 10 blocks × 18, and 71 against an expected 72.
- **A box symbol can be hidden under a block label.** In block 11 the box grid broke exactly where the "11*" label box sits. Flag it, keep every tracker assigned, and do not invent the box.
- **Sheets of one set plotted at one scale differ by a translation.** Match a symbol both draw (station skids) by translation vote: 14 of 14 agreed on +82.9, −10.3 pt.
- **INV tags were merged into one long text run**, and some sit about 30 m from their skid. Use regex matches on character boxes, and pair tags to symbols one to one with a 60 m limit. A fixed 30 m nearest-neighbour test missed 3 of 14.
- **Look for plant coordinates in the memoria**, the text chapters, not only the drawings. "Coordenadas de la planta … ETRS89 Huso 29" gave a provisional anchor, and the PVsyst report's latitude and longitude confirmed it to about 0.01°.
- **PyMuPDF**: create all pages first, then take `doc[i]`. A page object made before `new_page` goes stale.

## 5b. Route D lessons (per-station cabling sheets with leaders and a key plan)

Learned on the route D site (ten *Cableado corriente continua (BT) CTIN-nn* sheets, 1:1,200, each with the same 1:15,000 key plan):

- **Check the scale from the tables, not only the viewport.** A 20-module table was 47.4 pt = 20.0 m at 0.4216 m/pt on every sheet, which confirmed that the Distiller re-prints kept the AutoCAD scale.
- **Module size in plan is foreshortened.** Cells were 1.0 × 1.77 m: a 1.96 m module tilted 25°. 40 modules per table over about 2,000 tables against the published plant size gave 306 W, which confirms the reading.
- **PyMuPDF on a rotated page**: `get_drawings()` returns unrotated coordinates, `get_pixmap(clip=)` takes displayed ones. Apply `page.rotation_matrix` to drawings and words once, and do everything else in displayed coordinates.
- **Part of the cable can be raster.** On the AutoCAD sheets many green cable runs were 34 × 564 px image strips, not vectors. Trace cables on a colour raster (4 px/pt, anti-aliasing off) for all sheets alike, dilate 1 px (strips meet a pixel out of line), bridge gaps up to 16 px along rows and columns (dots, leader ellipses and purple cables are drawn on top), then cut at the board symbols.
- **Rows come from the taps, and every table in a row is wired.** Taps sit on table boundaries and bunch in pairs near the boards, so "the table under the cable" undercounts. Pair taps to tables in order along each row with a monotone alignment. Cluster tap rows at a third of the row pitch: one row had taps along the top and the bottom edge of its tables.
- **Flattened tables**: draw the thin grey module strokes, fill holes (each cell is a closed box), open, label, and split runs at the table pitch (48.08 pt). Where a label covers cells, extend the row's grid to cover its taps.
- **Merge cable fragments only on the same row, only when adjacent, and never across a board.** A cross-row fallback glued circuits whose link to the board was drawn in black.
- **Name circuits from the leaders.** Each label `CIRC. N1-xx a TAnn-1-mm` has a leader whose ellipse sits on that circuit's cable: a direct, local mapping. Leaders are two-segment strokes (underline, then the segment to the tip, in either order) or two separate paths: join a loose diagonal to an underline end. Skip tips nearer purple than green (board leaders).
- **OCR every leader.** On the AutoCAD sheets the leader font maps characters with an offset and drops the digits (`&,5& 1 D 7$` = `CIRC. N1 a TA`), and the re-prints have no text. Single-line OCR of the crop above the underline (500 dpi, psm 7), then a whitelisted pass on the left 55–70% of the line. Normalise `TAO`, `TAQ`, `Nt`, `Ni`.
- **Repair OCR with order.** N1 numbers run top to bottom and west to east. Distrust a reading only if it is missing from a gap-free table, duplicated, or out of order; refill a gap only when exactly one missing number fits. An aggressive longest-run filter threw away good readings where two leaders tip in swapped order.
- **The circuit table is a check, not the truth.** Trust it only from PDF text or a gap-free OCR. The drawings themselves disagreed four times between leader and table (e.g. `N1-19 a TA09-1-10` on the drawing, TA09-1-09 in the table): use the board the cable physically reaches, as named by the other circuits on it, and list each case.
- **Boards side by side** (two or three at one row) are touched by several cables: name board symbols by one-to-one assignment over all touches, not first-touch votes.
- **Never run two OCR jobs that share temp file names.** A foreground run and a background batch both wrote `/tmp/lead.png`; sheet 1 read sheet 9's labels (`TA09`). Name temp files per process and per sheet.
- **Area polygons per combiner (and circuit, inverter)** are worth adding when strings are rectangles: union of the group's tables, closed at a radius just over half the row gap (2.1 m for a 4.03 m gap), clipped so they never cover another group's table. Keep a group split by an aisle or by another board's table as a multipart polygon rather than painting over the gap.
- **A sheet's view shows its neighbours' tables.** After assembly, drop a table whose centre lies outside its own key-plan block and inside another (one on the route D site; every station then had the same number of).

## 5b2. Route A with tracker outlines per station layer (Casilla)

- **One layer per CT, trackers as outline boxes with module cross-lines** (`0_CT Nº1` … `Nº14`). Count trackers from the boxes (the loose verticals are torque tubes, not sides), and modules from the cross-lines: 41 lines = 42 rows × 2 = 84 (2P). Equal object counts per layer (5,160) were the first hint of 120 trackers each.
- **Strings from the printed module total**: 140,812 / 28 = 5,029 exactly; 84-module trackers carry 3 strings and 56-module ones 2. Geometry is derived (thirds of the tracker).
- **Placing a printed coordinate that does not say which point it is**: the location sheet drew a circle around the plant. Register that sheet to the layout through symbols both draw (the 14 CT symbols: 0.1–0.7 m residuals) and take the circle centre. Check the bin size when locating symbols on a histogram: 0.25 pt bins read as 1 pt put the plant 7 km away.
- **A dashed plant contour does not close into a boundary**: closing the dashes merged it with the floodplain. Export the contour as drawn lines.
- **Unzip on the Mac cannot overwrite** (deletion is off): write over an existing file with `unzip -p zip member > file` instead.

## 5c. Rolling the hierarchy up from its children

- **Rule:** if the finest drawn level names its parents, every parent level must exist in the output (area + record point), but only build what is missing. Nothing existing is redrawn.
- `pvgeo/rollup.py`: area = union of the children closed at just over half the typical row gap, clipped off other groups' children, never overlapping. The row gap is measured between blocks of children merged at 0.35 m (strings inside a table can sit 5–10 cm apart; a "nearest non-touching sibling" test picks the string two rows over instead of the next row). Measured: the route A site 1.10 m, Arcos 2 1.9 m, the route D site 2.2 m, Huévar I 2.8 m.
- **Match parents on the ids the children carry.** the route D site strings carry inverter and combiner but not station; matching on the full chain would have duplicated every combiner.
- **Use the 90th-percentile row gap, not the median**, and cap at 5 m: Casilla's 3.85 m and 4.13 m trackers on a 9.1 m pitch leave gaps of 4.97 and 5.25 m, and the median left every station area in pieces (8 to 22 parts; 1–2 after).
- **Keep combiner areas even when a combiner has one circuit**; only a station that is a single inverter is skipped as a duplicate.
- Applied to the four sites: the route A site gained about 20 station areas (two inverter fields each, mostly two parts); Arcos 2 and Huévar I had nothing missing (one inverter per station); the route D site already had circuit, combiner and inverter areas.

## 5d. Labelled stringing sheets with colour fills (Bufali-Palomar) and printed box labels on a flattened sheet (Huévar II)

- **Group membership can be a colour fill rather than a layer.** At Bufali-Palomar the 40 `ND_CAJA_AGRUPACION_n` layers held only one legend stroke each; the group colours on the stringing sheets were raster images. Sample each structure's colour on a render (skip blue wiring, black and white), group same-colour structures into connected groups (centres within a row pitch), and match groups to the labels one to one on distance plus a count penalty. A group split by an aisle comes back as two components: merge leftovers into the label that already holds that colour.
- **The labels carry the check.** `area.inv.n STRINGS-SBCxx` gives each box's string count: all 40 matched, and the per-inverter sums matched the summary table. The same check exposed a typo: SBC32/33 printed `2.1.17` on the inverter 2.2 sheet. Trust the sheet and the table, and log the label.
- **Register sheets of one CAD model by a translation vote on structure centres** (pairwise differences binned at 1 m, then refined on nearest neighbours): 3 to 12 cm on six sheets at 1:500 and 1:750 onto the 1:2,000 layout. Viewport scales make it a pure translation.
- **A viewport `/BBox` is not a reliable filter.** On p. 238 a third of the structures lay outside the model viewport's box; filter by size and drop far-off legend samples instead.
- **Rotated pages (270°)**: keep geometry unrotated, convert once with `page.rotation_matrix`, and filter insets in displayed coordinates.
- **Printed station coordinates rounded to the metre** gave a 0.93 m RMSE three-point fit with scale 0.9997 and 0.03° rotation: good enough to call surveyed, and the residual floor is the rounding.
- **Flattened sheet with every box labelled (Huévar II p. 199)**: the boxes, their `X-Y` names and the 9/10-tracker groups were all on the layout sheet, unlike Huévar I where boxes had to come from the grounding plan. The groups are dashed rectangles drawn as small filled dash pieces (0.8 x 3 pt), not as dashed strokes: rasterise the pieces plus the block outlines, label the empty cells, and give each tracker the majority cell under its rectangle (tracker centres sat on a dash line 887 times). Each box takes the cell holding its label. A capacity-constrained assignment with a heavy penalty for leaving the cell put 2,363 of 2,448 trackers in their box's group; plain distance gave 65 split groups and an anisotropic distance was worse.
- **Sister projects can share a memoria.** Huévar I and II have the same text and module count but different layouts and plant coordinates. Compare the drawings before reusing anything.
- **Fixed-structure types from drawn size (Mediterráneo IV)**: the legend samples are drawn at another scale, but their width/height ratios (2D, 4D, 6D, 4D-1V-7, 2Vx6D, S_4H7) identify the types on the layout; the counts then matched the printed table type by type (139, 164, 73; 6D = 105 + 2Hx6D drawn as 6 x 6D). The printed table did not add up to its own total: compare against the rows and the total separately and report both.
- **A small inset coloured by CT is the station assignment.** Register it through symbols both views draw (the 8 CT skids: scale 0.4000, residuals 0.01 pt), not through structure edges (the inset is a cropped zoom, not the whole plant, so extent-based scale guesses fail). Vote each structure's CT with every coloured mark the inset uses: stroked column lines, stroked boxes for small tables, and fills. Structures outside the inset take the nearest coloured neighbour's CT; check it against the nearest skid (0 of 161 disagreed).
- **Group outlines -> polygonize -> faces**, each face to its `INV-06-nn` label one to one, leftover faces (a group cut by a crossing outline) to the nearest label. The drawn groups (8-16 strings) disagreed with the BT single-line (18 x 12 + 12 x 10): follow the drawing and log it.
- **Printed CT coordinates are CAD insertion points**: eight of them gave a 1 cm RMSE similarity fit at scale 1.0001.

## 5e. Photographed prints (Palmira I)

Phone photos of a laminated 1:2,000 sheet on a wall: one whole-sheet photo, six close-ups, one of the coordinate table. Code: `scripts/sites/palmira_i/` (rectify > mosaic > extract_rows > build_palmira).

- **Rectify on the sheet frame, then register the close-ups to it.** Frame corners by a black-hat scan of the border and a RANSAC line per edge. Close-ups by SIFT + RANSAC homography onto the rectified sheet: 1,600 to 4,700 inliers, 1 to 2 px residuals. A close-up of a table full of small text (the coordinate table) found 25 inliers and was useless. Mosaic finest source first.
- **Never trust the nominal sheet size for scale.** The frame was not the assumed A0 frame (the photographed frame works out to about 960 mm at 1:2,000). Take the scale from the drawing content: row pitch (printed 4.5 m, 10.86 px) and module width (table length steps of 2.747 px per module, 1.134 m) agreed within 0.4 %. Two independent measures along the two axes also check the rectification for anisotropy.
- **Rows by demodulation, not by peaks.** Inter-row gaps are bright, narrow and vertically continuous (white top-hat 9x1, blur 1x21). Multiply by exp(-2πix/p0), blur (σ 20 px), take the phase: row centres where cos(2πx/p0 + φ) is at its minimum. The phase follows the ±2.5 % pitch drift a photo warp leaves. Get the sign right: the blur of G·e^{-iθ} carries +φ, so 1/p = 1/p0 + (dφ/dx)/2π.
- **Presence by darkness against the local paper white**, not by contrast with the neighbouring gaps: labels written in the gaps between rows broke every contrast-based run.
- **Table lengths quantise cleanly** (peaks at 88/175/255/336 px = 30/60/90/120 modules, length = A + B·n), so modules per run are reliable (98 % of the printed total). But A is small, so any two splits with the same module total have nearly the same length (120+60 = 90+90). At about 2.4 px per module the table ends, the module hatch and the drive lines (linked-row trackers like the DuraTrack HZ v3 draw a driveline across every row) look alike, and pooled break evidence did not separate them: table sizes came out 104/135/125/179 against the printed 126/97/83/235. Report table sizes as derived, and say so before anyone uses them.
- **Field colours by CT did not survive the photos**: the per-run colour followed which photo it came from (white balance), not the legend. Split strings over the CTs with capacities in proportion to the printed inverter counts; plain nearest-CT gave 524 strings to one CT and 271 to another.
- **A printed coordinate with no visible symbol**: the pole label sat at the start of a line; take the line end, call it provisional.
- **What to ask for next time**: square-on shots in diffuse light (laminate glare), close-ups at 6 px per sheet mm or more, one straight-on shot per table.

## 6. Georeferencing lessons

- **Look for surveyed points printed in the document** and find them on the drawing as feature intersections (`match_points.py`). At Arcos 2, "cruce zanja-DPH" meant the DC home-run trench or MV trench crossing a stream. That gave three automatic GCPs at 0.48 m RMSE.
- **A point that does not match can still be a check.** Its predicted position should land on the right feature type on the general layout, as Arcos 2 crossing 4 did on the stream.
- **Constrain the search.** Allow scale within 3% of 1 and rotation within 3°, because CAD layouts are true scale and grid-north. Without limits, the four points match noise.
- **CRS from context.** UK on OS MasterMap: British National Grid, EPSG:27700. Andalusia west of 6°W: ETRS89 UTM 29N, EPSG:25829; sheets often say "UTM H29 ETRS89". Spain otherwise: UTM 30N, EPSG:25830.
- **With no coordinates at all**, a published site centre (planning documents, archaeology reports, GEM) gives a *provisional* one-point placement. Label it provisional everywhere.
- **The cloud workspace cannot reach OSM, Overpass or tile servers.** Do not plan on automatic matching against basemaps from here.
- **A shared key plan is a common frame.** When every sheet carries the same key plan with its own block highlighted, place each sheet by the IoU of its tables against the highlight (0.83–0.94 on the route D site), then correct with a symbol drawn at true size in both, such as the station transformer: shifts of 0.3–7 m, after which east-west neighbours sat a uniform 1.5 m apart. The block outline alone is biased by its margin around the tables.
- **Colombia**: MAGNA-SIRGAS with the old origins (false E/N 1,000,000): Oeste zone EPSG:3115 covers 75.58-78.58°W (Cali, Palmira); Bogotá zone EPSG:3116. Newer drawings may use the single national origin CTM12 (EPSG:9377, E about 4.6-5.2 million): the size of the printed X tells which.
- **Elsewhere**: pick the WGS 84 UTM zone for the longitude (a national SIRGAS or ETRS frame is usually within a metre). GEM and WRI give a plant point; place the plant centroid on it and say it is provisional.

- **Auto-aligning tracker rows to imagery**:
  - Rows repeat every 5–6 m, so a local search wider than half the pitch locks onto the neighbouring row. Do the coarse match over the whole site, where block outlines break the repetition, then the local matches within ±3 m.
  - Do not trust rotation from one global correlation at 1 m: pixel aliasing of narrow rows outweighs fractions of a degree. Solve rotation and scale from several regional shifts instead. On a synthetic test this gave 0.05° and under 1 m at 300 m from the centre.

## 7. Performance and environment

- `get_drawings()` on a 460k-path sheet takes about 20 s. Cache it (`cache/page_NN.pkl`).
- **Intersecting against 19k small stream polygons**: query an STRtree per geometry. Unioning everything first took 12 minutes, against under 2 with the tree.
- **Commands that run several minutes** should run in the background with a long timeout. Poll the output; do not start a second copy.
- **OCR is the slow step**: about 50 leaders × up to 4 Tesseract calls per sheet, 1–2 minutes a sheet. Run sheets one after another in the background.
- **Quote paths with spaces** ("the route A site.kmz"). Use absolute paths for zip targets: a relative `../../..` that resolves to `/` trips the safety check.

## 8. Site log

| Site | Document | Route | Result |
|---|---|---|---|
| Route A example | As-built layout, 1 sheet, about 500 layers | A | about 20 stations, 40 inverters, 400 combiners, 9,000 strings, 200,000 modules. Two CAD layer mix-ups fixed. Provisional placement from a published site centre. |
| Arcos 2, Puerto Real, 47 MWdc | Project PDF pp. 58–71 (PVcase stringing) + p. 55 layout + pp. 82–85 crossings | B | 14 CT, 224 DCB, 3,616 strings, 94,016 modules (= printed). 0.48 m RMSE in EPSG:25829 from three printed crossings. |
| Huévar I, Sevilla, 50 MWp | PAL project PDF pp. 197–207, flattened (layout p. 199 + grounding plan p. 200) | C | 14 CT, 251 combiner boxes (one hidden under a label), 2,448 trackers (= printed per block), 4,896 derived strings, 127,296 modules. Provisional placement from the memoria's plant coordinate (EPSG:25829). |
| Casilla Solar PV, Valencina de la Concepción (Sevilla), 49.3 MWp | Anexo urbanístico rev1 (37 pp.), layout on p. 37, 1:6,500, 147 layers | A | 14 CT, 1,678 trackers (= printed), 140,784 modules (printed 140,812: one string short), 5,028 derived strings of 28, 14 derived station areas. No inverters or combiner boxes drawn. Provisional placement: printed coordinate at the location-circle centre (EPSG:25829). |
| Route D example | Ten as-built DC cabling sheets, one per CTIN, 1:1,200 + key plan; six AutoCAD, four Distiller re-prints | D | 10 CTIN, about 160 level-1 boards, about 300 circuits (= circuit tables, checked by eye where OCR'd), about 2,000 tables / fused taps (about 200 per CTIN), about 86,000 modules, about 4,300 derived strings. Four leader-versus-table conflicts in the drawings logged. Provisional placement on the GEM plant point. |
| PS IM2 Bufali-Palomar I y II, Bufali (Valencia), 11.3 MWp | GVA project PDF pp. 238-244: layout 1:2,000 + one stringing sheet per inverter, 123 layers, pages rotated 270° | A/B (layer structures, colour-fill groups, printed SBC labels) | 2 CIT, 6 inverters, 40 boxes (all drawn), 655 strings = structures, 19,650 modules: all equal to print. Similarity fit on 3 printed points, 0.93 m RMSE (EPSG:25830). |
| Huévar II, Huévar del Aljarafe (Sevilla), 49.65 MWp | Junta project PDF p. 199, 1:3,500, flattened | C + printed box labels + dashed group cells | 14 CT, 252 named boxes, 2,448 trackers (= printed per subcampo), 127,296 modules; tracker-to-box derived (2,363 inside their group). Provisional one-point placement from the memoria (EPSG:25829). |
| PSFV Mediterráneo IV, Monforte del Cid (Alicante), 40.55 MWp | GVA project Parte 2 (rev. Jan 2025): p. 12 layout + CT-coloured inset (1:5,000), p. 11 CT4.6 BT block (1:1,500), p. 8 coordinates; flattened | C (types by size, CT from inset, CT4.6 groups from outlines) | 8 CT, 607 structures (type counts = printed table), 1,953 strings of 28, 54,684 modules (printed 54,852; the table is inconsistent). CT read for 446 structures, derived for 161. CT4.6: 30 inverters, 334 strings in outlines (single-line 336). Similarity fit on 8 printed CTs, 0.01 m (EPSG:25830). |
| Celsia Solar Palmira I, Palmira (Valle del Cauca, Colombia), 24.53 MWp | 8 phone photos of the laminated 1:2,000 layout (no PDF) | E (photo mosaic) | 345 tracker rows, 44,470 modules and 1,482 strings (98 % of printed 45,270 / 1,509); 543 tables (printed 541) but sizes derived and off the printed mix; CT fields derived with capacities by printed inverter count. Provisional one-point placement on a printed pole coordinate (EPSG:3115). |

## 9. Exchange formats and hierarchy questions (from the P&ID side's DEXPI export)

- The P&ID skill's DEXPI 2.0.1 export (upstream, Nov 2026) set the pattern: map to a recognised standard, validate offline in layers (schema, then model rules), never fail the main build on an export error, and log **every invented item with a code**. The solar equivalent is PVCollada 2.0 (`pvc_export.py`).
- PVCollada needs things drawings never show (MPPT inputs, cable lengths, component ratings, module positions in a rack). Synthesize the minimum for a valid tree and code each one; the report's code table is the checklist for the reader.
- The COLLADA 1.5 schema imports MathML and xml.xsd from w3.org. Offline, vendor a copy with the MathML element replaced by `xs:any` (PV files never use formulas) and a local xml.xsd stub; record the change in SOURCE.md.
- The official references Schematron is quadratic (document-wide XPath per reference): 1 minute for 20k module positions, hours for 200k. Read the same .sch, check the same rules with dictionaries, refuse unknown rule shapes, and test both against a deliberately broken file.
- Round trip: rack models are rounded to 0.1 m and placed with translate + rotate; IoU against the source tables was 0.987-0.997 on all eight sites.
- Scanned and photographed prints are the next route: the P&ID skill's page preparation (classification, contrast boost, OCR cross-check, tiling) already handles scans and can be reused.

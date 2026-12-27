# Cluster reports

A report is a PDF of a flow run's box plots: one or more comparisons, each of side A (one or more
clusters) against side B (other clusters, or the rest of the run), with every marker's boxes, the
cells per file and the numbers behind them. The PDF's numbers are the box plots tab's numbers
([cluster-panel.md](cluster-panel.md)), computed by a port of the tab's code that tests hold to
the last bit against the tab's own JavaScript. The routes are in contract section 3.8.

## Opening the builder

- **Create report** at the bottom of the box plots tab's right column, under the cluster's
  numbers. It opens the run's Reports tab, `report:<run>`, with the tab's cluster against the
  rest of the run as the first comparison when the builder holds none yet. The line beside it,
  "N reports of this run", opens the same tab.
- **Reports** under a done run in the explorer, and "Reports: <run>" for each done run in the tab
  strip's + menu, after its box plots.

The Reports tab has the builder above and the run's reports below.

## The builder

Each card has two groups of checkboxes, one per cluster, each with its colour.

- **A**: one or more clusters, **Grouped**, **Separately** or **Both**. Grouped pools them into
  one comparison: "Comparison 1: Clusters 1+2+3 vs the rest of the run". Separately makes one
  comparison per cluster, in cluster order, against the same B, each with its own pages in the
  PDF: "Comparisons 1 to 3: clusters 1, 2, 3, each vs the rest of the run". Both, which every new
  card starts on, makes those and then the pooled one: "Comparisons 1 to 4: clusters 1, 2, 3,
  each, then together, vs the rest of the run". With B the rest of the run, each cluster is held
  against every other cluster, and the pooled clusters against every cluster not among them.
- **B**: the rest of the run (every cluster not in A), or one or more clusters.

A cluster ticked on one side is off on the other, with a note that says why, so no comparison
can put a cluster on both sides. While B is the rest of the run its clusters are hidden and none
is off. Under each side a line gives its exact cells and its share of
the run as the box plots tab counts them, from the nugget weights: "Clusters 2+4: 14,273 cells,
13.3%". Separately, the line under A gives each cluster's, and B the rest of the run reads
"Rest of the run: every other cluster, for each." Both adds the pooled clusters' line under A,
and B the rest of the run reads "Rest of the run: every other cluster, for each; against them
together, 93,308 cells, 86.7%."

Comparisons are counted as the report holds them: a Separately card of 3 clusters is 3
comparisons and a Both card of 3 is 4, and the next card is numbered on from there. The cap,
the fault messages, Create PDF and the buttons below count the same way.

- **Add comparison** adds a card, up to the server's cap (`limits.report_comparisons_max` in
  `GET /config`).
- **Each cluster vs the rest** adds one comparison per cluster against the rest, in cluster order,
  ahead of the comparisons built by hand, which stay; a cluster already against the rest, on its
  own or in a Separately or Both card, is not added twice, and a card with no cluster on either side
  goes. It is off, with the reason, when the list would pass the cap or every cluster is against
  the rest already.
- **Remove** drops a card and **Clear** drops them all.
- **Title** is optional: at most 120 characters, letters, numbers, spaces and punctuation. It is
  sent without its leading and trailing spaces, and a blank title is none.

The builder checks the list as the server does and shows the server's own words, under the
comparison at fault and once for the list: no comparison, more than the cap, an empty side, a
cluster the run lacks, an empty rest (A holds every cluster, Grouped, or in a Both card's
pooled comparison), or a comparison that repeats an earlier one. A Separately or Both card shows
the first fault among its comparisons. The faults show after an edit or after Create PDF was
tried, so a tick in a Separately or Both card that passes the cap is marked at once; an empty
list's fault waits for Create PDF, and choosing Clusters for B leaves B empty for a pick, so its
fault waits until a B cluster is ticked or Create PDF is tried. A repeat shows once any card was
edited, since a tick in one card can make another repeat it: with each cluster against the rest
listed, ticking cluster 2 in cluster 1's Both card makes card 2 a repeat of its comparison 2.
Picking a mode with one cluster in A or none changes nothing sent, so it is not an edit.
An untitled report is named as its PDF is, "Run r1: cluster report", in the list too. Create PDF stays
reachable by Tab while the list has faults, with "N comparisons need a fix" beside it: a
Separately card whose 3 comparisons all repeat earlier ones counts 3. The
builder's state stays with the run's tab for the session, including the focus.

## Making the PDF

**Create PDF** sends `POST /runs/{rid}/reports` and the report joins the list below as a job of
kind `report`, with a progress bar ("Queued", then "Making the PDF · N%") and Cancel; once Cancel
is pressed the row says "Cancelling…" and Cancel is off until the job ends. The bar reaches 8%
once the run's nuggets and sampled cells are read, 25% once every comparison's numbers are made,
45% once every comparison's pages are laid out, 95% once every page is drawn and 98% once the PDF
is written; it moves after each comparison and each page, and a cancel is checked at each of
those steps. The job is done once the PDF is in place. A report's `progress` is its job's, read
from the worker while it runs, in every route that shows the report. Then a toast says "The report is ready." and the row has **Download PDF**, named
`datanuggets-report-<run>-<report>.pdf`, with its pages and size. A failed or cancelled report
shows the error. Each row has **Delete**, which asks first and is off while the report is being
made. The job's own tab names the report and opens the run's reports once it is done.

Reports are records of the workspace, like runs: `GET /workspace` lists them, so they are there
after a reload, and `GET /runs/{rid}/reports` lists a run's.

## What the PDF holds

Every page is 595.28 x 792 pt, A4's width by US Letter's height, so it prints at 100% on either
paper without cutting a margin. Everything is vector: text in DejaVu Sans and DejaVu Sans Mono,
embedded as TrueType, so it can be searched and copied; boxes, bars and lines as paths; no images.
DejaVu has no Chinese, Japanese or Korean characters, so a title or name written in them prints as
empty boxes in the PDF; the screen shows it as typed. Each page's footer names the run, the title, the report, when it was made and the page.

**Layout.** No text is smaller than 7 pt, and every page keeps the same margins. A section's
heading stays with at least its first 3 rows (`REPORT_KEEP_ROWS`), so no heading ends a page,
and a section of 6 rows or fewer (`REPORT_KEEP_WHOLE`) moves to the next page whole rather
than split. A table or chart that runs onto the next page repeats its heading marked
"(continued)" and its header row or key there, and its last two pages share its rows so
they end near the same height (evenly, where both hold only that table or chart), so no
page is left holding a few rows or mostly empty. A table wider than the page (the Numbers
table, for long marker names) narrows its Marker column, breaking a long name after a
hyphen, so its numbers stay on one line; it wraps a number range only where keeping them
whole would leave the table more than a quarter taller (`REPORT_NUMBER_WRAP`), as when
every name would stack three or four lines deep. A comparison runs from section to section
without a page break of its own, and each page it runs onto starts with its title marked
"(continued)".

**The cover**: the title (or "Run r1: cluster report"), when it was made and the versions that
made it, then:

- Contents, under the title: each comparison and its first page, in two columns from 4
  comparisons and three from 21, so it fits on the first page. A report of one comparison
  has none.
- Run: its id and title, when it was made, its clusters, cells and nuggets, and its sampled cells
  (how many, with `cells_per_file` and the server's total cap).
- How the numbers are made, in a paragraph.
- Files: per file its number and name, its group, the events and the populations kept with their
  events (from the gate), its cells in the run and share, and its sampled cells.
- Gate: its settings, copied when the report was asked for. A gate deleted before then is named,
  "(deleted before this report; its settings were not kept)", and the files' events are `–`.
- Settings that shaped the clusters: the clustering rows of the run's Record tab, the channels
  clustered and left out, the Transform and Scale stages, dn_num1, dn_num2, the seed, the row
  filters, and `cells_per_file`. A channel left out and a row filter's channel are named as
  the cluster form names them, the stain then the `$PnN` ("IgG (FJComp-Alexa Fluor 647-A) <
  518,100"), from the run's channels or the gate's first file, copied with the gate; with the
  gate deleted, a channel the run did not cluster keeps its `$PnN`.

A term and its value that fit in half the page's width sit in half of it: a section of such rows
only (the gate's settings) in two columns, down the first and then the next, and among longer
rows (the run's sampled cells, the channels clustered) each run of two or more two to a line,
left then right, so dn_num1 and dn_num2 share a line. A cover that runs onto a second page starts
that page at the section that leaves its emptier page fullest, so 13 comparisons keep the cover
on one page and a longer contents never leaves a few rows of the settings alone on page 2.

**Each comparison**, from a new page:

1. "Comparison i of n: A vs B", and a line per side: its name, exact cells, share of the run and
   nuggets, as the box plots tab heads a cluster, then its sampled cells as "N sampled".
2. Markers: A and B. Every marker of the run in its order, A's box above B's, on one axis in the
   run's plotted units, under a key that names each side with its exact cells and sampled cells
   ("A: Clusters 2+4 · N cells · M sampled"), as the box plots tab's key names a side.
   Boxes are weighted quartiles; whiskers reach the last value within 1.5 IQR. Each box's median
   [Q1, Q3] is at the right. An arrow after a marker's name, ↑ or ↓, says A's median is above B's
   upper quartile or below its lower one. At most 36 markers a page; the rest continue on the
   next page under the heading marked "(continued)", with the key again, the last two pages
   sharing the markers by height.
3. Notes: each side's sampled cells beside its exact cells ("1,240 sampled of A's 18,549 cells,
   6,760 sampled of B's 89,032 cells") and how they are weighted, the units, the box and arrow
   rules, and a side with fewer than 5 sampled cells, which has no boxes. That note gives the
   side's exact cells first, as the box plots tab's does ("A has 1,234 cells, but only 3 of the
   sampled cells fall in it; a box needs 5, so A has no boxes.").
4. Cells per file: a bar per file for A and for B, each with its cells and its share of the file.
   A's and B's bars share one scale, as the box plots tab draws them.
5. The same as a table: per file, per group when the run has groups, and all files (the All files
   row's shares are of the run).
6. Numbers: under its heading, each side's cells and sampled cells, then per marker A's median,
   Q1 to Q3 and whiskers, B's, and "higher", "lower" or `–`.

When neither side has a box (each has fewer than 5 sampled cells), the comparison has no markers
chart and no Numbers table: its notes say why, and its cells per file follow as always.

A run made with `cells_per_file` 0 has no sampled cells: its report has the counts, the bars and
the tables, and says it has no boxes.

**Greyscale**: A's boxes and bars are filled with its cluster's colour, outlined in that colour
darkened to a relative luminance of at most 0.45; B's are grey outlines with no fill. So A and B
read apart on a greyscale printer, and a pale cluster colour still prints a dark edge. The
direction of each difference is in words and arrows, never in colour alone.

There are no p-values and no tests: like Compare, a report describes the cells it has.

## The numbers are the screen's

- **Cells are exact.** A side's cells are the sum of its nuggets' weights: on the screen,
  `sides.js` `sideCounts` adds up `shared/cells.js` `cellTotals` per cluster (the counts the
  legend, the plot and the box plots tab use), and the server adds the weights in nugget
  order; the run's cells and each file's the same. Each weight is a whole number of kept
  cells, so every sum is exact in any order and the two agree to the cell. A sampled count
  appears only as "N sampled" or under "Sampled".
- **Boxes come from the sampled cells** that `GET /runs/{rid}/cells` sends, read by the same
  function (`core/run_cells.py`), each cell weighted by its file's kept cells over its sampled
  cells, as `stats.js` `cellWeights`. Quartiles are `stats.js`'s weighted quantile (the Hazen
  rule when the weights are equal) and the whiskers its rule, with every sum taken in the order
  the JavaScript loop takes it, so each float is the screen's to the last bit.
- **The rest of the run** is every cluster not in A, so a single cluster against the rest is the
  box plots tab's own pair of boxes.
- **Text** goes through a port of `shared/format.js` (`jsfmt.py`): `toPrecision` and `toFixed`
  with JavaScript's rounding, the en dash for a missing number, and the tab's labels.

The job writes `report.json` beside the PDF with every number and string the pages draw. The
tests hold them to the web's code run in Node:

- `app/tests/test_report_parity_web.py`: every cluster of the public PBMC runs r3 and r7 against
  the rest, five sets of clusters against each other, the units and clustering rows, and the
  number formats over about 2,000 values with the rounding ties among them.
- `app/tests/test_report.py`: a real flow run through HTTP; its report's numbers against those
  built from `GET /plot` and `/cells`, and against `stats.js` on those payloads.
- `app/tests/test_report_pdf.py`: the PDF read back, page by page, against `report.json`.
- `app/tests/test_report_web.py`: the builder's names, live counts and every fault message against
  the server's, Separately and Both cards' as the request sends them.
- `app/tests/test_report_builder_web.py`: the builder and the run's reports drawn on r3 in Node,
  and the + menu's Reports entries.

## Caps and limits

| Cap | Trial | Local |
|---|---|---|
| `report_comparisons_max`, comparisons in one report | 24 | 100, the k cap, so each cluster vs the rest always fits |
| `reports_per_run` | 20 | none |
| title | 120 characters | 120 characters |

A run at `reports_per_run` takes no more (409 `wrong_state`) until one is deleted; none is ever
dropped to make room. A report is a job like any other, under the job caps: pending and hourly
jobs per IP, the queue and the job timeout. A report's PDF is not counted against
`WORKSPACE_BYTES`; the free-space floor (`MIN_FREE_BYTES`) still refuses a job below it.

## Deleting

- A report: Delete in its row (`DELETE /runs/{rid}/reports/{pid}`) removes its record and its
  folder. While it is queued or running the server refuses (409 `wrong_state`): cancel it first.
- A run: its delete removes its reports with it, and is refused while one of them is being made.
- A gate: its delete leaves its runs' reports as they are; a report made after it names the gate
  as deleted.
- `DELETE /workspace` removes every report.

At boot the server removes every report folder that is not a done report's: a job the stop cut
off (failed by then) or a folder with no record.

## Files on disk

`<workspace>/reports/<pid>/report.pdf`, written as `report.pdf.part` and renamed once whole, and
`report.json`. A failed or cancelled job leaves no folder. Only the job's worker imports
matplotlib, with its PDF backend and every rcParam in an `rc_context`; the API process never
loads it.

## The `cluster.more` slot

The box plots tab's page (`features/cluster-panel/tab.js`) puts every part registered in slot
`cluster.more`, rendered with `{rid, cluster}`, in one `div.cp-slot` after the panel, in the
order the features mount, and `cluster-panel.css` places that host in the right column under the
one-marker chart where the page has two columns. The report feature mounts last, so its Report
section with Create report is the host's last part, under the cells table's Cells section with
**Cells of cluster C (N)** ([cell-rows.md](cell-rows.md)). The slot needs nothing of `panel.js`.

## Fixture mode

The fixtures' `GET /config` has the caps and limits, and their workspaces have `"reports": []`.
The builder works on the recorded runs, with their live counts and checks. Create PDF has no
fixture, so it shows the missing-fixture error (contract section 6), and a report row on a
fixture page has no download link.

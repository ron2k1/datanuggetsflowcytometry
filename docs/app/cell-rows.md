# Cells of a nugget or a cluster

The cells table lists the cells of one nugget, or of one cluster, and points each one to where it
is in the uploaded .fcs file: the file and the upload it came from, the event's number in the
file, and a check that the upload is still the file the run read. Each row then gives the cell's
nugget and cluster, its distance to its nugget's center, every channel's value as the run read it
from the file, and the arcsinh value the run clustered for each clustered channel. A table of any
size downloads as one CSV. The routes are in contract section 3.9; the server feature is
`features/cellrows`, the page's `features/cell-rows`.

## Opening a table

- On the plot's point card, **Show its N cells** for a nugget, and **Show its nugget’s N cells**
  for a sampled cell (the Cells view), open the nugget's cells. N is the nugget's weight, the
  cells it holds, exact. From a sampled cell the table opens at the page that holds that cell,
  with its row marked and scrolled into view.
- In the box plots tab, **Cells of cluster C (N)** opens the cluster's cells. It sits in the
  right column under the one-marker chart, above Create report, and N is the cluster's cells,
  the sum of its nuggets' weights, as the legend counts them.

Each table is a tab of its run, keyed `cellrows:<run>~c<cluster>` for a cluster and
`cellrows:<run>~f<file>n<nugget0>` for a nugget.

## Which cells

A nugget's cells are the rows of its file's `events_N.csv` with its `nugget0`. A cluster's are
the rows of every `events_N.csv` with its `cluster`. These are the kept (gated) cells the run
clustered, so the counts are exact: a nugget's equal its weight and a cluster's the sum of its
nuggets' weights. The rows come by file, then by event, until a sort is picked; ties in any sort
go by file, then event, and a missing value sorts last either way. A cluster's table whose cells
are in more than one file filters to one from a select that lists each file with its cells
(`All files (6,204)`, `190.fcs (479)`, ...). Pages hold 500 rows, Previous and
Next step through them, and the line above the table names the files and the exact count.

## The values

The server reads each file again from its upload with the package's `kept_values`, the reader
and checks the run itself used: flowio's `as_array(preprocess=True)`, then the rows of
`events_N.csv`. So the values under **In the file, as flowio reads it** are the values the run
read, which aren't always the number the file's DATA segment stores. flowio decodes a channel
stored on a log scale (`$PnE` other than `0,0`), divides out a gain (`$PnG` other than 1), and
multiplies a Time channel by `$TIMESTEP`. A channel changed so is marked `*`, its head's title
says how, as in `times $TIMESTEP 0.0001`, `divided by $P7G 2.0` or
`$P5E 4,1: stored on a log scale, decoded to linear`, and a note under the table repeats each.
Another reader's raw channel values can differ on those channels; the event is the same one.
In a file stored as integers or 32-bit floats (`$DATATYPE I` or `F`) the table works a Time
channel's product out in decimal: the stored value (a whole number as itself, a float32 fraction
as its shortest decimal) times `$TIMESTEP` as the header writes it. So 1036 ticks at 0.0001 read
0.1036, where flowio's float64 product is 0.10360000000000001, and a float32 file's 0.1 at 0.01
reads 0.001, not 0.0010000000149011613. The stored value is found again from flowio's product:
the integer, or in an `F` file the float32, that times the step gives the product back bit for
bit, which no other integer or float32 does. A value keeps flowio's product when its stored
value isn't found so, when the decimal product needs more than a float64's 53 bits before its
one rounding, or when the Time channel is also on a log scale (decoded after the scaling); so
does every value under a step that isn't a positive decimal of at most 16 digits and 22 places,
and every value of a `$DATATYPE D` file, where a float64 a few ulps off a whole number gives the
whole number's product and the stored value can't be told from it. The arcsinh and the distance
keep flowio's product, as the run did.
The app applies no compensation of its own: values a file holds compensated, such as FlowJo's
FJComp channels, stay compensated, and values it holds uncompensated stay so. A file with a
spillover matrix says so on its line above the table.

The table shows the channels of its first file, in that file's order, that every file of the
table has; the channels the run clustered are always among them. Under **arcsinh(x / c), as
clustered** each clustered channel goes through the run's own transform, `arcsinh(x / c)` with
the channel's cofactor from run.json (the head's title gives `c`). Only the table's own cells are
read from the file, and the arcsinh is taken value by value on them as the run took it on its kept
cells, so a cell's value doesn't depend on the cells read with it. A run made with no transform
has no such columns.

The run's record is its output files: `events_N.csv` for every cell's nugget and cluster, and
`cells.csv` for the values of the cells it samples. The table recomputes its values from the file
each time it fills, and a test holds them to that record: for every cell `cells.csv` samples, the
table's arcsinh values equal `cells.csv`'s as float64 (it writes the shortest text that reads back
as the same number), and its file values equal flowio's read (that file has no Time channel; a
unit test holds Time to the decimal product). That holds where the run was made:
the arcsinh comes from the platform's math library, so a run made on one platform (the app's
Linux image, say) and opened on another (a Mac) can differ from `cells.csv` in the last bit or
two of a value, about 1e-16 of it. A file stored as 32-bit floats (`$DATATYPE F`) shows each
value as the shortest decimal of that float, so the CD4 of event 55,046 of 190.fcs reads
53437.633, not 53437.6328125; other files show the full float64. Each file is judged on its own
cells in the table, so a cluster's table and its CSV write a float32 file's values the same way
whatever the table's other files hold. The arcsinh
values and the distance show to four significant digits, with the full number in each cell's
title.

## Distance to the nugget's center

The package builds a file's nuggets on the clustered channels' arcsinh values, scaled to SD 1 over
the run's kept cells when the Scale stage ran, and assigns each cell to the nearest center by
Euclidean distance. The **Distance** column measures each cell's distance to its nugget's center
in that space, from the center `nuggets_N.csv` holds, and its head names the unit. The text over
the table says which space, one of four:

| Run | Text |
|---|---|
| arcsinh, Scale stage (the default) | `arcsinh(x / c) of the clustered channels, each scaled to SD 1 over the run's kept cells; Euclidean, in those SD units.` |
| arcsinh, no Scale stage | `arcsinh(x / c) of the clustered channels; Euclidean, in arcsinh units.` |
| no transform, Scale stage | `the clustered channels as the run read them, each scaled to SD 1 over the run's kept cells; Euclidean, in those SD units.` |
| no transform, no Scale stage | `the clustered channels as the run read them; Euclidean, in the file's units.` |

Each follows `Distance to the nugget's center, where each cell was assigned to its nugget: ` and
ends with what the center is, by the run's center method (`settings.center_method`; a run that
records none read as the package reads it, `mean`):

- `original`, the default: " The center is one of the nugget's cells, the one each cell was
  assigned by (center method original), tagged center." The distance is the one the assignment
  used.
- `random`: " The center is one of the nugget's cells, picked at random once the cells were
  assigned to a first-pass center this run did not keep (center method random), tagged center."
- `mean`: " The center is the mean of the nugget's cells (center method mean), so no cell is
  tagged; the cells were assigned to a first-pass center this run did not keep."

A cell sits at its nugget's center when its distance is within 1e-9 times (1 + the center's
length) of 0. It gets the tag **center** and the distance 0. Cells with the same values, such as
duplicate events, all sit there and all get the tag, whose title then says how many:
`3 cells sit at this center (duplicate events)`.

## Where each cell is in the uploaded file

| Column | What it is |
|---|---|
| File | the file's name in the workspace, its number in the run in the title |
| Upload | the upload the run read the file from, `u1` |
| FCS event (from 1) | `event 39,836 of 71,106`: the event's place among the file's events, from 1, of all the file holds; `events_N.csv` and `cells.csv` count it from 0 as `event0`, so it is `event0 + 1` |
| SHA-256 | `matches` when the upload's size and SHA-256 equal the run's record of the file, with which record and when in the title |
| Nugget (from 1) | `nugget0 + 1`, the number the plot gives the nugget within its file |
| Cluster | from 1, the nugget's |

The line above the table gives, per file, its number and name, its upload, its own `$FIL` when
the file has one, the first 12 hex digits of its SHA-256 (all 64 in the title and in the CSV), and
its cells of the table out of its events. Names are the ones the workspace gave the uploads: the
app keeps letters, digits, `.`, `_` and `-` of the name a file was uploaded under and makes the
rest `_`, so `C10 190.fcs` is `C10_190.fcs`, and a second upload of a name takes `-2`. `$FIL`
keeps the name the instrument or the export wrote. To check a copy of your own is the file, compare
its SHA-256 with the table's: `certutil -hashfile 190.fcs SHA256` on Windows,
`shasum -a 256 190.fcs` on macOS and Linux.

The server checks each file before it reads any of its events, and re-hashes it only when its size
or modification time changed since it last checked it. A file that fails a check refuses the
table with a 409 that names it by its upload and run, and no row is shown:

| Fault | Message |
|---|---|
| the upload was deleted | `190.fcs (upload u1), file 1 of run r2, is no longer in this workspace, so its cells can't be read back. Upload it again and make the run again.` |
| the file is gone from disk | `190.fcs (upload u1), file 1 of run r2, is missing from the workspace's uploads.` |
| its size or SHA-256 changed | `190.fcs (upload u1), file 1 of run r2, isn't the file the run read: its SHA-256 differs from the run's record (sources.json).` |
| a `$PnN` name repeated | `190.fcs (upload u1), file 1 of run r2: its channel FL1-A appears more than once among the file's $PnN names, so its values can't be read back by name.` |

Since the table reads the uploads, deleting a run's files ([deleting.md](deleting.md)) leaves its
cells tables with the first of these refusals.

## `sources.json`

A flow run writes `sources.json` in its folder as it starts: its gate and, for each of the gate's
files in order (left-out files too), the file's number from 1, its name and upload, and the size,
SHA-256, event count, `$PnN` and `$PnS` names the gate recorded for it.

```json
{"schema": "dnapp-run-sources/1", "gate": "g2",
 "files": [{"number": 1, "name": "190.fcs", "upload": "u1", "size": 11096133,
            "sha256": "<hex>", "n_events": 71106, "pnn": ["FSC-A", ...], "pns": ["", ...]}]}
```

It holds no path: a file is found again through its upload, so a data folder moved elsewhere still
works, and the record stays with the run after its gate is deleted. It is one of the run's files
(the Files tab, `download.zip`). The plot payload takes each file's event count from it, which the
point card shows (`(of 71,106 events)`).

A run made before runs wrote it takes the same record from its gate while the gate stands, and
says so (`"source": "gate"`). The gate must be done, list as many files as it has uploads, and
each upload must have the gate's name and size for its file, and its SHA-256 when the upload
records one; otherwise nothing can be traced and the table is refused with 409 `wrong_state`:

- `Run r2 was made before runs kept a record of their files (sources.json), and its gate g2 has been deleted, so its cells can't be traced to the uploads.`
- `… and its gate g2 has no readable record of them.`
- `… and its gate g2 records 4 files for 3 uploads, so its cells can't be traced to the uploads.`
- `… and its gate g2 records file 1 as 190.fcs (11,096,133 bytes), which isn't upload u1 (190-2.fcs, 11,096,133 bytes), so its cells can't be traced to the uploads.`

A `sources.json` that isn't such a record is refused too (`Run r2's sources.json is not a
dnapp-run-sources/1 record.`), and so is a run whose clustered file is missing from its record.

## The CSV

**Download CSV** gives every row of the table, every column, all its pages: a cluster's, or one
file's of it when a file is picked, or a nugget's. The file is `<run>-cluster<C>-cells.csv`,
`<run>-cluster<C>-file<N>-cells.csv` or `<run>-file<N>-nugget<n>-cells.csv`, and its header is

```
file,file_number,upload,sha256,fcs_event,event0,total_events,nugget,nugget0,cluster,distance,center,fcs:<$PnN>...,arcsinh:<label>...
```

- `fcs_event` = `event0 + 1` and `nugget` = `nugget0 + 1`; `file_number` and `cluster` count from
  1; `total_events` is the file's events; `sha256` all 64 hex digits.
- `center` is 1 for a cell at its nugget's center and 0 otherwise, empty under center method
  `mean`.
- `fcs:` columns, one per channel by its `$PnN`, are the values as flowio reads them, as in the
  table and in its number format; a value that is not a number is an empty cell. `arcsinh:`
  columns, one per clustered channel by its label, are there when the run has the transform.
  They and `distance` are at full float64 precision.
- The rows go file by file in file order, each file's in event order. The header and every name
  and upload cell are formula-safe, as the run's own CSVs are (contract 3.6).

The server checks every file of the CSV before it sends the first byte, so a refusal is a JSON
error. It then reads and writes one file at a time. A read that fails after that (a file changed
on disk in between) closes the response without its end, so the download fails rather than
saving a CSV that looks complete; it never holds an error row.

## Caps and limits

| Name | Trial | Local | What |
|---|---|---|---|
| `cellrows_table_max` | 200,000 | 1,000,000 | cells one table holds, lowered until its values fit in 256 MB |
| `cellrows_export_max` | 500,000 | none | cells one CSV holds |
| `cellrows_fills_per_ip_minute` | 30 | none | tables one address reads from the files a minute |
| `cellrows_exports_per_ip_minute` | 6 | none | CSVs one address starts a minute |

`GET /config` sends them with the other caps, and each page sends the table cap it worked to in
`limits.table_max`. A table holds its rows sorted and paged in memory, so one table's values must
fit in the 256 MB the server keeps (`CELLROWS_CACHE_BYTES`): 8 bytes per channel and per clustered
channel of each row, and 48 for its file, event, nugget, cluster, distance and center. On the four
Aurora demo files (39 channels, 32 of them clustered) that is 415,584 cells, so a local server's
tables of those files stop there. Over the cap a table is refused with 413 `too_large`, param
`file`. With caps of 4,000, cluster 3 of a run of those files (6,204 cells: 479, 1,309, 68 and
4,348 in files 1 to 4) reads:

- over it in all its files: `Cluster 3 has 6,204 cells, more than the 4,000 one table shows on this server. Pick one file: 190.fcs 479, 193.fcs 1,309, 199.fcs 68, 223.fcs 4,348.`
  The page then shows the file select, filled from the plot's counts.
- one file over it: `223.fcs holds 4,348 cells of cluster 3, more than the 4,000 one table shows on this server; Download CSV gives them all.`
- one file over it and over the export cap: `…, and more than the 4,000 it exports at once: the run's events_4.csv lists them, and the app run on your own computer (local mode) shows them all.`

A nugget's table over the cap reads `Nugget 116 of 190.fcs has …`. A CSV over the export cap is
refused before any byte: `The CSV would hold 6,204 cells, more than the 4,000 this server exports
at once. Pick one file.`, or, when its cells are all one file's already, `The CSV would hold 4,348
cells, more than the 4,000 this server exports at once, all of them in 223.fcs: the run's
events_4.csv lists them, and the app run on your own computer (local mode) exports them all.`
Download CSV is off on a page over the export cap, its title saying which.

A table filled once is kept (an LRU of 256 MB across the server) with its rows of
`events_N.csv`, so its other pages, sorts and CSV read nothing, neither the .fcs files nor
`events_N.csv`; a table being filled reads each `events_N.csv` once. A kept table is dropped when
one of its files changes on disk or its run is deleted. One table reads its files at a time,
server-wide: a request waits up to 60 seconds for the read and is then refused with 503 `busy`,
`The server is reading other .fcs files for a cells table; try again in a moment.` A second
request for a table being read waits and takes it from memory. Before reading a file the server
estimates the memory the read of the table's cells in it holds at its peak, as the package
estimates a run's read, and refuses with 503 `busy` when it is more than the read's part of the
memory free now: the package's share, 80%, divided between the jobs the server runs at once
(`DN_WORKERS`) and the one table read, so the read never plans on more than the part each gate
or flow job plans its files within (80% / `DN_WORKERS`): `Reading 190.fcs (upload u1) for its
cells needs about 3,000 MB of memory, and the server has 1,000 MB to spare now; try again in a
moment.` Where the free memory can't be read it reads. The per-address limits answer 429
`rate_limited` with `Retry-After`: `Too many cells
tables read from this address in the last minute; try again later.` and `Too many cells CSV
exports from this address in the last minute; try again later.` A page served from memory counts
against no limit.

Each refusal shows on the page with the server's words and **Try again**, and Download CSV is off
while the table is not loaded.

## Fixture mode

The fixtures hold no .fcs file, so a table asks for nothing. Its tab says `The cells table reads
the run’s .fcs files on the server; fixture mode has none of them.`, and Download CSV is off with
the title `The CSV comes from the server; fixture mode has none`. The point card's button and the
box plots tab's part still show, with their exact counts, and open the tab.

## Tests

- `app/tests/test_cell_rows.py`, on a run of two uploads of a real file: `sources.json` and the
  plot's event counts, read without the gate's `gates.json`; a nugget's and a cluster's rows are
  `events_N.csv`'s; the parity test, each sampled cell's arcsinh values in its cluster's table,
  its CSV and its nugget's table equal to `cells.csv`'s and its file values to flowio's read; a
  nugget's table reading only its own cells, admitted on them within the read's part of the
  memory share, and each `events_N.csv` read once a table, not again for a kept one's pages or CSV;
  flowio's preprocess notes and the spillover flag on a written file, and the Time channel and
  step `fcs_header` names (none for a log-scale Time or `$TIMESTEP` 1); the distance in the
  assignment space, each cell's own nugget its nearest center or one as near to 1e-12 relative
  (the lowest index on a tie, as the package's `nearest_index` takes, which is private to the
  library and so not imported); a mean run's text and no tag; sorts, pages, the file filter and
  opening at a cell; every 413 text; the per-address limits; the 503 on memory; a second page
  read from memory; a repeated `$PnN`; the CSV's header,
  rows, formula safety, check before the first byte and unfinished end; `/health` staying fast
  while a table fills and while a CSV streams; an old run traced through its gate, and refused
  when its gate is gone or disagrees; each refusal naming the file by its upload.
- `app/server/dnapp/features/cellrows/tests/test_cellrows_unit.py`: the caps, the sort keys and
  their ties, the number formats, each file's values by its own float32 check on a page and in
  the CSV, a Time channel worked in decimal (an integer file's ticks, a float32 file's values,
  a `$DATATYPE D` file's left as flowio's, a product too long to hold exactly, the steps refused,
  and seeded ticks and float32s against Python's `Decimal`) and `read_file` giving it so while
  its arcsinh keeps flowio's product, the Scale stage's three shapes in run.json, the
  CSV's formula guard, a page cut from a sorted table, every cell at a center tagged with the
  tie, the cache's bytes and a deleted run, `sources.json` round trips, `file_check`, the center
  method as the package loads it.
- `app/tests/test_flow_files_at_once.py`: `flow.read_memory`, which admits a table's read, giving
  the memory share split between the readers it is asked for.
- `app/tests/test_cell_rows_web.py` draws the tab in Node from the server's answers: a cluster's
  head, files and columns; a nugget's table opened at the clicked cell with its center tagged; the
  requests a sort, a page and a file make; the empty, refused and over-the-cap states; Download
  CSV off over the export cap; fixture mode asking for nothing; the point card's button; the box
  plots part before Create report; the Files tab's notes on what counts from 0.

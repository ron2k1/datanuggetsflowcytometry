# Release notes

## 0.1.0a11

This release gives every default run folder its own name. It's on PyPI as `datanuggets-flow==0.1.0a11` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a11`. The `datanuggets` library and the dependencies are those of 0.1.0a3, and the app is that of 0.1.0a10.

### Fixed

- A run without `--out` names its folder `outputs/flow-<timestamp>-<id>`, or `outputs/flow-gates-<timestamp>-<id>` with `--gates-only`, where the id is eight random hex digits. The name was the time alone, so two runs started in one tick of the clock, up to 16 ms on Windows with Python 3.12, chose the same folder and the second stopped with `output path already exists`. It never wrote into the first run's folder. `--out` is unchanged ([Outputs](cli.md#outputs)).

## 0.1.0a10

This release gates several files at once, draws the app's box plots as violins on request, and lets a report compare clusters one at a time. It's on PyPI as `datanuggets-flow==0.1.0a10` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a10`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### Changed

- The gate step reads and gates up to `--jobs` files at once, as the cluster stage's passes have since 0.1.0a7: fewer when 80% of the memory free can't hold them, estimated from each file's `$TOT` and `$PAR` before any file is read. The first file still settles the gate's two channels, so a later file, once read, is gated only after the first file has been read. Each file's lines, warnings and figure panels come in file order, so `gates.json` (but for the time it records), `gates.npz`, the figures and the printed lines, the run's own warnings included, are the same byte for byte for any `--jobs` (another package's warning, such as flowio's, can show fewer times: [Several files at once](cli.md#several-files-at-once)), and a run that fails stops with the lowest-numbered failing file's error. `--gates-only` takes `--jobs` now ([Several files at once](cli.md#several-files-at-once)).
- `gate_files` and `gate_stage` take `n_jobs`, the files read at once, which `cluster_stage` takes from `ClusterSettings.n_jobs`, and `check` and `memory_share`, as `cluster_stage` does. `n_jobs` is `-1` by default, one file per core, so a `read` or `ranges` passed in is called from several threads at once, and must be thread-safe; `n_jobs=1` runs one file at a time on the calling thread, as before. `gate_files`, and so `gate_stage`, first sends a `"gate"` event with `file` None and nothing to print, whose data says how many files it runs at once ([API](api.md)).

### App

- The gate job reads and gates files at once, within its part of the memory free, 80% divided by `DN_WORKERS`, as flow jobs do. Its step line reads `Gating: 4 files at once` while the files run, and Cancel takes once the files running finish ([docs/app/contract.md](app/contract.md)).
- The box plots tab has a **Box** / **Violin** switch. Violin draws each box of both box charts as a weighted Gaussian kernel density of the same sampled cells, each counted as its file's kept over sampled cells as the boxes count it, so a violin and its box agree whatever the files' sizes. The values are binned onto the drawn points as R's `density()` bins them, so a few far values, such as a saturated cell, can't hide the bulk. A bar from Q1 to Q3 and a dot at the median inside each violin are the box's own numbers, and the labels, hovers and tables keep the boxes' numbers. A row whose values are all equal keeps its box. The tab starts on Box and keeps its choice; reports keep box plots ([docs/app/cluster-panel.md](app/cluster-panel.md#violins)).
- Each report card's side A is **Grouped**, **Separately** or **Both**. Grouped pools the ticked clusters into one comparison, as before. Separately makes one comparison per cluster against the same B, each on its own pages of the PDF, so clusters 1, 2, 3 and 4 against the rest of the run make four comparisons. Both, which every new card starts on, makes those and then the pooled one, so clusters 16 and 27 make 16 vs the rest of the run, 27 vs the rest of the run, then 16+27 vs the rest of the run. With B the rest of the run, each cluster is held against every other cluster, so every cluster in A against the rest is allowed Separately. The cap, the faults and Create PDF count the comparisons the report holds ([docs/app/report.md](app/report.md)).
- A job page's **Cancel job** reads **Cancelling…** and is off from the click until the job ends, while the page stays open, and keeps the keyboard focus. A running job stops when the step it is on ends, and the button used to come back as soon as the page next drew the job's progress, so a click looked as if it did nothing.

## 0.1.0a9

This release puts each cluster's cell count in the tables a run writes, and the app's Points switch counts the sample before it is drawn. It's on PyPI as `datanuggets-flow==0.1.0a9` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a9`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### Changed

- `cluster_centers.csv` ends with `cells`, the cluster's kept events over every file, the sum of its `cells` in `cluster_summary.csv`, and `percent`, their share of all the clustered events, so the column adds up to 100. The channel columns are unchanged: the tests' recorded digests of the table still hold on them ([Outputs](cli.md#outputs)).
- `group_summary.csv` ends with `cells` and `percent`: the group's events in the cluster and their share of all the group's clustered events, pooled over its files, so a big file weighs more there than in `mean_percent`, where every file counts once. A group with no clustered file has 0 cells and an empty percent.
- `run.json`'s `clustering` records `cells_clustered`, the kept cells the run clustered, which `cluster_summary.csv`'s `cells` add up to ([Flow run records](reproducibility.md#flow-run-records)).
- The new columns come last, so a reader that takes the earlier columns by name or by position reads them as before. One that takes every column of `cluster_centers.csv` after `cluster` as a channel now gets `cells` and `percent` too. A run made before 0.1.0a9 keeps its tables as written, and the app reads both.

### App

- The plot's Points switch reads `Sampled cells (8,000 of 107,581)` from the start. It read `Sampled cells` until the sample was first drawn. The plot payload gives `sampled_cells`, the count `GET /runs/{rid}/cells` sends, read from `cells.csv` and thinned as that route thins it, and null for a run without `cells.csv`; from a server before it the switch reads as it did ([docs/app/contract.md](app/contract.md)).

## 0.1.0a8

This release fixes how the cells table shows a Time channel. It's on PyPI as `datanuggets-flow==0.1.0a8` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a8`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### App

- In a file stored as integers or 32-bit floats (`$DATATYPE I` or `F`), the cells table and its CSV show a Time channel that `$TIMESTEP` scales as its stored value times `$TIMESTEP`, worked in decimal: 1036 ticks at 0.0001 read 0.1036, where the table showed flowio's float64 product 0.10360000000000001, and a float32 file's 0.1 at 0.01 reads 0.001, not 0.0010000000149011613. The stored value is found again from flowio's product. A value it can't find exactly, or whose decimal product a float64 can't hold exactly, stays as flowio gives it, as do a Time channel also stored on a log scale and every Time value of a 64-bit float file. The arcsinh values and distances keep flowio's product, as the run did, so they still equal `cells.csv` ([docs/app/cell-rows.md](app/cell-rows.md)).

## 0.1.0a7

This release works on several files at once, and the app opens each dataset in a tab of its own, puts cell counts first, lists a nugget's or a cluster's cells with where each is in its uploaded file, makes PDF reports of a run's clusters and ships its image with no datasets. It's on PyPI as `datanuggets-flow==0.1.0a7` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a7`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### Changed

- The cluster stage's passes over the files, the check of the default channels, the `auto` cofactor's tally, the Scale stage and the nuggets, each read and work on up to `--jobs` files at once, the cores shared between the files and their `create_dn` calls, fewer at once when the memory free can't hold them, and one at a time where it can't be read. Each file's lines, events and warnings still come in file order and the Scale stage still merges in file order, so the tables, figures and printed lines are the same byte for byte for any `--jobs`; on the four Aurora demo files the nuggets took 2.5 s at the default `-1`, where one file at a time on every core took 4.9 s. A run that fails stops with the lowest-numbered failing file's error, as before. `cluster_stage` takes `check`, a cancel check it calls before each file and, with files at once, while a pass waits for one, and the app passes the job's, so Cancel no longer waits for the next file's event. The nuggets pass first sends a `"nuggets"` event with `file` None and nothing to print, whose data says how many files it runs at once; the app's job page shows `Nuggets: 4 files at once` while they run, and its log says so with each file's jobs. Ctrl+C stops a run without waiting for the files running, which end with the process ([Several files at once](cli.md#several-files-at-once)).
- `cluster_stage` takes `memory_share`, the run's share of the memory free its files at once plan within: 0.8 by default, as the command runs. The app gives each flow job 0.8 divided by the jobs it runs at once (`DN_WORKERS`), so two jobs at once no longer each plan for 80% of the memory free. The share changes only how many files run at once, so the outputs are the same byte for byte ([Limitations](limitations.md#memory)).
- The warning for a file with a compensation matrix reads `NAME has a compensation matrix, but its events are clustered as stored, with no compensation applied`. It said `as stored, uncompensated`, which is wrong of a file whose stored values are compensated already, as FlowJo exports them ([Spillover](cli.md#spillover)).

### App

- The image holds no datasets. Its build no longer downloads the four PBMC demo files, it has no `/app/app/demo`, and `/data` starts empty, so a new workspace is empty until you upload your own FCS files. Files loaded from the demo under an earlier version stay in your volume.
- The Start tab shows its demo section only when the server lists an FCS demo whose files it has. The image has none, so Start shows the drop zone and no demo section. The menu entry "Start and demo data" is now "Start".
- CI no longer loads a demo from the image. `app.yml` and `image.yml` fetch the four PBMC files onto the runner, checked against their sha256, and `smoke.py` uploads them through `POST /uploads` before the gate and the run. `smoke.py` now needs `--fcs` with one or more files, and it expects an empty workspace and no demos. Both workflows also check that the image has no `/app/app/demo`, no FCS or NPZ file under `/app` and an empty `/data`.
- A click on a dataset's row in the explorer opens the dataset's tab: its file count, colour channels, events and size, its colour channels with their stains, folded, then the gate form with every file of the dataset, ticked up to the files-per-gate cap, so Find populations gates the dataset from there. The chevron before the row folds and unfolds its files, which the row did before. The tab follows a rename and closes when the dataset has no file left. Files added from a gate form are ticked when they are in its dataset and the cap leaves room, and an upload's tab no longer ticks past the cap ([flow-only-and-datasets.md](app/flow-only-and-datasets.md)).
- The Live cells step's dropdowns list marker channels only: no forward or side scatter (by the package's scatter rule) and no Time. A file with nothing else gets a note instead of the dropdowns. Each row is named after the marker it filters, its `$PnS` or else its `$PnN`, so the CD45 row switched to `IgG (FJComp-Alexa Fluor 647-A)` reads "IgG" on its dropdown, its histogram card, its labels, the summary and the counts' "Counted with" line; a row on None keeps "Viability dye", "CD45" or "Channel n". No two rows share a name: two channels of one marker read in full, as "CD3 (FJComp-BV510-A)". The viability row on a channel says it is the dye's row, and a role row's suggestion note goes once a channel is picked. The server still takes any channel, scatter included.
- Cell counts come first. A cluster's cells are the sum of its nuggets' weights, exact in the Nuggets and the Cells views: each legend row gives them with their share of the run's cells (`Cluster 10 13,774 cells · 12.8%`), the legend's summary and the plot's header count the cells of the clusters shown, then the nuggets or sampled cells (`107,581 of 107,581 cells shown (4,000 nuggets)`), and hiding or isolating clusters changes them. The box plots name each row with its exact cells and give the sampled cells second (a Sampled column beside Cells, hovers ending `13,774 cells · 956 sampled`), and Compare's hovers, its All samples row, its group table and its head line lead with cells. A sampled count always has the exact cells beside it, both named: the plot's Points switch reads `Sampled cells (8,000 of 107,581)`, each row of the one-marker box plot ends in its cells and sampled cells under **Name (cells · sampled)**, and the box plots' and the report's notes read `745 sampled of the cluster's 6,782 cells`. A legend row of a million cells or more keeps the word and shortens the number (`3.3M cells`), its tooltip exact.
- The box plots tab has **Create report** at the bottom of its right column. It opens the run's Reports tab, where you compare one or more clusters against other clusters or the rest of the run (each cluster against the rest in one click), and Create PDF makes the report as a job with a progress bar. The PDF has a cover with the run, its files, gate and settings, then per comparison each side's exact cells, share and nuggets, every marker's boxes, the cells per file and a table of the numbers, all vector on 595.28 x 792 pt pages that print on A4 or Letter and read in greyscale. The contents sit on the cover under the title (a report of one comparison has none), short terms and values sit two to a line, a cover too long for one page breaks at the section that leaves its pages fullest, a heading always comes with its first rows, a table or chart that runs onto the next page repeats its header and shares its rows with it so neither page is left mostly empty, a table wider than the page breaks its long marker names rather than its numbers, each page a comparison runs onto starts with its title, and no text is under 7 pt. Its numbers are the tab's, and tests hold them to the tab's JavaScript. The reports are listed with the run and kept after a reload; a run's delete takes them. New routes are under `/runs/{rid}/reports` ([docs/app/report.md](app/report.md)), and the caps `report_comparisons_max` (24 in trial mode, 100 on a local server) and `reports_per_run` (20 in trial mode, none on a local server).
- A cells table lists a nugget's or a cluster's cells and points each one to where it is in the uploaded .fcs file: the file and its upload, `event 39,836 of 71,106` (from 1, of the file's events), and whether the upload's size and SHA-256 still match the file the run read. Each row then gives the cell's nugget (from 1), cluster, distance to its nugget's center in the space where it was assigned, with the center tagged, every channel as flowio reads it from the file and the arcsinh value the run clustered, which tests hold equal to `cells.csv` on the platform that made the run. **Show its N cells** on the plot's point card (**Show its nugget’s N cells** on a sampled cell, which the table opens at and marks) and **Cells of cluster C (N)** in the box plots tab, above Create report, open it as a tab of the run. It sorts, pages by 500 and filters to a file, and **Download CSV** gives every row, formula-safe, one file at a time. The values are read again from the uploads, so a table needs the run's files still uploaded and unchanged, and refuses, naming the file, when one isn't. It reads only its own cells, and only when they fit in its part of the memory free (80% shared with the flow jobs the server runs at once); its other pages, sorts and CSV read nothing again. A new run records the files it read in `sources.json` (name, upload, size, SHA-256, events, channels); an older run is traced through its gate while the gate stands. New routes are under `/runs/{rid}/clusters/{cluster}/cells` and `/runs/{rid}/nuggets/{file}/{nugget0}/cells`, with the caps `cellrows_table_max` (200,000 cells in trial mode, 1,000,000 on a local server, lowered until a table fits in 256 MB), `cellrows_export_max` (500,000 in trial mode, none on a local server) and per-address limits on table reads and CSVs in trial mode ([docs/app/cell-rows.md](app/cell-rows.md)).
- The point card gives its cluster's cells in the point's file and in the run, each labelled, where it gave the run's alone: `In this file: 479 of 26,878 kept cells (of 71,106 events) · 1.8%` and `In the run: 6,204 of 60,629 kept cells · 10.2%`. The plot's payload gives each file's events for it.
- Above 1,400 px the point card opens as a column of its own, which narrows the plot under a still cursor, and the hover label could then name another point than the one under it. A resize of the plot, from the card or the window, now clears the label and takes no hover until the cursor moves, in 2D and in 3D.
- The point card's note no longer calls a file's values uncompensated: the app applies no compensation of its own, so values a file holds compensated, such as FlowJo's FJComp channels, stay compensated, and values it holds uncompensated stay so. `limitations.md`, `methodology.md` and `cli.md` say the same of the command.
- The Files tab says, beside `nuggets_N.csv`, each `events_N.csv` and `cells.csv`, that their `event0` and `nugget0` count from 0 where the app counts events and nuggets from 1, and `cli.md` says it of `cells.csv`.
- The plot's header, its inspector and Compare's head line write the cluster count `k = 8`, as the title does, not `K=8`.

## 0.1.0a6

This release shows a run's progress through the t-SNE and the figures, and lets Cancel stop a run there. It's on PyPI as `datanuggets-flow==0.1.0a6` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a6`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### Changed

- `cluster_stage` sends a `"tsne"` event before the 2-D t-SNE fit and again before the 3-D call, with the nuggets and the dims as data, and a `"figures"` event before it draws the figures. Neither has anything to print, so the command's output is the same. A handler that raises at one stops the stage there.

### App

- The progress bar moves from the clustering through the 2-D t-SNE, the 3-D t-SNE and the figures, and its line names how many nuggets each fit takes. It used to stay at "Clustered" through all three, which took about 10 minutes on a 66-file run.
- Cancel stops a run before each t-SNE fit and before the figures. A fit that has started still runs to its end.

## 0.1.0a5

This release fixes three of the limits listed for 0.1.0a4: scatter names, a label column in the default channels, and the app's upload check. It's on PyPI as `datanuggets-flow==0.1.0a5` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a5`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### Changed

- Scatter is a channel named `FS` or `SS` followed by `C`, a space, a dash, an underscore or nothing, in any case. So `FSC-A`, a spectral cytometer's `SSC-B-A`, a Navios's `FS INT` and a lowercase `fsc-a` are scatter. A marker named from those letters, such as `SSEA4-A`, isn't, and names such as `FS1-A` or `FSPeak-A` are now marker channels too.
- Files with lowercase scatter or a marker whose name starts with `SS` get different default channels than under 0.1.0a4. Clustering a 0.1.0a4 gate folder with `--from-gates` takes the new defaults unless `--channels` names the channels.
- A default channel holding NaN or an infinite value among the kept cells, as a processed file's label column can, is left out with a warning. When fewer than two default channels are left, the run stops and asks for `--channels`. A channel named with `--channels` is still refused.
- That check reads each kept file once before the selection, so a run on the default channels makes one more pass over the files.

### App

- The page reads an upload's first six bytes and refuses a file without an FCS 2.0, 3.0 or 3.1 header before sending it. The server still refuses such a file when the browser can't read those bytes.
- The progress bar moves while a run checks the default channels, and Cancel stops the run there.
- The Cluster form sends no channel list when the ticked channels are the defaults, with or without a viability dye left out, so the package's default rule applies in both cases.
- Datasets group uploads by the new scatter rule, so lowercase scatter or an `SSEA4` marker can put a file in a different dataset than under 0.1.0a4.

## 0.1.0a4

This release runs FCS files from instruments other than the PBMC demo's. It's on PyPI as `datanuggets-flow==0.1.0a4` and is the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a4`. The `datanuggets` library and the dependencies are those of 0.1.0a3.

### Changed

- Scatter is known by name, as a channel starting with `FS` or `SS`, such as `FSC-A` or a Navios's `FS INT`. The gate uses the first file's forward and side scatter unless `--fsc` and `--ssc` name others. A file with no scatter is gated on its first two default channels ([Files from other instruments](cli.md#files-from-other-instruments)).
- When a file has fewer than two distinct `-A` channels, as with a FACSCalibur's heights or a mass cytometer's isotopes, the default channels are every channel but scatter and Time.
- Events past a gate channel's range (`$PnR`) are left out of every population when they're at most 1% of the file's events. The gate's log counts them, and `gates.png` keeps its axes on the rest. When more are past range, none are left out.
- A run warns when a clustered channel takes one value in every kept cell, and when files give one detector different stains (`$PnS`). The CLI prints each warning once as a `warning:` line.
- Clustering refuses a channel that holds NaN or an infinite value among the kept cells, and names it.
- The message for a file without the scatter channel names the flag to set.

### App

- An upload is taken as an FCS file by its header (FCS 2.0, 3.0 or 3.1) whatever its name, so a FACSCalibur's `.B08` or an `.LMD` file loads.
- The gate form's X and Y channel lists start on the scatter the file has, else on two different channels it offers. The form refuses one channel for both.
- Datasets group uploads by the package's default channels, so two mass cytometry panels no longer share a dataset.

## 0.1.0a3, first alpha

The first release of `datanuggets-flow`, on PyPI as `datanuggets-flow==0.1.0a3` and as the app image `ghcr.io/ron2k1/datanuggets-flow:0.1.0a3`. It needs Python 3.12 or newer and depends on `datanuggets>=0.1.0a3,<0.2`, numpy, scipy, flowio, matplotlib, pandas and scikit-learn. The code is GPL-2.0-only.

### Included

- The `datanuggets-flow` command. It gates FCS files with Prof. Cabrera's finder, asks which populations to keep in each file, and clusters the kept events of every file together. It runs at once or in two stages, `--gates-only` and `--from-gates` ([Staged runs](cli.md#staged-runs)).
- The Transform and Scale stages. Each clustered channel becomes `arcsinh(x / c)`, with a cofactor picked per channel from the cells being clustered, and is scaled to mean 0 and SD 1 over all clustered files ([Transform and Scale](cli.md#transform-and-scale)).
- Per-file nuggets with `create_dn`, pooled and clustered once with weighted k-means, `WCluster`'s `Wkmeans`, by default or with the hierarchical tree, `--method tree`. The nuggets and the k-means starts use R's draws from seed 291102, so `create.DN` and `Wkmeans` in R build the same nuggets and clusters ([rerunning a flow run in R](reproducibility.md#rerunning-a-flow-run-in-r)).
- Tables and figures for each run: per-file cluster shares, cluster marker levels, a weighted PCA, a 2-D and a 3-D t-SNE, a sample of cells and, with `--groups`, a descriptive comparison of groups of files. `run.json` records the settings, the cofactors, the R calls that rebuild the run and the package versions ([flow run records](reproducibility.md#flow-run-records)).
- The Python library in `datanuggets_flow.settings`, `.pipeline`, `.state` and `.figures`, which gates and clusters without the command ([API](api.md#the-flow-pipeline-library)).
- The web app in one Docker image for linux/amd64 and linux/arm64, with four public PBMC files as a demo ([Running the app locally](app/running-locally.md)).

### Before using it on your data

The API may change before a stable release. Pin the version and keep each run's `run.json` and gate folder. Look at the gates of every file. The command doesn't compensate, and nothing in this repository validates its clusters as cell types. Weighted k-means stops rather than clustering into fewer than `--k` clusters, and a large `--k` can fail to start ([limitations.md](limitations.md#weighted-k-means-starts)). Read the [limitations](limitations.md) and the [methodology](methodology.md) before interpreting results.

# Pipeline - getting the data out

The source material for this project was years of a private trading community's
Discord history: thousands of screenshots of message frames, each containing
text, timestamps, reaction badges, and embedded price charts. There was no API
and no export - only images. So this pipeline is where I turned that pile of
overlapping screenshots into a clean, deduplicated, chronologically ordered
transcript that the later stages can search and analyze. It runs in two stages
(extract, then clean/stitch), wrapped by two convenience shell scripts.
Throughout, the group leader is referred to as **the Lead**, their primary
channel as **@CHANNEL**, and other participants generically (e.g. **Trader B**).

## `01_extract_ocr.py` - screenshot to structured text

**What it does.** For every screenshot in a folder it detects the embedded
price chart, masks it out, runs Apple's Vision OCR on what remains, strips
reaction-badge junk, and writes two files per folder: a human-readable text
dump and a structured `.jsonl` (one record per frame, with each line's text,
confidence, and bounding box).

**Why I built it the way I did.**
- *Chart-masking before OCR.* Each frame embeds a price chart whose axis
  numbers, ticker labels, and "TradingView" watermark would otherwise get read
  by the OCR engine and pollute the message text with meaningless digits. The
  script finds the chart first - it's reliably a large, bright, solid
  rectangle on Discord's near-black UI - by downsampling the image, thresholding
  brightness, and taking the largest connected bright region via flood fill.
  That region gets painted over with the UI's background color *before* OCR runs,
  so the recognizer never sees it. A lightweight `[image attached]` marker is
  dropped in at the chart's position instead, preserving the fact that a chart
  was there without keeping its noisy contents. I kept the detection deliberately
  PIL-only (no numpy) and operating on a small grid, so it stays fast across
  thousands of frames.
- *Reaction stripping.* Emoji reaction badges OCR into short, low-confidence
  garbage like `$ 8` or a bare `11`. These get filtered out by a few cheap
  rules - bare count integers, short lines with no letters, short low-confidence
  lines - while genuine trading numbers (which carry separators like `,` or `/`
  and run longer) and author initials (which contain letters) are preserved.
- *Bounding-box reading order.* Vision returns lines in no guaranteed order, so
  each line is sorted by its vertical position on screen. This is what lets the
  next stage treat a frame as a coherent top-to-bottom message stream.

## `02_clean_stitch.py` - frames to a clean transcript

**What it does.** It reads the per-frame `.jsonl` from stage 1, segments each
frame's line stream into individual messages (author, timestamp, optional
title, body, chart flag), removes duplicates introduced by overlapping
screenshots, orders everything chronologically, and writes a structured
`.jsonl`, a readable Markdown transcript, and per-year Markdown splits. Pure
standard library - no dependencies.

**Why I built it the way I did.**
- *Dedup by content, not filename.* The screenshots overlap heavily (the same
  message appears in many consecutive frames), and the filenames are in reverse
  chronological order, so they can't be trusted for ordering. Instead, messages
  are keyed on `(timestamp, author, title)` and the **longest** body variant per
  key is kept. Keeping the longest is what discards the lossy, collapsed
  reply-preview strips automatically - they're always shorter than the full
  message. Final ordering is by the parsed timestamp, never the filename.
- *Generic, multi-participant header detection.* My earlier version assumed the
  Lead's specific layout (name → timestamp → @CHANNEL title). That breaks the
  moment a second person posts (I learned this the hard way). Headers are now
  detected generically as an optional username followed by a timestamp, handling
  every layout I observed - name-and-time on one line, a lone timestamp with the
  name on the line above, and relative "Yesterday at..." times resolved against
  the date in the title. Author is part of the dedup key precisely so two people
  posting in the same minute stay distinct. On single-author channels the same
  code still collapses cleanly to the original behavior, and a poorly-OCR'd
  header gets back-filled with the dominant author when one clearly dominates.
- *Configurable handles.* The Lead's handle and the channel handle were once
  hardcoded literals embedded in the parsing regexes. I lifted them into the
  module-level constants `LEAD_HANDLE` and `CHANNEL_HANDLE`, so the parser
  is configurable for any community rather than tied to one.
- *Per-year splits.* Some channels span years and produce transcripts too large
  to read or feed to a model in one piece. The full `.jsonl` remains the single
  source of truth for code-based queries; the per-year Markdown files exist so a
  human (or a later model stage) can take the corpus a bite-size year at a time.

## `run_ocr.sh` and `process_folder.sh` - the wrappers

`run_ocr.sh` activates the OCR virtual environment and runs only stage 1 on one
or more folders. `process_folder.sh` runs the full two-stage pipeline end to
end - extraction then clean/stitch - for each folder passed to it. Both exit on
the first error so a failed folder doesn't silently produce half-output. The
expected environment is a virtualenv at `$HOME/ocr-env`; adjust to taste.

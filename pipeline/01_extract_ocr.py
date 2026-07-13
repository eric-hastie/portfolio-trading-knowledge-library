# Discord OCR - Per-Frame Extractor
# Version 0.3
#   - Single-file output: each folder now produces ONE consolidated text file
#     (<folder>_ocr.txt) written directly into that folder, frame-separated in
#     reading order, plus a sibling <folder>_ocr.jsonl holding the structured
#     per-line records (text/confidence/bbox + [image attached] markers) the
#     later stitch script needs. No more per-frame files / ocr_output/ subdir.
#   - Emojis ignored: emoji / pictographic characters are stripped from kept
#     line text (Vision rarely emits them anyway; reaction badges are dropped
#     separately), so output is plain text.
# Version 0.2
#   - Folder-at-a-time: takes a folder (or several) and processes the
#     shot_*.png inside it, writing results to that folder's own ocr_output/
#     so same-named frames in different folders no longer collide. Compact
#     per-frame progress (the .txt/.json hold the detail) for big folders.
#     Faster chart masking (paste a solid rectangle, not per-pixel putpixel).
#     Tightened reaction stripping: bare count digits ("8", "11") and
#     letter-free short lines ("100 8") now drop even at high confidence;
#     real trading numbers and author initials are preserved.
# Version 0.1
#   - Initial version: built up from apple_vision_ocr_test_v0_1.py per
#     discord_ocr_spec_v0_1.md. For every shot_*.png it detects + masks the
#     chart before OCR (PIL-only, no numpy), runs Apple Vision OCR, emits
#     per-line {text, confidence, bbox}, inserts an [image attached] marker at
#     the chart position, strips reaction-badge junk rows, and writes one JSON
#     record per frame plus a human-readable plain-text dump.

import sys
import json
import glob
import os
import re
from collections import deque

from PIL import Image
from ocrmac import ocrmac

# --- Identifiers (genericized for the public copy) -------------------------

# The group leader's handle, used as an author initials token when filtering
# reaction junk. Centralized here rather than hardcoded inline.
LEAD_HANDLE = "LEAD"

# --- Tunables --------------------------------------------------------------

# Chart detection (PIL-only). The chart is a large bright rectangle on the
# near-black Discord UI. We downsample to a small grid, threshold luminance,
# and take the largest connected bright component.
DOWNSCALE_W = 160          # width of the analysis grid; height scales to match
BRIGHT_THRESH = 130        # 0-255 grayscale; Discord UI ~30-45, chart bg ~200+
MIN_CHART_AREA_FRAC = 0.03 # component must cover >=3% of the frame to be a chart
MIN_CHART_FILL = 0.45      # bbox must be reasonably solid (area / bbox-area)

# Reaction-row stripping. Reaction badges OCR as short, low-confidence junk
# (e.g. fire-8 -> "$ 8"). Drop short low-confidence lines.
REACTION_MAX_CONF = 0.60
REACTION_MAX_LEN = 5


# --- Chart detection -------------------------------------------------------

def detect_chart_bbox_px(img):
    """Return the chart's pixel bbox (left, top, w, h) or None.

    Downsamples to a small grid, finds the largest connected region of bright
    pixels via flood fill, and accepts it if it is big and solid enough to be a
    chart rather than an avatar or reaction badge.
    """
    W, H = img.size
    gw = DOWNSCALE_W
    gh = max(1, round(DOWNSCALE_W * H / W))
    # Bilinear resize averages thin dark candlesticks into the light chart
    # background, keeping the chart region connected as one bright blob.
    small = img.convert("L").resize((gw, gh))
    px = small.load()

    bright = [[px[x, y] >= BRIGHT_THRESH for y in range(gh)] for x in range(gw)]

    seen = [[False] * gh for _ in range(gw)]
    best = None  # (area, minx, miny, maxx, maxy)

    for sx in range(gw):
        for sy in range(gh):
            if not bright[sx][sy] or seen[sx][sy]:
                continue
            # BFS flood fill (4-connectivity) over the bright region.
            q = deque([(sx, sy)])
            seen[sx][sy] = True
            area = 0
            minx = maxx = sx
            miny = maxy = sy
            while q:
                x, y = q.popleft()
                area += 1
                if x < minx: minx = x
                if x > maxx: maxx = x
                if y < miny: miny = y
                if y > maxy: maxy = y
                for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    if 0 <= nx < gw and 0 <= ny < gh and bright[nx][ny] and not seen[nx][ny]:
                        seen[nx][ny] = True
                        q.append((nx, ny))
            if best is None or area > best[0]:
                best = (area, minx, miny, maxx, maxy)

    if best is None:
        return None

    area, minx, miny, maxx, maxy = best
    grid_total = gw * gh
    bbox_cells = (maxx - minx + 1) * (maxy - miny + 1)
    if area / grid_total < MIN_CHART_AREA_FRAC:
        return None
    if area / bbox_cells < MIN_CHART_FILL:
        return None

    # Map grid bbox back to original pixel coords.
    sx_scale = W / gw
    sy_scale = H / gh
    left = int(minx * sx_scale)
    top = int(miny * sy_scale)
    right = int((maxx + 1) * sx_scale)
    bottom = int((maxy + 1) * sy_scale)
    return (left, top, right - left, bottom - top)


def px_to_norm_bbox(px_bbox, W, H):
    """Pixel (left, top, w, h) -> Vision-style normalized bbox.

    Vision bbox = (x, y, width, height), normalized 0-1, origin BOTTOM-left.
    """
    left, top, w, h = px_bbox
    x = left / W
    width = w / W
    height = h / H
    y = 1.0 - (top + h) / H  # bottom edge, measured from the image bottom
    return (x, y, width, height)


# --- Text cleanup ----------------------------------------------------------

# Common emoji / pictographic / symbol ranges. The user is fine ignoring
# emojis entirely, so we strip any that Vision happens to emit inside a line.
_EMOJI = re.compile(
    "["
    "\U0001F300-\U0001FAFF"  # symbols, pictographs, emoji, supplemental
    "\U00002600-\U000027BF"  # misc symbols + dingbats
    "\U0001F1E6-\U0001F1FF"  # regional indicators (flags)
    "\U0000FE00-\U0000FE0F"  # variation selectors
    "\U00002190-\U000021FF"  # arrows (Discord ↗ reply arrow etc.)
    "\U00002B00-\U00002BFF"  # misc symbols and arrows
    "\U0000200D"             # zero-width joiner
    "]+"
)


def strip_emoji(text):
    """Remove emoji/pictographs and collapse the whitespace they leave behind."""
    cleaned = _EMOJI.sub("", text)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


# --- Reaction filtering ----------------------------------------------------

def is_reaction(text, conf):
    """Reaction-badge junk: short lines that are just a count and/or emoji noise.

    Real trading numbers (e.g. "7,514/18") survive: they carry ',' or '/'
    separators and run longer than a bare count. Author initials like the lead
    trader's handle survive because they contain letters.
    """
    t = text.strip()
    if not t:
        return True
    # A bare reaction-count integer ("8", "11", "127") at any confidence.
    if re.fullmatch(r"\d{1,3}", t):
        return True
    # Short line with no real letters is emoji/badge junk ("$ 8", "100 8").
    if len(t) <= REACTION_MAX_LEN and not any(c.isalpha() for c in t):
        return True
    # Original signal: short AND low confidence.
    return conf < REACTION_MAX_CONF and len(t) <= REACTION_MAX_LEN


# --- Per-frame extraction --------------------------------------------------

def top_key(entry):
    # entry: dict with bbox (x, y, w, h); higher on screen (larger y+h) first.
    _x, y, _w, h = entry["bbox"]
    return -(y + h)


def extract_frame(image_path):
    img = Image.open(image_path).convert("RGB")
    W, H = img.size

    chart_px = detect_chart_bbox_px(img)
    chart_norm = None

    if chart_px is not None:
        chart_norm = px_to_norm_bbox(chart_px, W, H)
        # Mask the chart BEFORE OCR so its axis numbers / "TradingView"
        # watermark don't leak into the text. Fill with the UI background
        # color sampled from a dark corner (bottom-right).
        bg = img.getpixel((W - 3, H - 3))
        masked = img.copy()
        left, top, w, h = chart_px
        right = min(left + w, W)
        bottom = min(top + h, H)
        # Paste a solid-color block over the region in one shot (fast at scale).
        masked.paste(Image.new("RGB", (right - left, bottom - top), bg), (left, top))
        ocr_img = masked
    else:
        ocr_img = img

    result = ocrmac.OCR(
        ocr_img,
        recognition_level="accurate",
        language_preference=["en-US"],
        framework="vision",
    )
    annotations = result.recognize()  # list of (text, confidence, bbox)

    lines = []
    dropped_reactions = []
    for text, conf, bbox in annotations:
        if is_reaction(text, conf):
            dropped_reactions.append(
                {"text": text, "confidence": round(conf, 4), "bbox": list(bbox)})
            continue
        cleaned = strip_emoji(text)
        if not cleaned:
            # Line was nothing but emoji/pictographs -> junk, drop it.
            dropped_reactions.append(
                {"text": text, "confidence": round(conf, 4), "bbox": list(bbox)})
            continue
        lines.append({"text": cleaned, "confidence": round(conf, 4), "bbox": list(bbox)})

    # Insert the [image attached] marker at the chart position so it sorts into
    # the correct reading-order slot among the text lines.
    if chart_norm is not None:
        lines.append({
            "text": "[image attached]",
            "confidence": 1.0,
            "bbox": list(chart_norm),
            "marker": "chart",
        })

    lines.sort(key=top_key)

    return {
        "filename": os.path.basename(image_path),
        "image_size": [W, H],
        "chart_bbox_px": list(chart_px) if chart_px else None,
        "chart_bbox_norm": list(chart_norm) if chart_norm else None,
        "lines": lines,
        "dropped_reactions": dropped_reactions,
    }


# --- Output ----------------------------------------------------------------

def frame_text_block(record):
    """One frame's section in the consolidated text file (reading order)."""
    head = f"===== {record['filename']} ====="
    body = "\n".join(ln["text"] for ln in record["lines"])
    return head + "\n" + body + "\n"


def gather_targets(args):
    """Resolve CLI args into a list of (label, [image_paths], folder).

    Each folder is processed as its own unit, with output written directly
    into that folder. Bare image files are grouped under their containing
    folder.
    """
    if not args:
        # Default: the script's own directory.
        args = [os.path.dirname(os.path.abspath(__file__))]

    folders = []   # ordered list of folder paths to process
    loose = {}     # folder -> explicit image files passed directly
    for a in args:
        a = os.path.abspath(a)
        if os.path.isdir(a):
            folders.append(a)
        elif os.path.isfile(a):
            loose.setdefault(os.path.dirname(a), []).append(a)
        else:
            sys.exit(f"Not a file or folder: {a}")

    targets = []
    for folder in folders:
        imgs = sorted(glob.glob(os.path.join(folder, "shot_*.png")))
        if not imgs:
            print(f"!! no shot_*.png in {folder} - skipping")
            continue
        targets.append((os.path.basename(folder.rstrip("/")) or folder, imgs, folder))
    for folder, imgs in loose.items():
        targets.append((os.path.basename(folder.rstrip("/")) or folder,
                        sorted(imgs), folder))
    return targets


def process_folder(label, paths, folder):
    """Process one folder -> a single <label>_ocr.txt + <label>_ocr.jsonl."""
    txt_path = os.path.join(folder, f"{label}_ocr.txt")
    jsonl_path = os.path.join(folder, f"{label}_ocr.jsonl")
    total = len(paths)
    n_charts = n_lines = n_dropped = 0

    print(f"\n=== {label}  ({total} frames) -> {txt_path} ===")
    with open(txt_path, "w") as txt, open(jsonl_path, "w") as stream:
        for i, p in enumerate(paths, 1):
            rec = extract_frame(p)
            txt.write(frame_text_block(rec) + "\n")
            stream.write(json.dumps(rec) + "\n")

            if rec["chart_bbox_px"]:
                n_charts += 1
            n_lines += len(rec["lines"])
            n_dropped += len(rec["dropped_reactions"])

            if i % 50 == 0 or i == total:
                print(f"  [{i:>4}/{total}] processed "
                      f"({n_charts} charts, {n_lines} lines, "
                      f"{n_dropped} reactions dropped so far)")

    print(f"  done: {total} frames, {n_charts} charts masked, "
          f"{n_lines} lines kept, {n_dropped} reaction rows dropped")
    return total


def main():
    targets = gather_targets(sys.argv[1:])
    if not targets:
        sys.exit("No shot_*.png files found.")

    grand = 0
    for label, paths, folder in targets:
        grand += process_folder(label, paths, folder)

    print(f"\nProcessed {len(targets)} folder(s), {grand} frame(s) total.")
    print("Per folder, written into the folder itself:")
    print("  - <folder>_ocr.txt    (single consolidated text dump, reading order)")
    print("  - <folder>_ocr.jsonl  (structured per-frame records for the stitch script)")


if __name__ == "__main__":
    main()

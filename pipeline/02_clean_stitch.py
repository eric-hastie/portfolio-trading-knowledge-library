# Discord OCR - Cleanup / Stitch
# Version 0.3
#   - Multi-participant ready: message segmentation no longer assumes the lead
#     trader's "LEAD -> timestamp -> @CHANNEL" format. Headers are detected
#     generically as [optional username] + timestamp (combined-on-one-line,
#     lone-timestamp with the name on the line above, or relative "Yesterday at
#     ..."), the username is captured as a dynamic `author`, and a nameless
#     grouped header carries the previous author forward. Dedup keys on
#     (timestamp, author, title) so two participants in the same minute stay
#     distinct; the @CHANNEL title extraction is now optional (lead-specific).
#     Output adds a per-author breakdown. Falls back exactly to the lead's
#     behavior on the single-author channels.
# Version 0.2
#   - Also emit per-year transcript splits (<label>_<year>.md) alongside the
#     full clean.md, so large channels can be read a bite-size year at a time
#     without exceeding a comfortable context size. The full clean.jsonl
#     remains the source of truth for code-based / filtered queries.
# Version 0.1
#   - Initial version: Stage 2 from discord_ocr_spec_v0_1.md. Takes a folder's
#     <folder>_ocr.jsonl (per-frame OCR records from the extractor) and produces
#     a deduplicated, chronologically-ordered set of messages:
#       - segments each frame's line stream into messages (LEAD -> timestamp ->
#         @CHANNEL title -> body), capturing has_chart from [image attached];
#       - dedups across overlapping frames by (timestamp, title), keeping the
#         longest body variant (this also discards the lossy collapsed
#         reply-preview strips, which are always shorter);
#       - drops UI noise ("Jump To Present" / "You're Viewing Older Messages");
#       - orders chronologically by parsed timestamp (filenames are reverse
#         chronological, so never trusted for order).
#     Output, written into the folder: <folder>_clean.jsonl (one structured
#     record per message: datetime, author, title, body, has_chart) and
#     <folder>_clean.md (readable chronological transcript). Pure stdlib;
#     no venv needed.

import sys
import os
import re
import json
import glob
from datetime import datetime

# --- Identifiers (genericized for the public copy) -------------------------

# The group leader's handle and the channel handle were originally hardcoded
# string/regex literals scattered through the parsing logic. They are lifted
# into module-level constants here so the parser is configurable rather than
# tied to one community's specific handles.
LEAD_HANDLE = "LEAD"
CHANNEL_HANDLE = "CHANNEL"

# --- Line classification ---------------------------------------------------

ABS_TS = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})\s*(\d{1,2}):(\d{2})\s*([AP])M", re.I)
REL_TS = re.compile(r"^(Yesterday|Today)\s+at\s+(\d{1,2}):(\d{2})\s*([AP])M", re.I)
DATE_SEP = re.compile(r"^[A-Z][a-z]+ \d{1,2},\s*\d{4}$")
# A title-date inside a message title, e.g. "28th May'26" / "27th May*26".
TITLE_DATE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)\s+([A-Za-z]+)\D{0,2}(\d{2})\b")

# Match the channel handle and its common OCR variants ("@CHANNEL", "@CHANNE L",
# "@CHANNE_L"). Built from CHANNEL_HANDLE so there is one source of truth.
_CH = re.escape(CHANNEL_HANDLE)
CHANNEL_RE = re.compile(r"^@" + _CH[:-1] + r"[ _]*" + _CH[-1] + r"\b")
# Header strip "LEAD @CHANNEL ... -" used to detect lossy reply-previews.
LEAD_CHANNEL_RE = re.compile(r"^" + re.escape(LEAD_HANDLE) + r" @" + _CH[:-1] + r"[ _]*" + _CH[-1] + r"\b")

NOISE_SUBSTR = ("Jump To Present", "Viewing Older Messages")
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}


def is_author(s):
    return s.strip() == LEAD_HANDLE


def is_channel(s):
    # "@CHANNEL", "@CHANNEL Trade Zones, ...", and OCR variants.
    return bool(CHANNEL_RE.match(s.strip()))


def is_noise(s):
    return any(n in s for n in NOISE_SUBSTR)


def is_preview_strip(s):
    """Lossy collapsed reply-previews to discard.

    Two forms: an inline header strip starting with the author+channel
    ("LEAD @CHANNEL ... -"), and a continuation preview ("- Context ... prIc...")
    that starts with "- " and trails off in an ellipsis.
    """
    t = s.strip()
    if LEAD_CHANNEL_RE.match(t):
        return True
    if t.startswith("- ") and (t.endswith("...") or t.endswith("…")):
        return True
    return False


def parse_abs(s):
    m = ABS_TS.match(s.strip())
    if not m:
        return None
    mo, d, y, hh, mm, ap = m.groups()
    hh = int(hh) % 12 + (12 if ap.upper() == "P" else 0)
    try:
        return datetime(int(y), int(mo), int(d), hh, int(mm))
    except ValueError:
        return None


def parse_rel(s, title):
    """Resolve "Yesterday/Today at h:mm AM" using the date in the title."""
    m = REL_TS.match(s.strip())
    if not m:
        return None
    _word, hh, mm, ap = m.groups()
    hh = int(hh) % 12 + (12 if ap.upper() == "P" else 0)
    dm = TITLE_DATE.search(title or "")
    if not dm:
        return None
    day, mon, yy = dm.groups()
    mon = MONTHS.get(mon.lower())
    if not mon:
        return None
    try:
        return datetime(2000 + int(yy), mon, int(day), hh, int(mm))
    except ValueError:
        return None


# Searchable timestamp (anywhere in a line), for generic multi-participant headers.
TS_SEARCH = re.compile(
    r"(\d{1,2}/\d{1,2}/\d{4}\s*\d{1,2}:\d{2}\s*[AP]M|"
    r"(?:Yesterday|Today)\s+at\s+\d{1,2}:\d{2}\s*[AP]M)", re.I)


def looks_like_name(s):
    """A Discord username: short, 1-4 words, has a letter, not a sentence."""
    s = s.strip(" -|·•®@*:")
    if not (1 <= len(s) <= 30):
        return False
    if s[-1] in ".!?,;":
        return False
    if not re.search(r"[A-Za-z]", s):
        return False
    if re.search(r"\d{2,}", s) or s.startswith("+"):
        return False  # prices/dates ("Now at 6,469", "+10 Points") aren't usernames
    return len(s.split()) <= 4


def clean_name(s):
    return s.strip(" -|·•®@*:").strip()


def bad_name(s):
    """Reject UI noise / markers / channel handles masquerading as a username."""
    low = clean_name(s).lower()
    if not low:
        return True
    if is_noise(s) or is_preview_strip(s) or DATE_SEP.match(s.strip()):
        return True
    if "image attached" in low or "viewing older" in low or "jump to present" in low:
        return True
    ch_low = CHANNEL_HANDLE.lower()
    if "@" + ch_low in low or ch_low in low or low.startswith(ch_low) or low.startswith("@"):
        return True
    return False


def _author_or_none(s):
    if not s or not looks_like_name(s) or bad_name(s):
        return None
    return clean_name(s)


def parse_header(line, prev):
    """Detect a message header generically: an optional username + a timestamp.

    Handles every layout seen across channels: "Username 9/15/2021 9:32 AM"
    (name combined on the timestamp line), a lone timestamp line preceded by a
    username line (the lead's compact format), and relative "Yesterday at ...".
    The username is captured as the author (the caller carries it forward for
    grouped messages). Returns (author_or_None, raw_ts, lone) or None.

    `lone` flags that the author came from the PREVIOUS line, so the caller can
    keep that line out of the prior message's body.
    """
    m = TS_SEARCH.search(line)
    if not m:
        return None
    ts = m.group(0)
    before = re.sub(r"^[\s•·®*\-|]+", "", line[:m.start()])
    before = re.sub(r"^\d{1,3}\s+(?=[A-Za-z@])", "", before).strip()  # drop a reaction-count prefix
    if before:
        if not looks_like_name(before):
            return None  # a body line that merely mentions a date, not a header
        return _author_or_none(before), ts, False  # real boundary; name may be junk -> None
    return _author_or_none(prev), ts, True


# --- Message segmentation --------------------------------------------------

def title_from_channel(channel_line):
    """Strip a leading @CHANNEL handle to get the post title (lead-specific, optional)."""
    return CHANNEL_RE.sub("", channel_line.strip()).strip()


def segment_frame(rec, carry=None):
    """Split one frame's lines into message blocks (multi-participant aware).

    Returns (messages, orphan_lines). Each message has author, raw_ts, title,
    body, has_chart. Author is whatever username preceded the timestamp; a
    nameless (grouped) header carries the previous author forward. orphan lines
    are the leading body before the first header (frame began mid-message).
    """
    texts = [l["text"] for l in rec["lines"]]
    n = len(texts)

    headers = []  # (idx, author, raw_ts, lone)
    for i, t in enumerate(texts):
        h = parse_header(t, texts[i - 1] if i > 0 else "")
        if h:
            headers.append((i, h[0], h[1], h[2]))

    if not headers:
        return [], [t for t in texts if t.strip()]
    orphan = [t for t in texts[:headers[0][0]] if t.strip()]

    messages = []
    for hi, (start, author, raw_ts, lone) in enumerate(headers):
        end = headers[hi + 1][0] if hi + 1 < len(headers) else n
        # If the next header is "lone", its author sits on line end-1 — exclude it.
        end_body = end - 1 if (hi + 1 < len(headers) and headers[hi + 1][3]) else end

        author = author or carry
        if author:
            carry = author

        m = TS_SEARCH.search(texts[start])
        after = texts[start][m.end():].strip() if m else ""

        j = start + 1
        title = ""
        if not after and j < end_body and is_channel(texts[j]):
            title = title_from_channel(texts[j])
            j += 1

        body, has_chart = [], False
        for t in ([after] if after else []) + [texts[k] for k in range(j, end_body)]:
            t = t.strip()
            if not t or t == author or is_noise(t) or is_preview_strip(t) or DATE_SEP.match(t):
                continue
            if t == "[image attached]" or "Click to see attachment" in t:
                has_chart = True
                continue
            body.append(t)
        messages.append({"author": author or "", "raw_ts": raw_ts,
                         "title": title, "body": body, "has_chart": has_chart})
    return messages, orphan


# --- Dedup + ordering ------------------------------------------------------

def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def body_text(body):
    return " ".join(body).strip()


def dedup(messages):
    """Keep the longest body per (timestamp, author, title) key.

    Author is part of the key so two participants posting in the same minute
    stay distinct in multi-participant channels.
    """
    best = {}
    order = []
    for m in messages:
        dt = parse_abs(m["raw_ts"]) or parse_rel(m["raw_ts"], m["title"])
        m["datetime"] = dt
        key = (dt.isoformat() if dt else m["raw_ts"], norm(m.get("author", "")), norm(m["title"]))
        prev = best.get(key)
        cur_len = len(body_text(m["body"]))
        if prev is None:
            best[key] = m
            order.append(key)
        else:
            # Longest body wins; OR-merge the chart flag.
            if cur_len > len(body_text(prev["body"])):
                m["has_chart"] = m["has_chart"] or prev["has_chart"]
                best[key] = m
            else:
                prev["has_chart"] = prev["has_chart"] or m["has_chart"]
    return [best[k] for k in order]


def keep_unique_orphans(orphans, messages):
    """Keep orphan fragments whose content isn't already inside a message.

    Guards against losing genuinely unique text at the corpus edges; the heavy
    frame overlap means almost all orphans are duplicates and get dropped.
    """
    haystack = "\n".join(norm(body_text(m["body"])) for m in messages)
    kept = []
    seen = set()
    for frag in orphans:
        text = body_text(frag)
        sig = norm(text)[:60]
        if len(sig) < 20 or sig in seen:
            continue
        if sig in haystack:
            continue
        seen.add(sig)
        kept.append({"author": "", "raw_ts": "", "title": "", "body": frag,
                     "has_chart": False, "datetime": None})
    return kept


# --- Output ----------------------------------------------------------------

def to_record(m):
    dt = m["datetime"]
    return {
        "datetime": dt.strftime("%Y-%m-%dT%H:%M") if dt else None,
        "date": dt.strftime("%Y-%m-%d") if dt else None,
        "time": dt.strftime("%H:%M") if dt else None,
        "weekday": dt.strftime("%A") if dt else None,
        "raw_timestamp": m["raw_ts"],
        "author": m.get("author") or "",
        "title": m["title"],
        "body": body_text(m["body"]),
        "has_chart": m["has_chart"],
    }


def md_block(m):
    dt = m["datetime"]
    when = dt.strftime("%Y-%m-%d %H:%M") if dt else (m["raw_ts"] or "[time unknown]")
    author = m.get("author") or "?"
    head = f"## {when} — {author}"
    if m["title"]:
        head += f" — {m['title']}"
    lines = [head, ""]
    lines.extend(m["body"])
    if m["has_chart"]:
        lines.append("[chart]")
    return "\n".join(lines)


def process(jsonl_path, folder, label):
    recs = [json.loads(l) for l in open(jsonl_path)]
    all_msgs = []
    all_orphans = []
    for r in recs:
        msgs, orphan = segment_frame(r)
        all_msgs.extend(msgs)
        if orphan:
            all_orphans.append({"body": orphan})

    raw_count = len(all_msgs)
    deduped = dedup(all_msgs)
    orphans = keep_unique_orphans([o for o in all_orphans], deduped)
    final = deduped + orphans

    # Chronological order; undated messages sort to the end (stable).
    final.sort(key=lambda m: (m["datetime"] is None,
                              m["datetime"] or datetime.max))

    # Single-author channels: fill blank authors with the dominant one (a
    # message whose header OCR'd poorly is almost certainly the same author).
    authored = [m.get("author") for m in final if m.get("author")]
    if authored:
        from collections import Counter
        dom, domc = Counter(authored).most_common(1)[0]
        if domc / len(authored) >= 0.75:
            for m in final:
                if not m.get("author"):
                    m["author"] = dom

    jsonl_out = os.path.join(folder, f"{label}_clean.jsonl")
    md_out = os.path.join(folder, f"{label}_clean.md")
    with open(jsonl_out, "w") as f:
        for m in final:
            f.write(json.dumps(to_record(m)) + "\n")
    with open(md_out, "w") as f:
        f.write(f"# {label} - cleaned transcript ({len(final)} messages)\n\n")
        f.write("\n\n".join(md_block(m) for m in final) + "\n")

    # Per-year transcript splits for bite-size reading.
    by_year = {}
    for m in final:
        yr = m["datetime"].year if m["datetime"] else "undated"
        by_year.setdefault(yr, []).append(m)
    year_files = []
    for yr, msgs in sorted(by_year.items(), key=lambda kv: str(kv[0])):
        yp = os.path.join(folder, f"{label}_{yr}.md")
        with open(yp, "w") as f:
            f.write(f"# {label} {yr} ({len(msgs)} messages)\n\n")
            f.write("\n\n".join(md_block(m) for m in msgs) + "\n")
        year_files.append((yr, len(msgs)))

    dated = [m for m in final if m["datetime"]]
    span = ""
    if dated:
        span = (f"  {min(m['datetime'] for m in dated):%Y-%m-%d} .. "
                f"{max(m['datetime'] for m in dated):%Y-%m-%d}")
    print(f"=== {label} ===")
    print(f"  {len(recs)} frames -> {raw_count} message blocks -> "
          f"{len(deduped)} unique messages (+{len(orphans)} unique orphans)")
    print(f"  {len(dated)} dated,{span}")
    authors = {}
    for m in final:
        authors[m.get("author") or "(unknown)"] = authors.get(m.get("author") or "(unknown)", 0) + 1
    top = sorted(authors.items(), key=lambda kv: -kv[1])[:6]
    print(f"  {len(authors)} author(s): "
          + ", ".join(f"{a}({c})" for a, c in top)
          + (" …" if len(authors) > 6 else ""))
    print(f"  wrote {jsonl_out}")
    print(f"  wrote {md_out}")
    print(f"  wrote {len(year_files)} per-year transcript(s): "
          + ", ".join(f"{y}({n})" for y, n in year_files))


def resolve_inputs(arg):
    """Accept a folder (find its *_ocr.jsonl) or a direct .jsonl path."""
    arg = os.path.abspath(arg)
    if os.path.isdir(arg):
        hits = sorted(glob.glob(os.path.join(arg, "*_ocr.jsonl")))
        if not hits:
            sys.exit(f"No *_ocr.jsonl found in {arg} (run the extractor first).")
        return hits[0], arg, os.path.basename(arg.rstrip("/"))
    if os.path.isfile(arg):
        folder = os.path.dirname(arg)
        label = os.path.basename(arg)[:-len("_ocr.jsonl")] if arg.endswith("_ocr.jsonl") \
            else os.path.splitext(os.path.basename(arg))[0]
        return arg, folder, label
    sys.exit(f"Not a file or folder: {arg}")


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python3 02_clean_stitch.py <folder-or-jsonl> [more...]")
    for arg in sys.argv[1:]:
        jsonl_path, folder, label = resolve_inputs(arg)
        process(jsonl_path, folder, label)


if __name__ == "__main__":
    main()

# Discord OCR - Query / Filter
# Version 0.1
#   - Initial version: filter a channel's cleaned messages down to a small,
#     focused subset to hand Claude, instead of dumping the whole (200K+ token)
#     transcript into context. Filters by year(s), date range, keyword(s),
#     hour-of-day range, weekday(s), and AUTHOR(s) (for multi-participant
#     channels); writes <out>.jsonl + <out>.md and prints the match count with
#     a rough token estimate. Pure stdlib.
#
# Examples:
#   # 2024 posts mentioning gap OR exhaust -> small file to read in Claude
#   python3 query.py channel_context_zones_1 \
#       --year 2024 --contains gap,exhaust --out gap2024
#
#   # everything the lead trader posted in the 05:00 hour, any year
#   python3 query.py channel_context_zones_1 --hour 5 --author LEAD
#
#   # a date window, requiring ALL keywords
#   python3 query.py channel_context_zones_1 \
#       --from 2025-01-01 --to 2025-03-31 --contains balance,breakout --match all

import sys
import os
import re
import json
import glob
import argparse
from datetime import datetime

# Group leader's handle used for author matching.
LEAD_HANDLE = "LEAD"
# Discord channel handle for this market context feed.
CHANNEL_HANDLE = "CHANNEL"


def load(arg):
    """Accept a folder (find its *_clean.jsonl) or a direct .jsonl path."""
    arg = os.path.abspath(arg)
    if os.path.isdir(arg):
        hits = sorted(glob.glob(os.path.join(arg, "*_clean.jsonl")))
        if not hits:
            sys.exit(f"No *_clean.jsonl in {arg} (run the cleanup step first).")
        path = hits[0]
    elif os.path.isfile(arg):
        path = arg
    else:
        sys.exit(f"Not a file or folder: {arg}")
    return path, [json.loads(l) for l in open(path)]


def parse_hours(spec):
    """'5' -> {5}; '5-7' -> {5,6,7}; '5,9,13' -> {5,9,13}."""
    out = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-")
            out.update(range(int(a), int(b) + 1))
        elif part:
            out.add(int(part))
    return out


WEEKDAYS = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday",
            "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}


def md_block(m):
    when = m.get("datetime") or m.get("raw_timestamp") or "[time unknown]"
    head = f"## {when} — {m.get('author') or '?'}"
    if m.get("title"):
        head += f" — {m['title']}"
    body = m.get("body", "")
    if m.get("has_chart"):
        body = (body + "\n[chart]").strip()
    return head + "\n\n" + body


def main():
    ap = argparse.ArgumentParser(description="Filter cleaned Discord messages.")
    ap.add_argument("source", help="folder or *_clean.jsonl")
    ap.add_argument("--year", help="comma-separated years, e.g. 2024 or 2024,2025")
    ap.add_argument("--from", dest="dfrom", help="start date YYYY-MM-DD (inclusive)")
    ap.add_argument("--to", dest="dto", help="end date YYYY-MM-DD (inclusive)")
    ap.add_argument("--contains", help="comma-separated keywords (case-insensitive)")
    ap.add_argument("--match", choices=["any", "all"], default="any",
                    help="keyword match mode (default any)")
    ap.add_argument("--hour", help="hour-of-day filter, e.g. 5 or 5-7 or 5,11")
    ap.add_argument("--weekday", help="comma-separated, e.g. mon,tue,wed")
    ap.add_argument("--author", help=f"comma-separated author substrings, e.g. 'TRADER_B,{LEAD_HANDLE}'")
    ap.add_argument("--with-chart", action="store_true", help="only messages with a chart")
    ap.add_argument("--out", default="query_out", help="output basename (default query_out)")
    args = ap.parse_args()

    path, msgs = load(args.source)

    years = set(args.year.split(",")) if args.year else None
    kws = [k.strip().lower() for k in args.contains.split(",")] if args.contains else None
    hours = parse_hours(args.hour) if args.hour else None
    wdays = {WEEKDAYS[w.strip().lower()[:3]] for w in args.weekday.split(",")} if args.weekday else None
    authors = [a.strip().lower() for a in args.author.split(",")] if args.author else None

    def keep(m):
        if authors is not None:
            who = (m.get("author") or "").lower()
            if not any(a in who for a in authors):
                return False
        dt = m.get("datetime")  # "YYYY-MM-DDTHH:MM" or None
        if years is not None and (not dt or dt[:4] not in years):
            return False
        if args.dfrom and (not m.get("date") or m["date"] < args.dfrom):
            return False
        if args.dto and (not m.get("date") or m["date"] > args.dto):
            return False
        if hours is not None and (not m.get("time") or int(m["time"][:2]) not in hours):
            return False
        if wdays is not None and m.get("weekday") not in wdays:
            return False
        if args.with_chart and not m.get("has_chart"):
            return False
        if kws:
            hay = (m.get("title", "") + " " + m.get("body", "")).lower()
            hits = [k in hay for k in kws]
            if (args.match == "all" and not all(hits)) or not any(hits):
                return False
        return True

    matched = [m for m in msgs if keep(m)]

    out_jsonl = args.out + ".jsonl"
    out_md = args.out + ".md"
    with open(out_jsonl, "w") as f:
        for m in matched:
            f.write(json.dumps(m) + "\n")
    with open(out_md, "w") as f:
        f.write(f"# query: {os.path.basename(path)} ({len(matched)} of {len(msgs)} messages)\n\n")
        f.write("\n\n".join(md_block(m) for m in matched) + "\n")

    chars = os.path.getsize(out_md)
    print(f"matched {len(matched)} / {len(msgs)} messages")
    print(f"  wrote {out_jsonl}")
    print(f"  wrote {out_md}  (~{chars/4/1000:.1f}K tokens — hand this to Claude)")


if __name__ == "__main__":
    main()

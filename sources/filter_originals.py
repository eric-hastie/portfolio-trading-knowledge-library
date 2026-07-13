#!/usr/bin/env python3
"""
filter_originals.py — extract a contributor's standalone original posts with media.

Reads `traderb_merged.json` and filters to tweets where:
  - author.username == "traderb" (case-insensitive)
  - is_reply == False
  - is_quote == False
  - is_retweet == False
  - timestamp >= --start (default 2022-01-01)
  - timestamp <= --end if provided
  - media is non-empty

Outputs:
  - traderb_originals_with_media.json  (filtered tweet records, newest first)
  - traderb_originals_media_urls.txt   (one media URL per line, for re-download)
  - traderb_originals_media/           (copies of local files, flat structure,
                                        prefixed with date for easy chronological review)

Uses media_index.json which maps tweet_id -> [relative paths] and assumes the
actual files live under <media-dir>/<relative_path>.

Usage:
    python filter_originals.py
    python filter_originals.py --start 2022-01-01 --end 2026-12-31
    python filter_originals.py --no-copy          # skip the media-copy step
    python filter_originals.py --no-date-prefix   # keep original filenames
"""

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_INPUT = "traderb_merged.json"
DEFAULT_INDEX = "media_index.json"
DEFAULT_MEDIA_DIR = "media"
DEFAULT_OUTPUT_DIR = "traderb_originals_media"
DEFAULT_OUTPUT_JSON = "traderb_originals_with_media.json"
DEFAULT_OUTPUT_URLS = "traderb_originals_media_urls.txt"


def parse_timestamp(ts: str) -> datetime | None:
    """Try several timestamp formats; return a tz-aware datetime or None."""
    if not ts:
        return None
    # ISO 8601 (most common after merge normalization)
    try:
        cleaned = ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        pass
    # RFC 2822 (raw twitter format like "Fri Apr 04 10:33:44 +0000 2025")
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(ts)
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        pass
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=DEFAULT_INPUT)
    parser.add_argument("--index", default=DEFAULT_INDEX)
    parser.add_argument("--media-dir", default=DEFAULT_MEDIA_DIR)
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--output-json", default=DEFAULT_OUTPUT_JSON)
    parser.add_argument("--output-urls", default=DEFAULT_OUTPUT_URLS)
    parser.add_argument("--username", default="traderb", help="Author username (case-insensitive)")
    parser.add_argument("--start", default="2022-01-01", help="ISO start date (inclusive)")
    parser.add_argument("--end", default=None, help="ISO end date (inclusive)")
    parser.add_argument("--no-copy", action="store_true", help="Skip copying media files")
    parser.add_argument("--no-date-prefix", action="store_true", help="Don't prefix copied filenames with date")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: input file not found: {input_path}")
        return 1

    with open(input_path) as f:
        tweets = json.load(f)
    print(f"Loaded {len(tweets)} tweets from {input_path}")

    start_dt = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end_dt = (
        datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        if args.end
        else None
    )
    target_user = args.username.lower().lstrip("@")

    matched = []
    skipped = {
        "not_target_user": 0,
        "is_reply": 0,
        "is_quote": 0,
        "is_retweet": 0,
        "no_media": 0,
        "before_start": 0,
        "after_end": 0,
        "no_timestamp": 0,
    }

    for t in tweets:
        author = (t.get("author") or {}).get("username", "").lower().lstrip("@")
        if author != target_user:
            skipped["not_target_user"] += 1
            continue
        if t.get("is_reply"):
            skipped["is_reply"] += 1
            continue
        if t.get("is_quote"):
            skipped["is_quote"] += 1
            continue
        if t.get("is_retweet"):
            skipped["is_retweet"] += 1
            continue
        if not t.get("media"):
            skipped["no_media"] += 1
            continue

        dt = parse_timestamp(t.get("timestamp", ""))
        if dt is None:
            skipped["no_timestamp"] += 1
            continue
        if dt < start_dt:
            skipped["before_start"] += 1
            continue
        if end_dt and dt > end_dt:
            skipped["after_end"] += 1
            continue

        matched.append(t)

    # Sort newest first by parsed timestamp
    def sort_key(t):
        dt = parse_timestamp(t.get("timestamp", ""))
        return dt or datetime.min.replace(tzinfo=timezone.utc)

    matched.sort(key=sort_key, reverse=True)

    # Write filtered JSON
    with open(args.output_json, "w") as f:
        json.dump(matched, f, indent=2, ensure_ascii=False)

    # Build URL list (deduped, in order of appearance)
    seen_urls: set[str] = set()
    url_list: list[str] = []
    for t in matched:
        for m in t.get("media", []):
            u = m.get("url")
            if u and u not in seen_urls:
                seen_urls.add(u)
                url_list.append(u)
    with open(args.output_urls, "w") as f:
        for u in url_list:
            f.write(u + "\n")

    # Copy media files
    copied = 0
    missing = 0
    no_index_entry = 0
    if not args.no_copy:
        index_path = Path(args.index)
        if not index_path.exists():
            print(f"\nNOTE: {index_path} not found; skipping media file copy.")
        else:
            with open(index_path) as f:
                index: dict[str, list[str]] = json.load(f)
            media_dir = Path(args.media_dir)
            output_dir = Path(args.output_dir)
            output_dir.mkdir(exist_ok=True)

            for t in matched:
                tid = str(t.get("id", ""))
                if not tid:
                    continue
                rel_paths = index.get(tid)
                if not rel_paths:
                    no_index_entry += 1
                    continue
                date_prefix = ""
                if not args.no_date_prefix:
                    parsed = parse_timestamp(t.get("timestamp", ""))
                    if parsed:
                        date_prefix = parsed.strftime("%Y-%m-%d_")

                for rel in rel_paths:
                    src = media_dir / rel
                    if not src.exists():
                        missing += 1
                        continue
                    dst_name = date_prefix + Path(rel).name
                    dst = output_dir / dst_name
                    if not dst.exists():
                        shutil.copy2(src, dst)
                    copied += 1

    # Report
    print()
    print("=" * 60)
    print(f"Matched: {len(matched)} tweets")
    print(f"Unique media URLs: {len(url_list)}")
    if not args.no_copy:
        print(f"Media files copied: {copied}")
        if missing:
            print(f"  Missing on disk: {missing}")
        if no_index_entry:
            print(f"  Tweets with no index entry: {no_index_entry}")
    print()
    print("Skipped breakdown:")
    for k, v in skipped.items():
        if v:
            print(f"  {k}: {v}")
    print()
    print("Outputs:")
    print(f"  {args.output_json}")
    print(f"  {args.output_urls}")
    if not args.no_copy and copied:
        print(f"  {args.output_dir}/  ({copied} files)")

    if matched:
        timestamps = [parse_timestamp(t.get("timestamp", "")) for t in matched]
        timestamps = [t for t in timestamps if t]
        if timestamps:
            print(f"\nDate range of matches: {min(timestamps).isoformat()}  ...  {max(timestamps).isoformat()}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

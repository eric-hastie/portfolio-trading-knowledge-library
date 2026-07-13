#!/usr/bin/env python3
"""
merge_tweets.py — Merge Apify Twitter scraper outputs into one unified dataset.

Handles two known schemas:
  - web.harvester/twitter-scraper        (best for text + reply threading)
  - kaitoeasyapi/twitter-x-data-...      (best for media URLs)

Output: a single JSON list where each record has a normalized schema and a
`sources` field tracking which scraper(s) the data came from. Media URLs from
kaitoeasyapi are merged onto matching tweet IDs from web.harvester.

Usage:
    python merge_tweets.py \
        --webharvester text_dataset.json \
        --kaitoeasyapi media_dataset.json backfill_dataset.json \
        --out merged.json

You can pass multiple files to either flag. Tweets are deduped by `id`.
"""

import argparse
import json
import sys
from pathlib import Path
from collections import Counter


def normalize_webharvester(record: dict) -> dict:
    """Map a web.harvester record into the unified schema."""
    user = record.get("user") or {}
    quoted = record.get("quotedTweet") or None

    return {
        "id": str(record.get("id", "")),
        "url": record.get("url", ""),
        "timestamp": record.get("timestamp", ""),
        "text": record.get("text", ""),
        "is_reply": bool(record.get("isReply", False)),
        "is_quote": bool(record.get("isQuote", False)),
        "is_retweet": bool(record.get("isRetweet", False)),
        "is_pinned": bool(record.get("isPinned", False)),
        "in_reply_to_id": None,  # web.harvester doesn't expose this directly
        "in_reply_to_username": (
            record.get("replyingTo") if isinstance(record.get("replyingTo"), str) else None
        ),
        "quoted_tweet": {
            "id": str(quoted.get("url", "").rsplit("/", 1)[-1]) if quoted else None,
            "username": quoted.get("username") if quoted else None,
            "text": quoted.get("text") if quoted else None,
        } if quoted else None,
        "engagement": {
            "likes": record.get("likes", 0) or 0,
            "replies": record.get("replies", 0) or 0,
            "retweets": record.get("retweets", 0) or 0,
            "quotes": record.get("quotes", 0) or 0,
            "views": record.get("views", 0) or 0,
        },
        "author": {
            "username": (user.get("username") or "").lstrip("@"),
            "fullname": user.get("userFullName") or record.get("fullname", ""),
            "user_id": user.get("userId", ""),
        },
        "media": [],  # web.harvester doesn't return media — kaitoeasyapi fills this
        "links": record.get("links", []) or [],
        "card": record.get("card") or None,
        "sources": ["web.harvester"],
    }


def extract_media_from_kaitoeasyapi(record: dict) -> list[dict]:
    """Pull media URLs out of a kaitoeasyapi record's extendedEntities."""
    media_items = []
    ext = record.get("extendedEntities") or {}
    for m in ext.get("media", []):
        mtype = m.get("type", "unknown")  # 'photo', 'video', 'animated_gif'
        if mtype == "photo":
            url = m.get("media_url_https") or m.get("media_url")
            if url:
                media_items.append({"type": "photo", "url": url})
        elif mtype in ("video", "animated_gif"):
            # pick highest-bitrate mp4 variant
            variants = (m.get("video_info") or {}).get("variants", [])
            mp4s = [v for v in variants if v.get("content_type") == "video/mp4"]
            mp4s.sort(key=lambda v: v.get("bitrate", 0), reverse=True)
            if mp4s:
                media_items.append({"type": mtype, "url": mp4s[0].get("url", "")})
            elif m.get("media_url_https"):
                # fallback to thumbnail if no mp4 variant
                media_items.append({"type": mtype, "url": m["media_url_https"]})
    return media_items


def normalize_kaitoeasyapi(record: dict) -> dict:
    """Map a kaitoeasyapi record into the unified schema."""
    author = record.get("author") or {}
    quoted = record.get("quoted_tweet") or None

    # Convert kaitoeasyapi's "Fri Apr 04 10:33:44 +0000 2025" to ISO if possible
    raw_ts = record.get("createdAt", "")
    iso_ts = raw_ts  # leave raw; caller can re-parse if needed
    try:
        from email.utils import parsedate_to_datetime
        iso_ts = parsedate_to_datetime(raw_ts).isoformat() if raw_ts else ""
    except Exception:
        pass

    return {
        "id": str(record.get("id", "")),
        "url": record.get("url", ""),
        "timestamp": iso_ts,
        "text": record.get("text", ""),
        "is_reply": bool(record.get("isReply", False)),
        "is_quote": bool(record.get("isQuote", False)),
        "is_retweet": bool(record.get("retweeted_tweet")),
        "is_pinned": bool(record.get("isPinned", False)),
        "in_reply_to_id": record.get("inReplyToId"),
        "in_reply_to_username": record.get("inReplyToUsername"),
        "quoted_tweet": {
            "id": str(quoted.get("id", "")) if quoted else None,
            "username": (quoted.get("author") or {}).get("userName") if quoted else None,
            "text": quoted.get("text") if quoted else None,
        } if quoted else None,
        "engagement": {
            "likes": record.get("likeCount", 0) or 0,
            "replies": record.get("replyCount", 0) or 0,
            "retweets": record.get("retweetCount", 0) or 0,
            "quotes": record.get("quoteCount", 0) or 0,
            "views": record.get("viewCount", 0) or 0,
        },
        "author": {
            "username": author.get("userName", ""),
            "fullname": author.get("name", ""),
            "user_id": author.get("id", ""),
        },
        "media": extract_media_from_kaitoeasyapi(record),
        "links": [],
        "card": record.get("card") or None,
        "sources": ["kaitoeasyapi"],
    }


def merge_records(existing: dict, incoming: dict) -> dict:
    """Merge `incoming` into `existing`, preferring richer data."""
    # Always union the sources
    sources = list(dict.fromkeys(existing["sources"] + incoming["sources"]))

    # Prefer non-empty media (kaitoeasyapi wins for media)
    media = existing["media"] if existing["media"] else incoming["media"]

    # Prefer the longer text (handles truncation differences)
    e_text = existing["text"] or ""
    i_text = incoming["text"] or ""
    text = e_text if len(e_text) >= len(i_text) else i_text

    # Prefer non-null reply context
    in_reply_to_id = existing["in_reply_to_id"] or incoming["in_reply_to_id"]
    in_reply_to_username = existing["in_reply_to_username"] or incoming["in_reply_to_username"]

    # Prefer richer quoted tweet
    quoted_tweet = existing["quoted_tweet"] or incoming["quoted_tweet"]

    # Prefer max engagement counts (data was pulled at different times)
    engagement = {
        k: max(existing["engagement"].get(k, 0), incoming["engagement"].get(k, 0))
        for k in {"likes", "replies", "retweets", "quotes", "views"}
    }

    # Prefer non-empty links
    links = existing["links"] if existing["links"] else incoming["links"]

    merged = dict(existing)
    merged.update({
        "text": text,
        "media": media,
        "in_reply_to_id": in_reply_to_id,
        "in_reply_to_username": in_reply_to_username,
        "quoted_tweet": quoted_tweet,
        "engagement": engagement,
        "links": links,
        "sources": sources,
    })
    return merged


def load_json(path: Path) -> list[dict]:
    with open(path) as f:
        data = json.load(f)
    if not isinstance(data, list):
        sys.exit(f"Expected a JSON list in {path}, got {type(data).__name__}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--webharvester", nargs="*", default=[], help="One or more web.harvester JSON files")
    parser.add_argument("--kaitoeasyapi", nargs="*", default=[], help="One or more kaitoeasyapi JSON files")
    parser.add_argument("--out", required=True, help="Output JSON path")
    args = parser.parse_args()

    if not args.webharvester and not args.kaitoeasyapi:
        sys.exit("Need at least one input file via --webharvester or --kaitoeasyapi")

    merged: dict[str, dict] = {}

    for path in args.webharvester:
        records = load_json(Path(path))
        print(f"Loaded {len(records)} records from {path} (web.harvester)")
        for r in records:
            norm = normalize_webharvester(r)
            if not norm["id"]:
                continue
            if norm["id"] in merged:
                merged[norm["id"]] = merge_records(merged[norm["id"]], norm)
            else:
                merged[norm["id"]] = norm

    for path in args.kaitoeasyapi:
        records = load_json(Path(path))
        print(f"Loaded {len(records)} records from {path} (kaitoeasyapi)")
        for r in records:
            norm = normalize_kaitoeasyapi(r)
            if not norm["id"]:
                continue
            if norm["id"] in merged:
                merged[norm["id"]] = merge_records(merged[norm["id"]], norm)
            else:
                merged[norm["id"]] = norm

    # Sort newest first by timestamp
    result = sorted(merged.values(), key=lambda r: r.get("timestamp", ""), reverse=True)

    with open(args.out, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    # Print summary
    with_media = sum(1 for r in result if r["media"])
    media_count = sum(len(r["media"]) for r in result)
    replies = sum(1 for r in result if r["is_reply"])
    source_combos = Counter(tuple(r["sources"]) for r in result)

    print()
    print("=" * 50)
    print(f"Merged dataset written to {args.out}")
    print(f"Total unique tweets: {len(result)}")
    print(f"  Replies: {replies}")
    print(f"  Originals: {len(result) - replies}")
    print(f"  Tweets with media: {with_media}")
    print(f"  Total media items: {media_count}")
    print(f"Source breakdown:")
    for combo, n in source_combos.most_common():
        print(f"  {' + '.join(combo)}: {n}")


if __name__ == "__main__":
    main()

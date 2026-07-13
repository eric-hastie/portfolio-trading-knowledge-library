#!/usr/bin/env python3
"""
download_media.py — Download tweet media (photos + videos) from a merged dataset.

Reads the JSON produced by merge_tweets.py, extracts every `media[]` URL,
downloads concurrently, organizes by tweet id, and writes an index.

Features:
  - Concurrent downloads (default 8 workers)
  - Resumable: skips files already on disk
  - Retries on transient errors
  - Writes media_index.json mapping tweet_id -> local file paths
  - Writes failures.log for anything it couldn't get

Usage:
    pip install requests
    python download_media.py --in merged.json --out media/ --workers 8
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

import requests


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Referer": "https://x.com/",
}
TIMEOUT = 30
MAX_RETRIES = 3
RETRY_BACKOFF = 2.0  # seconds between retries


def file_extension(url: str, media_type: str) -> str:
    """Pick a sensible file extension."""
    path = urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".m4v", ".mov"):
        if path.endswith(ext):
            return ext
    if media_type == "photo":
        return ".jpg"
    return ".mp4"


def upgrade_photo_url(url: str) -> str:
    """Request the original-quality variant of a pbs.twimg.com image."""
    if "pbs.twimg.com/media/" not in url:
        return url
    # X serves quality via the `name` query param; `orig` gives full-res
    base = url.split("?")[0]
    return f"{base}?name=orig"


def download_one(media_url: str, dest: Path, media_type: str) -> tuple[str, bool, str]:
    """Download a single file. Returns (url, success, message)."""
    if dest.exists() and dest.stat().st_size > 0:
        return (media_url, True, "skipped (already exists)")

    request_url = upgrade_photo_url(media_url) if media_type == "photo" else media_url

    last_err = ""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with requests.get(request_url, headers=HEADERS, timeout=TIMEOUT, stream=True) as resp:
                resp.raise_for_status()
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(dest.suffix + ".part")
                with open(tmp, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=64 * 1024):
                        if chunk:
                            f.write(chunk)
                tmp.rename(dest)
                return (media_url, True, f"ok ({dest.stat().st_size} bytes)")
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF * attempt)
    return (media_url, False, last_err)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--in", dest="input_path", required=True, help="Merged JSON from merge_tweets.py")
    parser.add_argument("--out", required=True, help="Output directory for media files")
    parser.add_argument("--workers", type=int, default=8, help="Concurrent downloads (default 8)")
    parser.add_argument("--limit", type=int, default=0, help="Stop after N media items (0 = no limit). Useful for testing.")
    args = parser.parse_args()

    with open(args.input_path) as f:
        tweets = json.load(f)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Build the download list. One subfolder per tweet keeps multi-image posts organized.
    jobs = []  # (tweet_id, media_url, dest_path, media_type)
    for tw in tweets:
        for idx, m in enumerate(tw.get("media", []) or []):
            url = m.get("url")
            mtype = m.get("type", "photo")
            if not url:
                continue
            ext = file_extension(url, mtype)
            dest = out_dir / tw["id"] / f"{tw['id']}_{idx}{ext}"
            jobs.append((tw["id"], url, dest, mtype))

    if args.limit > 0:
        jobs = jobs[: args.limit]

    print(f"Tweets in dataset: {len(tweets)}")
    print(f"Media items to fetch: {len(jobs)}")
    print(f"Output: {out_dir.resolve()}")
    print(f"Workers: {args.workers}")
    print()

    if not jobs:
        print("Nothing to download.")
        return

    successes = 0
    failures = []
    index: dict[str, list[str]] = {}

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        future_to_job = {
            ex.submit(download_one, url, dest, mtype): (tweet_id, url, dest)
            for (tweet_id, url, dest, mtype) in jobs
        }
        for i, fut in enumerate(as_completed(future_to_job), 1):
            tweet_id, url, dest = future_to_job[fut]
            _, ok, msg = fut.result()
            if ok:
                successes += 1
                index.setdefault(tweet_id, []).append(str(dest.relative_to(out_dir)))
            else:
                failures.append((tweet_id, url, msg))
            if i % 25 == 0 or i == len(jobs):
                print(f"  [{i}/{len(jobs)}]  ok={successes}  fail={len(failures)}")

    # Write index + failures log
    index_path = out_dir / "media_index.json"
    with open(index_path, "w") as f:
        json.dump(index, f, indent=2)

    if failures:
        fail_path = out_dir / "failures.log"
        with open(fail_path, "w") as f:
            for tid, url, msg in failures:
                f.write(f"{tid}\t{url}\t{msg}\n")
        print(f"\nFailures logged to {fail_path}")

    print()
    print("=" * 50)
    print(f"Done. Success: {successes}  Failed: {len(failures)}")
    print(f"Index: {index_path}")


if __name__ == "__main__":
    main()

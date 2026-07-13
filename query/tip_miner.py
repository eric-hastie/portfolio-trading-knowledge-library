# Discord OCR - Tip Miner
# Version 0.2
#   - Fix --author matching: v0.1 used a raw substring test, so a short handle
#     like "LEAD" leaked into other authors — it would wrongly match inside
#     words such as "LEADER" or "MISLEAD" (substring "lead" appears in both).
#     v0.2 matches on word boundaries: an author token matches if it equals the
#     full author name OR appears as a standalone alphanumeric word within it.
#     This keeps long-handle matches working ("traderb" -> "TRADER_B") while
#     making short handles exact. Use --author-substr to opt back into the old
#     loose substring behavior if ever needed.
# Version 0.1
#   - Mines a channel's cleaned messages for generalizable "rules/tips"
#     (vs. that-day's level calls), to compare against the project rule docs.
#     Strategy: tips are INSTRUCTIONAL and PRICE-LIGHT, daily calls are
#     price-heavy. We split bodies into sentences, score each by instructional
#     markers minus price-density, and emit two tiers plus a recurring-maxims
#     frequency pass (repetition itself flags a core discipline line). Every
#     line carries the channel + the post's datetime + AUTHOR so findings are
#     traceable in multi-participant channels. `--author` restricts to given
#     participant(s); output also lists candidate counts per author. Pure stdlib.
#
# Usage:
#   python3 tip_miner.py <folder-or-clean.jsonl> [--channel NAME] [--author "TRADER_B,LEAD"] [--out FILE]

import sys
import os
import re
import json
import glob
import argparse
from collections import Counter

# Group leader's handle used for author matching.
LEAD_HANDLE = "LEAD"
# Discord channel handle for this market context feed.
CHANNEL_HANDLE = "CHANNEL"

# Strong, explicit teaching cues -> Tier A (high precision).
STRONG = re.compile(
    r"\b(pro tip|golden rule|rule of thumb|as a reminder|note:|always|never|"
    r"typically|tends? to|the more\b|whenever|i recommend|i suggest|i'd suggest|"
    r"discipline|lesson|remember)\b", re.I)

# Broader instructional language -> Tier B (recall).
BROAD = re.compile(
    r"\b(do not|don't|avoid|make sure|ensure|be patient|be wary|be mindful|"
    r"suggest|recommend|important|the key|key is|focus on|stick to|wait for|"
    r"manage|trim|scale|runner|magnet|trap|watch for|observe|merit|patience|"
    r"expect|usually|often|tend|in the event|let the|don't fight|don't chase)\b", re.I)

# Price tokens that mark a line as a daily level call (e.g. 7,514 / 7,514/18 / 4,592/94).
PRICE = re.compile(r"\d[\d,]{2,}(?:/\d+)?")

# Post-structure boilerplate to skip.
BOILER = re.compile(
    r"(trade zones|pre-open analysis|level of interest|chart link|opening pivot:|"
    r"^@channel|val:|vah:|poc:|upside:|downside:)", re.I)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def author_words(who):
    # standalone alphanumeric words within an author name, lowercased
    return set(re.findall(r"[a-z0-9]+", who.lower()))


def author_matches(who, tokens, substr=False):
    # tokens: list of lowercased author filters. substr=True restores v0.1 behavior.
    wl = who.lower()
    if substr:
        return any(t in wl for t in tokens)
    words = author_words(who)
    return any(t == wl or t in words for t in tokens)


def split_sentences(text):
    return re.split(r"(?<=[.!?])\s+|\s*[•]\s*", text)


def score(sentence):
    s = sentence.strip()
    if not (25 <= len(s) <= 280):
        return None
    if BOILER.search(s):
        return None
    words = max(1, len(s.split()))
    price_density = len(PRICE.findall(s)) / words
    strong = bool(STRONG.search(s))
    broad = bool(BROAD.search(s))
    if strong and price_density < 0.25:
        return "A"
    if broad and price_density < 0.12:
        return "B"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="folder or *_clean.jsonl")
    ap.add_argument("--channel", help="channel label for attribution")
    ap.add_argument("--author", help="comma-separated author names to restrict to "
                                     "(word-boundary match; exact for short handles)")
    ap.add_argument("--author-substr", action="store_true",
                    help="use loose substring matching (v0.1 behavior)")
    ap.add_argument("--out", default="/tmp/tips.txt")
    args = ap.parse_args()

    src = os.path.abspath(args.source)
    if os.path.isdir(src):
        hits = sorted(glob.glob(os.path.join(src, "*_clean.jsonl")))
        if not hits:
            sys.exit(f"No *_clean.jsonl in {src}")
        path = hits[0]
        channel = args.channel or os.path.basename(src.rstrip("/"))
    else:
        path = src
        channel = args.channel or os.path.basename(src).replace("_clean.jsonl", "")

    msgs = [json.loads(l) for l in open(path)]
    authors = [a.strip().lower() for a in args.author.split(",")] if args.author else None
    tierA, tierB = [], []
    seen = set()
    maxim_counts = Counter()
    by_author = Counter()

    for m in msgs:
        who = m.get("author") or "?"
        if authors is not None and not author_matches(who, authors, args.author_substr):
            continue
        dt = m.get("datetime") or m.get("raw_timestamp") or "?"
        for sent in split_sentences(m.get("body", "")):
            t = score(sent)
            if not t:
                continue
            s = sent.strip()
            maxim_counts[norm(s)[:40]] += 1
            key = norm(s)[:55]
            if key in seen:
                continue
            seen.add(key)
            by_author[who] += 1
            (tierA if t == "A" else tierB).append((dt, who, s))

    with open(args.out, "w") as f:
        f.write(f"# channel: {channel}   source: {os.path.basename(path)}   "
                f"({len(msgs)} messages)\n")
        f.write("# columns: tier <TAB> datetime <TAB> author <TAB> sentence\n\n")
        f.write(f"## TIER A — explicit teaching cues ({len(tierA)})\n")
        for dt, who, s in tierA:
            f.write(f"A\t{dt}\t{who}\t{s}\n")
        f.write(f"\n## TIER B — generalizing, price-light ({len(tierB)})\n")
        for dt, who, s in tierB:
            f.write(f"B\t{dt}\t{who}\t{s}\n")
        f.write("\n## CANDIDATES BY AUTHOR\n")
        for who, c in by_author.most_common():
            f.write(f"{c}\t{who}\n")
        f.write("\n## RECURRING MAXIMS (same opening, >=3x — core disciplines)\n")
        for pref, c in maxim_counts.most_common():
            if c >= 3 and len(pref) >= 20:
                f.write(f"{c}x\t{pref}\n")

    print(f"channel={channel}  messages={len(msgs)}")
    print(f"  Tier A (explicit): {len(tierA)}")
    print(f"  Tier B (recall):   {len(tierB)}")
    print(f"  candidates by author: "
          + ", ".join(f"{w}({c})" for w, c in by_author.most_common(6)))
    print(f"  wrote {args.out}")


if __name__ == "__main__":
    main()

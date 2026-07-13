# Turning 4 Years of Chat into a Queryable Knowledge Library

> A real project I built for the leader of a private futures-trading community who
> needed a way to make four years of hard-won, scattered knowledge useful to the
> beginners in his group. This repo is the **engineering story and the tooling** -
> not the data. None of the community's private content, member identities, or the
> leader's proprietary methodology is published here (see *A note on privacy* below).

---

## The 30-second version

The leader of a private trading community - I'll call him **the Lead** - came to me
with a problem: four years of genuinely valuable teaching was buried inside his
Discord server, spread across 10+ channels, impossible for a new member to search,
and getting deeper every day. New people kept asking questions that had already been
answered dozens of times, years earlier, by someone who'd since scrolled out of view.

He asked me to **turn that history into a knowledge library beginners could actually use.**

There was no export and no API - the knowledge only existed as messages you had to
scroll to read. So I built a pipeline that:

| Step | Result |
|---|---|
| Captured the chat history as **~40,000 sequential screenshots** | the only way to get the data out |
| Ran **OCR + de-duplication + stitching** | **~161,000 clean, structured messages** across 13 channels, 2021-2026 |
| Built **querying + a tip-mining workflow** on top | turned 161k raw messages into **~18 source-cited topic guides** |
| Expanded the corpus beyond Discord (**YouTube + X/Twitter scrapes**) | captured the same voices teaching across other platforms |

The deliverable was a library a beginner could query in plain language and trust,
because every answer traced back to a cited source.

---

## Why this is here

I'm an **enterprise account executive**, not an engineer 🙂 - I'm sharing this because
the project is a clean demonstration of how I work a problem:

- **Discovery first.** A vague ask ("make this useful") became three concrete
  deliverables only after I dug into what the *real* need was and who it served -
  the same "deeper discovery" I'd run with any prospect.
- **Creativity when the obvious path is blocked.** The data had no clean exit. I
  found a way out anyway instead of going back to say "it can't be done."
- **Trust through sourcing.** Every claim in the final library is citation-backed and
  ranked by source authority - the same discipline that makes a sales narrative
  credible to a skeptical buyer.
- **Iterate toward the outcome.** I shipped a rough v0, learned from where it broke,
  and tightened it - rather than over-engineering up front.
- **Judgment with sensitive data.** This was someone else's community and someone
  else's intellectual property. How I handled that (below) is part of the work.

Everything below is told decision-by-decision, with the **reasoning** for each choice -
because the *why* is the point.

---

## The problem, in full

**The ask:** "Build a comprehensive, queryable knowledge library for the beginners in
my group."

**What I found in discovery:**

- The value was real but **trapped**. Four years × 10+ channels of daily commentary,
  weekly plans, Q&A, and teaching - none of it searchable in any practical way.
- The **audience was beginners**, which set the bar: the library had to answer
  plain-language questions and be *trustworthy*, because a beginner can't tell a
  throwaway comment from a core rule.
- There were **multiple voices** in the server - the Lead (the authority), a second
  specialist contributor I'll call **Trader B**, and dozens of members. Treating them
  as equal would produce a confusing, sometimes-contradictory library.
- **The hard constraint:** Discord gave no usable export of the history I needed, and
  no API access to it. The knowledge only existed as pixels you had to scroll past.

So the real project wasn't "summarize some chat." It was: **get the data out at all,
make it structured, make it queryable, and impose a source-of-truth hierarchy so the
answers could be trusted.**

---

## The approach - and why, at each step

### 1. Get the data out: screenshot capture → OCR → `pipeline/`

**My decision:** capture the history as sequential, overlapping screenshots and OCR them,
rather than wait for an export that was never coming.

**Why:** the alternative was no project. Scroll-capturing the channels produced ~40,000
images - but screenshots aren't data, so the real engineering was turning them back into
text. I used Apple's on-device Vision OCR (accurate, free, private - the data never left
the machine) and masked out the trading **charts** in each frame so the OCR only read
the *words*, not noise off a price chart.

→ [`pipeline/01_extract_ocr.py`](pipeline/) - OCR each frame into per-line text with
confidence + position, chart region masked out.

### 2. Turn 40k overlapping frames into 161k clean messages → `pipeline/`

**The catch:** scroll-captured screenshots **overlap heavily** - the same message
appears in many frames, and filename order is *not* reading order. A naive concatenation
would be an unusable, duplicate-riddled mess.

**My decision:** de-duplicate by *content* (timestamp + author + message), keep the most
complete copy of each message, and re-order **chronologically by the timestamp in the
message itself** - never by filename.

**Why:** this is the difference between "a pile of text" and "a clean transcript." I also
made the stitcher **multi-participant aware** (it detects who is speaking and carries
that forward), because several channels were group conversations, not one person talking.

→ [`pipeline/02_clean_stitch.py`](pipeline/) - de-dup, stitch, attribute authors, output
structured records (date / time / author / message / has-chart).

### 3. Make 161k messages usable → `query/`

**The catch:** a busy channel is ~0.5-1 MB of text - far too big to hand to an AI
assistant in one shot.

**My decision:** three deliberate query patterns instead of one.
- **Aggregate with code** ("how often / when / count") - run a script over the structured
  data; exact, no size limit.
- **Targeted slice** - filter to a small, focused set of messages (by date, keyword,
  author) that *does* fit in context.
- **Browse by period** - pre-built per-year views.

**Why:** matching the retrieval method to the question is what made the library actually
answerable in practice instead of in theory.

→ [`query/query.py`](query/) - filter the corpus to a focused, right-sized slice.

### 4. Distill raw chat into trustworthy guides → `query/`

**My decision:** a **tip-mining** workflow that surfaces *instructional* statements (rules,
principles, "always/never" guidance) and filters out the daily noise - then a human
judges each candidate against what's already documented before it enters the library.

**Why this mattered most:** beginners can't weigh sources, so I imposed a **source-of-truth
hierarchy** - the Lead is authoritative, Trader B is a complementary secondary source, and
general member chatter ranks below both. Every entry in the final library is **cited back
to who said it and when.** That hierarchy + citation discipline is what makes the library
*trustworthy*, which was the entire point for a beginner audience.

→ [`query/tip_miner.py`](query/) - extract instructional candidate statements, tagged by
author and date, ready for human review.

### 5. Expand the corpus beyond Discord → `sources/`

The same voices taught on **YouTube and X/Twitter** too. To make the library complete I
pulled those in:

- **YouTube** - I scraped video transcripts and cleaned the rolling-caption noise into
  readable text. → [`sources/youtube_transcripts.sh`](sources/), [`sources/clean_srt.py`](sources/)
- **X/Twitter** - I pulled a contributor's post history via a scraping service, **merged two
  different scrapers' outputs** (one had better text, the other better media) into one
  normalized dataset, then filtered to *original* posts and downloaded the attached media.
  → [`sources/merge_tweets.py`](sources/), [`sources/filter_originals.py`](sources/), [`sources/download_media.py`](sources/)
- **Audio/video** - I transcribed podcast and video appearances with Whisper.
  → [`sources/transcribe.py`](sources/)

**Why:** the goal was the *person's* knowledge, not "their Discord messages." Following the
teaching across platforms made the library a complete reference instead of a partial one.

### 6. Turn knowledge into a live decision tool → `analysis/`

Once the methodology was documented, I built tooling that put it to work on live market
data - for example computing the market-profile value areas the Lead's method relies on,
directly from price data.

→ [`analysis/value_area.py`](analysis/) - a self-contained implementation of the
market-profile (TPO) value-area calculation the methodology is built around.

*(The full live cross-market decision tool that consumes the Lead's private level feed is
intentionally not published here - see privacy note.)*

---

## What it delivered

- **~40,000 screenshots → ~161,000 clean, structured, searchable messages** spanning
  Aug 2021 - May 2026, across 13 channels.
- **~18 citation-backed topic guides** distilled from that corpus - a beginner can ask a
  plain-language question and get a sourced, trustworthy answer.
- A **reusable pipeline**, not a one-off: any new channel or any new question runs back
  through the same tooling.

---

## How to read this repo

| Folder | What's in it |
|---|---|
| [`pipeline/`](pipeline/) | Get the data out: screenshots → OCR → clean, structured messages |
| [`query/`](query/) | Make 161k messages usable: querying + distilling guides from chat |
| [`sources/`](sources/) | Expand the corpus beyond Discord: YouTube + X/Twitter + audio |
| [`analysis/`](analysis/) | Turn the documented knowledge into a live decision tool |

Each folder has its own README explaining what each script does and **why it works the
way it does.**

**Built with:** Python, Apple Vision OCR, OpenAI Whisper, web scraping APIs, and
AI pair-programming tools. I'm an AE who can
scope a problem, work with these tools, and ship something real.

---

## A note on privacy

This was a real community's private data and the Lead's proprietary methodology, built
*for them*. Handling that responsibly is part of the work:

- **No data is published** - no screenshots, no messages, no scraped content, no
  knowledge guides. Only the tooling I wrote.
- **Identities are removed** - real names and handles are replaced with neutral
  placeholders (`the Lead`, `Trader B`, `@CHANNEL`) throughout the code and docs.
- **No secrets** - no API keys, credentials, or private endpoints; a `.gitignore`
  actively blocks every data format as a backstop against accidental commits.

The point of this repo is to show *how I solved the problem* - not to expose what
belonged to the people I built it for.

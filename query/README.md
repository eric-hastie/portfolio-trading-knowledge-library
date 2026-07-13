# Query & distill - making 161k messages usable

A trading community's working knowledge lived in ~161k Discord messages: years of
pre-open analysis, level calls, and offhand coaching, recovered via OCR and
cleaned into one JSONL record per message (author, timestamp, title, body, chart
flag). That corpus is far too large - well over 200K tokens - to hand to an LLM
directly. So I built two tools that turn it into something an LLM (or a person)
can actually reason over: a precise slice for a specific question, and a
distilled set of durable trading principles separated from day-specific noise.

## `query.py` - pull a focused slice

Filters the cleaned corpus down to a small, on-topic subset and writes both
`.jsonl` (machine-readable) and `.md` (human/LLM-readable), with a rough token
estimate so you know the result will fit in context.

Filters: year(s), date range, keyword(s) with `any`/`all` matching, hour-of-day,
weekday, author, and chart-present. Pure standard library - no dependencies.

**Why three query patterns matched to question type.** Different questions need
different cuts of the data - it's the same instinct as matching the discovery
question to the buyer - so the tool deliberately supports three:

- **Topical** (`--contains`, `--match any|all`) - "what does the group say about
  gap fills?" Keyword search across title and body, with `all` for narrowing a
  broad theme to its intersection.
- **Temporal** (`--year`, `--from/--to`, `--hour`, `--weekday`) - "what was the
  read going into that week?" or "what does the lead post in the pre-open 05:00
  hour?" Time slices isolate a regime or a recurring routine.
- **Attributive** (`--author`) - "show me only the lead trader's posts." In a
  multi-participant channel, who said something is as important as what was said
  (see the source-of-truth hierarchy below).

These compose, so a realistic query - *the lead trader, 2025, mentioning balance
AND breakout* - is one command and produces a few-KB file instead of a
multi-megabyte transcript.

## `tip_miner.py` - surface the durable rules

The corpus mixes two very different things: **that-day level calls**
("watch 4,592/94, fade into VAH") and **generalizable instruction**
("never chase a gap that hasn't filled"). Only the second kind is reusable
knowledge. `tip_miner.py` separates them and emits ranked candidate tips for
human review.

**Why surface instructional statements + human review, not auto-extraction.**
The signal that separates a teaching line from a daily call is linguistic, not
numeric: tips are *instructional and price-light*; calls are *price-heavy*. The
miner splits bodies into sentences and scores each one on instructional markers
("always", "never", "rule of thumb", "wait for", "don't chase") minus
price-token density. It emits two tiers - **Tier A** (explicit teaching cues,
high precision) and **Tier B** (broader instructional language, higher recall) -
plus a **recurring-maxims** pass: a line repeated three or more times is, by its
repetition, flagged as a core discipline. Heuristics surface *candidates*; they
don't decide truth. A human curates the output into the rule docs, because the
cost of canonizing a wrong "rule" is high and a regex can't judge intent.

**Why a source-of-truth hierarchy.** Every emitted line carries channel +
datetime + **author**, and output tallies candidates per author, because not all
voices carry equal weight. The methodology is the lead trader's, so the **Lead is
authoritative**; **Trader B is a credible secondary** voice; **other members rank
below** that. When two statements conflict, attribution decides which one wins -
which is only possible if attribution is preserved at the sentence level.

**Why word-boundary author matching matters.** My v0.1 matched authors by raw
substring, which is dangerous for short handles: a handle like `LEAD` would
wrongly match inside unrelated words such as "LEADER" or "MISLEAD". v0.2 matches
on word boundaries - a filter token matches only if it equals the full author
name or appears as a standalone alphanumeric word within it. That keeps
long-handle matches working (`traderb` → `TRADER_B`) while making short handles
exact, so the source-of-truth hierarchy above doesn't get silently corrupted by
mis-attributed lines. (`--author-substr` restores the loose behavior if needed.)

## Note on redaction

These are publication-safe copies. The community's real identities and channel
handles are genericized (`LEAD`, `TRADER_B`, `@CHANNEL`, `MEMBER_A`/`MEMBER_B`);
logic and structure are otherwise faithful to the originals.

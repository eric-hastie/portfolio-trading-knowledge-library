# Sources - expanding the corpus beyond Discord

The Discord export was the starting point, but my real goal was never "every message someone typed in chat." It was the **knowledge** - the way a handful of experienced traders actually think about markets, risk, and setups. People don't put their best thinking in one place. The same voices show up on YouTube talking through a chart, on X/Twitter posting an annotated screenshot, or on a recorded call walking through a trade live.

So this folder is where I captured those same contributors across three other channels and normalized everything into clean, readable text and well-organized media that can feed the same downstream pipeline as the Discord corpus. The scripts below are grouped by source.

## YouTube

Long-form explanations - someone narrating their reasoning over a chart - are some of the richest material in the corpus. YouTube auto-captions are a free transcript of all of it, but they come out as rolling "karaoke" captions where each subtitle block repeats the previous line plus one new word, which is unreadable as prose.

- **`youtube_transcripts.sh`** - Batch subtitle pull with `yt-dlp` from a file of video URLs. Writes English subs (manual or auto-generated) as SRT, then does a first-pass cleanup with shell tools (strips index numbers, timestamps, duplicate lines, and blanks) into plain `.txt`. Polite rate-limiting between requests.
- **`clean_srt.py`** - Collapses the rolling/karaoke caption duplication into readable text. Each block's *new* content is its last line, so it keeps that and merges timing, turning hundreds of overlapping blocks into clean, deduplicated subtitles.
- **`srt.py`** - A one-step convenience wrapper: hand it a YouTube URL (or a file full of URLs, or a local subtitle file) and it downloads the captions and cleans them in a single pass, using the same cleaning logic as `clean_srt.py`.

## X / Twitter

A trader's feed is full of original posts - chart screenshots, short market takes, threads - that never appear in Discord. Pulling that history reliably turned out to require **two different scrapers**, because no single one did both jobs well:

- one (`web.harvester`) returns the best **text and reply-threading** context, but no media;
- the other (`kaitoeasyapi`) returns the **media URLs** (full-res images, highest-bitrate video variants), but weaker text/threading.

Rather than choose, I ran both and merged them (why settle for half the value?).

- **`merge_tweets.py`** - Normalizes both scrapers' very different schemas into one unified record shape, then merges by tweet `id`: it unions the source tags, keeps the longer text, fills in media from whichever source has it, prefers non-null reply/quote context, and takes the max of each engagement count (the two pulls happened at different times). The result is one deduplicated dataset that's strictly richer than either source alone.
- **`filter_originals.py`** - Filters the merged dataset down to a single contributor's **original** posts with media - dropping replies, quotes, and retweets, applying a date window, and emitting the filtered records, a deduplicated list of media URLs, and date-prefixed local copies for easy chronological review.
- **`download_media.py`** - Resumable, concurrent media downloader for the merged dataset. Thread-pooled with retries and backoff, skips files already on disk, upgrades image URLs to original quality, organizes one folder per tweet, and writes an index (`tweet_id -> local paths`) plus a failures log.

## Audio / video

Recorded calls and audio walkthroughs are pure spoken knowledge with no text equivalent anywhere.

- **`transcribe.py`** - Batch transcription of a directory of audio/video via the Whisper API. Files under the 25 MB API limit go as-is; larger ones are auto-downsampled with `ffmpeg` (16 kHz mono, 32 kbps - plenty for speech, well under the limit) before upload. It's resumable (skips anything already transcribed) and reports a per-run summary. The API key is read from the environment (`OPENAI_API_KEY`), never hardcoded.

---

Together these turn scattered public material from the same set of voices into the same clean, structured text-and-media corpus produced from Discord - so the downstream knowledge work draws on everything a person has shared, not just where they happened to type.

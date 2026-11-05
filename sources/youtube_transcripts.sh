#!/bin/bash
# Batch YouTube transcripts from a file of video URLs, as plain .txt next to this script.
#
# Track choice matters. YouTube labels an English video's own automatic captions
# "en-orig"; plain "en" automatic captions are machine translations, and YouTube
# rate-limits only those (HTTP 429, yt-dlp issue #13831). So pass 1 takes human-made
# "en" subtitles, pass 2 takes "en-orig" automatic captions for the rest.
if [ -z "$1" ]; then
  echo "Usage: ./youtube_transcripts.sh <url-file.txt>"
  exit 1
fi
LINKS="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
cd "$(dirname "$0")" || exit 1
OUT="%(upload_date)s_%(title)s.%(ext)s"

yt-dlp --write-sub --sub-lang en --skip-download --convert-subs srt --sleep-interval 3 -o "$OUT" -a "$LINKS"
yt-dlp --write-auto-sub --sub-lang en-orig --skip-download --convert-subs srt --sleep-interval 3 -o "$OUT" -a "$LINKS"

for f in *.srt; do
  [ -e "$f" ] || continue
  base="${f%.srt}"; base="${base%.en-orig}"; base="${base%.en}"
  [ -e "$base.txt" ] && { rm -f "$f"; continue; }   # human-made subtitles already won
  grep -v "^[0-9]*$" "$f" | grep -v "^[0-9:,]* --> " | awk '!seen[$0]++' | grep -v "^$" > "$base.txt"
  rm -f "$f"
done

echo "Done. Files in $(pwd):"
ls -la *.txt

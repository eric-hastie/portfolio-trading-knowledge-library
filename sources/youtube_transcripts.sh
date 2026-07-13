#!/bin/bash
if [ -z "$1" ]; then
  echo "Usage: ./youtube_transcripts.sh <url-file.txt>"
  exit 1
fi

cd "$(dirname "$0")"
yt-dlp --write-auto-sub --write-sub --sub-lang en --skip-download --convert-subs srt --sleep-interval 3 -o "%(upload_date)s_%(title)s.%(ext)s" -a "$1"

for f in *.srt; do
  grep -v "^[0-9]*$" "$f" | grep -v "^[0-9:,]* --> " | awk '!seen[$0]++' | grep -v "^$" > "${f%.srt}.txt"
done
rm -f *.srt

echo "Done. Files in $(pwd):"
ls -la *.txt

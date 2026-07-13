#!/bin/bash
# process_folder.sh - full pipeline for a folder of shot_*.png:
#   1) OCR extractor  (01_extract_ocr.py)  -> <folder>_ocr.{txt,jsonl}
#   2) cleanup/stitch (02_clean_stitch.py) -> <folder>_clean.{jsonl,md} + per-year .md
#
# Usage:
#   ./process_folder.sh <folder> [more folders...]
#   ./process_folder.sh channel_context_zones_2
#
# Final cleaned output lands inside the folder:
#   <folder>_clean.jsonl  (structured: datetime, author, title, body, has_chart)
#   <folder>_clean.md     (readable chronological transcript)

set -e

if [ "$#" -lt 1 ]; then
  echo "Usage: ./process_folder.sh <folder> [more folders...]"
  echo "Example: ./process_folder.sh channel_context_zones_2"
  exit 1
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HOME/ocr-env/bin/activate"

for folder in "$@"; do
  echo ""
  echo "############################################################"
  echo "# PROCESSING: $folder"
  echo "############################################################"

  echo ""
  echo ">>> Step 1/2: OCR extraction"
  python3 "$HERE/01_extract_ocr.py" "$folder"

  echo ""
  echo ">>> Step 2/2: cleanup / stitch"
  python3 "$HERE/02_clean_stitch.py" "$folder"
done

echo ""
echo "############################################################"
echo "# DONE. Final cleaned output per folder:"
for folder in "$@"; do
  name="$(basename "${folder%/}")"
  echo "#   $folder/${name}_clean.jsonl   (structured)"
  echo "#   $folder/${name}_clean.md      (readable transcript)"
done
echo "############################################################"

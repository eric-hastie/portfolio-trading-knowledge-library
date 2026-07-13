#!/bin/bash
# run_ocr.sh - activate the OCR venv and run the extractor on a folder.
#
# Usage:
#   ./run_ocr.sh <folder> [more folders...]
#   ./run_ocr.sh channel_context_zones_1
#
# Output lands inside each folder: <folder>_ocr.txt (single text dump) and
# <folder>_ocr.jsonl (structured records for the later stitch script).

set -e

if [ "$#" -lt 1 ]; then
  echo "Usage: ./run_ocr.sh <folder> [more folders...]"
  echo "Example: ./run_ocr.sh channel_context_zones_1"
  exit 1
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HOME/ocr-env/bin/activate"
python3 "$HERE/01_extract_ocr.py" "$@"

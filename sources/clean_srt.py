#!/usr/bin/env python3
"""
Clean up rolling/karaoke-style SRT files where each block shows
the previous line + a new line. Extracts just the new line per block.

Usage: python clean_srt.py file.srt [file2.srt ...]
Output: file.clean.srt alongside each input file.
"""

import re
import sys
from pathlib import Path


def parse_srt(text: str) -> list[dict]:
    blocks = []
    for block in re.split(r'\n{2,}', text.strip()):
        lines = block.strip().splitlines()
        if len(lines) < 2 or '-->' not in lines[1]:
            continue
        try:
            idx = int(lines[0])
        except ValueError:
            continue
        start, end = lines[1].split('-->')
        blocks.append({
            'idx': idx,
            'start': start.strip(),
            'end': end.strip(),
            'text': '\n'.join(lines[2:]),
        })
    return blocks


def clean_blocks(blocks: list[dict]) -> list[dict]:
    result = []
    prev_text = None

    for block in blocks:
        lines = [l.strip() for l in block['text'].splitlines() if l.strip()]
        if not lines:
            continue

        new_text = lines[-1]  # new content is always the last line

        if new_text != prev_text:
            result.append({'start': block['start'], 'end': block['end'], 'text': new_text})
            prev_text = new_text
        elif result:
            result[-1]['end'] = block['end']

    # Each subtitle ends when the next one starts
    for i in range(len(result) - 1):
        result[i]['end'] = result[i + 1]['start']

    return result


def write_srt(blocks: list[dict]) -> str:
    return '\n'.join(
        f"{i}\n{b['start']} --> {b['end']}\n{b['text']}\n"
        for i, b in enumerate(blocks, 1)
    )


def process(path: Path) -> None:
    text = path.read_text(encoding='utf-8', errors='replace')
    blocks = parse_srt(text)
    cleaned = clean_blocks(blocks)
    out = path.with_suffix('.clean.srt')
    out.write_text(write_srt(cleaned), encoding='utf-8')
    print(f"{path.name}: {len(blocks)} blocks -> {len(cleaned)} blocks => {out.name}")


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("Usage: python clean_srt.py file.srt [file2.srt ...]")
        sys.exit(1)
    for arg in sys.argv[1:]:
        process(Path(arg))

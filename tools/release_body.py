"""The release page's text (the workflow's "Release notes" step): docs/release_notes.md as long as GitHub takes it.

GitHub refuses a release body over 125 000 characters ("body is too long"), and the notes grow with every
version — 0.13.83's publish failed so: its files were uploaded but the release kept 0.13.82's title. Kept here:
the part before the versions (how to download and install) and the newest versions whole, as many as fit; the
older ones are left out with a line to the full notes in the repository.

    python3 tools/release_body.py docs/release_notes.md OUT.md --link URL

Standard library only (the publish job runs it without installing anything)."""
from __future__ import annotations

import argparse
import re
import sys

GITHUB_MAX = 125_000              # characters GitHub takes in a release body
LIMIT = 120_000                   # kept under it (the closing line, and room to spare)
VERSION = re.compile(r"^### 버전 ", re.M)


def trim(text: str, link: str, limit: int = LIMIT) -> str:
    """The notes whole when they fit in ``limit`` characters; else the part before the first version and the
    newest versions whole that fit, then a line to the full notes (``link``)."""
    if len(text) <= limit:
        return text
    starts = [m.start() for m in VERSION.finditer(text)]
    if not starts:
        return text[:limit]
    more = f"\n\n---\n\n이전 버전의 변경 내역은 [전체 변경 내역]({link})에 있습니다.\n"
    room = limit - len(more)
    end = starts[0]
    for i, start in enumerate(starts):
        stop = starts[i + 1] if i + 1 < len(starts) else len(text)
        if stop > room:
            break
        end = stop
    if end == starts[0]:                  # (not even the newest version fits: as much of it as fits)
        end = room
    return text[:end].rstrip() + more


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("notes")
    ap.add_argument("out")
    ap.add_argument("--link", required=True, help="the full notes in the repository")
    ap.add_argument("--limit", type=int, default=LIMIT)
    a = ap.parse_args(argv)
    with open(a.notes, encoding="utf-8") as f:
        text = f.read()
    body = trim(text, a.link, a.limit)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"release notes: {len(body)} of {len(text)} characters", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

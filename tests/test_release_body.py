"""tools/release_body.py — the release page's text as long as GitHub takes it (125 000 characters): 0.13.83's
publish was refused with the whole of docs/release_notes.md ("body is too long")."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_body as rb  # noqa: E402

NOTES = ROOT / "docs" / "release_notes.md"
LINK = "https://github.com/kukje1980/Image-capture/blob/fundus-viewer/docs/release_notes.md"


def test_the_notes_go_on_the_release_page_as_long_as_github_takes_them():
    text = NOTES.read_text(encoding="utf-8")
    body = rb.trim(text, LINK)
    assert len(body) <= rb.LIMIT < rb.GITHUB_MAX
    first = re.search(r"^### 버전 ", text, re.M).start()
    assert body.startswith(text[:first])                      # how to download and install: all of it
    newest = re.findall(r"^### 버전 [^\n]+", text, re.M)
    kept = re.findall(r"^### 버전 [^\n]+", body, re.M)
    assert kept and kept == newest[:len(kept)]                # the newest versions, each whole …
    for head in kept:
        i, j = text.index(head), body.index(head)
        nxt = text.find("\n### ", i + 1)
        assert body[j:j + (nxt - i)] == text[i:nxt] if nxt > 0 else True
    if len(text) > rb.LIMIT:                                  # … and a line to the rest
        assert len(kept) < len(newest) and body.rstrip().endswith(f"({LINK})에 있습니다.")


def test_short_notes_stay_whole_and_a_long_version_is_cut_to_fit():
    short = "intro\n\n### 버전 1 — a\n- x\n"
    assert rb.trim(short, LINK) == short
    text = "intro\n\n" + "".join(f"### 버전 0.{k} — v\n" + "가" * 300 + "\n\n" for k in range(9, 0, -1))
    body = rb.trim(text, LINK, limit=1000)
    assert len(body) <= 1000 and body.count("### 버전 ") == 2 and LINK in body
    assert "### 버전 0.9 " in body and "### 버전 0.8 " in body and "### 버전 0.7 " not in body
    huge = "intro\n\n### 버전 1 — a\n" + "나" * 5000
    assert len(rb.trim(huge, LINK, limit=1000)) <= 1000


def test_the_command_line_writes_the_release_text(tmp_path):
    out = tmp_path / "notes.md"
    run = subprocess.run([sys.executable, str(ROOT / "tools" / "release_body.py"), str(NOTES), str(out),
                          "--link", LINK], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert out.read_text(encoding="utf-8") == rb.trim(NOTES.read_text(encoding="utf-8"), LINK)

"""초성 검색: ㅎㄱㄷ finds 홍길동. A query letter that is a bare consonant (ㄱ … ㅎ) matches any syllable that
starts with it; every other letter matches itself. Spaces are ignored, Latin letters without regard to case."""
from __future__ import annotations

CHOSEONG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_FIRST, _LAST = 0xAC00, 0xD7A3


def initial(ch: str) -> str:
    """The first consonant of a Hangul syllable (the letter itself for anything else)."""
    o = ord(ch)
    if _FIRST <= o <= _LAST:
        return CHOSEONG[(o - _FIRST) // 588]
    return ch


def initials(text: str) -> str:
    return "".join(initial(c) for c in text)


def _same(q: str, c: str) -> bool:
    return q == c or (q in CHOSEONG and initial(c) == q)


def matches(name: str, query: str) -> bool:
    """``query`` found in ``name`` — each bare consonant of the query standing for a syllable starting with it."""
    n = (name or "").replace(" ", "").lower()
    q = (query or "").replace(" ", "").lower()
    if not q:
        return True
    for start in range(len(n) - len(q) + 1):
        if all(_same(qc, n[start + i]) for i, qc in enumerate(q)):
            return True
    return False

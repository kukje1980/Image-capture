"""Balloons of a few words only (0.13.61).

Every balloon (tool tip) in the program goes through :class:`BriefTips`, an event filter on the
application: a tip shorter than :data:`LIMIT` letters comes up as it is; a longer one comes up as its
name only — the words before the first "—", ":" or "(" ("깊이 막대 — 끌어서 …" → "깊이 막대") — or not at
all when there is no short name, or the name is already written on the button. So no paragraph ever
covers the photo or the 3D eye, in any window, without rewriting each tip.

What's This (Shift+F1) is off as well: the long texts are in the 사용설명.

Balloons that *are* the information — the photo's details on the info line, the processing applied, the
self-check's findings, a cut-off name — are kept whole: :func:`keep_whole` marks their widget. So are the
rows of a list (a patient's exams, the photos), whose balloon says what the row is; a drop-down's
choices are cut like any other balloon.
"""
from __future__ import annotations

import html
import re

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QApplication, QLabel, QMenu, QToolTip, QWidget

LIMIT = 40          # letters: a tip this long or longer is an explanation, not a name
NAME = 20           # the most letters a name taken from a long tip may have

_TAG = re.compile(r"<[^>]+>")
_BR = re.compile(r"<br\s*/?>|</p>", re.I)
# where the name ends: "이름 — 설명", "이름: 설명", "이름 (설명)", a new line, "이름. 설명"
_END = re.compile(r"\s+[—–-]\s|:\s|\s+\(|\n|\.\s")


def plain(tip: str) -> str:
    """The tip as plain text (a rich-text tip's tags taken away, its line breaks kept)."""
    t = tip or ""
    if "<" in t:
        t = html.unescape(_TAG.sub("", _BR.sub("\n", t)))
    return "\n".join(line.strip() for line in t.strip().splitlines() if line.strip())


def brief(tip: str, name: str = "") -> str:
    """What the balloon says: ``tip`` when it is short, else its name (``""``: no balloon)."""
    t = plain(tip)
    if len(t) < LIMIT:
        return t
    head = _END.split(t, 1)[0].strip(" ·,—")
    if not head or len(head) > NAME:
        return ""
    if name and plain(name).replace("&", "").strip(" ▶▾…") == head:
        return ""                          # the button already says it
    return head


WHOLE = "briefTipsWhole"


def keep_whole(w: QWidget) -> QWidget:
    """``w``'s balloon is information, not an explanation: it comes up whole."""
    w.setProperty(WHOLE, True)
    return w


def _name_of(w: QWidget) -> str:
    if isinstance(w, (QAbstractButton, QLabel)):
        return w.text()
    return w.accessibleName()


class BriefTips(QObject):
    """The application's event filter: long balloons cut to a name, What's This swallowed."""

    def eventFilter(self, obj, e) -> bool:     # noqa: N802 (Qt)
        t = e.type()
        if t == QEvent.Type.WhatsThis or t == QEvent.Type.QueryWhatsThis:
            return True
        if t != QEvent.Type.ToolTip or not isinstance(obj, QWidget):
            return False
        tip, name = "", ""
        if isinstance(obj, QMenu):
            a = obj.actionAt(e.pos())
            if a is None:
                return False
            tip, name = a.toolTip(), a.text()
        elif isinstance(obj.parentWidget(), QAbstractItemView) and obj is obj.parentWidget().viewport():
            if type(obj.parentWidget()).__name__ != "QComboBoxListView":
                return False               # a list's rows: what the row is, kept whole
            idx = obj.parentWidget().indexAt(e.pos())
            if idx.isValid():
                tip = idx.data(Qt.ItemDataRole.ToolTipRole) or ""
                name = idx.data(Qt.ItemDataRole.DisplayRole) or ""
            if not tip:
                return False               # (the view's own tip, if any: its own event)
        elif obj.property(WHOLE):
            return False
        else:
            tip, name = obj.toolTip(), _name_of(obj)
        if not tip:
            return False                   # Qt passes it on to the parent
        short = brief(str(tip), str(name))
        if short == plain(str(tip)) and "<" not in str(tip):
            return False                   # short already: Qt shows it as it is
        if short:
            QToolTip.showText(e.globalPos(), short, obj)
        else:
            QToolTip.hideText()
        return True


_filter: BriefTips | None = None


def install(app: QApplication | None = None) -> None:
    """Put the filter on the application once (the main window does it; tests open several windows)."""
    global _filter
    app = app or QApplication.instance()
    if app is None or (_filter is not None and _filter.parent() is app):
        return
    _filter = BriefTips(app)
    app.installEventFilter(_filter)

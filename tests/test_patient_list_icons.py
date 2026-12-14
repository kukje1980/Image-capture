"""0.13.63: the 환자 목록 window's buttons are pictures with their names, and it writes no explanations of its own."""
import pytest


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def pl(app, tmp_path):
    from fundusview.db import Database
    from fundusview.ui.patient_list import PatientListWindow

    w = PatientListWindow(Database(tmp_path / "fundus.db"))
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


def test_no_hints_in_the_window(pl):
    """No words in the search boxes ("환자 ID (일부만 적어도 됨)" …), no line of instructions under the table,
    no balloon on the table, its headings, the segments or the recent patients."""
    from PySide6.QtWidgets import QLabel, QPushButton

    for edit in (pl.f_id, pl.f_name, pl.f_birth):
        assert edit.placeholderText() == ""
    words = " ".join(lb.text() for lb in pl.findChildren(QLabel))
    for hint in ("일부만", "초성", "예:", "한 번 누르기", "두 번 누르기", "Esc: 닫기"):
        assert hint not in words, hint
    assert not pl.exams.toolTip() and not pl.table.horizontalHeader().toolTip()
    assert not pl.exams.whatsThis()                  # (no What's This either since 0.13.61: the 사용설명 has it)
    for b in [*pl.period_buttons.values(), *pl.sort_buttons.values()]:
        assert not b.toolTip(), b.text()
    # 0.13.75: no [지우기], no 최근 본 환자, no head count, no 검사 목록 · N회 · 사진 N장 line
    for gone in ("btn_clear", "set_recent", "recent_buttons", "lbl_count", "lbl_exams", "btn_3d"):
        assert not hasattr(pl, gone), gone
    # what is left when there is nothing to show: one short line
    assert pl.lbl_exam_empty.text() == "환자를 선택하세요"
    assert all("\n" not in b.toolTip() for b in pl.findChildren(QPushButton))


def test_buttons_are_pictures_with_their_names(pl):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QToolButton

    from fundusview.ui.patient_list import ACTION_ICON_PX, HEAD_ICON_PX

    want = {"btn_input": ("환자 입력", "환자 입력 (Ctrl+N)"), "btn_worklist": ("워크리스트", "워크리스트 (Ctrl+L)"),
            "btn_edit": ("정보 수정", "정보 수정"), "btn_merge": ("환자 합치기", "환자 합치기"),
            "btn_delete": ("환자 삭제", "환자 삭제"), "btn_import": ("사진 가져오기", "사진 가져오기"),
            "btn_all": ("전체 보기", "전체 보기"),
            "btn_open": ("사진 보기", "사진 보기"), "btn_close": ("닫기", "닫기 (Esc)")}
    for attr, (text, tip) in want.items():
        b = getattr(pl, attr)
        assert isinstance(b, QToolButton), attr
        assert b.text() == text and b.toolTip() == tip, (attr, b.text(), b.toolTip())
        assert b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon and not b.icon().isNull(), attr
        assert not b.whatsThis(), attr                       # (what it does: the 사용설명)
        top = attr in ("btn_input", "btn_worklist")
        assert b.objectName() == ("listHead" if top else "listAction"), attr
        assert b.iconSize().width() == (HEAD_ICON_PX if top else ACTION_ICON_PX) <= 22, attr   # (0.13.75: smaller)
    assert pl.btn_open.property("primary") is True                 # 사진 보기 stays the accented one


def test_the_new_pictures_are_drawn(app):
    """환자 합치기 · 환자 삭제 · 정보 수정 · 워크리스트 · 닫기 have glyphs of their own (not two letters)."""
    from fundusview.ui import icons

    def ink(name):
        img = icons.icon(name, style="accent").pixmap(64, 64).toImage()
        return {(x, y) for x in range(64) for y in range(64) if img.pixelColor(x, y).alpha() > 128}

    fallback = ink("zz")                                       # an unknown name: its first letters
    for name in ("patient_edit", "patient_merge", "patient_delete", "worklist", "close"):
        drawn = ink(name)
        assert len(drawn) > 150 and drawn != fallback, name
        assert icons.group_of(name) in icons.GROUPS and name in icons.TILE_OF, name
    assert ink("patient_edit") != ink("patient_delete") != ink("patient_add")
    # the colour that says what it is: the minus of 환자 삭제 red, the arrow of 환자 합치기 blue
    img = icons.icon("patient_delete", style="accent").pixmap(64, 64).toImage()
    c = img.pixelColor(int(52 * 0.92 + 32 * 0.08), int(21 * 0.92 + 32 * 0.08))
    assert c.red() > 200 and c.green() < 140, c.name()
    img = icons.icon("patient_merge", style="accent").pixmap(64, 64).toImage()
    c = img.pixelColor(32, int(52 * 0.92 + 32 * 0.08))
    assert c.blue() > 200 and c.red() < 140, c.name()


def test_ctrl_n_and_ctrl_l_work_in_the_window(pl):
    """The balloons say (Ctrl+N) · (Ctrl+L): the keys work with this window in front, not only in the main one."""
    from PySide6.QtGui import QKeySequence, QShortcut

    keys = {sc.key().toString(QKeySequence.SequenceFormat.PortableText): sc for sc in pl.findChildren(QShortcut)}
    got = []
    pl.inputRequested.connect(lambda: got.append("input"))
    pl.worklistRequested.connect(lambda: got.append("worklist"))
    keys["Ctrl+N"].activated.emit()
    keys["Ctrl+L"].activated.emit()
    pl.btn_input.click()
    pl.btn_worklist.click()
    assert got == ["input", "worklist", "input", "worklist"]

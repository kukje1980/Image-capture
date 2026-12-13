# PyInstaller spec — Windows 10/11 build of the fundus viewer.
#
#   pip install -r requirements.txt pyinstaller
#   pyinstaller fundus_viewer.spec --noconfirm
#
# Windows: dist/FundusViewer/FundusViewer.exe (one-folder build: starts fast,
# and the bundled opengl32sw.dll from PySide6 enables the software-OpenGL
# fallback on PCs without a capable GPU driver).
# (The Mac build — build_mac.sh, macos_bundle.py — went in 0.13.35; 0.13.13 was the last one.)
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

sys.path.insert(0, str(Path(SPECPATH)))
from fundusview import __version__  # noqa: E402
from fundusview.ui.icon import write_ico  # noqa: E402

build_dir = Path(SPECPATH) / "build"
build_dir.mkdir(exist_ok=True)
icon = build_dir / "FundusViewer.ico"
write_ico(icon)

# the version in FundusViewer.exe's own properties (0.13.45): 오른쪽 클릭 → 속성 → 자세히 → 파일 버전 · 제품 버전
_nums = (tuple(int(n) for n in __version__.split(".")) + (0, 0, 0, 0))[:4]
version_file = build_dir / "version_info.txt"
version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={_nums}, prodvers={_nums}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041204B0', [
      StringStruct('CompanyName', 'FundusViewer'),
      StringStruct('FileDescription', 'Fundus Viewer {__version__}'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'FundusViewer'),
      StringStruct('OriginalFilename', 'FundusViewer.exe'),
      StringStruct('ProductName', 'FundusViewer'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [0x0412, 1200])])
  ]
)
""", encoding="utf-8")

hidden = (
    collect_submodules("OpenGL.platform")
    + collect_submodules("OpenGL.arrays")
    + collect_submodules("pydicom.pixels")
    + collect_submodules("fundusview.webtools")   # the web page's tools: imported by area name (webtools.load)
    + ["pylibjpeg", "libjpeg", "watchdog.observers.polling"]
    + ["watchdog.observers.read_directory_changes"]
)

a = Analysis(
    ["run_viewer.py"],
    pathex=[SPECPATH],
    datas=[("fundusview/ui/style.qss", "fundusview/ui"),
           ("fundusview/sample_photos", "fundusview/sample_photos"),    # 질환 샘플: the program's own sample photos
           ("fundusview/rd_model", "fundusview/rd_model"),              # 망막박리 자동으로 찾기: the learned model (rdnet.py)
           ("fundusview/web", "fundusview/web")],                       # the screen a web browser gets (share.py)
    hiddenimports=hidden,
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="FundusViewer",
    console=False,
    icon=str(icon),
    version=str(version_file),
    argv_emulation=False,
    target_arch=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FundusViewer")

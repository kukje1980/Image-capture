"""A sharing server on demo photos, to look at the web page (and its tools) in a browser.

    python tools/web_demo.py [HOME] [PORT]       # default: a folder in the temp folder, port 8765

Opens http://127.0.0.1:PORT/ — password ``test``. The library is the program's demo drop folder
(``fundusview/demo.py``: several patients, two earlier exams of one, a 5-field 45° series of one eye) in
``HOME/lib``, made the first time; settings stay in ``HOME`` (FUNDUSVIEW_HOME), never in the real ones.
Hooks as the program's window has them: 설정 changed on the page are saved, 감시 폴더 지금 검사 scans.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def main(argv: list[str]) -> None:
    home = Path(argv[1] if len(argv) > 1 else Path(tempfile.gettempdir()) / "fundusview-web-demo").resolve()
    port = int(argv[2]) if len(argv) > 2 else 8765
    home.mkdir(parents=True, exist_ok=True)
    os.environ["FUNDUSVIEW_HOME"] = str(home)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    from fundusview import share
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.demo import write_demo_folder
    from fundusview.importer import Importer

    settings = Settings(library_dir=str(home / "lib"), inbox_dir=str(home / "inbox"), stable_seconds=0.0,
                        share_key="test")
    db = Database(settings.library / "fundus.db")
    importer = Importer(db, settings)
    if not db.list_patients():
        drop = home / "drop"
        write_demo_folder(drop, small=True, history=True, montage=True)
        for f in sorted(p for p in drop.rglob("*") if p.is_file()):
            importer.import_file(f, wait=False)
    server = share.ShareServer(db, settings, importer, port=port)
    server.hooks.update(settings=lambda old: settings.save(),
                        scan=lambda: print("감시 폴더 지금 검사 (demo: nothing watched)", flush=True))
    print(f"http://127.0.0.1:{server.port}/  (password: test)  — {len(db.list_patients())} patients, home {home}",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv)

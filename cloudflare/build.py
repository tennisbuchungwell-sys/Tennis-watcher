#!/usr/bin/env python3
"""Erzeugt cloudflare/worker.js aus worker.src.js und dashboard/index.html."""
import json
from pathlib import Path

here = Path(__file__).resolve().parent
page = (here.parent / "dashboard" / "index.html").read_text(encoding="utf-8")
src = (here / "worker.src.js").read_text(encoding="utf-8")
src = src.replace("// Quelle für worker.js. Nach Änderungen hier oder an dashboard/index.html: python3 cloudflare/build.py",
                  "// Erzeugt von cloudflare/build.py. Änderungen in worker.src.js oder dashboard/index.html machen.")
(here / "worker.js").write_text(src.replace("__PAGE__", json.dumps(page, ensure_ascii=False)), encoding="utf-8")
print("cloudflare/worker.js geschrieben")

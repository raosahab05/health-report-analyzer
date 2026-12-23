"""
patch_navbar.py
Replaces the old navbar in your pages with the shared one (templates/_navbar.html),
so the HealthCare logo links to the home page and every page has the same menu.

Run it from the project folder (next to app.py):

    python patch_navbar.py

Pages that are changed are first copied to templates/_backup_navbar/.
"""
import re
import shutil
import sys
from pathlib import Path

TEMPLATES = Path("templates")
BACKUP = TEMPLATES / "_backup_navbar"

# page -> which menu item should be highlighted ("" = none)
PAGES = {
    "index.html": "home",
    "analysis.html": "analysis",
    "diet.html": "diet",
    "precautions.html": "precautions",
    "trends.html": "trends",
    "upload.html": "upload",
    "processing.html": "",
}

NAVBAR_BLOCK = re.compile(
    r'<(header|nav)\b[^>]*\bclass="[^"]*\bnavbar\b[^"]*"[^>]*>.*?</\1>',
    re.S,
)

if not TEMPLATES.is_dir():
    sys.exit("templates folder not found. Run this script from the folder that contains app.py.")

if not (TEMPLATES / "_navbar.html").exists():
    sys.exit("templates/_navbar.html is missing. Copy the new _navbar.html there first.")

changed, skipped, manual = [], [], []

for name, active in PAGES.items():
    path = TEMPLATES / name

    if not path.exists():
        skipped.append(f"{name}: file not found")
        continue

    text = path.read_text(encoding="utf-8-sig")

    if "_navbar.html" in text:
        skipped.append(f"{name}: already uses the shared navbar")
        continue

    match = NAVBAR_BLOCK.search(text)

    if not match:
        manual.append(name)
        continue

    include = "{% with active='" + active + "' %}{% include \"_navbar.html\" %}{% endwith %}"

    BACKUP.mkdir(exist_ok=True)
    shutil.copy(path, BACKUP / name)
    path.write_text(text[:match.start()] + include + text[match.end():], encoding="utf-8")
    changed.append(name)

print("Navbar updated in:")
for name in changed:
    print("  OK     ", name)
if not changed:
    print("  (nothing)")

if skipped:
    print("\nSkipped:")
    for line in skipped:
        print("  -", line)

if manual:
    print("\nCould not find the navbar block in these pages, replace it by hand with the line below:")
    for name in manual:
        print("  -", name)
    print('\n  {% with active=\'home\' %}{% include "_navbar.html" %}{% endwith %}')
    print("  (use the matching name instead of 'home': analysis, diet, precautions, trends, upload)")

print("\nDone. Refresh the browser with Ctrl + Shift + R.")

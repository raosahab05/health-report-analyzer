"""
patch_app.py
Applies every fix to your app.py in one go. A backup is saved as app.py.bak first.

Run it from the project folder (next to app.py):

    python patch_app.py

Each step prints OK or FAILED. If a step fails the rest still run, and the
summary at the end tells you which one to do by hand.
"""
import ast
import re
import shutil
import sys
from pathlib import Path

APP = Path("app.py")
BACKUP = Path("app.py.bak")
MARKER = "# --- patched by patch_app.py ---"

if not APP.exists():
    sys.exit("app.py not found. Run this script from the folder that contains app.py.")

source = APP.read_text(encoding="utf-8-sig")  # utf-8-sig also removes a hidden BOM at the start of the file

if MARKER in source:
    sys.exit("app.py is already patched. Nothing to do.")

if not BACKUP.exists():
    shutil.copy(APP, BACKUP)
    print(f"Backup saved as {BACKUP}\n")

results = []


def patch(label, pattern, replacement, flags=0):
    global source
    new_source, count = re.subn(pattern, lambda match: replacement, source, count=1, flags=flags)
    results.append((label, count == 1))
    if count == 1:
        source = new_source


def patch_with(label, pattern, builder, flags=0):
    global source
    new_source, count = re.subn(pattern, builder, source, count=1, flags=flags)
    results.append((label, count == 1))
    if count == 1:
        source = new_source


# ------------------------------------------------------------
# 1. imports
# ------------------------------------------------------------
patch(
    "Add imports for the fixes and the accounts module",
    r"^import hashlib[ \t]*$",
    '''import hashlib

''' + MARKER + '''
from extraction_fixes import (
    USE_FALLBACK_RANGES,
    add_parameter as _fixed_add_parameter,
    _add_line_parameter as _fixed_add_line_parameter,
    _extract_simple_label_rows as _fixed_extract_simple_label_rows,
)
from accounts import (
    current_user,
    get_secret_key,
    init_accounts,
    list_user_reports,
    load_user_report,
    login_required,
    save_user_report,
)''',
    re.M,
)

# ------------------------------------------------------------
# 2. secret key
# ------------------------------------------------------------
patch(
    "Use a random secret key instead of the default one",
    r"^app\.secret_key = os\.environ\.get\([^\n]*\)[ \t]*$",
    "app.secret_key = get_secret_key()",
    re.M,
)

# ------------------------------------------------------------
# 3. start the accounts system
# ------------------------------------------------------------
patch(
    "Start the accounts system (users, login, saved reports)",
    r'^app\.config\["UPLOAD_FOLDER"\] = UPLOAD_FOLDER[ \t]*$',
    '''app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

init_accounts(app)  # users, login/logout and per-user saved reports (SQLite)''',
    re.M,
)

# ------------------------------------------------------------
# 4. get_analysis_data now reads the logged-in user's saved report
# ------------------------------------------------------------
NEW_GET_ANALYSIS = '''def get_analysis_data(analysis_id):
    """Load one saved report of the logged-in user (None if it is not theirs)."""
    if not analysis_id:
        return None

    entry = load_user_report(analysis_id)

    if not entry:
        return None

    params = entry.get("parameters", {})
    patient_info = dict(entry.get("patient_info") or {})
    user = current_user() or {}

    # Fill gaps from the profile when the report does not mention age or gender
    if patient_info.get("age", "Not Available") == "Not Available" and user.get("age"):
        patient_info["age"] = f"{user['age']} Years"

    if patient_info.get("gender", "Not Available") == "Not Available" and user.get("gender"):
        patient_info["gender"] = user["gender"]

    return {
        "report_name": entry.get("report_name", "Uploaded Report"),
        "analysis_date": entry.get("analysis_date", "Not Available"),
        "report_type": entry.get("report_type", "Laboratory Report"),
        "test_name": entry.get("test_name", "Not Available"),
        "test_result": entry.get("test_result", "Not Applicable"),
        "patient_info": patient_info,
        "report_date": entry.get("report_date", "Not Available"),
        "parameters": params,
        "parameter_analysis": params,
        "qualitative_results": entry.get("qualitative_results", []),
        "findings": create_findings(params),
        "result_summary": create_result_summary(
            entry.get("report_type", "Laboratory Report"),
            entry.get("test_name", "Not Available"),
            entry.get("test_result", "Not Applicable"),
            params,
            entry.get("qualitative_results", [])
        )
    }


'''
patch(
    "Replace get_analysis_data (reads from the user's saved reports)",
    r"def get_analysis_data\(analysis_id\):.*?(?=\n# =+\n# REPORT HISTORY DATE HELPERS)",
    NEW_GET_ANALYSIS,
    re.S,
)

# ------------------------------------------------------------
# 5. rebind the fixed extraction functions (after all originals are defined)
# ------------------------------------------------------------
BIND_BLOCK = '''# ============================================================
# FIXED EXTRACTION FUNCTIONS (see extraction_fixes.py)
# These replace the older versions defined above.
# ============================================================

add_parameter = _fixed_add_parameter
_add_line_parameter = _fixed_add_line_parameter
_extract_simple_label_rows = _fixed_extract_simple_label_rows


'''
patch_with(
    "Switch to the fixed extraction functions",
    r'^@app\.route\("/"\)\ndef home\(\):',
    lambda match: BIND_BLOCK + match.group(0),
    re.M,
)

# ------------------------------------------------------------
# 6. no report text in the terminal (privacy)
# ------------------------------------------------------------
patch(
    "Stop printing the full report text to the terminal",
    r'\n[ \t]*print\([^\n]*EXTRACTED REPORT TEXT[^\n]*\)\n[ \t]*print\(text\)\n[ \t]*print\([^\n]*END OF REPORT TEXT[^\n]*\)',
    '\n    if os.environ.get("DEBUG_OCR") == "1":\n        print(text)',
)

patch(
    "Print raw OCR text only when DEBUG_OCR=1",
    r'print\("--- RAW OCR TEXT DEBUG ---\\n", extracted_text\[:1000\]\)',
    r'''if os.environ.get("DEBUG_OCR") == "1":
                print("--- RAW OCR TEXT DEBUG ---\n", extracted_text[:1000])''',
)

# ------------------------------------------------------------
# 7. kidney rows: judge only by the range printed in the report
# ------------------------------------------------------------
patch_with(
    "Kidney values: use only the reference range found in the report",
    r'add_parameter\(\s*parameters,\s*name,\s*value,\s*("mEq/L" if name in \{"Sodium", "Potassium", "Chloride"\} else "mg/dL"),\s*reference_range,\s*minimum,\s*maximum,\s*display_value=display_value\s*\)',
    lambda match: (
        'has_report_range = bool(range_match) or USE_FALLBACK_RANGES\n'
        '            add_parameter(\n'
        '                parameters,\n'
        '                name,\n'
        '                value,\n'
        f'                {match.group(1)},\n'
        '                reference_range if has_report_range else "Not provided in report",\n'
        '                minimum if has_report_range else None,\n'
        '                maximum if has_report_range else None,\n'
        '                display_value=display_value\n'
        '            )'
    ),
)

# ------------------------------------------------------------
# 8. save each report to the logged-in user's account
# ------------------------------------------------------------
NEW_SAVE_BLOCK = '''        # SAVE THE REPORT FOR THE LOGGED-IN USER
        # (uploading the same file again updates the old entry with the new analysis)
        extracted_date = patient_info.get("report_date", "Not Available")

        history_entry = {
            "report_id": analysis_id,
            "file_hash": file_hash,
            "report_name": filename,
            "report_type": report_type,
            "test_name": test_name,
            "test_result": test_result,
            "patient_info": patient_info,
            "report_date": extracted_date,
            "report_date_display": format_report_date(extracted_date),
            "analysis_date": analysis_store[analysis_id]["analysis_date"],
            "parameters": parameter_analysis,
            "qualitative_results": qualitative_results
        }

        session["analysis_id"] = save_user_report(history_entry)
'''
patch(
    "Save reports per user instead of one shared JSON file",
    r'        # REPORT HISTORY \(WITH DUPLICATE PREVENTION\).*?(?=\n    return redirect\(url_for\("processing_page"\)\))',
    NEW_SAVE_BLOCK,
    re.S,
)

# ------------------------------------------------------------
# 9. require login on the pages that show personal data
# ------------------------------------------------------------
patch_with(
    "Require login on upload, processing, analysis, diet, precautions and trends",
    r'^(@app\.route\("(?:/upload|/processing|/processing-page|/analysis|/diet|/precautions|/trends)"[^\n]*\)[ \t]*\n)(def )',
    lambda match: match.group(1) + "@login_required\n" + match.group(2),
    re.M,
)
# the pattern above replaces one route at a time; repeat until all seven are done
for _ in range(6):
    new_source, count = re.subn(
        r'^(@app\.route\("(?:/upload|/processing|/processing-page|/analysis|/diet|/precautions|/trends)"[^\n]*\)[ \t]*\n)(def )',
        lambda match: match.group(1) + "@login_required\n" + match.group(2),
        source,
        count=1,
        flags=re.M,
    )
    if count == 0:
        break
    source = new_source

# ------------------------------------------------------------
# 10. trends page shows only the logged-in user's reports
# ------------------------------------------------------------
patch(
    "Trends page: only the logged-in user's reports",
    r"def trends\(\):\n    trend_parameters = \[\]",
    "def trends():\n    report_history = list_user_reports()  # only this user's reports\n    trend_parameters = []",
)

# ------------------------------------------------------------
# 11. safer server start (no debugger open to the network)
# ------------------------------------------------------------
patch(
    "Run on 127.0.0.1 and make debug mode optional",
    r'^if __name__ == "__main__":.*\Z',
    '''if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("FLASK_DEBUG", "1") == "1"
    )
''',
    re.M | re.S,
)

# ------------------------------------------------------------
# write the result
# ------------------------------------------------------------
print("Results")
print("-------")
for label, ok in results:
    print(("OK      " if ok else "FAILED  ") + label)

failed = [label for label, ok in results if not ok]
decorated = source.count("@login_required\ndef ")
print(f"OK      @login_required added on {decorated} of 7 routes" if decorated == 7
      else f"FAILED  @login_required added on only {decorated} of 7 routes")
if decorated != 7:
    failed.append("login_required decorators")

try:
    ast.parse(source)
except SyntaxError as error:
    print(f"\nThe patched file has a syntax error (line {error.lineno}): {error.msg}")
    print("app.py was NOT changed. Your original is untouched.")
    sys.exit(1)

APP.write_text(source, encoding="utf-8")

if failed:
    print(f"\n{len(failed)} step(s) did not apply. app.py was still updated with the rest.")
    print("Send me the FAILED lines above and I will give you the exact manual edit.")
else:
    print("\nAll steps applied. Run:  python app.py   then open /register to create your account.")
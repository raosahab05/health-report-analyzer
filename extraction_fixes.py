"""
extraction_fixes.py
Fixed versions of three functions from app.py:

  add_parameter                 status was never calculated (broken indentation)
  _extract_simple_label_rows    uses the reference range printed in the report
  _add_line_parameter           same, for the extra markers

A value is judged ONLY against the reference range found in the report itself.
If the report prints no range, the status stays "Not Available".
Set USE_FALLBACK_RANGES = True to fall back to the typical ranges below instead.
"""
import re

USE_FALLBACK_RANGES = False
NO_RANGE_TEXT = "Not provided in report"

_NUM = r"\d+(?:\.\d+)?"
RANGE_RE = re.compile(rf"(?<![\d.])({_NUM})\s*(?:-|to)\s*({_NUM})(?![\d.])", re.I)
UPPER_RE = re.compile(rf"(?:<=?|upto|up to|less than|not more than)\s*({_NUM})", re.I)
LOWER_RE = re.compile(rf"(?:>=?|more than|greater than)\s*({_NUM})", re.I)
FLAG_RE = re.compile(r"(?<![/A-Za-z])(H|L)(?![A-Za-z/])")  # case sensitive on purpose


def _number(value):
    match = re.search(r"\d+(?:\.\d+)?", str(value).replace(",", ""))
    return float(match.group()) if match else None


def _status(value, low, high):
    if low is not None and value < low:
        return "Low"
    if high is not None and value > high:
        return "High"
    return "Normal"


def add_parameter(
    result,
    name,
    value,
    unit,
    reference_range,
    minimum=None,
    maximum=None,
    status=None,
    display_value=None
):
    numeric_value = _number(value)

    if numeric_value is None:
        return

    if status is None:
        if minimum is None and maximum is None:
            status = "Not Available"
        else:
            status = _status(numeric_value, minimum, maximum)

    result[name] = {
        "value": display_value if display_value is not None else numeric_value,
        "numeric_value": numeric_value,
        "unit": unit,
        "reference_range": reference_range,
        "status": status
    }


def parse_reference(text):
    """Return (low, high, label) from reference text such as '13 - 17', '< 200' or '> 90'."""
    match = RANGE_RE.search(text)
    if match:
        a, b = float(match.group(1)), float(match.group(2))
        if a < b:
            return a, b, f"{a:g} - {b:g}"

    match = UPPER_RE.search(text)
    if match:
        high = float(match.group(1))
        return None, high, f"< {high:g}"

    match = LOWER_RE.search(text)
    if match:
        low = float(match.group(1))
        return low, None, f"> {low:g}"

    return None


def _reference_from_next_line(line):
    """Some reports print the range on the line below the value, e.g. '(13.0 - 17.0)'."""
    text = line.strip()

    if re.search(r"[A-Za-z]{4,}", re.sub(r"(?i)reference|range|normal|ref", "", text)):
        return None

    if not re.match(r"[\(\[]?\s*(?:ref\w*\.?:?\s*)?(?:[<>]=?\s*)?\d", text, re.I):
        return None

    return parse_reference(text)


def _resolve_range(tail, next_line, fallback):
    """Pick the range from the report; use the typical one only if allowed."""
    ref = parse_reference(tail)

    if ref is None and next_line is not None:
        ref = _reference_from_next_line(next_line)

    if ref is not None:
        return ref

    if USE_FALLBACK_RANGES and fallback and (fallback[1] is not None or fallback[2] is not None):
        return fallback[1], fallback[2], fallback[0]

    return None, None, NO_RANGE_TEXT


# name, label pattern, unit, typical range text, typical low, typical high
# (the typical values are only used when USE_FALLBACK_RANGES is True)
SIMPLE_SPECS = [
    # CBC
    ("Hemoglobin", r"(?<!glycated )(?<!glycosylated )\b(?:haemoglobin|hemoglobin)\b(?:\s*\([^)]*\))?\s*[:.-]?\s*", "g/dL", "13 - 17", 13, 17),
    ("RBC Count", r"(?:total\s+rbc\s+count|rbc\s+count)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "Million/cmm", "4.5 - 5.5", 4.5, 5.5),
    ("WBC Count", r"(?:total\s+wbc\s+count|total\s+leu[ck]ocyte\s+count|\btlc\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "/cumm", "4000 - 10000", 4000, 10000),
    ("Platelet Count", r"platelet\s+count(?:\s*\([^)]*\))?\s*[:.-]?\s*", "/cumm", "150000 - 450000", 150000, 450000),
    ("Hematocrit", r"(?:packed\s+cell\s+volume|\bp\.?c\.?v\b|\bhematocrit|\bhct\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "40 - 50", 40, 50),
    ("MCV", r"(?:mean\s+(?:corpuscular|cell)\s+volume|\bm\.?c\.?v\b\.?)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "fL", "80 - 96", 80, 96),
    ("MCH", r"(?:mean\s+corpuscular\s+hemoglobin|\bm\.?c\.?h\b\.?)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "pg", "27 - 33", 27, 33),
    ("MCHC", r"(?:mean\s+corpuscular\s+hemoglobin\s+concentration|\bm\.?c\.?h\.?c\b\.?)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "g/dL", "32 - 36", 32, 36),
    ("RDW CV", r"\br\.?d\.?w\b\.?\s*(?:-\s*cv)?(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "11.5 - 15", 11.5, 15),
    ("Neutrophils", r"(?:polymorphs|neutrophils)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "40 - 80", 40, 80),
    ("Lymphocytes", r"lymphocytes(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "20 - 45", 20, 45),
    ("Eosinophils", r"eosinophils(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "1 - 6", 1, 6),
    ("Monocytes", r"monocytes(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "2 - 10", 2, 10),
    ("Basophils", r"basophils(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "0 - 2", 0, 2),

    # Common chemistry
    ("Creatinine", r"(?:serum\s+)?creatinine(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "0.66 - 1.25", 0.66, 1.25),
    ("Urea", r"(?:serum\s+)?\burea(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "19.3 - 43", 19.3, 43),
    ("Fasting Blood Sugar", r"(?:fasting\s+blood\s+sugar|fasting\s+glucose|\bfbs\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "74 - 106", 74, 106),
    ("SGPT", r"(?:\bs\.?g\.?p\.?t\.?|\balt\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "U/L", "0 - 50", 0, 50),
    ("SGOT", r"(?:\bs\.?g\.?o\.?t\.?|\bast\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "U/L", "17 - 59", 17, 59),
    ("Total Protein", r"total\s+protein(?:\s*\([^)]*\))?\s*[:.-]?\s*", "g/dL", "5.70 - 8.20", 5.70, 8.20),
    ("Albumin", r"(?<!micro)\balbumin(?:\s*\([^)]*\))?\s*[:.-]?\s*", "g/dL", "3.20 - 4.80", 3.20, 4.80),
    ("Globulin", r"\bglobulin(?:\s*\([^)]*\))?\s*[:.-]?\s*", "g/dL", "Not Available", None, None),
    ("Total Bilirubin", r"total\s+bilirubin(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "0.2 - 1.3", 0.2, 1.3),
    ("Calcium", r"\bcalcium(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "8.4 - 10.2", 8.4, 10.2),
    ("Iron", r"(?<!total\s)\biron(?:\s*\([^)]*\))?\s*[:.-]?\s*", "µg/dL", "49 - 181", 49, 181),
    ("Homocysteine", r"homocysteine(?:\s*\([^)]*\))?\s*[:.-]?\s*", "µmol/L", "6 - 14.8", 6, 14.8),
    ("TSH", r"(?:thyroid\s+stimulating\s+hormone|\btsh\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "µIU/mL", "0.35 - 4.94", 0.35, 4.94),
    ("T3", r"(?:triiodothyronine|\bt3\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "ng/mL", "0.58 - 1.59", 0.58, 1.59),
    ("T4", r"(?:thyroxine|\bt4\b)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "µg/dL", "4.87 - 11.72", 4.87, 11.72),
    ("Vitamin D", r"(?:25\s*\(?oh\)?\s*vitamin\s*d|vitamin\s*d)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "ng/mL", "30 - 100", 30, 100),
    ("Vitamin B12", r"(?:vitamin\s*b12|cyanocobalamin)(?:\s*\([^)]*\))?\s*[:.-]?\s*", "pg/mL", "211 - 911", 211, 911),
    ("HbA1c", r"(?:hba1c|haemoglobin\s+a1c|hemoglobin\s+a1c)\)?(?:\s*\([^)]*\))?\s*[:.-]?\s*", "%", "4.0 - 5.6", 4.0, 5.6),
    ("CRP", r"(?:\bc\.?r\.?p\b\.?|c-reactive\s+protein)\s*(?:test)?(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/L", "0 - 5", 0, 5),

    # Lipid profile
    ("Total Cholesterol", r"total\s+cholesterol(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "0 - 200", 0, 200),
    ("Triglycerides", r"triglycerides?(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "0 - 150", 0, 150),
    ("HDL Cholesterol", r"hdl\s+cholesterol(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "40 - 60", 40, 60),
    ("LDL Cholesterol", r"ldl\s+cholesterol(?:\s*\([^)]*\))?\s*[:.-]?\s*", "mg/dL", "0 - 100", 0, 100),
]


def _extract_simple_label_rows(parameters, lines):
    for name, label_pattern, unit, typical_ref, typical_low, typical_high in SIMPLE_SPECS:
        if name in parameters:
            continue

        pattern = re.compile(
            label_pattern + r"(?P<value><\s*\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?)",
            re.I
        )

        for index, line in enumerate(lines):
            match = pattern.search(line)

            if not match:
                continue

            raw = match.group("value").replace(",", "").replace(" ", "")

            try:
                value = float(raw.lstrip("<"))
            except ValueError:
                continue

            tail = line[match.end():]

            if tail.lstrip().startswith("-"):
                continue

            next_line = lines[index + 1] if index + 1 < len(lines) else None
            low, high, label = _resolve_range(
                tail, next_line, (typical_ref, typical_low, typical_high)
            )

            if name == "Platelet Count" and value < 1000 and (low or 0) >= 100000:
                value *= 100000  # report prints lakhs, e.g. 2.5

            flag = FLAG_RE.search(tail)
            status = {"H": "High", "L": "Low"}.get(flag.group(1)) if flag else None

            add_parameter(parameters, name, value, unit, label, low, high, status=status)
            break


def _add_line_parameter(
    parameters,
    lines,
    name,
    label_pattern,
    unit,
    reference_range,
    minimum=None,
    maximum=None
):
    if name in parameters:
        return False

    try:
        label_re = re.compile(label_pattern, re.IGNORECASE)
    except re.error:
        return False

    for index, line in enumerate(lines):
        label_match = label_re.search(line)

        if not label_match:
            continue

        tail = line[label_match.end():]
        chosen = None

        for num_match in re.finditer(r"(?<!\d)(\d+(?:\.\d+)?)(?!\d)", tail):
            after = tail[num_match.end():].lstrip()
            before = tail[:num_match.start()].rstrip()

            if after.startswith("-") or before.endswith("-"):
                continue

            if maximum is not None and float(num_match.group(1)) > maximum * 20:
                continue

            chosen = num_match
            break

        if chosen is None:
            continue

        rest = tail[chosen.end():]
        next_line = lines[index + 1] if index + 1 < len(lines) else None
        low, high, label = _resolve_range(rest, next_line, (reference_range, minimum, maximum))

        flag = FLAG_RE.search(rest)
        status = {"H": "High", "L": "Low"}.get(flag.group(1)) if flag else None

        add_parameter(
            parameters, name, float(chosen.group(1)), unit, label, low, high, status=status
        )
        return True

    return False

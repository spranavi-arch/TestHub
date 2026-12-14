"""Parse a spreadsheet CSV export into test cases.

Supports the two layouts teams use in spreadsheets:
- one row per case, with numbered lines ("1. ...", "2) ...") in the steps and expected cells;
- one row per step, where a row with an empty title continues the case above.
"""

import csv
import html
import io
import re
from dataclasses import dataclass, field

from app.core.richtext import clean_html, looks_like_html

MAX_BYTES = 5 * 1024 * 1024  # above either limit the import runs as a background job
MAX_ROWS = 5000
JOB_MAX_BYTES = 25 * 1024 * 1024
JOB_MAX_ROWS = 50_000
FIELDS = (
    "suite", "section", "title", "preconditions", "steps", "expected", "priority", "type", "estimate",
    "external_id", "automation_id", "references", "automated", "user_story",
)
CUSTOM_PREFIX = "cf:"  # mapping key for a custom field: "cf:<field id>"
DEFAULT_SUITE = "Imported"
DEFAULT_SECTION = "General"

# Header words that suggest a field (compared after lowercasing and removing non-letters).
_HEADER_HINTS: dict[str, tuple[str, ...]] = {
    "suite": ("suite", "testsuite", "module", "feature", "area"),
    "section": ("section", "folder", "subsection", "component", "group"),
    "title": ("title", "testcase", "testcasetitle", "testcasename", "name", "summary", "case", "scenario"),
    "preconditions": ("precondition", "preconditions", "prerequisite", "prerequisites", "setup"),
    "steps": ("steps", "step", "teststeps", "action", "actions", "procedure", "stepdescription", "instructions"),
    "expected": ("expected", "expectedresult", "expectedresults", "expectedoutcome", "expectedbehaviour", "expectedbehavior"),
    "priority": ("priority", "severity", "importance"),
    "type": ("type", "testtype", "casetype", "category"),
    "estimate": ("estimate", "estimated", "estimatedtime", "time", "duration", "effort", "minutes"),
    "external_id": ("externalid", "extid", "referenceid"),
    "automation_id": ("automationid", "autoid", "automationkey", "automatedtestid"),
    "references": ("references", "reference", "refs", "requirements", "requirement", "requirementid", "links"),
    "automated": ("automated", "isautomated", "automationstatus", "automatedyesno"),
    "user_story": ("userstory", "story", "storyid", "userstoryid", "storylink", "userstorylink"),
}

_PRIORITY_WORDS = {
    "critical": "critical", "highest": "critical", "blocker": "critical", "urgent": "critical", "p0": "critical",
    "high": "high", "major": "high", "p1": "high",
    "medium": "medium", "normal": "medium", "moderate": "medium", "p2": "medium",
    "low": "low", "lowest": "low", "minor": "low", "trivial": "low", "p3": "low", "p4": "low",
}
_NUMBERED = re.compile(r"^\s*(?:step\s*)?\d+\s*[.):-]\s*", re.IGNORECASE)
_DURATION = re.compile(r"^\s*(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?\s*$", re.IGNORECASE)


class ImportFileError(ValueError):
    """The file itself can't be read (encoding, size, empty)."""


@dataclass
class ParsedCase:
    row: int
    suite: str
    section: str
    title: str
    preconditions: str = ""
    priority: str = "medium"
    type_name: str | None = None
    estimate: int | None = None
    steps: list[dict[str, str]] = field(default_factory=list)
    external_id: str | None = None
    automation_id: str | None = None
    references: list[str] = field(default_factory=list)
    is_automated: bool = False
    user_story: str | None = None
    custom: dict[str, str] = field(default_factory=dict)  # field id -> raw cell text


@dataclass
class ParsedFile:
    headers: list[str]
    rows: list[list[str]]
    delimiter: str
    row_numbers: list[int] = field(default_factory=list)  # spreadsheet row of each entry in rows


def read_csv(data: bytes, max_bytes: int = JOB_MAX_BYTES, max_rows: int = JOB_MAX_ROWS) -> ParsedFile:
    if len(data) > max_bytes:
        raise ImportFileError(f"The file is larger than {max_bytes // (1024 * 1024)} MB")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodes almost anything
        raise ImportFileError("The file is not UTF-8 text")
    if not text.strip():
        raise ImportFileError("The file is empty")
    first_line = text.splitlines()[0]
    delimiter = max((",", ";", "\t"), key=first_line.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    all_rows = [[cell.strip() for cell in row] for row in reader]
    headers = all_rows[0]
    numbered = [(i + 1, r) for i, r in enumerate(all_rows) if i > 0 and any(r)]
    rows = [r for _, r in numbered]
    if len(rows) > max_rows:
        raise ImportFileError(f"The file has {len(rows)} rows; the limit is {max_rows:,}")
    if not rows:
        raise ImportFileError("The file has a header row but no data")
    return ParsedFile(headers=headers, rows=rows, delimiter=delimiter, row_numbers=[n for n, _ in numbered])


def _norm(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def guess_mapping(headers: list[str], custom_names: dict[str, str] | None = None) -> dict[str, int]:
    """Guess field -> column index. `custom_names` maps "cf:<id>" -> field name; those match by exact name."""
    normalized = [re.sub(r"[^a-z]", "", h.lower()) for h in headers]
    mapping: dict[str, int] = {}
    used: set[int] = set()
    exact = [_norm(h) for h in headers]
    for key, name in (custom_names or {}).items():
        for i, h in enumerate(exact):
            if i not in used and h and h == _norm(name):
                mapping[key] = i
                used.add(i)
                break
    # Exact hint matches first, then "header contains hint", so "Expected Result" doesn't become "title".
    for exact in (True, False):
        for f in FIELDS:
            if f in mapping:
                continue
            for i, h in enumerate(normalized):
                if i in used or not h:
                    continue
                if any((h == hint) if exact else (hint in h) for hint in _HEADER_HINTS[f]):
                    mapping[f] = i
                    used.add(i)
                    break
    return mapping


def _to_html(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    if looks_like_html(text):  # exported from another tool as HTML: keep the formatting
        return clean_html(text)
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    return "".join("<p>" + html.escape(p.strip()).replace("\n", "<br>") + "</p>" for p in paragraphs)


def _split_numbered(text: str) -> list[str]:
    """'1. a\\n2. b' -> ['a', 'b']. Text without numbering stays one item."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if sum(1 for ln in lines if _NUMBERED.match(ln)) < 2:
        return [text.strip()] if text.strip() else []
    items: list[str] = []
    for ln in lines:
        if _NUMBERED.match(ln) or not items:
            items.append(_NUMBERED.sub("", ln).strip())
        else:  # wrapped line belongs to the previous step
            items[-1] += "\n" + ln.strip()
    return items


def _steps(steps_cell: str, expected_cell: str) -> list[dict[str, str]]:
    actions, expected = _split_numbered(steps_cell), _split_numbered(expected_cell)
    if len(expected) > 1 and len(actions) <= 1 and not steps_cell.strip():
        actions = [""] * len(expected)
    if len(actions) == 1 and len(expected) > 1:
        expected = ["\n".join(expected)]
    count = max(len(actions), len(expected))
    out = []
    for i in range(count):
        a = actions[i] if i < len(actions) else ""
        e = expected[i] if i < len(expected) else ""
        if a or e:
            out.append({"instruction": _to_html(a), "expected": _to_html(e)})
    return out


def parse_priority(value: str) -> str | None:
    return _PRIORITY_WORDS.get(re.sub(r"[^a-z0-9]", "", value.lower()))


def parse_estimate(value: str) -> int | None:
    """'30', '30m', '1h', '1h 30m', '1.5h' -> minutes. None when unreadable."""
    value = value.strip()
    if value.isdigit():
        return int(value)
    match = _DURATION.match(value)
    if not match or not (match.group(1) or match.group(2)):
        return None
    hours = float(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    return round(hours * 60) + minutes


def build_cases(
    parsed: ParsedFile, mapping: dict[str, int], type_names: dict[str, str], custom_ids: set[str] | None = None
) -> tuple[list[ParsedCase], list[tuple[int, str]]]:
    """Turn rows into cases. `type_names` maps lowercase type name -> canonical name; `custom_ids`
    are the custom field ids that may be mapped (as "cf:<id>"). Custom cells are kept as raw text
    for the caller to check against each field. Returns (cases, errors) where errors are
    (spreadsheet row number, message)."""
    allowed = set(FIELDS) | {CUSTOM_PREFIX + i for i in (custom_ids or set())}
    unknown = set(mapping) - allowed
    if unknown:
        return [], [(1, f"Unknown field: {', '.join(sorted(unknown))}")]
    if "title" not in mapping:
        return [], [(1, "Map a column to Title")]
    width = len(parsed.headers)
    bad = [f for f, i in mapping.items() if not 0 <= i < width]
    if bad:
        return [], [(1, f"Column for {bad[0]} is out of range")]

    def cell(row: list[str], name: str) -> str:
        i = mapping.get(name)
        return row[i] if i is not None and i < len(row) else ""

    cases: list[ParsedCase] = []
    errors: list[tuple[int, str]] = []
    current: ParsedCase | None = None
    suite, section = DEFAULT_SUITE, DEFAULT_SECTION
    for index, row in enumerate(parsed.rows):
        # The row number the spreadsheet shows (header = 1), counting blank rows that were skipped.
        row_no = parsed.row_numbers[index] if parsed.row_numbers else index + 2
        title = cell(row, "title")
        steps_cell, expected_cell = cell(row, "steps"), cell(row, "expected")
        if not title:
            if current is not None and (steps_cell or expected_cell):
                current.steps.extend(_steps(steps_cell, expected_cell))
                continue
            errors.append((row_no, "Title is empty"))
            continue
        if len(title) > 500:
            errors.append((row_no, "Title is longer than 500 characters"))
            continue

        # Suite/section carry down from the row above when left blank (merged cells export this way).
        if "suite" in mapping and cell(row, "suite") and cell(row, "suite")[:120] != suite:
            suite = cell(row, "suite")[:120]
            section = DEFAULT_SECTION  # a new suite starts without the previous suite's section
        if "section" in mapping and cell(row, "section"):
            section = cell(row, "section")[:120]

        case = ParsedCase(row=row_no, suite=suite, section=section, title=title)
        case.preconditions = _to_html(cell(row, "preconditions"))
        if raw := cell(row, "priority"):
            p = parse_priority(raw)
            if p is None:
                errors.append((row_no, f'Unknown priority "{raw}" (use Critical, High, Medium or Low)'))
            else:
                case.priority = p
        if raw := cell(row, "type"):
            name = type_names.get(raw.lower())
            if name is None:
                errors.append((row_no, f'Unknown type "{raw}" (use {", ".join(sorted(type_names.values()))})'))
            case.type_name = name
        if raw := cell(row, "estimate"):
            minutes = parse_estimate(raw)
            if minutes is None:
                errors.append((row_no, f'Can\'t read estimate "{raw}" (use minutes, e.g. 30 or 1h 30m)'))
            case.estimate = minutes
        case.steps = _steps(steps_cell, expected_cell)
        for id_field in ("external_id", "automation_id"):
            if raw := cell(row, id_field):
                if len(raw) > 200:
                    errors.append((row_no, f"{_ID_LABELS[id_field]} is longer than 200 characters"))
                setattr(case, id_field, raw[:200])
        if raw := cell(row, "references"):
            case.references = [r.strip() for r in re.split(r"[,;\n]", raw) if r.strip()]
            if len(case.references) > 50 or any(len(r) > 100 for r in case.references):
                errors.append((row_no, "References: at most 50, each up to 100 characters"))
        if raw := cell(row, "automated"):
            word = raw.strip().lower()
            if word in _TRUE or word == "automated":
                case.is_automated = True
            elif word not in _FALSE and word not in ("manual", "not automated"):
                errors.append((row_no, f'Can\'t read Automated "{raw}" (use Yes or No)'))
        if raw := cell(row, "user_story"):
            if len(raw) > 1000:
                errors.append((row_no, "User story is longer than 1000 characters"))
            case.user_story = raw[:1000]
        for key in mapping:
            if key.startswith(CUSTOM_PREFIX) and (raw := cell(row, key)):
                case.custom[key[len(CUSTOM_PREFIX):]] = raw
        cases.append(case)
        current = case

    seen: dict[tuple[str, str], int] = {}
    for case in cases:
        if len(case.steps) > 200:
            errors.append((case.row, "A case can have at most 200 steps"))
        for id_field in ("external_id", "automation_id"):
            value = getattr(case, id_field)
            if not value:
                continue
            first = seen.setdefault((id_field, value.lower()), case.row)
            if first != case.row:
                errors.append((case.row, f'{_ID_LABELS[id_field]} "{value}" is also used on row {first}'))
    return cases, errors


_ID_LABELS = {"external_id": "External ID", "automation_id": "Automation ID"}
_TRUE = {"yes", "y", "true", "1", "x", "checked", "on"}
_FALSE = {"no", "n", "false", "0", "unchecked", "off"}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%b %d, %Y")


def parse_custom_cell(field_type: str, options: dict, raw: str, people: dict[str, str]):
    """A spreadsheet cell -> the value the API takes for this field type (validated afterwards by
    custom_fields.clean_value). Raises ValueError with a message for cells that can't be read.
    `people` maps lowercase email and name -> user id."""
    from datetime import datetime

    raw = raw.strip()
    if field_type == "checkbox":
        if raw.lower() in _TRUE:
            return True
        if raw.lower() in _FALSE:
            return False
        raise ValueError(f'"{raw}" is not Yes or No')
    if field_type == "date":
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(raw, fmt).date().isoformat()
            except ValueError:
                continue
        raise ValueError(f'"{raw}" is not a date (use YYYY-MM-DD)')
    if field_type == "integer":
        try:
            number = float(raw.replace(",", ""))
        except ValueError:
            raise ValueError(f'"{raw}" is not a whole number') from None
        if not number.is_integer():
            raise ValueError(f'"{raw}" is not a whole number')
        return int(number)
    if field_type in ("dropdown", "multiselect"):
        by_label = {c["label"].lower(): c["id"] for c in options.get("choices", [])}
        labels = [raw] if field_type == "dropdown" else [p.strip() for p in re.split(r"[,;\n]", raw) if p.strip()]
        ids = []
        for label in labels:
            if label.lower() not in by_label:
                known = ", ".join(c["label"] for c in options.get("choices", [])[:10])
                raise ValueError(f'"{label}" is not one of the choices ({known})')
            ids.append(by_label[label.lower()])
        return ids[0] if field_type == "dropdown" else ids
    if field_type == "steps":
        return [{"instruction": _to_html(item), "expected": ""} for item in _split_numbered(raw)]
    if field_type == "textarea":
        return _to_html(raw) if options.get("rich") else raw
    if field_type == "user":
        uid = people.get(raw.lower())
        if uid is None:
            raise ValueError(f'"{raw}" is not a person in this project (use their email)')
        return uid
    return raw  # text, url

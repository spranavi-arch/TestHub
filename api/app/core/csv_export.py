"""Small CSV downloads (dashboard cards, the all-projects overview)."""

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import date

from fastapi import Response


def safe_cell(value) -> str | int | float:
    """A value a spreadsheet won't run as a formula. Numbers are left alone."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv_response(name: str, header: Sequence[str], rows: Iterable[Sequence]) -> Response:
    """A UTF-8 CSV (with a BOM so Excel reads it) named "<name>-<today>.csv"."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([safe_cell(h) for h in header])
    for row in rows:
        writer.writerow([safe_cell(v) for v in row])
    filename = f"{name}-{date.today().isoformat()}.csv".replace('"', "")
    return Response(
        content="﻿" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

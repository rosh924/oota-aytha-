"""Optional menu-photo OCR (easyocr): photo -> text lines -> *suggested* menu items.

Flow: a student uploads a menu photo, OCR reads it, and we suggest ``(name, price)`` rows. The
student reviews them and picks a diet for each before anything is saved. The OCR text is
stored as a ``menu_text`` document (citable as ``M…``). Structured items are saved only with
a diet a human chose, because menu items feed the hard budget filter
(``effective_price``): OCR noise or a guessed diet must never decide what a Jain student is
shown.

easyocr pulls in CPU torch (large), so it is optional: ``requirements-ocr.txt``. Without it,
:func:`ocr_available` is False and the API answers 503 with install instructions.
Tesseract is not used because it is not installed on the dev machine (needs a system binary).
"""

from __future__ import annotations

import importlib.util
import re
import statistics
from functools import lru_cache

from pydantic import BaseModel, Field

MAX_IMAGE_BYTES = 6 * 1024 * 1024
INSTALL_HINT = "python -m pip install -r requirements-ocr.txt -c constraints-windows.txt"

_PRICE_AT_END = re.compile(
    r"^(?P<name>.*?[A-Za-z].*?)[\s.:\-–_=*]*(?:rs\.?|₹|inr)?\s*(?<!\d)(?P<price>\d{1,4})(?:\.00|\s*/-)?\s*$", re.I)
_HINTS = [  # shown to the user as a hint only; never saved without confirmation
    ("jain", r"\bjain\b"),
    ("non_veg", r"chicken|mutton|fish|prawn|beef|pork|kheema|keema|\bmeat\b|non[\s-]?veg"),
    ("egg", r"\begg|omelet|omelette|bhurji"),
    ("veg", r"paneer|\bveg\b|dal|sambar|idli|dosa|thali|chapati|roti|rice|curd|gobi|aloo|chole"),
]


class MenuLine(BaseModel):
    name: str
    price: float = Field(gt=0)
    diet_hint: str | None = None
    raw: str


class OcrPreview(BaseModel):
    lines: list[str]
    items: list[MenuLine]
    text: str = Field(description="OCR text cleaned into one block, to be stored as menu_text")


def ocr_available() -> bool:
    return importlib.util.find_spec("easyocr") is not None


def _diet_hint(name: str) -> str | None:
    n = name.lower()
    return next((d for d, pat in _HINTS if re.search(pat, n)), None)


def parse_menu_lines(lines: list[str], min_price: float = 5, max_price: float = 2000) -> list[MenuLine]:
    """Turn OCR lines like ``"Jain Thali ...... Rs 90/-"`` into suggested items.

    Lines without a trailing price (headings, addresses, phone numbers) are skipped. A number
    with more than 4 digits is never read as a price.
    """
    out: list[MenuLine] = []
    for raw in lines:
        line = raw.strip()
        m = _PRICE_AT_END.match(line)
        if not m:
            continue
        name = re.sub(r"[\s.:\-–_=*]+$", "", m.group("name")).strip(" .:-")
        name = re.sub(r"\s*(?:rs\.?|₹|inr)\s*$", "", name, flags=re.I).strip()
        price = float(m.group("price"))
        if len(re.sub(r"[^A-Za-z]", "", name)) < 2 or not (min_price <= price <= max_price):
            continue
        out.append(MenuLine(name=name, price=price, diet_hint=_diet_hint(name), raw=line))
    return out


def group_rows(boxes: list[tuple[list[list[float]], str, float]], min_conf: float = 0.3) -> list[str]:
    """easyocr returns word/phrase boxes; join boxes on the same visual row (by vertical
    centre, tolerance half the median box height), left to right."""
    items = []
    for bbox, text, conf in boxes:
        if conf < min_conf or not text.strip():
            continue
        ys = [p[1] for p in bbox]
        xs = [p[0] for p in bbox]
        items.append(((min(ys) + max(ys)) / 2, min(xs), max(ys) - min(ys), text.strip()))
    if not items:
        return []
    tol = statistics.median(h for _, _, h, _ in items) / 2
    rows: list[list[tuple]] = []
    for it in sorted(items):
        if rows and abs(it[0] - rows[-1][0][0]) <= tol:
            rows[-1].append(it)
        else:
            rows.append([it])
    return [" ".join(t for *_, t in sorted(r, key=lambda x: x[1])) for r in rows]


@lru_cache(maxsize=1)
def _reader():
    import easyocr  # lazy: heavy import, optional dependency

    return easyocr.Reader(["en"], gpu=False, verbose=False)  # first call downloads ~100 MB of models


def ocr_menu(image: bytes) -> OcrPreview:
    """Run OCR on an image and return lines + suggested items (nothing is saved here)."""
    if not ocr_available():
        raise RuntimeError(f"easyocr is not installed. Install it with: {INSTALL_HINT}")
    if len(image) > MAX_IMAGE_BYTES:
        raise ValueError(f"image too large (max {MAX_IMAGE_BYTES // (1024 * 1024)} MB)")
    lines = group_rows(_reader().readtext(image))
    return OcrPreview(lines=lines, items=parse_menu_lines(lines), text=menu_text_from_lines(lines))


def menu_text_from_lines(lines: list[str]) -> str:
    body = "; ".join(re.sub(r"\s+", " ", x).strip() for x in lines if x.strip())
    return f"Menu (from a student's photo, OCR): {body}." if body else ""

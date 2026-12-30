import re
import unicodedata


_NUMBER = r"\d+(?:[.,]\d+)?(?:(?:\s+|-)\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?"
_UNIT_WORD = r"(?:cm|mm|m|inches|inch|in\.?)"
_QUOTE_UNIT = r"[\"″”]+"
_UNIT = rf"(?:{_UNIT_WORD}\b|{_QUOTE_UNIT})"


def _normalize_quote_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    cleaned = re.sub(r'(["″”])\1+', r"\1", unit.strip())
    return cleaned or None


def _clean_dim_original(value: str) -> str:
    return re.sub(r'(["″”])\1+', r"\1", value.strip())


def clean_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("\u00a0", " ").replace("\u2011", "-")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _parse_dimensions_chunk(source: str) -> dict | None:
    patterns = [
        rf'(?<![\w])(?P<a>{_NUMBER})\s*(?P<ua>{_UNIT})\s*[x×X]\s*(?P<b>{_NUMBER})\s*(?P<ub>{_UNIT})(?:\s*[x×X]\s*(?P<c>{_NUMBER})\s*(?P<uc>{_UNIT})?)?',
        rf'(?<![\w])(?P<a>{_NUMBER})\s*[x×X]\s*(?P<b>{_NUMBER})(?:\s*[x×X]\s*(?P<c>{_NUMBER}))?\s*(?P<u>{_UNIT_WORD})\b',
        r'height\s*[:=]\s*(?P<a>[\d.]+\s*(?:cm|mm|inches|inch|in\.?))[,; ]+width\s*[:=]\s*(?P<b>[\d.]+\s*(?:cm|mm|inches|inch|in\.?))',
    ]
    for pattern in patterns:
        match = re.search(pattern, source, re.I)
        if match:
            groups = match.groupdict()
            unit_value = _normalize_quote_unit(
                groups.get("u") or groups.get("ub") or groups.get("ua") or groups.get("uc")
            )
            return {
                "original": _clean_dim_original(match.group(0)),
                "height": re.sub(r"\s+", " ", groups.get("a") or "").strip() or None,
                "width": re.sub(r"\s+", " ", groups.get("b") or "").strip() or None,
                "depth": re.sub(r"\s+", " ", groups.get("c") or "").strip() or None,
                "unit": unit_value,
            }

    # Fallback: H/W/D-labelled inch expressions (e.g. 50” H x 36” W).
    labelled_hwd = re.search(
        rf"(?P<h>{_NUMBER})\s*(?:\"|″|”)+\s*H?\s*[x×X]\s*"
        rf"(?P<w>{_NUMBER})\s*(?:\"|″|”)+\s*W"
        rf"(?:\s*[x×X]\s*(?P<d>{_NUMBER})\s*(?:\"|″|”)+\s*D)?",
        source,
        re.I,
    )
    if labelled_hwd:
        return {
            "original": _clean_dim_original(labelled_hwd.group(0)),
            "height": re.sub(r"\s+", " ", labelled_hwd.group("h")).strip(),
            "width": re.sub(r"\s+", " ", labelled_hwd.group("w")).strip(),
            "depth": re.sub(r"\s+", " ", labelled_hwd.group("d")).strip() if labelled_hwd.group("d") else None,
            "unit": '"',
        }

    # Fallback: mixed inch/quote dimensions with partial units (e.g. 21 ¼" x 9 ½ x 2 ¾").
    mixed = re.search(
        rf"(?<![\w])(?P<a>{_NUMBER})(?:\s*(?P<ua>{_UNIT}))?"
        rf"\s*[x×X]\s*(?P<b>{_NUMBER})(?:\s*(?P<ub>{_UNIT}))?"
        rf"(?:\s*[x×X]\s*(?P<c>{_NUMBER})(?:\s*(?P<uc>{_UNIT}))?)?",
        source,
        re.I,
    )
    if mixed and any(mixed.group(k) for k in ("ua", "ub", "uc")):
        groups = mixed.groupdict()
        raw_unit = _normalize_quote_unit(groups.get("uc") or groups.get("ub") or groups.get("ua")) or ""
        return {
            "original": _clean_dim_original(mixed.group(0)),
            "height": re.sub(r"\s+", " ", groups.get("a") or "").strip() or None,
            "width": re.sub(r"\s+", " ", groups.get("b") or "").strip() or None,
            "depth": re.sub(r"\s+", " ", groups.get("c") or "").strip() or None,
            "unit": '"' if raw_unit in {'"', "″", "”"} else (raw_unit or None),
        }

    # Fallback: single qualified dimension (e.g. 30” tall, Ø 45 1/4 in, Height: 30").
    single = (
        re.search(
            rf"(?<![\w])(?P<a>{_NUMBER})\s*(?P<ua>{_UNIT})\s*"
            r"(?P<axis>tall|high|wide|long|deep|diameter|diam\.?|height|width|depth|h|w|d)\b",
            source,
            re.I,
        )
        or re.search(
            rf"(?P<axis>height|width|depth|diameter|diam\.?|∅|ø)\s*[:=]?\s*(?P<a>{_NUMBER})\s*(?P<ua>{_UNIT})",
            source,
            re.I,
        )
    )
    if single:
        axis = (single.group("axis") or "").casefold()
        value = re.sub(r"\s+", " ", single.group("a") or "").strip() or None
        raw_unit = _normalize_quote_unit(single.group("ua"))
        is_width = axis in {"width", "wide", "w"}
        is_depth = axis in {"depth", "deep", "d"}
        return {
            "original": _clean_dim_original(single.group(0)),
            "height": None if (is_width or is_depth) else value,
            "width": value if is_width else None,
            "depth": value if is_depth else None,
            "unit": raw_unit,
        }

    # Fallback: axis-prefixed L/W/H/D dimensions (e.g. "L53 1/4 x W30 x H19 in").
    prefixed_lwd = re.search(
        rf"(?<![\w])(?:[LHWD]\s*)(?P<a>{_NUMBER})\s*[x×X]\s*(?:[LHWD]\s*)(?P<b>{_NUMBER})"
        rf"(?:\s*[x×X]\s*(?:[LHWD]\s*)(?P<c>{_NUMBER}))?\s*(?P<u>{_UNIT})",
        source,
        re.I,
    )
    if prefixed_lwd:
        groups = prefixed_lwd.groupdict()
        return {
            "original": _clean_dim_original(prefixed_lwd.group(0)),
            "height": re.sub(r"\s+", " ", groups.get("a") or "").strip() or None,
            "width": re.sub(r"\s+", " ", groups.get("b") or "").strip() or None,
            "depth": re.sub(r"\s+", " ", groups.get("c") or "").strip() or None,
            "unit": _normalize_quote_unit(groups.get("u")),
        }

    # Fallback: dimensions with a shape/axis word between the last number and the unit
    # (e.g. "16.75 x 15 diameter inches", "18 x 12 diam. cm").
    qualified_seq = re.search(
        rf"(?<![\w])(?P<a>{_NUMBER})\s*[x×X]\s*(?P<b>{_NUMBER})(?:\s*[x×X]\s*(?P<c>{_NUMBER}))?"
        rf"\s+(?:diameter|diam\.?)\s+(?P<u>{_UNIT_WORD})\b",
        source,
        re.I,
    )
    if qualified_seq:
        groups = qualified_seq.groupdict()
        return {
            "original": _clean_dim_original(qualified_seq.group(0)),
            "height": re.sub(r"\s+", " ", groups.get("a") or "").strip() or None,
            "width": re.sub(r"\s+", " ", groups.get("b") or "").strip() or None,
            "depth": re.sub(r"\s+", " ", groups.get("c") or "").strip() or None,
            "unit": _normalize_quote_unit(groups.get("u")),
        }

    # Fallback: variable dimensions notation (e.g. "variable dimensions based on installation").
    variable = re.search(
        r"\b(?:dimensions?\s*(?::|-)?\s*variable|variable\s+dimensions?(?:\s+based\s+on\s+[^\n,;|]+)?)\b",
        source,
        re.I,
    )
    if variable:
        return {
            "original": variable.group(0).strip(),
            "height": None,
            "width": None,
            "depth": None,
            "unit": None,
        }

    # Fallback: open/variable size wording (e.g. "Available in various sizes", "Various sizes available").
    variable_sizes = re.search(
        r"\b(?:(?:available\s+in\s+)?various\s+sizes(?:\s+available)?|sizes?\s+available\s+on\s+request)\b",
        source,
        re.I,
    )
    if variable_sizes:
        return {
            "original": re.sub(r"\s+", " ", variable_sizes.group(0)).strip(),
            "height": None,
            "width": None,
            "depth": None,
            "unit": None,
        }

    return None


def parse_dimensions(text: str) -> dict:
    source = clean_text(text or "")
    empty = {"original": None, "height": None, "width": None, "depth": None, "unit": None}
    if not source:
        return empty

    for line in source.splitlines():
        parsed = _parse_dimensions_chunk(line)
        if parsed:
            return parsed

    return _parse_dimensions_chunk(source) or empty
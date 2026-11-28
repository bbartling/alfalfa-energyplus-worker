"""Replace Autosize fields in an expanded IDF using annual EIO Component Sizing Information."""

from __future__ import annotations

import re
from collections import defaultdict


def hard_size_idf_from_eio(idf: str, eio: str) -> str:
    records = _parse_component_sizing(eio)
    for obj_type, eio_name, metric, value in records:
        idf = _apply_sizing_record(idf, obj_type, eio_name, metric, value)
    idf = _patch_sizing_system_from_eio(idf, eio)
    by_object: dict[tuple[str, str], list[str]] = defaultdict(list)
    for obj_type, eio_name, metric, value in records:
        if _value_plausible(metric, value):
            by_object[(obj_type, _normalize_name(eio_name))].append(value)
    for (obj_type, norm), values in by_object.items():
        idf = _fill_object_autosize(idf, obj_type, norm, values)
    return idf


def _fill_object_autosize(idf: str, obj_type: str, norm_name: str, values: list[str]) -> str:
    block_span = _find_object_block_by_norm(idf, obj_type, norm_name)
    if not block_span:
        return idf
    start, end = block_span
    block = idf[start:end]
    idx = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal idx
        while idx < len(values) and not _still_autosize_ok(values[idx], match.group(0)):
            idx += 1
        if idx >= len(values):
            return match.group(0)
        val = values[idx]
        idx += 1
        return f"{match.group(1)}{val},{match.group(3)}"

    new_block = re.sub(r"(?im)^(\s*)([Aa]utosize),(\s*!-.*)$", repl, block)
    return idf[:start] + new_block + idf[end:]


def _still_autosize_ok(value: str, comment_line: str) -> bool:
    comment = comment_line.lower()
    try:
        v = float(value)
    except ValueError:
        return False
    if "heat ratio" in comment or "fraction" in comment:
        return v <= 1.5
    if "capacity" in comment and v < 10 and "fraction" not in comment:
        return False
    return True


def _find_object_block_by_norm(idf: str, obj_type: str, norm_name: str) -> tuple[int, int] | None:
    obj_re = re.compile(rf"^{re.escape(obj_type)},\s*\n\s*([^\n]+),", re.MULTILINE | re.IGNORECASE)
    for m in obj_re.finditer(idf):
        if _normalize_name(m.group(1)) == norm_name:
            return m.start(), _next_object_start(idf, m.end())
    return None


def _patch_sizing_system_from_eio(idf: str, eio: str) -> str:
    oa = _eio_line_value(eio, "Controller:OutdoorAir", "OA CONTROLLER", "Maximum Outdoor Air Flow Rate")
    cool = _eio_system_sensible(eio, "Cooling")
    heat = _eio_system_sensible(eio, "Heating")
    if oa:
        idf = re.sub(
            r"(Sizing:System,\s*\n\s*rtu-1 PackagedVAV,[^\n]+\n[^\n]+\n\s*)autosize,",
            rf"\g<1>{oa},",
            idf,
            count=1,
            flags=re.IGNORECASE,
        )
    if cool:
        idf = re.sub(
            r"(Sizing:System,\s*\n\s*rtu-1 PackagedVAV,[\s\S]*?CoolingDesignCapacity,[^\n]+\n\s*)autosize,",
            rf"\g<1>{cool},",
            idf,
            count=1,
            flags=re.IGNORECASE,
        )
    if heat:
        idf = re.sub(
            r"(Sizing:System,\s*\n\s*rtu-1 PackagedVAV,[\s\S]*?HeatingDesignCapacity,[^\n]+\n\s*)autosize,",
            rf"\g<1>{heat},",
            idf,
            count=1,
            flags=re.IGNORECASE,
        )
    return idf


def _eio_system_sensible(eio: str, mode: str) -> str | None:
    for line in eio.splitlines():
        if "System Sizing Information" not in line or f", {mode}," not in line:
            continue
        m = re.search(r",\s*Sensible,\s*([\d.E+-]+)", line)
        if m:
            return m.group(1)
    return None


def _eio_line_value(eio: str, obj_type: str, name_hint: str, metric_hint: str) -> str | None:
    for line in eio.splitlines():
        if obj_type not in line or name_hint.upper() not in line.upper():
            continue
        if metric_hint in line:
            return line.split(",")[-1].strip()
    return None


def _parse_component_sizing(eio: str) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    for line in eio.splitlines():
        if "Component Sizing Information" not in line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        rows.append((parts[1], parts[2], parts[3], parts[-1]))
    return rows


def _apply_sizing_record(idf: str, obj_type: str, eio_name: str, metric: str, value: str) -> str:
    if not _value_plausible(metric, value):
        return idf
    block_span = _find_object_block(idf, obj_type, eio_name)
    if block_span is None:
        return idf
    start, end = block_span
    block = idf[start:end]
    key = _metric_field_key(metric)
    tail = key.replace("design size ", "")
    patterns = [
        rf"(?im)^(\s*)([Aa]utosize),(\s*!-[^\n]*{re.escape(tail)}[^\n]*)",
        rf"(?im)^(\s*)([Aa]utosize),(\s*!-[^\n]*{re.escape(key)}[^\n]*)",
    ]
    for pat in patterns:
        new_block, n = re.subn(pat, rf"\g<1>{value},\g<3>", block, count=1)
        if n:
            return idf[:start] + new_block + idf[end:]
    for m in re.finditer(r"(?im)^(\s*)([Aa]utosize),(\s*!-.*)$", block):
        if _comment_matches_metric(m.group(3), metric):
            new_block = block[: m.start()] + f"{m.group(1)}{value},{m.group(3)}" + block[m.end() :]
            return idf[:start] + new_block + idf[end:]
    return idf


def _value_plausible(metric: str, value: str) -> bool:
    try:
        v = float(value)
    except ValueError:
        return False
    m = metric.lower()
    if "heat ratio" in m or "fraction" in m or "coefficient" in m:
        return 0.0 <= v <= 1.5
    if "sensible heat ratio" in m:
        return 0.0 < v <= 1.0
    return True


def _metric_field_key(metric: str) -> str:
    m = re.sub(r"^Design Size ", "", metric.strip())
    return m.split("[")[0].strip().lower()


def _comment_matches_metric(comment: str, metric: str) -> bool:
    tail = _metric_field_key(metric)
    words = [w for w in re.split(r"[^a-z0-9]+", tail) if len(w) > 2]
    c = comment.lower()
    return bool(words) and all(w in c for w in words)


def _find_object_block(idf: str, obj_type: str, eio_name: str) -> tuple[int, int] | None:
    target = _normalize_name(eio_name)
    obj_re = re.compile(rf"^{re.escape(obj_type)},\s*\n\s*([^\n]+),", re.MULTILINE | re.IGNORECASE)
    for m in obj_re.finditer(idf):
        if _normalize_name(m.group(1)) != target:
            continue
        start = m.start()
        end = _next_object_start(idf, m.end())
        return start, end
    return None


def _next_object_start(idf: str, pos: int) -> int:
    m = re.search(r"\n([A-Za-z][A-Za-z0-9_:]+),\s*\n", idf[pos:])
    return pos + m.start() if m else len(idf)


def _normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def count_autosize_fields(idf: str) -> int:
    n = 0
    for line in idf.splitlines():
        if line.lstrip().startswith("!"):
            continue
        if re.match(r"^\s*[Aa]utosize,\s*", line):
            n += 1
    return n


def autosize_report(idf: str, eio: str) -> dict:
    remaining = count_autosize_fields(idf)
    sized = len(_parse_component_sizing(eio))
    return {"eio_sizing_rows": sized, "remaining_autosize_fields": remaining}
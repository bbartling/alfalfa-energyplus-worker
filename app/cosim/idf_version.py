"""Official EnergyPlus IDF version transitions (no header-only relabel)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from app.cosim.eplus_exec import resolve_idf_version_updater


def read_idf_version(idf_path: Path) -> str | None:
    text = idf_path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"(?im)^\s*Version,\s*(?:\n\s*)?([0-9.]+)", text)
    return match.group(1).strip() if match else None


def _version_to_float(version: str) -> float:
    tokens = version.split(".")
    if len(tokens) < 2:
        raise ValueError(f"bad version {version!r}")
    return float(f"{tokens[0]}.{tokens[1]}")


def _load_transition_binaries(eplus_root: Path) -> list[tuple[float, float, Path]]:
    transition_dir = eplus_root / "PreProcess" / "IDFVersionUpdater"
    binaries: list[tuple[float, float, Path]] = []
    for path in sorted(transition_dir.glob("Transition-V*")):
        if not path.is_file():
            continue
        name = path.name  # Transition-V24-2-0-to-V25-1-0
        try:
            parts = name.split("-")
            src = float(f"{parts[1]}.{parts[2]}")
            dst = float(f"{parts[4]}.{parts[5]}")
            binaries.append((src, dst, path))
        except (IndexError, ValueError):
            continue
    return binaries


def _plan_transition_chain(
    available: list[tuple[float, float, Path]], source: float, target: float
) -> list[Path]:
    by_src: dict[float, tuple[float, Path]] = {}
    for src, dst, path in available:
        by_src[src] = (dst, path)
    chain: list[Path] = []
    current = source
    safety = 0
    while abs(current - target) > 0.001 and safety < 16:
        safety += 1
        step = by_src.get(round(current, 1))
        if step is None:
            step = by_src.get(current)
        if step is None:
            raise RuntimeError(f"No official transition from EnergyPlus version {current} toward {target}")
        dst, binary = step
        chain.append(binary)
        current = dst
    if abs(current - target) > 0.001:
        raise RuntimeError(f"Official transition chain ends at {current}, not {target}")
    return chain


def transition_idf_to_version(
    source_idf: Path,
    work_dir: Path,
    *,
    target_version: str,
    energyplus_exe: Path,
    eplus_root: Path,
) -> tuple[Path, Path | None]:
    """Run official Transition-V* binaries until ``target_version`` or raise."""
    work_dir.mkdir(parents=True, exist_ok=True)
    original_copy = work_dir / f"{source_idf.stem}.original.idf"
    shutil.copy2(source_idf, original_copy)
    current = read_idf_version(source_idf)
    if current == target_version:
        return source_idf, None

    available = _load_transition_binaries(eplus_root)
    if not available and resolve_idf_version_updater(eplus_root) is None:
        raise RuntimeError(
            f"IDF version {current!r} != target {target_version!r} and no Transition-V* binaries under {eplus_root}"
        )

    chain = _plan_transition_chain(
        available, _version_to_float(current or "0.0"), _version_to_float(target_version)
    )
    combined_log = work_dir / "idf_version_transitions.log"
    logs: list[str] = []
    working = source_idf
    for step_idx, binary in enumerate(chain, start=1):
        step_dir = work_dir / f"step_{step_idx}"
        step_dir.mkdir(exist_ok=True)
        staged = step_dir / f"input_v{read_idf_version(working)}.idf"
        shutil.copy2(working, staged)
        cmd = [str(binary), str(staged)]
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(step_dir), check=False)
        log_body = "\n".join(
            [
                f"command: {' '.join(cmd)}",
                f"exit_code: {result.returncode}",
                "--- stdout ---",
                result.stdout,
                "--- stderr ---",
                result.stderr,
            ]
        )
        logs.append(log_body)
        candidates = list(step_dir.glob("*.idf"))
        upgraded = max(candidates, key=lambda p: p.stat().st_mtime, default=None)
        if upgraded is None:
            raise RuntimeError(f"Transition produced no idf\n{log_body}")
        if read_idf_version(upgraded) == read_idf_version(working):
            raise RuntimeError(f"Transition did not advance version\n{log_body}")
        working = upgraded

    final = work_dir / "cosim_versioned.idf"
    shutil.copy2(working, final)
    if read_idf_version(final) != target_version:
        raise RuntimeError(
            f"After official transitions, version is {read_idf_version(final)!r}, expected {target_version!r}"
        )
    combined_log.write_text("\n\n".join(logs), encoding="utf-8")
    return final, combined_log
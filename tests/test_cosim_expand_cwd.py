"""ExpandObjects runs in each session's own directory, so sessions created at once do not collide."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from app.cosim import idf_patch


def test_expand_objects_runs_in_the_session_expand_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def fake_run(cmd, **kwargs):  # noqa: ANN001, ANN003, ANN202
        seen.update(kwargs, cmd=cmd)
        (tmp_path / "expand" / "eplusout.expidf").write_text("Version,26.1;\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(idf_patch.subprocess, "run", fake_run)
    out = idf_patch._expand_objects(Path("energyplus"), Path("w.epw"), tmp_path / "expand", tmp_path / "p.idf")
    assert out == tmp_path / "expand" / "eplusout.expidf"
    assert seen["cwd"] == str(tmp_path / "expand")
    assert seen["cmd"][:2] == ["energyplus", "-x"]


def test_expand_objects_reports_a_missing_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(idf_patch.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))
    with pytest.raises(RuntimeError, match="ExpandObjects failed"):
        idf_patch._expand_objects(Path("energyplus"), Path("w.epw"), tmp_path / "expand", tmp_path / "p.idf")

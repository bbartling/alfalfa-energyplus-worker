from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from nf_bridge.config import load_bridge_config
from nf_bridge.cosim_adapter import adapter_for
from nf_bridge.cosim_client import CosimClient
from nf_bridge.loop import run_tick
from nf_bridge.nf_client import NfClient
from nf_bridge.settings import Settings
from tests.nf_bridge_fakes import _Handler, reset_fakes, start_fake_server


@pytest.fixture
def fake_base():
    reset_fakes()
    server, thread = start_fake_server()
    host, port = server.server_address
    base = f"http://{host}:{port}"
    yield base
    server.shutdown()
    thread.join(timeout=2)


MINIMAL_CONFIG = """\
version: "1"
open_fdd: "5.0.22"
title: test
equipment_ids: [rtu-1]
points:
  - role_id: discharge-air-temp-sp
    direction: actuator
    nf_point: nfft-sim.rtu-1.discharge-air-temp-sp
    unit: C
  - role_id: supply-air-temp-sensor
    direction: sensor
    nf_point: nfft-sim.rtu-1.supply-air-temp
    unit: C
"""


def test_config_load(tmp_path: Path):
    path = tmp_path / "cfg.yaml"
    path.write_text(MINIMAL_CONFIG, encoding="utf-8")
    cfg = load_bridge_config(path)
    assert cfg.open_fdd == "5.0.22"
    assert len(cfg.actuators()) == 1
    assert len(cfg.sensors()) == 1


def test_acme_office_config_parses():
    cfg = load_bridge_config(Path("nf_bridge/config/acme_office.yaml"))
    assert "rtu-1" in cfg.equipment_ids
    assert any(p.role_id == "supply-air-temp-sensor" for p in cfg.sensors())


def test_nf_client_never_posts(fake_base):
    _Handler.nf_uuids = {
        "nfft-sim.rtu-1.supply-air-temp": "uuid-supply",
    }
    _Handler.nf_points = {
        "nfft-sim.rtu-1.discharge-air-temp-sp": 13.0,
    }
    client = NfClient(fake_base, client=httpx.Client(base_url=fake_base))
    result = client.patch_local_present(
        {"nfft-sim.rtu-1.supply-air-temp": 21.5},
        confirm=False,
    )
    assert result["patched"] == 0
    assert not _Handler.last_patch

    result = client.patch_local_present(
        {"nfft-sim.rtu-1.supply-air-temp": 21.5},
        confirm=True,
    )
    assert result["patched"] == 1
    assert _Handler.nf_points["nfft-sim.rtu-1.supply-air-temp"] == 21.5
    client.close()


def test_bridge_tick_with_fakes(fake_base, tmp_path: Path):
    path = tmp_path / "cfg.yaml"
    path.write_text(MINIMAL_CONFIG, encoding="utf-8")
    config = load_bridge_config(path)

    _Handler.nf_uuids = {
        "nfft-sim.rtu-1.discharge-air-temp-sp": "uuid-dat-sp",
        "nfft-sim.rtu-1.supply-air-temp": "uuid-sat",
    }
    _Handler.nf_points = {
        "nfft-sim.rtu-1.discharge-air-temp-sp": 12.8,
    }
    _Handler.cosim_outputs = {
        "supply-air-temp-sensor": 18.2,
    }

    nf = NfClient(fake_base, client=httpx.Client(base_url=fake_base))
    cosim = CosimClient(fake_base, client=httpx.Client(base_url=fake_base))
    cosim.start_session("acme_office_cz6a", 1)

    settings = Settings(
        nf_base_url=fake_base,
        nf_token=None,
        cosim_base_url=fake_base,
        cosim_adapter="documented",
        map_path=None,
        bridge_config=str(path),
        enable_loop=True,
        confirm_patch=True,
        dry_run=False,
        model_id="acme_office_cz6a",
        step_minutes=1,
        loop_interval_s=0.1,
    )

    summary = run_tick(config, cosim, nf=nf, settings=settings)
    assert summary["commanded_actuators"] == 1
    assert summary["sensor_updates"] == 1
    assert _Handler.nf_points["nfft-sim.rtu-1.supply-air-temp"] == 18.2
    assert len(_Handler.cosim_actuators) == 1
    nf.close()
    cosim.close()


def test_dry_run_skips_patch(fake_base, tmp_path: Path):
    path = tmp_path / "cfg.yaml"
    path.write_text(MINIMAL_CONFIG, encoding="utf-8")
    config = load_bridge_config(path)
    _Handler.nf_uuids = {
        "nfft-sim.rtu-1.supply-air-temp": "uuid-sat",
    }
    _Handler.nf_points = {"nfft-sim.rtu-1.discharge-air-temp-sp": 12.0}
    _Handler.cosim_outputs = {"supply-air-temp-sensor": 20.0}

    nf = NfClient(fake_base, client=httpx.Client(base_url=fake_base))
    cosim = CosimClient(fake_base, client=httpx.Client(base_url=fake_base))
    cosim.start_session("acme_office_cz6a", 1)
    settings = Settings(
        nf_base_url=fake_base,
        nf_token=None,
        cosim_base_url=fake_base,
        cosim_adapter="documented",
        map_path=None,
        bridge_config=str(path),
        enable_loop=True,
        confirm_patch=True,
        dry_run=True,
        model_id="acme_office_cz6a",
        step_minutes=1,
        loop_interval_s=0.1,
    )
    run_tick(config, cosim, nf=nf, settings=settings)
    assert _Handler.last_patch == []
    assert "nfft-sim.rtu-1.supply-air-temp" not in _Handler.nf_points or _Handler.nf_points.get(
        "nfft-sim.rtu-1.supply-air-temp"
    ) != 20.0
    nf.close()
    cosim.close()


def test_legacy_cosim_adapter(fake_base):
    _Handler.mode = "legacy"
    client = CosimClient(fake_base, adapter=adapter_for("legacy"), client=httpx.Client(base_url=fake_base))
    client.start_session("acme_office_cz6a", 1)
    client.write_actuators([{"role_id": "discharge-air-temp-sp", "value": 11.0, "unit": "C"}])
    client.step(1)
    outputs = client.read_outputs(["supply-air-temp-sensor"])
    assert isinstance(outputs, list)
    client.close()
#!/usr/bin/env python3
"""Minimal client: open session, step, write OA mass flow, observe mixed air."""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request


def _post(url: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as resp:
        return json.loads(resp.read().decode())


def _put(url: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.loads(resp.read().decode())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8081")
    parser.add_argument("--model-id", default="acme_office_cz6a")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    try:
        health = _get(f"{base}/healthz")
        print("health", json.dumps(health, indent=2))
        session = _post(f"{base}/v1/sessions", {"model_id": args.model_id})
        sid = session["session_id"]
        print("session", sid)
        actuators = {
            "actuators": [{"role_id": "rtu-1.oa_damper_command", "equipment_id": "rtu-1", "value": 0.15}]
        }
        _put(f"{base}/v1/sessions/{sid}/actuators", actuators)
        first = _post(f"{base}/v1/sessions/{sid}/step")
        print(
            "step0",
            first["sim_month"],
            first["sim_day"],
            first["sim_hour"],
            first["sim_minute"],
            "warmup",
            first["warmup"],
        )
        _put(
            f"{base}/v1/sessions/{sid}/actuators",
            {"actuators": [{"role_id": "rtu-1.oa_damper_command", "equipment_id": "rtu-1", "value": 0.0}]},
        )
        second = _post(f"{base}/v1/sessions/{sid}/step")
        print("step1 warmup", second["warmup"])
        for name in ("rtu-1.mat", "rtu-1.rat", "rtu-1.oa_damper_position"):
            match = next((p for p in second["outputs"] if p["role_id"] == name), None)
            if match:
                print(name, match["value"], match["source"])
    except urllib.error.HTTPError as exc:
        print(exc.read().decode())
        raise SystemExit(1)


if __name__ == "__main__":
    main()
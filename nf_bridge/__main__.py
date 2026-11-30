from __future__ import annotations

import logging
import sys

from nf_bridge.config import load_bridge_config
from nf_bridge.cosim_adapter import adapter_for
from nf_bridge.cosim_client import CosimClient
from nf_bridge.loop import run_loop
from nf_bridge.map_backend import MapBackend
from nf_bridge.nf_client import NfClient
from nf_bridge.settings import Settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
LOG = logging.getLogger("nf_bridge")


def main() -> int:
    settings = Settings.from_env()
    config = load_bridge_config(settings.bridge_config)

    nf: NfClient | None = None
    map_backend: MapBackend | None = None
    if settings.map_path:
        map_backend = MapBackend(settings.map_path)
        LOG.info("using map file backend: %s", settings.map_path)
    else:
        nf = NfClient(settings.nf_base_url, settings.nf_token)

    cosim = CosimClient(settings.cosim_base_url, adapter=adapter_for(settings.cosim_adapter))
    try:
        run_loop(config, cosim, settings, nf=nf, map_backend=map_backend)
    finally:
        cosim.close()
        if nf:
            nf.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Owned Linux underlay publisher; independent of the viewer and guest CPU."""
import argparse
from pathlib import Path
import signal
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idroid_web_panel.linux_network_source import LinuxNetworkSource
from idroid_web_panel.network_snapshot_publisher import NetworkSnapshotPublisher
from idroid_web_panel.network_service import NetworkService


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--network-home", required=True, type=Path)
    arguments = parser.parse_args()
    stopped = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda signum, frame: stopped.set())
    try:
        publisher = NetworkSnapshotPublisher(arguments.network_home)
        NetworkService(LinuxNetworkSource(), publisher).run(stopped)
        return 0
    except (OSError, RuntimeError) as error:
        print(f"host-network: provider stopped ({type(error).__name__}); inspect Linux network availability", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

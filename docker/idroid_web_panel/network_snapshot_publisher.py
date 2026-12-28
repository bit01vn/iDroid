# SPDX-License-Identifier: GPL-3.0-or-later
"""Publish the existing network-v4/network-dns contracts under a POSIX lease."""
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import stat
import struct
import tempfile
import time
from .network_snapshot import NetworkSnapshot


class NetworkSnapshotPublisher:
    def __init__(self, directory, clock=time.monotonic):
        self.directory = Path(directory)
        self.clock = clock
        self.descriptor = None
        self.last = None
        self.last_status = -float("inf")
        descriptor = os.open(self.directory / "network-dns.lock",
                             os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            metadata = os.fstat(descriptor)
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                    or metadata.st_nlink != 1 or metadata.st_mode & 0o077):
                raise PermissionError("network lease must be a private same-user regular file")
            fcntl.lockf(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.descriptor = descriptor
        except OSError:
            os.close(descriptor)
            raise

    def _replace(self, name, data):
        destination = self.directory / name
        try:
            metadata = destination.lstat()
            if (stat.S_ISREG(metadata.st_mode) and metadata.st_size == len(data)
                    and destination.read_bytes() == data):
                return
        except FileNotFoundError:
            # Atomic replace also creates the first publication.
            destination = self.directory / name
        descriptor, temporary = tempfile.mkstemp(prefix="." + name + ".", dir=self.directory)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(data)
            os.replace(temporary, destination)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def publish(self, snapshot: NetworkSnapshot, state: str):
        if self.descriptor is None:
            raise RuntimeError("network publisher is closed")
        if state not in ("routed", "offline", "unavailable"):
            raise ValueError("invalid network publication state")
        if (snapshot.address is not None) != (state == "routed"):
            raise ValueError("publication state must agree with the effective route")
        observation = (snapshot, state)
        if observation != self.last:
            record = b""
            if snapshot.address is not None:
                flags = 1 | (snapshot.interface_index << 8)
                if snapshot.transport in ("ethernet", "wifi"):
                    flags |= 4 | (16 if snapshot.transport == "ethernet" else 2)
                record = (ipaddress.IPv4Address(snapshot.address).packed
                          + ipaddress.IPv4Network(f"0.0.0.0/{snapshot.prefix}").netmask.packed
                          + ipaddress.IPv4Address(snapshot.gateway or "0.0.0.0").packed
                          + struct.pack("!I", flags))
            # Fail closed during handover: never expose the old DNS beside a new route.
            self._replace("network-dns", b"")
            self._replace("network-v4", record)
            self._replace("network-dns", "".join(item + "\n" for item in snapshot.resolvers).encode())
        now = self.clock()
        if observation != self.last or now - self.last_status >= 5:
            status = {"state": state, "transport": snapshot.transport,
                      "interface": snapshot.interface, "resolver_configured": bool(snapshot.resolvers),
                      "published_at": now}
            self._replace("linux-network-status.json", json.dumps(status).encode())
            self.last_status = now
        self.last = observation

    def close(self):
        if self.descriptor is not None:
            try:
                self.publish(NetworkSnapshot(), "unavailable")
            finally:
                os.close(self.descriptor)
                self.descriptor = None

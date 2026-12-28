# SPDX-License-Identifier: GPL-3.0-or-later
"""Read effective Linux routing and resolver policy; never mutate a connection."""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
from .network_snapshot import NetworkSnapshot


class LinuxNetworkSource:
    def __init__(self, command_runner=subprocess.run, resolver_path=Path("/etc/resolv.conf"),
                 network_devices=Path("/sys/class/net")):
        self.command_runner = command_runner
        self.resolver_path = Path(resolver_path)
        self.network_devices = Path(network_devices)

    def _command(self, arguments):
        result = self.command_runner(arguments, capture_output=True, text=True, timeout=2,
                                     env=dict(os.environ, LC_ALL="C"))
        if result.returncode:
            if "Network is unreachable" in result.stderr:
                return []
            raise RuntimeError("Linux route observation failed")
        if len(result.stdout) > 1_048_576:
            raise RuntimeError("Linux route response exceeds the observation limit")
        value = json.loads(result.stdout)
        if not isinstance(value, list):
            raise ValueError("Linux route output must be an array")
        return value

    def read(self):
        try:
            # Same documentation-prefix destination as ikernel; route lookup sends no packet.
            routes = self._command(["ip", "-j", "-4", "route", "get", "192.0.2.1"])
            if not routes or routes[0].get("type", "unicast") != "unicast":
                return NetworkSnapshot()
            route = routes[0]
            interface, source = route.get("dev"), route.get("prefsrc", route.get("src"))
            if not interface or not source:
                raise ValueError("effective route lacks source or device")
            links = self._command(["ip", "-j", "-4", "address", "show"])
            link = next((item for item in links if item.get("ifname") == interface), None)
            if link is None:
                raise ValueError("effective route device disappeared")
            address = next((item for item in link.get("addr_info", [])
                            if item.get("family") == "inet" and item.get("local") == source), None)
            if address is None:
                raise ValueError("effective source does not match device addresses")
            device = self.network_devices / interface
            kind = link.get("linkinfo", {}).get("info_kind", "")
            if (device / "wireless").is_dir():
                transport = "wifi"
            elif kind in ("tun", "wireguard", "xfrm") or "POINTOPOINT" in link.get("flags", []):
                transport = "vpn"
            elif ((device / "device").exists() and not kind
                  and (device / "type").read_text().strip() == "1"):
                transport = "ethernet"
            else:
                transport = "other"
            resolvers = []
            with self.resolver_path.open() as configuration:
                text = configuration.read(65_537)
            if len(text) > 65_536:
                raise ValueError("resolver configuration exceeds the observation limit")
            for line in text.splitlines():
                fields = line.split("#", 1)[0].split()
                if len(fields) != 2 or fields[0] != "nameserver":
                    continue
                try:
                    resolver = ipaddress.ip_address(fields[1])
                except ValueError:
                    continue
                if not resolver.is_unspecified and str(resolver) not in resolvers:
                    resolvers.append(str(resolver))
                if len(resolvers) == 4:
                    break
            return NetworkSnapshot(source, address["prefixlen"], route.get("gateway"),
                                   interface, link["ifindex"], transport, tuple(resolvers))
        except (OSError, ValueError, KeyError, TypeError, AttributeError,
                subprocess.SubprocessError) as error:
            raise RuntimeError("Linux network state is unavailable") from error

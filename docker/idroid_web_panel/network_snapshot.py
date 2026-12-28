# SPDX-License-Identifier: GPL-3.0-or-later
"""Effective Linux IPv4 underlay; a route does not imply Internet validation."""
from dataclasses import dataclass
import ipaddress


@dataclass(frozen=True)
class NetworkSnapshot:
    address: str | None = None
    prefix: int = 0
    gateway: str | None = None
    interface: str = ""
    interface_index: int = 0
    transport: str = "none"
    resolvers: tuple[str, ...] = ()

    def __post_init__(self):
        if self.transport not in ("none", "ethernet", "wifi", "vpn", "other"):
            raise ValueError("unknown network transport")
        if type(self.prefix) is not int or not 0 <= self.prefix <= 32:
            raise ValueError("IPv4 prefix must be an integer in [0,32]")
        if type(self.interface_index) is not int or not 0 <= self.interface_index <= 0xFFFFFF:
            raise ValueError("interface index is outside the network-v4 contract")
        if not isinstance(self.interface, str) or len(self.interface) > 15:
            raise ValueError("invalid Linux interface name")
        if not isinstance(self.resolvers, tuple) or len(self.resolvers) > 4:
            raise ValueError("at most four immutable resolver addresses are supported")
        for resolver in self.resolvers:
            if not isinstance(resolver, str) or ipaddress.ip_address(resolver).is_unspecified:
                raise ValueError("invalid resolver address")
        if self.address is None:
            if (self.prefix or self.gateway is not None or self.interface or self.interface_index
                    or self.transport != "none" or self.resolvers):
                raise ValueError("an offline snapshot must not retain route or DNS metadata")
        else:
            if not isinstance(self.address, str):
                raise ValueError("IPv4 source must be an address string")
            address = ipaddress.IPv4Address(self.address)
            if address.is_unspecified or address.is_loopback or address.is_multicast:
                raise ValueError("effective source must be a usable non-loopback IPv4 address")
            if not self.interface or self.transport == "none":
                raise ValueError("an active route needs an interface and transport")
            if self.gateway is not None:
                if not isinstance(self.gateway, str):
                    raise ValueError("IPv4 gateway must be an address string")
                ipaddress.IPv4Address(self.gateway)

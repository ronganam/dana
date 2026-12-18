"""Which IP addresses are the public internet: one list for every check that asks (the restricted download's
gate, ``core/outbound.py``; the connector's allowed source ranges, ``core/connector/network.py``).

:data:`NOT_PUBLIC` is the private ranges (:data:`PRIVATE_RANGES`: loopback, RFC 1918, CGNAT, link-local, IPv6
loopback, unique-local, link-local) and every prefix of IANA's IPv4 and IPv6 special-purpose address registries
(RFC 6890 and its updates), multicast, and the translation and tunnelling prefixes, under which one address would
stand for another (NAT64 ``64:ff9b::/96`` is all of IPv4 again; ``::a.b.c.d`` is the old IPv4-compatible form, in
``::/8``; 6to4 ``2002::/16`` and Teredo ``2001::/32`` carry IPv4 addresses inside). A public IPv6 address is also
global unicast (:data:`GLOBAL_V6`, ``2000::/3``). An IPv4-mapped address (``::ffff:a.b.c.d``) is read as its IPv4
one first (:func:`normalised`).
"""

import ipaddress
from typing import Tuple, Union

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]


def _nets(*texts: str) -> Tuple[Network, ...]:
    return tuple(ipaddress.ip_network(t) for t in texts)


# Loopback, RFC 1918, CGNAT, link-local, IPv6 loopback, unique-local, link-local.
PRIVATE_RANGES = _nets("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
                       "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10")
SPECIAL_V4 = _nets("0.0.0.0/8", "192.0.0.0/24", "192.0.2.0/24", "192.31.196.0/24", "192.52.193.0/24",
                   "192.88.99.0/24", "192.175.48.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
                   "224.0.0.0/4", "240.0.0.0/4", "255.255.255.255/32")
SPECIAL_V6 = _nets("::/8", "::ffff:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "100::/64", "100:0:0:1::/64",
                   "2001::/23", "2001:db8::/32", "2002::/16", "2620:4f:8000::/48", "3fff::/20", "5f00::/16",
                   "ff00::/8")
NOT_PUBLIC = PRIVATE_RANGES + SPECIAL_V4 + SPECIAL_V6
GLOBAL_V6 = ipaddress.ip_network("2000::/3")


def normalised(ip: Address) -> Address:
    """``ip``, an IPv4-mapped IPv6 address as its IPv4 one."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def public(ip: Address) -> bool:
    """``ip`` (IPv4-mapped read as IPv4) is on the public internet: in none of :data:`NOT_PUBLIC`, an IPv6 one
    global unicast, and global by Python's own registry too."""
    ip = normalised(ip)
    if any(ip.version == n.version and ip in n for n in NOT_PUBLIC):
        return False
    if ip.version == 6 and ip not in GLOBAL_V6:
        return False
    return ip.is_global and not ip.is_multicast

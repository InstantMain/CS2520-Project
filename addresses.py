# addresses: work out which of this computer's addresses another computer should join.
# a computer can have several (wi-fi, ethernet, vpns, virtual machines), and only some of
# them can be reached by other people on the same network. the app only uses ipv4

import ctypes
import ipaddress
import logging
import socket
import sys
from dataclasses import dataclass


LOCAL_ONLY = "127.0.0.1"    # only reachable from this computer
log = logging.getLogger("pychat")
log.addHandler(logging.NullHandler())

PRIVATE_NETWORKS = [ipaddress.ip_network(network) for network in
                    ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
# words windows uses to describe adapters that don't lead to the local network
VIRTUAL_WORDS = ("virtual", "vethernet", "hyper-v", "vmware", "vbox", "wsl", "docker", "vpn",
                 "tap-", "wintun", "tunnel", "wireguard", "tailscale", "zerotier", "hamachi",
                 "nordlynx", "anyconnect", "bluetooth")


@dataclass
class Adapter:
    name: str
    ip: str
    up: bool = True
    virtual: bool = False    # a vpn, virtual machine, or similar
    gateway: bool = False    # it leads to a router
    metric: int = 0          # windows prefers lower numbers


# --- windows: ask the system for every adapter. the fields below must match the ones in
# --- IP_ADAPTER_ADDRESSES_LH from iptypes.h, in order, up to the last one we need ---
class SocketAddress(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("length", ctypes.c_int32)]


class AddressEntry(ctypes.Structure):
    # the start of both IP_ADAPTER_UNICAST_ADDRESS and IP_ADAPTER_GATEWAY_ADDRESS
    pass


AddressEntry._fields_ = [("alignment", ctypes.c_uint64), ("next", ctypes.POINTER(AddressEntry)),
                         ("address", SocketAddress)]


class AdapterEntry(ctypes.Structure):
    pass


AdapterEntry._fields_ = [
    ("alignment", ctypes.c_uint64),
    ("next", ctypes.POINTER(AdapterEntry)),
    ("adapter_name", ctypes.c_char_p),
    ("first_unicast", ctypes.POINTER(AddressEntry)),
    ("first_anycast", ctypes.c_void_p),
    ("first_multicast", ctypes.c_void_p),
    ("first_dns", ctypes.c_void_p),
    ("dns_suffix", ctypes.c_wchar_p),
    ("description", ctypes.c_wchar_p),
    ("friendly_name", ctypes.c_wchar_p),
    ("physical_address", ctypes.c_ubyte * 8),
    ("physical_length", ctypes.c_uint32),
    ("flags", ctypes.c_uint32),
    ("mtu", ctypes.c_uint32),
    ("if_type", ctypes.c_uint32),
    ("oper_status", ctypes.c_int32),
    ("ipv6_index", ctypes.c_uint32),
    ("zone_indices", ctypes.c_uint32 * 16),
    ("first_prefix", ctypes.c_void_p),
    ("transmit_speed", ctypes.c_uint64),
    ("receive_speed", ctypes.c_uint64),
    ("first_wins", ctypes.c_void_p),
    ("first_gateway", ctypes.POINTER(AddressEntry)),
    ("ipv4_metric", ctypes.c_uint32),
]

AF_INET = 2
IF_UP = 1
VIRTUAL_TYPES = (23, 53, 131)    # ppp, virtual, and tunnel adapters
ERROR_BUFFER_OVERFLOW = 111
ERROR_NO_DATA = 232
# skip anycast, multicast, and dns addresses, but include gateways
FLAGS = 0x02 | 0x04 | 0x08 | 0x80


def walk(pointer):
    # windows gives linked lists
    while pointer:
        yield pointer.contents
        pointer = pointer.contents.next


def read_addresses(pointer):
    # every ipv4 address in a list of addresses
    found = []
    for entry in walk(pointer):
        if entry.address.data and entry.address.length >= 8:
            raw = ctypes.string_at(entry.address.data, 8)    # family, port, address
            if int.from_bytes(raw[:2], sys.byteorder) == AF_INET:
                found.append(socket.inet_ntoa(raw[4:8]))
    return found


def read_adapters(pointer):
    found = []
    for entry in walk(pointer):
        name = entry.friendly_name or "Network"
        words = f"{name} {entry.description or ''}".casefold()
        virtual = (entry.if_type in VIRTUAL_TYPES
                   or any(word in words for word in VIRTUAL_WORDS))
        gateways = [ip for ip in read_addresses(entry.first_gateway) if ip != "0.0.0.0"]
        for ip in read_addresses(entry.first_unicast):
            found.append(Adapter(name, ip, entry.oper_status == IF_UP, virtual,
                                 bool(gateways), entry.ipv4_metric))
    return found


def windows_adapters():
    get_adapters = ctypes.WinDLL("iphlpapi").GetAdaptersAddresses
    get_adapters.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_uint32)]
    get_adapters.restype = ctypes.c_uint32
    size = ctypes.c_uint32(16384)
    for _ in range(4):
        # 64-bit numbers, so that the memory is aligned the way windows needs
        buffer = (ctypes.c_uint64 * (size.value // 8 + 1))()
        result = get_adapters(AF_INET, FLAGS, None, buffer, ctypes.byref(size))
        if result == 0:
            return read_adapters(ctypes.cast(buffer, ctypes.POINTER(AdapterEntry)))
        if result == ERROR_NO_DATA:
            return []
        if result != ERROR_BUFFER_OVERFLOW:    # otherwise windows updated size, so try again
            break
    raise OSError(f"GetAdaptersAddresses failed with code {result}")


# --- choosing an address ---
def route_ip():
    # which address the computer uses to reach the internet, or "" if it can't.
    # nothing is sent here. with a vpn this is often the vpn's address
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return ""


def list_adapters():
    if sys.platform == "win32":
        try:
            return windows_adapters()
        except (OSError, AttributeError, ValueError) as error:
            log.warning("ADAPTER_LIST_FAILED %s", error)
    # no details available, so all we have are addresses
    found = [route_ip()]
    if sys.platform == "win32":
        try:
            found += socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            pass
    return [Adapter("Network", ip) for ip in dict.fromkeys(found) if ip]


def is_usable(ip):
    # could another computer connect to this?
    try:
        address = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return not (address.is_loopback or address.is_link_local or address.is_unspecified
                or address.is_multicast or address.is_reserved)


def is_private(ip):
    # True for addresses that only work inside a local network
    return any(ipaddress.ip_address(ip) in network for network in PRIVATE_NETWORKS)


def usable_adapters(adapters=None):
    # the adapters another computer could connect to, best one first
    if adapters is None:
        adapters = list_adapters()
    route = route_ip()
    usable = {adapter.ip: adapter for adapter in adapters
              if adapter.up and is_usable(adapter.ip)}
    return sorted(usable.values(), key=lambda adapter: (
        adapter.virtual, not is_private(adapter.ip), not adapter.gateway, adapter.ip != route,
        adapter.metric))


def is_ambiguous(adapters):
    # is there more than one equally good choice?
    if len(adapters) < 2:
        return False
    first, second = adapters[:2]
    return all((a.virtual, is_private(a.ip), a.gateway)
               == (first.virtual, is_private(first.ip), first.gateway) for a in (first, second))


def is_available(ip):
    # does this computer still have this address?
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.bind((ip, 0))
            return True
        except OSError:
            return False


def in_wsl():
    # linux running inside windows usually has its own hidden network
    try:
        with open("/proc/version", encoding="utf-8") as file:
            return "microsoft" in file.read().casefold()
    except OSError:
        return False

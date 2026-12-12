'''
run with: python -m unittest -v
hosting: which address is shown, what the listener really does, and what errors say
'''
import ctypes
import errno
import logging
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

import addresses
import diagnostics
import network
from addresses import Adapter
from test_main import free_port

WIFI = Adapter("Wi-Fi", "192.168.1.20", gateway=True, metric=35)
ETHERNET = Adapter("Ethernet", "192.168.1.30", gateway=True, metric=25)
VPN = Adapter("Work VPN", "10.8.0.2", virtual=True, gateway=True, metric=1)
HYPER_V = Adapter("vEthernet (Default Switch)", "172.28.0.1", virtual=True)


def usable(*adapters, route=""):
    with mock.patch.object(addresses, "route_ip", return_value=route):
        return [adapter.ip for adapter in addresses.usable_adapters(list(adapters))]


class AddressTests(unittest.TestCase):
    def test_unusable_addresses_are_excluded(self):
        for ip in ("127.0.0.1", "127.5.5.5", "0.0.0.0", "169.254.10.10", "224.0.0.1",
                   "255.255.255.255", "::1", "fe80::1", "2001:db8::1", ""):
            with self.subTest(ip=ip):
                self.assertEqual(usable(Adapter("x", ip), WIFI), [WIFI.ip])

    def test_disconnected_adapters_are_excluded(self):
        self.assertEqual(usable(Adapter("Ethernet", "192.168.5.5", up=False), WIFI), [WIFI.ip])

    def test_real_adapter_beats_vpn_and_virtual(self):
        # with a vpn the computer's main route goes through it, which used to fool the app
        self.assertEqual(usable(VPN, HYPER_V, WIFI, route=VPN.ip)[0], WIFI.ip)

    def test_virtual_adapter_is_used_if_its_the_only_one(self):
        # hyper-v can turn the real network into a virtual adapter
        self.assertEqual(usable(HYPER_V), [HYPER_V.ip])

    def test_private_address_is_preferred(self):
        self.assertEqual(usable(Adapter("Mobile", "8.8.4.4", gateway=True), WIFI)[0], WIFI.ip)

    def test_adapter_with_a_router_is_preferred(self):
        self.assertEqual(usable(Adapter("Lab", "10.0.0.5"), WIFI)[0], WIFI.ip)

    def test_route_then_metric_break_ties(self):
        self.assertEqual(usable(WIFI, ETHERNET), [ETHERNET.ip, WIFI.ip])
        self.assertEqual(usable(WIFI, ETHERNET, route=WIFI.ip), [WIFI.ip, ETHERNET.ip])

    def test_ambiguous(self):
        self.assertTrue(addresses.is_ambiguous([ETHERNET, WIFI]))
        for adapters in ([], [WIFI], [WIFI, VPN], [WIFI, Adapter("Lab", "10.0.0.5")]):
            self.assertFalse(addresses.is_ambiguous(adapters))

    def test_private_and_internet_addresses(self):
        for ip, expected in (("192.168.0.1", True), ("10.1.1.1", True), ("172.31.0.1", True),
                             ("172.32.0.1", False), ("8.8.8.8", False), ("100.64.0.1", False)):
            self.assertEqual(addresses.is_private(ip), expected, ip)

    def test_available(self):
        self.assertTrue(addresses.is_available("127.0.0.1"))
        self.assertFalse(addresses.is_available("192.0.2.1"))    # reserved for documentation

    def test_windows_failure_falls_back(self):
        with mock.patch.object(addresses.sys, "platform", "win32"), \
                mock.patch.object(addresses, "windows_adapters", side_effect=OSError("no")), \
                mock.patch.object(addresses, "route_ip", return_value="192.168.1.9"), \
                mock.patch.object(socket, "gethostbyname_ex",
                                  return_value=("pc", [], ["192.168.1.9", "10.0.0.9"])):
            self.assertEqual([a.ip for a in addresses.list_adapters()],
                             ["192.168.1.9", "10.0.0.9"])

    def test_field_positions_match_windows(self):
        # where 64-bit windows puts these fields, according to iptypes.h
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            self.skipTest("64-bit only")
        for name, position in (("next", 8), ("first_unicast", 24), ("description", 64),
                               ("friendly_name", 72), ("flags", 92), ("if_type", 100),
                               ("oper_status", 104), ("first_prefix", 176),
                               ("first_gateway", 208), ("ipv4_metric", 216)):
            self.assertEqual(getattr(addresses.AdapterEntry, name).offset, position, name)

    def test_reading_windows_adapters(self):
        keep = []    # everything the pointers point to

        def address(ip, family=socket.AF_INET, following=None):
            raw = int(family).to_bytes(2, addresses.sys.byteorder) + b"\0\0" + socket.inet_aton(ip)
            data = ctypes.create_string_buffer(raw, 16)
            entry = addresses.AddressEntry()
            entry.address.data = ctypes.addressof(data)
            entry.address.length = 16
            if following:
                entry.next = ctypes.pointer(following)
            keep.extend((data, entry))
            return entry

        def adapter(name, description, first, following=None, **fields):
            entry = addresses.AdapterEntry(friendly_name=name, description=description, **fields)
            entry.first_unicast = ctypes.pointer(first)
            if following:
                entry.next = ctypes.pointer(following)
            keep.append(entry)
            return entry

        vpn = adapter("Work", "Wintun Userspace Tunnel", address("10.8.0.2"), if_type=53,
                      oper_status=1)
        unplugged = adapter("Ethernet", "Intel Ethernet", address("192.168.1.30"), vpn,
                            if_type=6, oper_status=2)
        wifi = adapter("Wi-Fi", "Intel Wi-Fi",
                       address("9.9.9.9", family=23, following=address("192.168.1.20")),
                       unplugged, if_type=71, oper_status=1, ipv4_metric=35)
        wifi.first_gateway = ctypes.pointer(address("192.168.1.1"))
        self.assertEqual(addresses.read_adapters(ctypes.pointer(wifi)), [
            WIFI, Adapter("Ethernet", "192.168.1.30", up=False),
            Adapter("Work", "10.8.0.2", virtual=True)])

    @unittest.skipUnless(addresses.sys.platform == "win32", "needs windows")
    def test_real_windows_adapters(self):
        self.assertIn("127.0.0.1", [adapter.ip for adapter in addresses.windows_adapters()])


class HostTest(unittest.TestCase):
    def setUp(self):
        self.notes = []
        self.announced = []
        self.use_adapters(WIFI)

    def use_adapters(self, *adapters):
        patch = mock.patch.object(network, "usable_adapters", return_value=list(adapters))
        patch.start()
        self.addCleanup(patch.stop)

    def notify(self, level, text):
        self.notes.append(f"[{level}] {text}")

    def shown(self):
        return "\n".join(self.notes)

    def wait_for(self, ready):
        end = time.time() + 5
        while not ready():
            self.assertLess(time.time(), end, f"waited too long:\n{self.shown()}")
            time.sleep(0.01)

    def host(self, port=None, **options):
        # start hosting in the background. returns (port, stop)
        port = port or free_port()
        cancel = threading.Event()
        result = []
        count = len(self.announced)
        thread = threading.Thread(target=lambda: result.append(network.host_chat(
            port, "seb", self.notify, cancel,
            on_listening=lambda ip, port: self.announced.append((ip, port)), **options)))
        thread.start()

        def stop():
            cancel.set()
            thread.join(5)
            for connection in result:
                if connection:
                    connection.close()
        self.addCleanup(stop)
        self.wait_for(lambda: len(self.announced) > count)
        return port, stop


class ListenerTests(HostTest):
    def test_announced_only_after_listening(self):
        port = free_port()
        connected = []

        def on_listening(ip, real_port):
            with socket.create_connection(("127.0.0.1", real_port), 2):
                connected.append((ip, real_port))
            cancel.set()
        cancel = threading.Event()
        network.host_chat(port, "seb", self.notify, cancel, on_listening=on_listening)
        self.assertEqual(connected, [(WIFI.ip, port)])

    def test_what_the_host_is_told(self):
        port, _ = self.host()
        self.assertEqual(self.announced, [(WIFI.ip, port)])
        self.assertIn(f"[INFO] Hosting started. Listening on every network on this computer "
                      f"(0.0.0.0), TCP port {port}.", self.notes)
        waiting = self.notes[-1]
        self.assertIn(f"IP: {WIFI.ip}  Port: {port}  (same network only)", waiting)
        self.assertNotIn("0.0.0.0", waiting)

    def test_binding(self):
        for local_only, expected in ((False, "0.0.0.0"), (True, "127.0.0.1")):
            with network.open_listener(0, local_only) as server:
                ip, port = server.getsockname()
                self.assertEqual(ip, expected)
                self.assertGreater(port, 0)

    def test_shown_port_is_the_real_one(self):
        # port 0 means any free port, so this only passes if the listener is really asked
        cancel = threading.Event()

        def on_listening(ip, port):
            self.announced.append(port)
            cancel.set()
        network.host_chat(0, "seb", self.notify, cancel, on_listening=on_listening)
        self.assertGreater(self.announced[0], 0)

    def test_local_only(self):
        port, _ = self.host(address=addresses.LOCAL_ONLY)
        self.assertEqual(self.announced, [("127.0.0.1", port)])
        self.assertIn("this computer only", self.shown())

    def test_chosen_address(self):
        with mock.patch.object(network, "is_available", return_value=True):
            port, _ = self.host(address=ETHERNET.ip)
        self.assertEqual(self.announced, [(ETHERNET.ip, port)])

    def test_other_addresses_are_listed_when_unsure(self):
        self.use_adapters(ETHERNET, WIFI)
        self.host()
        self.assertEqual(self.announced[0][0], ETHERNET.ip)
        self.assertIn(f"try {WIFI.ip} (Wi-Fi)", self.shown())

    def test_restarting(self):
        port = free_port()
        for _ in range(3):
            _, stop = self.host(port)
            stop()
        self.assertEqual(len(self.announced), 3)
        self.assertNotIn("[ERROR]", self.shown())

    def test_restarting_after_a_chat(self):
        port = free_port()
        for number in range(2):
            _, stop = self.host(port)
            guest = network.join_chat("127.0.0.1", port, "alex", lambda level, text: None)
            self.assertIsNotNone(guest)
            stop()
            guest.close()
        self.assertEqual(self.shown().count("Connection attempt from 127.0.0.1"), 2)
        self.assertNotIn("[ERROR]", self.shown())

    def test_address_changes_while_waiting(self):
        with mock.patch.object(network, "ADDRESS_CHECK", 0.1), \
                mock.patch.object(network, "is_available", return_value=False):
            port, stop = self.host()
            self.use_adapters()
            self.wait_for(lambda: "[WARNING] No usable network" in self.shown())
            self.use_adapters(ETHERNET)
            self.wait_for(lambda: len(self.announced) == 2)
            stop()
        self.assertEqual(self.announced[-1], (ETHERNET.ip, port))
        self.assertEqual(self.shown().count("No usable network"), 1)

    def test_aborted_connection_does_not_stop_hosting(self):
        real, failed = socket.socket.accept, []

        def accept(server):
            if not failed:
                failed.append(True)
                raise ConnectionResetError("reset")    # windows does this
            return real(server)
        with mock.patch.object(socket.socket, "accept", accept):
            port, _ = self.host()
            guest = network.join_chat("127.0.0.1", port, "alex", self.notify)
        self.assertIsNotNone(guest)
        guest.close()

    def test_wsl_warning(self):
        with mock.patch.object(network, "in_wsl", return_value=True):
            self.host()
        self.assertIn("[WARNING] PyChat is running inside WSL", self.shown())


class HostErrorTests(HostTest):
    def fail(self, port=5050, **options):
        self.assertIsNone(network.host_chat(port, "seb", self.notify, **options))
        self.assertEqual(len(self.notes), 1)
        self.assertIn("[ERROR]", self.notes[0])
        return self.notes[0]

    def test_port_in_use(self):
        with network.open_listener(0, False) as server:
            self.assertIn("already using it", self.fail(server.getsockname()[1]))

    def test_other_listener_errors(self):
        for number, expected in ((errno.EACCES, "the system reserves it"),
                                 (errno.ENOBUFS, "Could not use port 5050")):
            self.notes.clear()
            with mock.patch.object(network, "open_listener", side_effect=OSError(number, "x")):
                self.assertIn(expected, self.fail())

    def test_failed_listener_is_closed(self):
        with network.open_listener(0, False) as server:
            port = server.getsockname()[1]
            with mock.patch.object(socket.socket, "close", autospec=True) as close, \
                    self.assertRaises(OSError) as raised:
                network.open_listener(port, False)
            self.assertEqual(close.call_count, 1)
            socket.socket.close(close.call_args[0][0])
            del raised

    def test_no_network(self):
        self.use_adapters()
        self.assertIn("No usable network connection", self.fail())
        self.assertEqual(self.announced, [])

    def test_chosen_address_is_gone(self):
        self.assertIn("192.0.2.1 is not available", self.fail(address="192.0.2.1"))

    def test_loopback_and_wildcard_cannot_be_shared(self):
        for ip in ("0.0.0.0", "127.0.0.2"):
            self.notes.clear()
            self.fail(address=ip)


class JoinErrorTests(HostTest):
    def join(self, ip="192.168.1.50", error=None):
        self.notes.clear()
        with mock.patch.object(network, "connect", side_effect=error):
            self.assertIsNone(network.join_chat(ip, 5050, "alex", self.notify))
        return self.notes[-1]

    def test_each_problem_has_its_own_explanation(self):
        timeout = self.join(error=TimeoutError())
        self.assertIn("Nothing answered at 192.168.1.50, TCP port 5050", timeout)
        self.assertNotIn("internet", timeout)
        self.assertIn("internet address", self.join("8.8.8.8", TimeoutError()))
        self.assertIn("nothing is hosting", self.join(error=ConnectionRefusedError()))
        self.assertIn("no network path", self.join(error=OSError(errno.EHOSTUNREACH, "x")))

    def test_addresses_that_can_never_work(self):
        for ip in ("0.0.0.0", "224.0.0.1", "255.255.255.255"):
            self.assertIn("not a valid address", self.join(ip, AssertionError("tried anyway")))
        self.assertIn("only uses IPv4", self.join("fe80::1", AssertionError("tried anyway")))


class LogTests(HostTest):
    def test_log_file(self):
        logger = logging.getLogger("pychat")
        old = logger.level, logger.propagate, logging.raiseExceptions
        with tempfile.TemporaryDirectory() as folder:
            path = f"{folder}/pychat.log"
            with mock.patch.object(diagnostics, "LOG_FILE", path):
                handler = diagnostics.start_logging()
            try:
                port, _ = self.host()
                guest = network.join_chat("127.0.0.1", port, "secretname", self.notify)
                network.send_message(guest, "secret text", self.notify)
                guest.close()
                network.join_chat("not an ip", 5050, "alex", self.notify)
            finally:
                logger.removeHandler(handler)
                handler.close()
                logger.level, logger.propagate, logging.raiseExceptions = old
            with open(path, encoding="utf-8") as file:
                text = file.read()
        for expected in (f"LISTENING tcp address=0.0.0.0 port={port} advertised={WIFI.ip}",
                         "CONNECTION_ATTEMPT from=127.0.0.1", "code=INVALID_ADDRESS"):
            self.assertIn(expected, text)
        self.assertNotIn("secret", text)


if __name__ == "__main__":
    unittest.main()

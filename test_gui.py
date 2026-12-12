'''
run with: python -m unittest -v
opens real chat windows (hidden) and makes them talk over 127.0.0.1
'''
import gc
import json
import os
import re
import runpy
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

import gui
import history
import messages
import network
from test_main import free_port, history_in, make_connection, pairs


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.windows = []
        self.addCleanup(self.free_windows)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = history_in(folder.name)
        patch.start()
        self.addCleanup(patch.stop)
        # a real popup would wait forever for someone to click it
        patch = mock.patch.object(gui, "messagebox")
        self.popups = patch.start()
        self.addCleanup(patch.stop)

    def free_windows(self):
        # python must clean up old windows here in the main thread. tk crashes if it happens
        # in a background thread. the real program only ever has one window, so it's safe
        self.windows.clear()
        gc.collect()

    def open(self, username=""):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"no display available: {error}")
        root.withdraw()
        window = gui.ChatWindow(root)
        window.username.insert(0, username)
        self.windows.append(window)
        self.addCleanup(window.close)
        return window

    def pump(self):
        for window in self.windows:
            if not window.closing:
                window.root.update()

    def wait_for(self, ready):
        end = time.time() + 10
        while not ready():
            self.assertLess(time.time(), end, "waited too long")
            self.pump()
            time.sleep(0.01)

    def connect(self, host, guest):
        port = str(free_port())
        for window in (host, guest):
            window.port.delete(0, "end")
            window.port.insert(0, port)
        host.choose("host")
        host.connect()
        self.wait_for(lambda: f"Port: {port}" in self.banner(host))
        guest.choose("join")
        guest.ip.delete(0, "end")
        guest.ip.insert(0, "127.0.0.1")
        guest.connect()
        self.wait_for(lambda: host.state == guest.state == "connected")

    def pair(self):
        host, guest = self.open("seb"), self.open("alex")
        self.connect(host, guest)
        return host, guest

    def type(self, window, text):
        window.composer.insert("end", text)

    def say(self, window, text):
        self.type(window, text)
        window.send()

    def typed(self, window):
        return window.composer.get("1.0", "end-1c")

    def status(self, window):
        return window.status.get("1.0", "end")

    def posts(self, window):
        # (sender, text) for every message in the conversation
        return re.findall(r"^ #\d+  (\w+)(?: \(you\))?  \|  .+\n(.+)$",
                          window.conversation.get("1.0", "end"), re.MULTILINE)

    def banner(self, window):
        return window.banner.cget("text") + " " + window.details.cget("text")

    def page(self, window):
        self.pump()
        pages = {"start": window.start_page, "setup": window.setup_page, "chat": window.chat_page}
        shown = [name for name, page in pages.items() if page.winfo_manager()]
        self.assertEqual(len(shown), 1)
        return shown[0]

    def states(self, window):
        return re.findall(r"^ #\d+  \w+ \(you\).+  \|  (.+)$",
                          window.conversation.get("1.0", "end"), re.MULTILINE)

    def info(self, window, name):
        return window.info[name].cget("text")

    def threads(self):
        return {thread for thread in threading.enumerate() if "(run)" in thread.name
                or "(send_waiting)" in thread.name}


class ChatWindowTests(WindowTest):
    def test_senders_on_screen_and_in_history(self):
        host, guest = self.pair()
        expected = [("seb", "one"), ("seb", "two"), ("alex", "three"), ("seb", "four")]
        for name, text in expected:
            self.say(host if name == "seb" else guest, text)
            self.wait_for(lambda: all((name, text) in self.posts(w) for w in (host, guest)))
        for window in (host, guest):
            self.assertEqual(self.posts(window), expected)
        self.wait_for(lambda: len(history.load_history()) == 8)
        for local, peer in (("seb", "alex"), ("alex", "seb")):
            self.assertEqual(pairs(history.search_history(local=local, peer=peer)), expected)

    def test_simultaneous_messages(self):
        host, guest = self.pair()
        for number in range(20):
            self.say(host, f"ping{number}")
            self.say(guest, f"pong{number}")
        self.wait_for(lambda: len(self.posts(host)) == len(self.posts(guest)) == 40)
        for window in (host, guest):
            for name, word in (("seb", "ping"), ("alex", "pong")):
                self.assertEqual([post for post in self.posts(window) if post[0] == name],
                                 [(name, f"{word}{number}") for number in range(20)])
            self.wait_for(lambda: self.info(window, "Total messages") == "40")
            self.assertEqual(self.info(window, "Messages sent"), "20")
            self.assertEqual(self.info(window, "Messages received"), "20")

    def test_typing_is_kept_when_a_message_arrives(self):
        host, guest = self.pair()
        self.type(host, "half a sent")
        self.say(guest, "interrupting")
        self.wait_for(lambda: self.posts(host))
        self.assertEqual(self.typed(host), "half a sent")
        self.say(host, "ence")
        self.wait_for(lambda: ("seb", "half a sentence") in self.posts(guest))

    def test_invalid_message_is_not_lost(self):
        host, _ = self.pair()
        self.say(host, "x" * 501)
        self.assertEqual(self.typed(host), "x" * 501)
        self.assertIn("[WARNING] Message not sent", self.status(host))
        self.assertEqual(self.info(host, "Messages sent"), "0")
        self.popups.showerror.assert_not_called()

    def test_not_connected(self):
        window = self.open("seb")
        self.assertEqual(str(window.send_button.cget("state")), "disabled")
        self.say(window, "hello?")
        self.assertEqual(self.typed(window), "hello?")
        self.assertIn("[ERROR] Message not sent because you are not connected",
                      self.status(window))

    def test_disconnect_and_reconnect(self):
        host, guest = self.pair()
        self.say(guest, "first")
        self.wait_for(lambda: self.info(host, "Messages received") == "1")
        guest.disconnect()
        self.wait_for(lambda: host.state == guest.state == "idle")
        self.assertIn("[INFO] alex disconnected.", self.status(host))
        self.assertIn("[INFO] Disconnected.", self.status(guest))
        # the last known numbers stay visible, but nothing can be sent
        self.assertEqual(self.info(host, "Status"), "Disconnected")
        self.assertEqual(self.info(host, "Messages received"), "1")
        self.assertEqual(str(host.send_button.cget("state")), "disabled")
        # the conversation stays on screen until the user goes back
        self.assertEqual(self.page(host), "chat")
        self.assertEqual(self.posts(host), [("alex", "first")])
        self.assertIn("Your chat with alex has ended", self.banner(host))
        host.leave_button.invoke()
        self.assertEqual(self.page(host), "setup")
        self.assertEqual(host.username.get(), "seb")

        self.connect(host, guest)
        self.pump()
        self.assertEqual(self.info(host, "Total messages"), "0")
        self.say(host, "second")
        self.wait_for(lambda: ("seb", "second") in self.posts(guest))
        self.wait_for(lambda: len(history.list_sessions("seb", "alex")) == 2)

    def test_only_one_connection_at_a_time(self):
        host, guest = self.pair()
        for window in (host, guest):
            worker = window.worker
            self.assertEqual(self.page(window), "chat")    # the setup form is hidden
            window.connect()
            self.assertIs(window.worker, worker)

    def test_cancel_waiting(self):
        window = self.open("seb")
        window.port.delete(0, "end")
        window.port.insert(0, str(free_port()))
        window.connect()
        self.wait_for(lambda: "Waiting for someone" in self.status(window))
        port = window.port.get()
        self.assertIn(f"Port: {port}", self.banner(window))
        self.assertEqual(str(window.send_button.cget("state")), "disabled")
        self.assertEqual(window.leave_button.cget("text"), "Cancel")
        window.leave_button.invoke()
        self.wait_for(lambda: window.state == "idle")
        self.assertIn("[INFO] Cancelled.", self.status(window))
        self.assertEqual(self.page(window), "setup")
        self.assertEqual((window.username.get(), window.port.get()), ("seb", port))
        self.popups.showerror.assert_not_called()

    def test_bad_form_input(self):
        window = self.open()
        window.connect()
        window.username.insert(0, "seb")
        window.port.insert(0, "abc")
        window.connect()
        window.port.delete(0, "end")
        window.choose("join")
        window.connect()
        self.assertEqual(self.popups.showerror.call_count, 3)
        self.assertEqual(window.state, "idle")

    def test_failed_connection_shows_one_popup(self):
        window = self.open("seb")
        window.choose("join")
        window.ip.insert(0, "127.0.0.1")
        window.port.delete(0, "end")
        window.port.insert(0, str(free_port()))
        window.connect()
        self.wait_for(lambda: window.state == "idle")
        self.popups.showerror.assert_called_once()
        self.assertIn("[ERROR] Connection refused", self.status(window))
        # back on the setup page with everything still filled in, ready to try again
        self.assertEqual(self.page(window), "setup")
        self.assertEqual((window.username.get(), window.ip.get()), ("seb", "127.0.0.1"))
        window.connect()
        self.assertEqual(self.page(window), "chat")
        self.wait_for(lambda: window.state == "idle")

    def test_bad_and_repeated_messages(self):
        window = self.open("seb")
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        window.choose("join")
        window.ip.insert(0, "127.0.0.1")
        window.port.delete(0, "end")
        window.port.insert(0, str(server.getsockname()[1]))
        window.connect()
        sock, _ = server.accept()
        self.addCleanup(sock.close)
        real = json.dumps(messages.create_message("alex", "real")).encode() + b"\n"
        fake = json.dumps(messages.create_message("seb", "fake")).encode() + b"\n"
        sock.sendall(b'{"type": "hello", "username": "alex"}\n' + real + real + fake + b"junk\n")
        self.wait_for(lambda: self.status(window).count("Ignored an invalid message") == 2)
        self.assertEqual(self.posts(window), [("alex", "real")])
        self.assertEqual(self.info(window, "Messages received"), "1")
        self.popups.showerror.assert_not_called()


class StateTests(WindowTest):
    def silent_peer(self):
        # a window connected to a peer that only does what the test says
        window = self.open("seb")
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        window.choose("join")
        window.ip.insert(0, "127.0.0.1")
        window.port.insert(0, str(server.getsockname()[1]))
        window.connect()
        sock, _ = server.accept()
        self.addCleanup(sock.close)
        sock.sendall(b'{"type": "hello", "username": "alex"}\n')
        self.wait_for(lambda: window.state == "connected")
        return window, sock

    def test_delivered(self):
        host, guest = self.pair()
        for number in range(5):
            self.say(host, f"a{number}")
            self.say(guest, f"b{number}")
        for window in (host, guest):
            self.wait_for(lambda: self.states(window) == ["Delivered"] * 5)
            # changing the states must not damage the messages
            self.wait_for(lambda: len(self.posts(window)) == 10)

    def test_sending_is_shown_immediately(self):
        window, _ = self.silent_peer()
        self.say(window, "hi")
        self.assertEqual(self.states(window), ["Sending"])
        self.wait_for(lambda: self.states(window) == ["Sent"])

    def test_unconfirmed_then_delivered(self):
        with mock.patch.object(network, "ACK_TIMEOUT", 0.1):
            window, sock = self.silent_peer()
            window.connection.sock.settimeout(0.1)
            # let the listener pick up the shorter timeout
            sock.sendall(json.dumps(messages.create_message("alex", "x")).encode() + b"\n")
            self.say(window, "hi")
            self.wait_for(lambda: self.states(window) == ["Unconfirmed"])
        (message_id,) = window.connection.states
        sock.sendall(json.dumps(messages.create_ack(message_id)).encode() + b"\n")
        self.wait_for(lambda: self.states(window) == ["Delivered"])

    def test_connection_ends(self):
        window, sock = self.silent_peer()
        self.say(window, "hi")
        self.wait_for(lambda: self.states(window) == ["Sent"])
        sock.close()
        self.wait_for(lambda: window.state == "idle" and self.states(window) == ["Unconfirmed"])
        self.assertEqual(self.typed(window), "")    # it may have arrived, so don't offer it again

    def test_not_sent_gives_the_text_back(self):
        window, _ = self.silent_peer()
        window.connection.close()     # before the window has noticed
        self.say(window, "hi")
        self.wait_for(lambda: self.states(window) == ["Not sent"])
        self.assertEqual(self.typed(window), "hi")
        self.wait_for(lambda: window.state == "idle")
        self.assertEqual(history.load_history(), [])

    def test_sent_after_the_worker_finished(self):
        window, _ = self.silent_peer()
        window.connection.close()
        window.worker.thread.join(5)
        self.say(window, "hi")
        self.wait_for(lambda: window.state == "idle" and self.states(window) == ["Not sent"])


class PageTests(WindowTest):
    def test_choosing_host_or_join(self):
        window = self.open()
        self.assertEqual(self.page(window), "start")
        for mode, other, button, has_ip in (("host", "join", "Start hosting", False),
                                            ("join", "host", "Connect", True)):
            window.cards[mode].invoke()
            self.assertEqual(self.page(window), "setup")
            self.assertEqual(window.connect_button.cget("text"), button)
            self.assertEqual(bool(window.ip.winfo_manager()), has_ip)
            self.assertEqual(bool(window.ip_label.winfo_manager()), has_ip)
            window.back_to_start()
            self.assertEqual(self.page(window), "start")
            # only the last choice is highlighted
            self.assertIn("Chosen", str(window.cards[mode].cget("style")))
            self.assertNotIn("Chosen", str(window.cards[other].cget("style")))

    def test_going_back_keeps_what_was_entered(self):
        window = self.open("seb")
        window.choose("join")
        window.ip.insert(0, "1.2.3.4")
        window.port.insert(0, "6000")
        window.back_to_start()
        window.choose("host")
        window.back_to_start()
        window.choose("join")
        self.assertEqual((window.username.get(), window.ip.get(), window.port.get()),
                         ("seb", "1.2.3.4", "6000"))

    def test_port_hint(self):
        window = self.open("seb")
        hint = window.port_hint
        self.assertEqual(hint.cget("text"), "5050 (default)")
        self.assertEqual((hint.winfo_manager(), window.port.get()), ("place", ""))
        window.port.insert(0, "6")
        self.assertEqual(hint.winfo_manager(), "")
        window.port.delete(0, "end")
        self.assertEqual((hint.winfo_manager(), window.port.get()), ("place", ""))

    def test_empty_port_means_default(self):
        window = self.open("seb")
        for mode, function in (("host", "host_chat"), ("join", "join_chat")):
            window.choose(mode)
            window.ip.delete(0, "end")
            window.ip.insert(0, "1.2.3.4")
            with mock.patch.object(gui, function, return_value=None) as start:
                window.connect()
                self.wait_for(lambda: window.state == "idle")
            expected = (5050, "seb") if mode == "host" else ("1.2.3.4", 5050, "seb")
            self.assertEqual(start.call_args[0][:len(expected)], expected)

    def test_waiting_details_are_separate(self):
        window = self.open("seb")
        port = free_port()
        window.choose("host")
        window.port.insert(0, str(port))
        window.connect()
        self.wait_for(lambda: window.banner.cget("text") == "Waiting for someone to join")
        self.assertEqual(self.info(window, "Your name"), "seb")    # known before connecting
        self.assertRegex(window.details.cget("text"), rf"^IP: [\d.]+  \|  Port: {port}$")
        window.leave_button.invoke()
        self.wait_for(lambda: window.state == "idle")
        self.assertEqual(window.details.cget("text"), "")

    def test_connection_status(self):
        window = self.open("seb")
        shown = lambda: window.state_label.cget("text")
        self.assertEqual(shown(), "Not connected")

        # joining: connecting, then not connected by the time the error popup opens
        window.choose("join")
        window.ip.insert(0, "1.2.3.4")
        during = []
        self.popups.showerror.side_effect = lambda *args, **kwargs: during.append(shown())

        def time_out(ip, port, username, notify, cancel):
            notify("ERROR", "Connection timed out.")
        with mock.patch.object(gui, "join_chat", side_effect=time_out):
            window.connect()
            self.assertEqual(shown(), "Connecting...")
            self.wait_for(lambda: window.state == "idle")
        self.assertEqual(during, ["Not connected"])
        self.assertEqual(shown(), "Not connected")

        # hosting: waiting until someone joins, and not connected once they leave
        window.choose("host")
        window.port.insert(0, str(free_port()))
        window.connect()
        self.assertEqual(shown(), "Waiting for someone to join")
        window.leave_button.invoke()
        self.wait_for(lambda: window.state == "idle")
        guest = self.open("alex")
        self.connect(window, guest)
        self.assertEqual(shown(), "Connected to alex")
        self.assertEqual(guest.state_label.cget("text"), "Connected to seb")
        guest.leave_button.invoke()
        self.wait_for(lambda: window.state == "idle")
        self.assertEqual(shown(), "Not connected")

    def test_hiding_info(self):
        host, guest = self.pair()
        host.info_button.invoke()
        self.assertEqual(host.info_box.winfo_manager(), "")
        self.assertEqual(host.info_button.cget("text"), "Show info")
        self.say(guest, "hi")
        self.wait_for(lambda: self.info(host, "Messages received") == "1")    # still updating
        host.info_button.invoke()
        self.assertEqual(host.info_box.winfo_manager(), "pack")
        self.assertEqual(host.info_button.cget("text"), "Hide info")

    def test_history_from_the_first_page(self):
        window = self.open()
        window.open_history()
        self.assertTrue(window.history.window.winfo_exists())
        self.assertEqual(self.page(window), "start")


class ShutdownTests(WindowTest):
    def check_closed(self, window):
        worker = window.worker
        start = time.time()
        window.close()
        self.assertLess(time.time() - start, 2)
        if worker:
            self.assertFalse(worker.thread.is_alive())

    def test_close_while_idle(self):
        self.check_closed(self.open("seb"))

    def test_close_while_waiting(self):
        window, port = self.open("seb"), free_port()
        window.port.delete(0, "end")
        window.port.insert(0, str(port))
        window.connect()
        self.wait_for(lambda: "Waiting for someone" in self.status(window))
        self.check_closed(window)
        with socket.socket() as server:
            server.bind(("", port))    # fails if the window left its socket open

    def test_close_while_connected(self):
        host, guest = self.pair()
        self.check_closed(host)
        self.assertEqual(host.connection.sock.fileno(), -1)
        self.wait_for(lambda: guest.state == "idle")
        self.assertIn("[INFO] seb disconnected.", self.status(guest))
        self.check_closed(guest)
        self.assertEqual(self.threads(), set())

    def test_ctrl_c_closes_the_window(self):
        window = self.open("seb")
        window.interrupted = True    # what main() does when ctrl+c is pressed
        self.wait_for(lambda: window.closing)


class HistoryWindowTests(WindowTest):
    def test_browse_search_and_delete_while_disconnected(self):
        first, second = make_connection(), make_connection()
        for connection, name, text in ((first, "seb", "apples"), (second, "alex", "oranges"),
                                       (make_connection(peer="sam"), "sam", "apples too")):
            history.save_history(messages.create_message(name, text), connection)
        with open(history.LEGACY_FILE, "w") as file:
            file.write(json.dumps(messages.create_message("seb", "old apples")) + "\n")

        self.open().open_history()
        window = self.windows[0].history

        def shown():
            self.pump()
            return re.findall(r"\n(.+)$", "\n" + window.text.get("1.0", "end"), re.MULTILINE)[1::2]

        def choose(**wanted):
            window.tree.selection_set([row for row, choice in window.rows.items()
                                       if choice == wanted])
        self.assertEqual(sorted(shown()), ["apples", "apples too", "old apples", "oranges"])
        choose(local="seb", peer="alex")
        self.assertEqual(shown(), ["apples", "oranges"])
        choose(local="seb", peer="alex", session=second.session)
        self.assertEqual(shown(), ["oranges"])
        choose(local="", peer="")
        self.assertEqual(shown(), ["old apples"])
        choose()
        window.search.insert(0, "APPLES")
        window.show()
        self.assertEqual(sorted(shown()), ["apples", "apples too", "old apples"])

        # deleting asks first, and says what will be deleted
        choose(local="seb", peer="alex")
        self.pump()
        self.popups.askyesno.return_value = False
        window.delete()
        self.assertIn("all 2 saved message(s)", self.popups.askyesno.call_args[0][1])
        self.assertIn("seb with alex", self.popups.askyesno.call_args[0][1])
        self.assertEqual(len(history.load_history()), 4)
        self.popups.askyesno.return_value = True
        window.delete()
        self.assertEqual(sorted(shown()), ["apples too", "old apples"])

    def test_unreadable_history(self):
        with mock.patch.object(gui, "load_history", side_effect=PermissionError("locked")):
            self.open().open_history()
        self.popups.showerror.assert_called_once()


class EntryPointTests(unittest.TestCase):
    # pychat.py opens the window, pychat_cli.py the terminal, and importing either opens nothing
    def test_importing_starts_nothing(self):
        folder = os.path.dirname(os.path.abspath(gui.__file__))
        code = "import pychat, pychat_cli, gui; print(pychat.main is gui.main)"
        result = subprocess.run([sys.executable, "-c", code], cwd=folder, capture_output=True,
                                text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "True")    # no menu was printed

    def test_pychat_py_opens_the_window(self):
        folder = os.path.dirname(os.path.abspath(gui.__file__))
        with mock.patch.object(gui, "main") as window:
            runpy.run_path(os.path.join(folder, "pychat.py"), run_name="__main__")
        window.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

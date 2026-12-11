'''
run with: python -m unittest -v
the last class starts real copies of the chat and makes them talk over 127.0.0.1
'''
import _thread
import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import display
import history
import main
import messages
import network

PROGRAM = os.path.abspath(main.__file__)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def find_messages(output):
    # list the (sender, text) of every message shown on screen, in order
    return re.findall(r"^(\w+) \| .+ at .+\n  (.+)$", output, re.MULTILINE)


def pairs(messages):
    # the same list, but for saved messages
    return [(message["username"], message["text"]) for message in messages]


class TempFolderTest(unittest.TestCase):
    # run each test in its own folder so real chat history is never touched
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        path = os.path.join(self.folder.name, "history.txt")
        patch = mock.patch.object(history, "HISTORY_FILE", path)
        patch.start()
        self.addCleanup(patch.stop)
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)


class MessageTests(unittest.TestCase):
    def test_good_messages(self):
        for text in ("hi", "x" * 500, "héllo 你好 👋🏽 👨‍👩‍👧"):
            message = messages.create_message("seb", text)
            self.assertEqual(messages.check_message(message)["text"], text)

    def test_ids_are_unique(self):
        ids = {messages.create_message("seb", "ok")["id"] for _ in range(100)}
        self.assertEqual(len(ids), 100)

    def test_bad_outgoing(self):
        for username, text in (("seb", ""), ("seb", "   "), ("", "hi"), ("seb", "x" * 501),
                               ("s" * 31, "hi"), ("seb", "\x1b[2J")):
            with self.assertRaises(ValueError):
                messages.create_message(username, text)

    def test_bad_incoming(self):
        good = messages.create_message("seb", "hi")
        for field, value in (("type", "x"), ("id", None), ("id", "abc"), ("username", 5),
                             ("text", ["hi"]), ("text", "\ud800"), ("text", "a\nb"),
                             ("timestamp", 1), ("timestamp", "yesterday"),
                             ("timestamp", "2026-01-01T00:00:00"),
                             ("timestamp", "0001-01-01T00:00:00+14:00")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                messages.check_message({**good, field: value})
        for value in (None, [], "hi", {}):
            with self.assertRaises(ValueError):
                messages.check_message(value)

    def test_bad_json(self):
        for line in (b"", b"{", b"\xff\xfe", b"[" * 8000):
            with self.assertRaises(ValueError):
                messages.read_json(line)

    def test_largest_message_fits(self):
        message = messages.create_message("👋" * 30, "👋" * 500)
        self.assertLess(len(json.dumps(message)), network.MAX_LINE_BYTES)


class SocketTests(TempFolderTest):
    def pair(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        connection = network.Connection(left)
        connection.peer = "alex"
        return connection, right

    def run_receiver(self, data):
        connection, other = self.pair()
        sender = threading.Thread(target=lambda: (other.sendall(data), other.close()))
        sender.start()
        network.receive_messages(connection)
        sender.join()
        return self.output.getvalue()

    def test_split_and_joined_lines(self):
        connection, other = self.pair()
        other.sendall(b"one\ntwo\nth")
        self.assertEqual(connection.read_line(), b"one")
        self.assertEqual(connection.read_line(), b"two")
        for byte in (b"r", b"e", b"e", b"\n"):
            other.sendall(byte)
        self.assertEqual(connection.read_line(), b"three")
        other.close()
        self.assertIsNone(connection.read_line())

    def test_too_much_data(self):
        self.assertIn("too much data", self.run_receiver(b"x" * 20000))

    def test_bad_then_good_message(self):
        good = json.dumps(messages.create_message("alex", "still works")).encode() + b"\n"
        fake = json.dumps(messages.create_message("seb", "pretending")).encode() + b"\n"
        output = self.run_receiver(b"garbage\n" + fake + good)
        self.assertEqual(output.count("ignored a bad message"), 2)
        self.assertIn("still works", output)
        self.assertNotIn("pretending", output)

    def test_repeated_messages(self):
        # same id counts once, same text with different ids counts twice
        first = json.dumps(messages.create_message("alex", "ok")).encode() + b"\n"
        second = json.dumps(messages.create_message("alex", "ok")).encode() + b"\n"
        self.run_receiver(first + first + second)
        self.assertEqual(len(history.load_history()), 2)

    def test_quiet_connection_stays_open(self):
        connection, other = self.pair()
        connection.sock.settimeout(0.1)
        listener = threading.Thread(target=network.receive_messages, args=(connection,))
        listener.start()
        time.sleep(0.5)
        self.assertFalse(connection.closed.is_set())
        connection.close()
        listener.join(timeout=2)
        self.assertFalse(listener.is_alive())
        self.assertNotIn("disconnected", self.output.getvalue())

    def test_connection_errors(self):
        self.assertIsNone(network.join_chat("127.0.0.1", free_port(), "seb"))
        self.assertIn("refused", self.output.getvalue())
        self.assertIsNone(network.join_chat("not an ip", 5050, "seb"))
        self.assertIn("not a valid address", self.output.getvalue())
        with mock.patch.object(network, "connect", side_effect=TimeoutError):
            self.assertIsNone(network.join_chat("192.0.2.1", 5050, "seb"))
        self.assertIn("no answer", self.output.getvalue())

    def test_port_in_use(self):
        with socket.socket() as server:
            server.bind(("", 0))
            server.listen()
            self.assertIsNone(network.host_chat(server.getsockname()[1], "seb"))
        self.assertIn("already be in use", self.output.getvalue())

    def test_same_username_is_rejected(self):
        # matching names would make it impossible to tell who sent what
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        right.sendall(b'{"type": "hello", "username": "Seb"}\n')
        with self.assertRaisesRegex(ValueError, "same name"):
            network.start_connection(left, "seb")
        self.assertEqual(left.fileno(), -1)

    def test_slow_greeting_times_out(self):
        # sending one byte at a time must not keep the host busy forever
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        done = threading.Event()

        def drip():
            while not done.is_set():
                try:
                    right.sendall(b"x")
                except OSError:
                    return
                time.sleep(0.05)
        sender = threading.Thread(target=drip)
        sender.start()
        with mock.patch.object(network, "SOCKET_TIMEOUT", 0.5), self.assertRaises(TimeoutError):
            network.start_connection(left, "seb")
        done.set()
        sender.join()


class DisplayTests(TempFolderTest):
    def test_show_keeps_typing_line_and_prompt(self):
        def typing():
            display.show("news")     # something arrives while input() is waiting
            return "hello"
        with mock.patch("builtins.input", side_effect=typing):
            self.assertEqual(display.ask("You > "), "hello")
        display.show("later")
        self.assertEqual(self.output.getvalue(), "You > \nnews\nYou > later\n")

    def test_header_uses_the_message_sender(self):
        for _ in range(2):
            display.show(display.format_message(messages.create_message("seb", "same")))
        self.assertEqual(find_messages(self.output.getvalue()), [("seb", "same")] * 2)


class CtrlCTests(TempFolderTest):
    # ctrl+c must end the whole program. input() has no answers left after ctrl+c, so
    # going back to any prompt makes the test fail
    def run_program(self, *answers):
        threads = threading.active_count()
        with mock.patch("builtins.input", side_effect=list(answers)):
            main.main()
        self.assertTrue(self.output.getvalue().endswith("goodbye!\n"))
        self.assertEqual(threading.active_count(), threads)

    def run_until_ctrl_c(self, ready, *answers):
        # press ctrl+c for real once the program is waiting on the network
        pressed = []

        def press():
            end = time.time() + 10
            while not ready() and time.time() < end:
                time.sleep(0.02)
            time.sleep(0.4)
            pressed.append(time.time())
            _thread.interrupt_main()
        presser = threading.Thread(target=press)
        presser.start()
        with mock.patch("builtins.input", side_effect=list(answers)):
            main.main()
        presser.join()
        self.assertLess(time.time() - pressed[0], 2, "ctrl+c took too long")
        self.assertTrue(self.output.getvalue().endswith("goodbye!\n"))

    def shown(self, text):
        return lambda: text in self.output.getvalue()

    def silent_server(self):
        server = socket.socket()
        self.addCleanup(server.close)
        server.bind(("127.0.0.1", 0))
        server.listen()
        return server, str(server.getsockname()[1])

    def test_at_every_menu_prompt(self):
        for answers in ([], ["seb"], ["seb", "1"], ["seb", "2"], ["seb", "2", "127.0.0.1"]):
            with self.subTest(answers=answers):
                self.run_program(*answers, KeyboardInterrupt)

    def test_waiting_for_a_peer(self):
        port = free_port()
        self.run_until_ctrl_c(self.shown("waiting for someone"), "seb", "1", str(port))
        with socket.socket() as server:
            server.bind(("", port))     # fails if the program left its socket open

    def test_host_greeting_a_silent_peer(self):
        port, peer = free_port(), socket.socket()
        self.addCleanup(peer.close)

        def ready():
            if "waiting for someone" not in self.output.getvalue():
                return False
            peer.connect(("127.0.0.1", port))
            return True
        self.run_until_ctrl_c(ready, "seb", "1", str(port))

    def test_connecting(self):
        # make the connection look like it never finishes
        def never_ready(read, write, error, timeout):
            time.sleep(timeout)
            return [], [], []
        _, port = self.silent_server()
        with mock.patch("select.select", never_ready):
            self.run_until_ctrl_c(self.shown("connecting to"), "seb", "2", "127.0.0.1", port)

    def test_joining_a_silent_host(self):
        server, port = self.silent_server()
        self.run_until_ctrl_c(self.shown("connecting to"), "seb", "2", "127.0.0.1", port)
        sock, _ = server.accept()
        with sock:
            while sock.recv(100):   # ends only once the program closes its side
                pass

    def chat_program(self, *answers):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        connection = network.Connection(left)
        connection.peer = "alex"
        with mock.patch.object(main, "host_chat", return_value=connection):
            self.run_program("seb", "1", "5050", *answers)
        self.assertTrue(connection.closed.is_set())
        self.assertEqual(right.recv(10), b"")

    def test_chatting(self):
        self.chat_program(KeyboardInterrupt)

    def test_confirming_clear(self):
        message = messages.create_message("seb", "keep me")
        history.save_history(message)
        self.chat_program("/clear", KeyboardInterrupt)
        self.assertEqual(history.load_history(), [message])


class HistoryTests(TempFolderTest):
    def test_no_duplicates(self):
        message = messages.create_message("seb", "hi")
        history.save_history(message)
        history.save_history(message)
        self.assertEqual(history.load_history(), [message])

    def test_damaged_file(self):
        with open(history.HISTORY_FILE, "wb") as file:
            file.write(b'\xff\xfe\n{"id": "cut off')
        message = messages.create_message("seb", "after the crash")
        history.save_history(message)
        self.assertEqual(history.load_history(), [message])

    def test_storage_error(self):
        with mock.patch("builtins.open", side_effect=PermissionError("locked")):
            network.save_message(messages.create_message("seb", "hi"))
            main.view_history()
        self.assertIn("could not save history", self.output.getvalue())
        self.assertIn("could not read history", self.output.getvalue())

    def test_commands(self):
        history.save_history(messages.create_message("seb", "Hello there"))
        history.save_history(messages.create_message("alex", "bye"))
        for command, shown, hidden in (("/search hello", "Hello there", "bye"),
                                       ("/user ALEX", "bye", "Hello there")):
            self.output.seek(0)
            self.output.truncate()
            self.assertEqual(main.handle_command(command), "skip")
            self.assertIn(shown, self.output.getvalue())
            self.assertNotIn(hidden, self.output.getvalue())
        with mock.patch("builtins.input", return_value=""):
            main.handle_command("/clear")
        self.assertEqual(len(history.load_history()), 2)
        with mock.patch("builtins.input", return_value="yes"):
            main.handle_command("/clear")
        self.assertEqual(history.load_history(), [])
        self.assertEqual(main.handle_command("/quit"), "quit")
        self.assertEqual(main.handle_command("/nope"), "skip")
        self.assertEqual(main.handle_command("hi"), "send")


class User:
    # one running copy of the chat
    def __init__(self, folder, *lines):
        self.history = os.path.join(folder, "chat_history.txt")
        self.output = ""
        self.process = subprocess.Popen(
            [sys.executable, "-u", "-X", "utf8", PROGRAM], cwd=folder, encoding="utf-8",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()
        for line in lines:
            self.type(line)

    def read(self):
        while char := self.process.stdout.read(1):
            self.output += char

    def type(self, line):
        self.process.stdin.write(f"{line}\n")
        self.process.stdin.flush()

    def wait_for(self, text, count=1):
        end = time.time() + 15
        while time.time() < end:
            if self.output.count(text) >= count:
                return
            time.sleep(0.05)
        raise AssertionError(f"never saw {text!r} in:\n{self.output}")

    def saved(self):
        with mock.patch.object(history, "HISTORY_FILE", self.history):
            return history.load_history()

    def shown(self):
        return find_messages(self.output)

    def stop(self):
        self.process.kill()
        self.process.wait()
        self.reader.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()


class TwoUserTests(unittest.TestCase):
    def start(self, name, *lines):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        user = User(folder.name, name, *lines)
        self.addCleanup(user.stop)
        return user

    def connect(self, port):
        host = self.start("seb", "1", port)
        host.wait_for("waiting for someone")
        guest = self.start("alex", "2", "127.0.0.1", port)
        host.wait_for("connected to alex")
        guest.wait_for("connected to seb")
        return host, guest

    def test_conversation(self):
        host, guest = self.connect(free_port())
        host.type("héllo 你好 👋")
        guest.wait_for("héllo 你好 👋")
        for _ in range(2):
            guest.type("same thing")
        host.wait_for("same thing", 2)
        host.type("x" * 501)
        host.wait_for("cannot be longer than 500")

        # both users send at the same time
        def flood(user, word):
            for number in range(30):
                user.type(f"{word}-{number}.")
        threads = [threading.Thread(target=flood, args=pair)
                   for pair in ((host, "ping"), (guest, "pong"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        # wait until each side has shown everything it sent and received
        for user in (host, guest):
            user.wait_for("ping-29.")
            user.wait_for("pong-29.")

        for user in (host, guest):
            user.type("/quit")
        for user in (host, guest):
            user.process.wait(timeout=10)
            self.assertNotIn("Traceback", user.output)
            user.reader.join(timeout=5)
            # the two users may see a different order, but each sender's messages stay in order
            for name, word in (("seb", "ping"), ("alex", "pong")):
                expected = [(name, f"{word}-{number}.") for number in range(30)]
                for shown in (user.shown(), pairs(user.saved())):
                    self.assertEqual([m for m in shown if m[1].startswith(word)], expected)
        first, second = host.saved(), guest.saved()
        self.assertEqual(len(first), 63)
        self.assertEqual({m["id"] for m in first}, {m["id"] for m in second})

    def check_senders(self, users, expected):
        # the screen and the saved history must both show who really sent each message
        for user in users:
            user.wait_for(expected[-1][1])
            user.type("/quit")
        for user in users:
            user.process.wait(timeout=10)
            user.reader.join(timeout=5)
            self.assertEqual(user.shown(), expected)
            self.assertEqual(pairs(user.saved()), expected)
            self.assertIn("You > ", user.output)
            self.assertNotIn("[alex] >", user.output)
            self.assertNotIn("[seb] >", user.output)

    def test_consecutive_messages_show_sender(self):
        users = host, guest = self.connect(free_port())
        for word in ("one", "two", "three"):
            host.type(word)
        guest.wait_for("three")
        for word in ("four", "five", "six"):
            guest.type(word)
        self.check_senders(users, [("seb", "one"), ("seb", "two"), ("seb", "three"),
                                   ("alex", "four"), ("alex", "five"), ("alex", "six")])

    def test_alternating_messages_show_sender(self):
        users = host, guest = self.connect(free_port())
        expected = []
        for number in range(3):
            for sender, other, name in ((host, guest, "seb"), (guest, host, "alex")):
                text = f"turn-{number}-{name}"
                sender.type(text)
                other.wait_for(text)
                expected.append((name, text))
        self.check_senders(users, expected)

    def test_message_during_clear_keeps_the_question(self):
        host, guest = self.connect(free_port())
        host.type("/clear")
        host.wait_for("type yes to confirm")
        guest.type("surprise")
        host.wait_for("surprise")
        host.wait_for("type yes to confirm", 2)
        host.type("")
        host.wait_for("history was not cleared")
        self.assertEqual(pairs(host.saved()), [("alex", "surprise")])

    def test_abrupt_disconnect_and_restart(self):
        port = free_port()
        host, guest = self.connect(port)
        host.type("before")
        guest.wait_for("before")
        guest.process.kill()
        host.wait_for("press enter to go back")
        host.type("")
        host.wait_for("not connected", 2)

        # host again on the same port and have someone new join
        host.type("1")
        host.type(port)
        host.wait_for("waiting for someone", 2)
        guest = self.start("alex", "2", "127.0.0.1", port)
        host.wait_for("connected to alex", 2)
        host.type("after")
        guest.wait_for("after")

        # a third user can't get in
        third = self.start("sam", "2", "127.0.0.1", port)
        third.wait_for("refused")

        # when the host quits, the other user is told
        host.type("/quit")
        self.assertEqual(host.process.wait(timeout=10), 0)
        guest.wait_for("seb disconnected")
        host.wait_for("goodbye!")
        self.assertEqual([m["text"] for m in host.saved()], ["before", "after"])

    def test_bad_client_does_not_stop_host(self):
        port = free_port()
        host = self.start("seb", "1", port)
        host.wait_for("waiting for someone")
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.sendall(b"GET / HTTP/1.1\r\n\r\n")
            host.wait_for("ignored a bad connection")
        guest = self.start("alex", "2", "127.0.0.1", port)
        guest.wait_for("connected to seb")


if __name__ == "__main__":
    unittest.main()

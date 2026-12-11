'''
run with: python -m unittest -v
the last class starts real copies of the chat and makes them talk over 127.0.0.1
'''
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import main

PROGRAM = os.path.abspath(main.__file__)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class TempFolderTest(unittest.TestCase):
    # run each test in its own folder so real chat history is never touched
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        path = os.path.join(self.folder.name, "history.txt")
        patch = mock.patch.object(main, "HISTORY_FILE", path)
        patch.start()
        self.addCleanup(patch.stop)
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)


class MessageTests(unittest.TestCase):
    def test_good_messages(self):
        for text in ("hi", "x" * 500, "héllo 你好 👋🏽 👨‍👩‍👧"):
            message = main.create_message("seb", text)
            self.assertEqual(main.check_message(message)["text"], text)

    def test_ids_are_unique(self):
        ids = {main.create_message("seb", "ok")["id"] for _ in range(100)}
        self.assertEqual(len(ids), 100)

    def test_bad_outgoing(self):
        for username, text in (("seb", ""), ("seb", "   "), ("", "hi"), ("seb", "x" * 501),
                               ("s" * 31, "hi"), ("seb", "\x1b[2J")):
            with self.assertRaises(ValueError):
                main.create_message(username, text)

    def test_bad_incoming(self):
        good = main.create_message("seb", "hi")
        for field, value in (("type", "x"), ("id", None), ("id", "abc"), ("username", 5),
                             ("text", ["hi"]), ("text", "\ud800"), ("text", "a\nb"),
                             ("timestamp", 1), ("timestamp", "yesterday"),
                             ("timestamp", "2026-01-01T00:00:00"),
                             ("timestamp", "0001-01-01T00:00:00+14:00")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                main.check_message({**good, field: value})
        for value in (None, [], "hi", {}):
            with self.assertRaises(ValueError):
                main.check_message(value)

    def test_bad_json(self):
        for line in (b"", b"{", b"\xff\xfe", b"[" * 8000):
            with self.assertRaises(ValueError):
                main.read_json(line)

    def test_largest_message_fits(self):
        message = main.create_message("👋" * 30, "👋" * 500)
        self.assertLess(len(json.dumps(message)), main.MAX_LINE_BYTES)


class SocketTests(TempFolderTest):
    def pair(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        connection = main.Connection(left)
        connection.peer = "alex"
        return connection, right

    def run_receiver(self, data):
        connection, other = self.pair()
        sender = threading.Thread(target=lambda: (other.sendall(data), other.close()))
        sender.start()
        main.receive_messages(connection, "> ")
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
        good = json.dumps(main.create_message("alex", "still works")).encode() + b"\n"
        fake = json.dumps(main.create_message("seb", "pretending")).encode() + b"\n"
        output = self.run_receiver(b"garbage\n" + fake + good)
        self.assertEqual(output.count("ignored a bad message"), 2)
        self.assertIn("still works", output)
        self.assertNotIn("pretending", output)

    def test_repeated_messages(self):
        # same id counts once, same text with different ids counts twice
        first = json.dumps(main.create_message("alex", "ok")).encode() + b"\n"
        second = json.dumps(main.create_message("alex", "ok")).encode() + b"\n"
        self.run_receiver(first + first + second)
        self.assertEqual(len(main.load_history()), 2)

    def test_quiet_connection_stays_open(self):
        connection, other = self.pair()
        connection.sock.settimeout(0.1)
        listener = threading.Thread(target=main.receive_messages, args=(connection, "> "))
        listener.start()
        time.sleep(0.5)
        self.assertFalse(connection.closed.is_set())
        connection.close()
        listener.join(timeout=2)
        self.assertFalse(listener.is_alive())
        self.assertNotIn("disconnected", self.output.getvalue())

    def test_connection_errors(self):
        self.assertIsNone(main.join_chat("127.0.0.1", free_port(), "seb"))
        self.assertIn("refused", self.output.getvalue())
        self.assertIsNone(main.join_chat("not an ip", 5050, "seb"))
        self.assertIn("not a valid address", self.output.getvalue())
        with mock.patch("socket.create_connection", side_effect=TimeoutError):
            self.assertIsNone(main.join_chat("192.0.2.1", 5050, "seb"))
        self.assertIn("no answer", self.output.getvalue())

    def test_port_in_use(self):
        with socket.socket() as server:
            server.bind(("", 0))
            server.listen()
            self.assertIsNone(main.host_chat(server.getsockname()[1], "seb"))
        self.assertIn("already be in use", self.output.getvalue())

    def test_cancel_waiting(self):
        # pretend ctrl+c is pressed while the host waits, then quit from the menu
        answers = ["seb", "1", str(free_port()), "3"]
        with mock.patch("socket.socket.accept", side_effect=KeyboardInterrupt), \
                mock.patch("builtins.input", side_effect=answers):
            main.main()
        self.assertIn("cancelled", self.output.getvalue())

    def test_ctrl_c_in_chat_closes_everything(self):
        connection, other = self.pair()
        with mock.patch("builtins.input", side_effect=KeyboardInterrupt):
            self.assertTrue(main.chat(connection, "seb"))
        self.assertTrue(connection.closed.is_set())
        self.assertEqual(other.recv(10), b"")


class HistoryTests(TempFolderTest):
    def test_no_duplicates(self):
        message = main.create_message("seb", "hi")
        main.save_history(message)
        main.save_history(message)
        self.assertEqual(main.load_history(), [message])

    def test_damaged_file(self):
        with open(main.HISTORY_FILE, "wb") as history:
            history.write(b'\xff\xfe\n{"id": "cut off')
        message = main.create_message("seb", "after the crash")
        main.save_history(message)
        self.assertEqual(main.load_history(), [message])

    def test_storage_error(self):
        with mock.patch("builtins.open", side_effect=PermissionError("locked")):
            self.assertFalse(main.save_history(main.create_message("seb", "hi")))
            main.view_history()
        self.assertIn("could not save history", self.output.getvalue())

    def test_commands(self):
        main.save_history(main.create_message("seb", "Hello there"))
        main.save_history(main.create_message("alex", "bye"))
        for command, shown, hidden in (("/search hello", "Hello there", "bye"),
                                       ("/user ALEX", "bye", "Hello there")):
            self.output.seek(0)
            self.output.truncate()
            self.assertEqual(main.handle_command(command), "skip")
            self.assertIn(shown, self.output.getvalue())
            self.assertNotIn(hidden, self.output.getvalue())
        with mock.patch("builtins.input", return_value=""):
            main.handle_command("/clear")
        self.assertEqual(len(main.load_history()), 2)
        with mock.patch("builtins.input", return_value="yes"):
            main.handle_command("/clear")
        self.assertEqual(main.load_history(), [])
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
        with mock.patch.object(main, "HISTORY_FILE", self.history):
            return main.load_history()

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
        first, second = host.saved(), guest.saved()
        self.assertEqual(len(first), 63)
        self.assertEqual({m["id"] for m in first}, {m["id"] for m in second})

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

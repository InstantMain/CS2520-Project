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
import messages
import network
import pychat_cli

PROGRAM = os.path.abspath(pychat_cli.__file__)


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


def history_in(folder):
    # use the saved history in this folder instead of the real one
    return mock.patch.multiple(history, HISTORY_FOLDER=os.path.join(folder, "chat_history"),
                               LEGACY_FILE=os.path.join(folder, "chat_history.txt"))


def make_connection(sock=None, username="seb", peer="alex"):
    # a connection that has already finished trading usernames
    if sock is None:
        sock = mock.Mock()
        sock.recv.return_value = b""    # like a socket the other side has closed
    connection = network.Connection(sock)
    connection.begin(username, peer)
    return connection


def plain(records):
    # saved messages without the history fields, to compare with the originals
    return [messages.check_message(record) for record in records]


class TempFolderTest(unittest.TestCase):
    # run each test in its own folder so real chat history is never touched
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patch = history_in(self.folder.name)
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
        return make_connection(left), right

    def run_receiver(self, data):
        connection, other = self.pair()
        sender = threading.Thread(target=lambda: (other.sendall(data), other.close()))
        sender.start()
        pychat_cli.listen(connection)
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
        self.assertEqual(output.count("[WARNING] Ignored an invalid message from alex"), 2)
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
        listener = threading.Thread(target=pychat_cli.listen, args=(connection,))
        listener.start()
        time.sleep(0.5)
        self.assertFalse(connection.closed.is_set())
        connection.close()
        listener.join(timeout=2)
        self.assertFalse(listener.is_alive())
        self.assertNotIn("disconnected", self.output.getvalue())

    def test_connection_errors(self):
        self.assertIsNone(network.join_chat("127.0.0.1", free_port(), "seb", display.notify))
        self.assertIn("[ERROR] Connection refused", self.output.getvalue())
        self.assertIsNone(network.join_chat("not an ip", 5050, "seb", display.notify))
        self.assertIn("not a valid address", self.output.getvalue())
        with mock.patch.object(network, "connect", side_effect=TimeoutError):
            self.assertIsNone(network.join_chat("192.0.2.1", 5050, "seb", display.notify))
        self.assertIn("[ERROR] Connection timed out. Nothing answered at 192.0.2.1, TCP port 5050.", self.output.getvalue())

    def test_port_in_use(self):
        with socket.socket() as server:
            server.bind(("", 0))
            server.listen()
            self.assertIsNone(network.host_chat(server.getsockname()[1], "seb", display.notify))
        self.assertIn("[ERROR] Could not use port", self.output.getvalue())

    def test_same_username_is_rejected(self):
        # matching names would make it impossible to tell who sent what
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        right.sendall(b'{"type": "hello", "username": "Seb"}\n')
        with self.assertRaisesRegex(ValueError, "both users are named Seb"):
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
            pychat_cli.main()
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
            pychat_cli.main()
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
        history.save_history(messages.create_message("seb", "hi"), make_connection())
        for answers in ([], ["seb"], ["seb", "1"], ["seb", "2"], ["seb", "2", "127.0.0.1"],
                        ["seb", "3"], ["seb", "3", "1"], ["seb", "3", "1", "delete"]):
            with self.subTest(answers=answers):
                self.run_program(*answers, KeyboardInterrupt)

    def test_waiting_for_a_peer(self):
        port = free_port()
        self.run_until_ctrl_c(self.shown("Waiting for someone"), "seb", "1", str(port))
        with socket.socket() as server:
            server.bind(("", port))     # fails if the program left its socket open

    def test_host_greeting_a_silent_peer(self):
        port, peer = free_port(), socket.socket()
        self.addCleanup(peer.close)

        def ready():
            if "Waiting for someone" not in self.output.getvalue():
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
            self.run_until_ctrl_c(self.shown("Connecting to"), "seb", "2", "127.0.0.1", port)

    def test_joining_a_silent_host(self):
        server, port = self.silent_server()
        self.run_until_ctrl_c(self.shown("Connecting to"), "seb", "2", "127.0.0.1", port)
        sock, _ = server.accept()
        with sock:
            while sock.recv(100):   # ends only once the program closes its side
                pass

    def chat_program(self, *answers):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        connection = make_connection(left)
        with mock.patch.object(pychat_cli, "host_chat", return_value=connection):
            self.run_program("seb", "1", "5050", *answers)
        self.assertTrue(connection.closed.is_set())
        self.assertEqual(right.recv(10), b"")

    def test_chatting(self):
        self.chat_program(KeyboardInterrupt)

    def test_confirming_clear(self):
        message = messages.create_message("seb", "keep me")
        history.save_history(message, make_connection())
        self.chat_program("/clear", KeyboardInterrupt)
        self.assertEqual(plain(history.load_history()), [message])


class HistoryTests(TempFolderTest):
    def save(self, username, text, connection):
        message = messages.create_message(username, text)
        history.save_history(message, connection)
        return message

    def save_legacy(self, username, text):
        # what older versions of the program wrote
        message = messages.create_message(username, text)
        with open(history.LEGACY_FILE, "ab") as file:
            file.write(json.dumps(message).encode() + b"\n")
        return message

    def texts(self, **filters):
        return [record["text"] for record in history.search_history(**filters)]

    def test_no_duplicates(self):
        connection = make_connection()
        message = self.save("seb", "hi", connection)
        history.save_history(message, connection)
        self.assertEqual(plain(history.load_history()), [message])

    def test_record_has_every_field(self):
        connection = make_connection()
        message = self.save("alex", "hi", connection)
        self.assertEqual(history.load_history(), [{
            **message, "local": "seb", "peer": "alex", "session": connection.session,
            "session_start": connection.session_start}])

    def test_conversations_are_separate(self):
        self.save("seb", "to alex", make_connection())
        self.save("alex", "to seb", make_connection())
        self.save("seb", "to sam", make_connection(peer="sam"))
        self.save("kim", "kim to alex", make_connection(username="kim"))
        self.assertEqual(self.texts(local="seb", peer="alex"), ["to alex", "to seb"])
        self.assertEqual(self.texts(local="SEB", peer="Sam"), ["to sam"])
        self.assertEqual(len(history.list_conversations()), 3)
        history.delete_conversation("seb", "alex")
        self.assertEqual(sorted(self.texts()), ["kim to alex", "to sam"])

    def test_sessions_are_separate(self):
        first, second = make_connection(), make_connection()
        self.save("seb", "one", first)
        self.save("alex", "two", second)
        self.save("seb", "three", second)
        sessions = history.list_sessions("seb", "alex")
        self.assertEqual([(entry["session"], entry["count"]) for entry in sessions],
                         [(first.session, 1), (second.session, 2)])
        self.assertEqual(self.texts(local="seb", peer="alex", session=second.session),
                         ["two", "three"])

    def test_legacy_messages_are_kept(self):
        old = self.save_legacy("seb", "from before")
        with open(history.LEGACY_FILE, "rb") as file:
            before = file.read()
        self.save("seb", "new", make_connection())
        self.assertEqual(plain(history.search_history(local="", peer="")), [old])
        self.assertEqual(self.texts(text="BEFORE"), ["from before"])
        self.assertIn({"local": "", "peer": "", "count": 1}, history.list_conversations())
        history.delete_conversation("seb", "alex")
        with open(history.LEGACY_FILE, "rb") as file:
            self.assertEqual(file.read(), before)

    def test_unusual_usernames_stay_in_the_folder(self):
        names = ["../../evil", "..\\..\\evil", "con", "a/b:c*?", "你好", "👋" * 30, ".", "a_b", "a"]
        paths = set()
        for name in names:
            self.save("seb", "hi", make_connection(peer=name))
            path = history.conversation_file("seb", name)
            self.assertEqual(os.path.dirname(path), history.HISTORY_FOLDER)
            self.assertTrue(os.path.isfile(path))
            paths.add(path)
        self.assertEqual(len(paths), len(names))
        self.assertEqual(len(os.listdir(history.HISTORY_FOLDER)), len(names))

    def test_damaged_file(self):
        connection = make_connection()
        os.mkdir(history.HISTORY_FOLDER)
        with open(history.conversation_file("seb", "alex"), "wb") as file:
            file.write(b'\xff\xfe\n{"id": "cut off')
        message = self.save("seb", "after the crash", connection)
        self.assertEqual(plain(history.load_history()), [message])

    def test_storage_error(self):
        os.mkdir(history.HISTORY_FOLDER)
        connection = make_connection()
        with mock.patch("builtins.open", side_effect=PermissionError("locked")):
            # the message still counts as sent, because only saving it failed
            self.assertTrue(network.send_message(connection, "hi", display.notify))
            pychat_cli.handle_command("/history", connection)
        self.assertEqual(connection.sent, 1)
        self.assertIn("[WARNING] Could not save this message to local history.",
                      self.output.getvalue())
        self.assertIn("[ERROR] Could not use the saved history.", self.output.getvalue())

    def test_commands(self):
        connection = make_connection()
        self.save("seb", "Hello there", connection)
        self.save("alex", "bye", connection)
        self.save("sam", "hello from sam", make_connection(username="kim", peer="sam"))
        self.save_legacy("seb", "hello from before")
        for command, shown, hidden in (("/search hello", "Hello there", "bye"),
                                       ("/search hello", "hello from before", "from sam"),
                                       ("/user ALEX", "bye", "Hello there"),
                                       ("/history", "Hello there", "from before")):
            self.output.seek(0)
            self.output.truncate()
            self.assertEqual(pychat_cli.handle_command(command, connection), "skip")
            self.assertIn(shown, self.output.getvalue())
            self.assertNotIn(hidden, self.output.getvalue())
        with mock.patch("builtins.input", return_value=""):
            pychat_cli.handle_command("/clear", connection)
        self.assertEqual(len(history.load_history()), 4)
        with mock.patch("builtins.input", return_value="yes"):
            pychat_cli.handle_command("/clear", connection)
        self.assertIn("deletes 2 saved message(s)", self.output.getvalue())
        self.assertIn("seb with alex", self.output.getvalue())
        self.assertEqual(sorted(self.texts()), ["hello from before", "hello from sam"])
        self.assertEqual(pychat_cli.handle_command("/quit", connection), "quit")
        self.assertEqual(pychat_cli.handle_command("/nope", connection), "skip")
        self.assertEqual(pychat_cli.handle_command("hi", connection), "send")

    def test_browse_while_disconnected(self):
        self.save("alex", "read me later", make_connection())
        for answers in (["1", ""], ["1", "1"], ["later"]):
            self.output.seek(0)
            self.output.truncate()
            with mock.patch("builtins.input", side_effect=["seb", "3", *answers, "4"]):
                pychat_cli.main()
            self.assertIn("read me later", self.output.getvalue())


class StatisticsTests(TempFolderTest):
    def test_only_real_messages_count(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        connection = make_connection(left)
        for text in ("one", "", "x" * 501, "two"):
            network.send_message(connection, text, display.notify)
        for command in ("/help", "/info", "/history"):
            pychat_cli.handle_command(command, connection)
        good = json.dumps(messages.create_message("alex", "hi")).encode() + b"\n"
        fake = json.dumps(messages.create_message("sam", "hi")).encode() + b"\n"
        right.sendall(good + good + b"garbage\n" + fake)
        right.shutdown(socket.SHUT_WR)
        pychat_cli.listen(connection)
        info = connection.info()
        self.assertEqual((info["Messages sent"], info["Messages received"],
                          info["Total messages"]), ("2", "1", "3"))
        self.assertIn("Your name: seb", self.output.getvalue())     # from /info

    def test_new_connection_starts_from_zero(self):
        old = make_connection()
        network.send_message(old, "hi", display.notify)
        new = make_connection()
        self.assertEqual((new.sent, new.received), (0, 0))
        self.assertNotEqual(new.session, old.session)

    def test_time_connected(self):
        with mock.patch("time.monotonic", return_value=1000.0):
            connection = make_connection()
        with mock.patch("time.monotonic", return_value=4725.5):
            self.assertEqual(connection.info()["Time connected"], "01:02:05")
            connection.close()
        with mock.patch("time.monotonic", return_value=9999.0):
            self.assertEqual(connection.info()["Time connected"], "01:02:05")   # stopped
        self.assertEqual(connection.info()["Status"], "Disconnected")

    def test_time_is_zero_before_the_greeting(self):
        self.assertEqual(network.Connection(mock.Mock()).info()["Time connected"], "00:00:00")


class AckTests(TempFolderTest):
    def setUp(self):
        super().setUp()
        self.changes = []

    def start(self):
        # a connection with a listener, where the test plays the part of the other user
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        self.connection = make_connection(left)
        self.connection.sock.settimeout(0.05)
        self.connection.on_state = lambda message_id, state: self.changes.append(state)
        right.settimeout(5)
        self.other, self.lines = right, right.makefile("rb")
        self.addCleanup(self.lines.close)
        self.shown = []
        listener = threading.Thread(target=network.receive_messages, args=(
            self.connection, self.shown.append, display.notify))
        listener.start()
        self.addCleanup(listener.join, 5)
        self.addCleanup(self.connection.close)

    def send(self, text="hi"):
        return network.send_message(self.connection, text, display.notify)

    def give(self, data):
        self.other.sendall(json.dumps(data).encode() + b"\n")

    def read(self):
        return json.loads(self.lines.readline())

    def wait_for(self, ready):
        end = time.time() + 5
        while not ready():
            self.assertLess(time.time(), end, "waited too long")
            time.sleep(0.01)

    def state(self, message):
        return self.connection.states[message["id"]]

    def test_message_is_acknowledged(self):
        self.start()
        message = messages.create_message("alex", "hi")
        self.give(message)
        self.assertEqual(self.read(), {"type": "ack", "id": message["id"]})

    def test_duplicate_is_acknowledged_but_not_shown(self):
        self.start()
        message = messages.create_message("alex", "hi")
        for _ in range(3):
            self.give(message)
            self.assertEqual(self.read()["id"], message["id"])
        self.assertEqual(len(self.shown), 1)
        self.assertEqual(self.connection.received, 1)
        self.wait_for(lambda: len(history.load_history()) == 1)

    def test_rejected_messages_and_acks_are_not_acknowledged(self):
        self.start()
        sent = self.send()
        self.read()
        self.give(messages.create_ack(sent["id"]))
        self.give(messages.create_message("sam", "wrong name"))
        self.give({"type": "message", "text": "incomplete"})
        good = messages.create_message("alex", "good")
        self.give(good)
        self.assertEqual(self.read()["id"], good["id"])    # nothing came before this

    def test_sent_then_delivered(self):
        self.start()
        message = self.send()
        self.assertEqual(self.state(message), network.SENT)
        self.give(messages.create_ack(message["id"]))
        self.wait_for(lambda: self.state(message) == network.DELIVERED)
        self.assertEqual(self.changes, [network.SENDING, network.SENT, network.DELIVERED])

    def test_ack_before_sending_finishes(self):
        # the answer can arrive before our own thread gets to mark the message as sent
        connection = make_connection()
        connection.on_state = lambda message_id, state: self.changes.append(state)

        def answer_at_once(line):
            connection.set_state(json.loads(line)["id"], network.DELIVERED)
        connection.sock.sendall.side_effect = answer_at_once
        message = network.send_message(connection, "hi", display.notify)
        connection.check_deadlines(ended=True)
        self.assertEqual(connection.states[message["id"]], network.DELIVERED)
        self.assertEqual(self.changes, [network.SENDING, network.DELIVERED])

    def test_bad_acks_are_ignored(self):
        self.start()
        message = self.send()
        ack = messages.create_ack(message["id"])
        for bad in ({"type": "ack"}, {"type": "ack", "id": 5}, {"type": "ack", "id": "nope"},
                    {"type": "ack", "id": [1]}):
            self.give(bad)
        self.wait_for(lambda: self.output.getvalue().count("Ignored an invalid message") == 4)
        self.give(messages.create_ack(messages.create_message("seb", "unknown")["id"]))
        self.assertEqual(self.state(message), network.SENT)
        for _ in range(3):
            self.give(ack)
        self.give(messages.create_message("alex", "done"))
        self.wait_for(lambda: self.shown)
        self.assertEqual(self.changes.count(network.DELIVERED), 1)
        self.assertEqual(len(self.connection.states), 1)

    def test_timeout_then_late_ack(self):
        with mock.patch.object(network, "ACK_TIMEOUT", 0.1):
            self.start()
            message = self.send()
        self.wait_for(lambda: self.state(message) == network.UNCONFIRMED)
        self.give(messages.create_ack(message["id"]))
        self.wait_for(lambda: self.state(message) == network.DELIVERED)

    def test_quitting_right_after_sending(self):
        # nothing should be lost, and it should look like a normal goodbye
        for _ in range(20):
            left, right = socket.socketpair()
            sender, receiver = make_connection(left), make_connection(right, "alex", "seb")
            shown = []
            listeners = [threading.Thread(target=network.receive_messages,
                                          args=(connection, shown.append, display.notify))
                         for connection in (sender, receiver)]
            for listener in listeners:
                listener.start()
            for number in range(5):
                network.send_message(sender, str(number), display.notify)
            sender.close()
            for listener in listeners:
                listener.join(5)
            self.assertEqual([message["text"] for message in shown], list("01234"))
            self.assertEqual(receiver.status, "Disconnected")

    def test_no_retries(self):
        with mock.patch.object(network, "ACK_TIMEOUT", 0.1):
            self.start()
            message = self.send()
        self.wait_for(lambda: self.state(message) == network.UNCONFIRMED)
        self.assertEqual(self.read()["id"], message["id"])
        self.other.settimeout(0.3)
        with self.assertRaises(TimeoutError):
            self.other.recv(10)

    def test_connection_ends_without_an_answer(self):
        connection = make_connection()
        message = network.send_message(connection, "hi", display.notify)
        connection.close()
        connection.check_deadlines(ended=True)
        self.assertEqual(connection.states[message["id"]], network.UNCONFIRMED)

    def test_interrupted_and_never_started(self):
        connection = make_connection()
        connection.sock.sendall.side_effect = OSError("broken")
        first = network.prepare_message(connection, "interrupted")
        second = network.prepare_message(connection, "too late")
        for message in (first, second):
            self.assertFalse(network.transmit_message(connection, message, display.notify))
        self.assertEqual(connection.states[first["id"]], network.UNCONFIRMED)
        self.assertEqual(connection.states[second["id"]], network.NOT_SENT)
        self.assertEqual(connection.sock.sendall.call_count, 1)
        self.assertEqual(connection.sent, 0)

    def test_acks_are_not_counted_or_saved(self):
        self.start()
        message = self.send()
        self.give(messages.create_ack(message["id"]))
        self.give(messages.create_message("alex", "hello"))
        self.wait_for(lambda: len(history.load_history()) == 2)
        self.wait_for(lambda: self.state(message) == network.DELIVERED)
        self.assertEqual((self.connection.sent, self.connection.received), (1, 1))
        self.assertEqual(sorted(pairs(history.load_history())), [("alex", "hello"), ("seb", "hi")])

    def test_writes_do_not_mix(self):
        # a socket that writes one byte at a time, so threads would mix without the lock
        written = bytearray()

        def slow_sendall(line):
            for byte in line:
                written.append(byte)
                time.sleep(0)
        connection = make_connection()
        connection.sock.sendall.side_effect = slow_sendall
        threads = [threading.Thread(target=lambda: [connection.send({"n": "x" * 50})
                                                    for _ in range(20)]) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        lines = bytes(written).splitlines()
        self.assertEqual(len(lines), 80)
        self.assertTrue(all(json.loads(line) == {"n": "x" * 50} for line in lines))

    def test_terminal_shows_state(self):
        for late, expected in ((False, "| Delivered\n"), (True, "| Sent\n")):
            connection = make_connection()

            def sendall(line):
                if not late:
                    connection.set_state(json.loads(line)["id"], network.DELIVERED)
            connection.sock.sendall.side_effect = sendall
            with mock.patch.object(pychat_cli, "receive_messages"), \
                    mock.patch.object(pychat_cli, "ACK_WAIT", 0.05), \
                    mock.patch("builtins.input", side_effect=["hello", "/quit"]):
                pychat_cli.chat(connection)
            self.assertIn(expected, self.output.getvalue())
        self.assertIn("[WARNING] Unconfirmed, it may not have arrived: hello",
                      self.output.getvalue())


class WarningTests(TempFolderTest):
    def test_send_fails(self):
        sock = mock.Mock()
        sock.sendall.side_effect = OSError("broken")
        connection = make_connection(sock)
        self.assertIsNone(network.send_message(connection, "hi", display.notify))
        self.assertIn("[WARNING] Connection lost. Delivery of your last message is uncertain.",
                      self.output.getvalue())
        self.assertEqual(connection.sent, 0)
        self.assertEqual(connection.info()["Status"], "Connection lost")
        self.assertEqual(history.load_history(), [])

    def test_send_while_disconnected(self):
        connection = make_connection()
        connection.close()
        self.assertIsNone(network.send_message(connection, "hi", display.notify))
        self.assertIn("[ERROR] Message not sent because you are not connected.",
                      self.output.getvalue())
        connection.sock.sendall.assert_not_called()

    def test_disconnect_and_lost_connection_are_different(self):
        for result, sent, expected in (
                ([b"", b""], 1, "[INFO] alex disconnected."),
                (OSError("reset"), 1, "[WARNING] Connection lost. Delivery of your last"),
                (OSError("reset"), 0, "[WARNING] Connection lost. (reset)")):
            connection = make_connection()
            if sent:
                network.send_message(connection, "hi", display.notify)
            connection.sock.recv.side_effect = result
            pychat_cli.listen(connection)
            self.assertIn(expected, self.output.getvalue())

    def test_invalid_input(self):
        with mock.patch("builtins.input", side_effect=["", "seb", "9", "2", "", "1", "70000",
                                                       KeyboardInterrupt]):
            pychat_cli.main()
        for expected in ("[WARNING] Invalid username", "[WARNING] Choose 1, 2, 3, or 4.",
                         "[WARNING] The IP address cannot be empty.",
                         "[WARNING] The port must be a number"):
            self.assertIn(expected, self.output.getvalue())

    def test_not_a_chat_program(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        right.sendall(b"HTTP/1.1 400 Bad Request\r\n")
        with mock.patch.object(network, "connect", return_value=left):
            self.assertIsNone(network.join_chat("1.2.3.4", 5050, "seb", display.notify))
        self.assertIn("[ERROR] Could not start the chat: the other side did not answer like",
                      self.output.getvalue())

    def test_cancel_stops_waiting(self):
        cancel = threading.Event()
        cancel.set()
        self.assertIsNone(network.host_chat(free_port(), "seb", display.notify, cancel))
        with mock.patch.object(network, "connect", side_effect=network.Cancelled):
            self.assertIsNone(network.join_chat("1.2.3.4", 1, "seb", display.notify, cancel))


class User:
    # one running copy of the chat
    def __init__(self, folder, *lines):
        self.folder = folder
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
        with history_in(self.folder):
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
        host.wait_for("Waiting for someone")
        guest = self.start("alex", "2", "127.0.0.1", port)
        host.wait_for("[INFO] Connected to alex.")
        guest.wait_for("[INFO] Connected to seb.")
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

        guest.type("/info")     # acknowledgments don't count as messages
        guest.wait_for("Total messages: 3")
        self.assertIn("| Delivered\n", host.output)
        self.assertIn("| Delivered\n", guest.output)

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
        host.wait_for("[INFO] Nothing was deleted.")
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
        host.wait_for("Waiting for someone", 2)
        guest = self.start("alex", "2", "127.0.0.1", port)
        host.wait_for("[INFO] Connected to alex.", 2)
        host.type("after")
        guest.wait_for("after")

        # a third user can't get in
        third = self.start("sam", "2", "127.0.0.1", port)
        third.wait_for("[ERROR] Connection refused")

        # when the host quits, the other user is told
        host.type("/quit")
        self.assertEqual(host.process.wait(timeout=10), 0)
        guest.wait_for("[INFO] seb disconnected.")
        host.wait_for("goodbye!")
        self.assertEqual([m["text"] for m in host.saved()], ["before", "after"])

    def test_bad_client_does_not_stop_host(self):
        port = free_port()
        host = self.start("seb", "1", port)
        host.wait_for("Waiting for someone")
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.sendall(b"GET / HTTP/1.1\r\n\r\n")
            host.wait_for("[WARNING] Rejected a connection")
        guest = self.start("alex", "2", "127.0.0.1", port)
        guest.wait_for("[INFO] Connected to seb.")


if __name__ == "__main__":
    unittest.main()

# network: connect two users, then send and receive messages

import errno
import json
import os
import select
import socket
import threading
import time

from display import format_message, show
from history import save_history
from messages import MAX_USERNAME_LENGTH, check_message, clean_text, create_message, read_json


MAX_LINE_BYTES = 8192    # biggest line we accept from the other user
SOCKET_TIMEOUT = 5       # seconds to wait when connecting or sending
POLL_TIME = 0.25         # windows can't see ctrl+c during a network wait, so wait in short steps


# --- connection: wraps a socket so we can send and read whole messages ---
class Connection:
    def __init__(self, sock):
        self.sock = sock
        self.buffer = b""
        self.peer = ""                      # the other user's name
        self.closed = threading.Event()
        sock.settimeout(SOCKET_TIMEOUT)
        # keepalive notices if the other computer loses wi-fi or power
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for option, value in (("TCP_KEEPIDLE", 10), ("TCP_KEEPINTVL", 3), ("TCP_KEEPCNT", 3)):
            if hasattr(socket, option):
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)
                except OSError:
                    pass

    def send(self, data):
        self.sock.sendall(json.dumps(data).encode("utf-8") + b"\n")

    def read_line(self, deadline=None):
        # tcp can split or join messages, so keep reading until there's a full line.
        # returns None when the other user disconnects. with a deadline, short timeouts
        # are ignored until that time is reached
        while b"\n" not in self.buffer:
            if len(self.buffer) > MAX_LINE_BYTES:
                raise ConnectionError("the other user sent too much data")
            if deadline is not None and time.monotonic() > deadline:
                raise TimeoutError("the other side did not answer")
            try:
                chunk = self.sock.recv(4096)
            except TimeoutError:
                if deadline is None:
                    raise
                continue
            if not chunk:
                return None
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        if len(line) > MAX_LINE_BYTES:
            raise ConnectionError("the other user sent too much data")
        return line

    def close(self):
        self.closed.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)    # wakes up the background thread
        except OSError:
            pass
        self.sock.close()


# --- connecting: the host waits, the other user joins, then they trade usernames ---
def start_connection(sock, username):
    # trade usernames so each side knows who they're talking to
    connection = Connection(sock)
    try:
        sock.settimeout(POLL_TIME)
        connection.send({"type": "hello", "username": username})
        line = connection.read_line(deadline=time.monotonic() + SOCKET_TIMEOUT)
        if line is None:
            raise ConnectionError("the other side closed the connection")
        hello = read_json(line)
        if not isinstance(hello, dict) or hello.get("type") != "hello":
            raise ValueError("the other side is not running this chat")
        connection.peer = clean_text(hello.get("username"), "username", MAX_USERNAME_LENGTH)
        if connection.peer.casefold() == username.casefold():
            raise ValueError("both users have the same name. one of you must restart and pick another")
        sock.settimeout(SOCKET_TIMEOUT)
        return connection
    except BaseException:
        connection.close()
        raise


def get_local_ip():
    # nothing is sent here. this just asks which address the computer would use
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def host_chat(port, username):
    # wait for one user to join. returns a Connection, or None if it didn't work
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        # on windows SO_REUSEADDR would let two programs share a port by mistake
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(("", port))
            server.listen(1)
        except OSError as error:
            print(f"could not use port {port}, it may already be in use. try another one ({error})")
            return None

        print("\nwaiting for someone to join. press ctrl+c to exit")
        print(f"  ip:   {get_local_ip()}")
        print(f"  port: {port}")
        # a short timeout lets ctrl+c work while we wait
        server.settimeout(POLL_TIME)
        while True:
            try:
                sock, address = server.accept()
            except TimeoutError:
                continue
            except OSError as error:
                print(f"could not accept a connection: {error}")
                return None
            try:
                return start_connection(sock, username)
            except (OSError, ValueError) as error:
                print(f"ignored a bad connection from {address[0]}: {error}")


def connect(ip, port):
    # like socket.create_connection, but ctrl+c works while it waits
    address = socket.getaddrinfo(ip, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setblocking(False)
        error = sock.connect_ex(address)
        if error in (errno.EINPROGRESS, errno.EWOULDBLOCK):
            deadline = time.monotonic() + SOCKET_TIMEOUT
            finished = failed = []
            while not finished and not failed:
                if time.monotonic() > deadline:
                    raise TimeoutError("no answer")
                # the socket is "writable" once connected. windows reports failures separately
                _, finished, failed = select.select([], [sock], [sock], POLL_TIME)
            error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if error:
            # windows keeps its network error descriptions in socket.errorTab
            reason = getattr(socket, "errorTab", {}).get(error) or os.strerror(error)
            raise OSError(error, reason)
        return sock
    except BaseException:
        sock.close()
        raise


def join_chat(ip, port, username):
    # connect to a host. returns a Connection, or None if it didn't work
    print(f"\nconnecting to {ip}:{port}...")
    try:
        sock = connect(ip, port)
    except (socket.gaierror, UnicodeError):
        print(f"'{ip}' is not a valid address. check the host's ip")
        return None
    except ConnectionRefusedError:
        print("connection refused. check the port and make sure the host is waiting")
        return None
    except TimeoutError:
        print("no answer. check the ip, the wi-fi network, and the host's firewall")
        return None
    except OSError as error:
        print(f"could not connect: {error}")
        return None
    try:
        return start_connection(sock, username)
    except (OSError, ValueError) as error:
        print(f"could not start the chat: {error}")
        return None


# --- messaging: send what the user types and show what the other user sends ---
def save_message(message):
    # a full disk or locked file shouldn't end the chat
    try:
        save_history(message)
    except OSError as error:
        show(f"could not save history: {error}")


def send_message(connection, username, text):
    # returns the message, or None if the text isn't allowed.
    # raises OSError if the connection is lost
    try:
        message = create_message(username, text)
    except ValueError as error:
        show(f"error: {error}")
        return None
    connection.send(message)
    save_message(message)
    return message


def receive_messages(connection):
    # runs in the background until the connection closes
    seen = set()
    reason = f"{connection.peer} disconnected"
    while not connection.closed.is_set():
        try:
            line = connection.read_line()
        except TimeoutError as error:
            if error.errno is None:
                continue    # nothing arrived yet, keep waiting
            reason = "connection lost"
            break
        except OSError as error:
            reason = f"connection lost: {error}"
            break
        if line is None:
            break

        try:
            message = check_message(read_json(line))
            if message["username"] != connection.peer:
                raise ValueError("wrong username")
        except ValueError as error:
            show(f"(ignored a bad message: {error})")
            continue

        if message["id"] in seen:
            continue
        seen.add(message["id"])
        show(format_message(message))
        save_message(message)

    # if we closed it ourselves, there's nothing to report
    if not connection.closed.is_set():
        connection.close()
        show(f"\n--- {reason} ---\npress enter to go back to the menu")

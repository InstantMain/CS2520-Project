# network: connect two users, then send and receive messages.
# nothing here prints. functions report what happened by calling notify(level, text), so the
# terminal and the window can each show it their own way

import errno
import ipaddress
import json
import os
import queue
import select
import socket
import threading
import time
import uuid

from addresses import (LOCAL_ONLY, in_wsl, is_ambiguous, is_available, is_private, is_usable,
                       log, usable_adapters)
from history import save_history
from messages import (MAX_USERNAME_LENGTH, check_ack, check_message, clean_text, create_ack,
                      create_message, current_timestamp, read_json)


DEFAULT_PORT = 5050
MAX_LINE_BYTES = 8192    # biggest line we accept from the other user
SOCKET_TIMEOUT = 5       # seconds to wait when connecting or sending
CLOSE_WAIT = 0.5         # seconds to wait for the other side when closing
ACK_TIMEOUT = 10         # seconds before a message with no acknowledgment is unconfirmed
ADDRESS_CHECK = 5        # seconds between checks that the host's address still works
POLL_TIME = 0.25         # wait in short steps so ctrl+c and the cancel button work


# --- message states: what we know about each message we send ---
SENDING = "Sending"            # waiting to be sent
SENT = "Sent"                  # handed to the network
DELIVERED = "Delivered"        # the other program says it got it
UNCONFIRMED = "Unconfirmed"    # it may or may not have arrived
NOT_SENT = "Not sent"          # we never started sending it

# which states can come before each one. for example, a message that's already delivered
# can't go back to sent, even if the acknowledgment arrives before we finish sending
ALLOWED_BEFORE = {
    SENDING: (None,),
    SENT: (SENDING,),
    DELIVERED: (SENDING, SENT, UNCONFIRMED),
    UNCONFIRMED: (SENDING, SENT),
    NOT_SENT: (SENDING,),
}


class Cancelled(Exception):
    # the user gave up while we were waiting or connecting
    pass


# --- connection: wraps a socket so we can send and read whole messages ---
class Connection:
    def __init__(self, sock):
        self.sock = sock
        self.buffer = b""
        self.username = ""                  # our name
        self.peer = ""                      # the other user's name
        self.session = ""                   # a new id for every connection
        self.session_start = ""
        self.started = self.ended = None    # monotonic times, so clock changes don't matter
        self.sent = self.received = 0
        self.status = "Connecting"
        self.close_lock = threading.Lock()
        self.send_lock = threading.Lock()   # only one thread can write to the socket at a time
        self.broken = False                 # a write failed, so don't write anything else
        self.states = {}                    # message id -> state, for messages we send
        self.deadlines = {}                 # message id -> when to stop expecting an answer
        self.state_lock = threading.Lock()
        self.on_state = lambda message_id, state: None    # called when a state changes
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

    def begin(self, username, peer):
        # both users traded names, so the session starts now
        self.username = username
        self.peer = peer
        self.session = str(uuid.uuid4())
        self.session_start = current_timestamp()
        self.started = time.monotonic()
        self.status = "Connected"

    def info(self):
        seconds = 0
        if self.started is not None:
            end = time.monotonic() if self.ended is None else self.ended
            seconds = int(end - self.started)
        return {
            "Your name": self.username,
            "Other user": self.peer,
            "Status": self.status,
            "Time connected": f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}",
            "Messages sent": str(self.sent),
            "Messages received": str(self.received),
            "Total messages": str(self.sent + self.received),
        }

    def send(self, data):
        # messages and acknowledgments come from different threads, so take turns. if a write
        # fails it may have stopped halfway, and anything after it would be garbled
        line = json.dumps(data).encode("utf-8") + b"\n"
        with self.send_lock:
            if self.broken:
                raise ConnectionError("the connection is broken")
            try:
                self.sock.sendall(line)
            except OSError:
                self.broken = True
                raise

    def set_state(self, message_id, state):
        # changes that don't make sense are ignored, such as an unknown or repeated id
        with self.state_lock:
            if self.states.get(message_id) not in ALLOWED_BEFORE[state]:
                return
            self.states[message_id] = state
            if state == SENT:
                self.deadlines[message_id] = time.monotonic() + ACK_TIMEOUT
            else:
                self.deadlines.pop(message_id, None)
            # still holding the lock, so changes are always reported in the right order
            self.on_state(message_id, state)

    def check_deadlines(self, ended=False):
        # give up on messages that waited too long, or on all of them if the connection ended.
        # an acknowledgment that comes later still changes them to delivered
        with self.state_lock:
            late = [message_id for message_id, deadline in self.deadlines.items()
                    if ended or time.monotonic() > deadline]
        for message_id in late:
            self.set_state(message_id, UNCONFIRMED)

    def has_unconfirmed(self):
        with self.state_lock:
            return any(state in (SENT, UNCONFIRMED) for state in self.states.values())

    def read_line(self, deadline=None, cancel=None):
        # tcp can split or join messages, so keep reading until there's a full line.
        # returns None when the other user disconnects. with a deadline, short timeouts
        # are ignored until that time is reached
        while b"\n" not in self.buffer:
            if len(self.buffer) > MAX_LINE_BYTES:
                raise ConnectionError("the other user sent too much data")
            if cancel and cancel.is_set():
                raise Cancelled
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

    def close(self, status="Disconnected"):
        # several threads can call this, but only the first call does anything
        with self.close_lock:
            if self.closed.is_set():
                return
            self.status = status
            self.ended = time.monotonic()
            self.closed.set()
            if self.started is not None and not self.broken:
                self.say_goodbye()
            try:
                self.sock.shutdown(socket.SHUT_RDWR)    # wakes up the background thread
            except OSError:
                pass
            self.sock.close()

    def say_goodbye(self):
        # closing right away could throw out messages the other side hasn't read yet. so say
        # we're done sending, then give them a moment to finish and hang up
        end = time.monotonic() + CLOSE_WAIT
        try:
            self.sock.shutdown(socket.SHUT_WR)
            self.sock.settimeout(CLOSE_WAIT)
            while time.monotonic() < end and self.sock.recv(4096):
                pass
        except OSError:
            pass    # they're already gone


# --- connecting: the host waits, the other user joins, then they trade usernames ---
def start_connection(sock, username, cancel=None):
    # trade usernames so each side knows who they're talking to
    connection = Connection(sock)
    try:
        sock.settimeout(POLL_TIME)
        connection.send({"type": "hello", "username": username})
        line = connection.read_line(time.monotonic() + SOCKET_TIMEOUT, cancel)
        if line is None:
            raise ConnectionError("the other side closed the connection")
        try:
            hello = read_json(line)
        except ValueError:
            hello = None
        if not isinstance(hello, dict) or hello.get("type") != "hello":
            raise ValueError("the other side did not answer like this chat program")
        peer = clean_text(hello.get("username"), "username", MAX_USERNAME_LENGTH)
        if peer.casefold() == username.casefold():
            raise ValueError(f"both users are named {peer}. One of you must pick another name "
                             "(in the terminal, restart the program) and connect again")
        sock.settimeout(SOCKET_TIMEOUT)
        connection.begin(username, peer)
        return connection
    except BaseException:
        connection.close()
        raise


def parse_port(text):
    # nothing entered means the default. raises ValueError if it isn't a port number
    if not text.strip():
        return DEFAULT_PORT
    try:
        port = int(text)
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise ValueError("The port must be a number from 1 to 65535.")
    return port


def choose_address(requested=None):
    # returns the address to give to the other user, plus any others that might work.
    # raises ValueError if there isn't one
    if requested == LOCAL_ONLY:
        return LOCAL_ONLY, []
    adapters = usable_adapters()
    if requested:
        if not is_usable(requested) or not is_available(requested):
            raise ValueError(f"The network address {requested} is not available on this computer "
                             "anymore. Choose another one")
        return requested, []
    if not adapters:
        raise ValueError("No usable network connection was found, so nobody else could join. "
                         "Connect to Wi-Fi or Ethernet and try again")
    return adapters[0].ip, adapters[1:] if is_ambiguous(adapters) else []


def explain_bind_error(port, error):
    # returns a short code for the log and an explanation for the user
    if error.errno == errno.EADDRINUSE:
        return "PORT_IN_USE", (f"Could not use port {port} because another program or PyChat "
                               f"window is already using it. Try another one. ({error})")
    if error.errno in (errno.EACCES, getattr(errno, "WSAEACCES", None)):
        return "PORT_NOT_ALLOWED", (f"Could not use port {port} because the system reserves it "
                                    f"or another program has locked it. Try another one. ({error})")
    return "LISTENER_FAILED", f"Could not use port {port}. Try another one. ({error})"


def open_listener(port, local_only):
    # returns a socket that's ready for someone to connect. raises OSError if it can't
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # on windows SO_REUSEADDR would let two programs share a port by mistake
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # "" listens on every network this computer is connected to
        server.bind((LOCAL_ONLY if local_only else "", port))
        server.listen(5)
        # a short timeout lets ctrl+c and cancel work while we wait
        server.settimeout(POLL_TIME)
        return server
    except BaseException:
        server.close()
        raise


def host_chat(port, username, notify, cancel=None, address=None, on_listening=None):
    # wait for one user to join. returns a Connection, or None if it failed or was cancelled.
    # address is what to tell the other user (None picks one, LOCAL_ONLY is for testing on one
    # computer). on_listening(ip, port) is called once people can really connect there
    cancel = cancel or threading.Event()
    local_only = address == LOCAL_ONLY
    try:
        ip, others = choose_address(address)
    except ValueError as error:
        log.error("NO_USABLE_ADDRESS requested=%s", address or "automatic")
        notify("ERROR", f"{error}.")
        return None
    try:
        server = open_listener(port, local_only)
    except OSError as error:
        code, text = explain_bind_error(port, error)
        log.error("%s tcp port=%s error=%s", code, port, error)
        notify("ERROR", text)
        return None

    with server:
        listen_ip, port = server.getsockname()    # what the listener really uses
        log.info("LISTENING tcp address=%s port=%s advertised=%s", listen_ip, port, ip)
        where = ("this computer only (127.0.0.1)" if local_only
                 else f"every network on this computer ({listen_ip})")
        notify("INFO", f"Hosting started. Listening on {where}, TCP port {port}.")
        if in_wsl():
            log.warning("RUNNING_IN_WSL")
            notify("WARNING", "PyChat is running inside WSL, which other computers usually can't "
                              "reach. Run it with Python for Windows instead.")
        for adapter in others:
            notify("INFO", f"If that address doesn't work, try {adapter.ip} ({adapter.name}).")

        def announce():
            if on_listening:
                on_listening(ip, port)
            kind = ("this computer only" if local_only else "same network only"
                    if is_private(ip) else "this is not a private network address")
            notify("INFO", f"Waiting for someone to join. IP: {ip}  Port: {port}  ({kind})")
        announce()

        next_check = time.monotonic() + ADDRESS_CHECK
        missing = False
        while not cancel.is_set():
            try:
                sock, peer = server.accept()
            except TimeoutError:
                # the address changes if the user switches networks while waiting
                if not local_only and time.monotonic() > next_check:
                    next_check = time.monotonic() + ADDRESS_CHECK
                    try:
                        current, _ = choose_address(address)
                    except ValueError as error:
                        if not missing:
                            log.warning("ADDRESS_LOST address=%s", ip)
                            notify("WARNING", f"{error}.")
                        missing = True
                        continue
                    # only replace an address that stopped working, not one that still does
                    if missing or (current != ip and not is_available(ip)):
                        missing = False
                        log.info("ADDRESS_CHANGED old=%s new=%s", ip, current)
                        ip = current
                        announce()
                continue
            except (ConnectionError, InterruptedError) as error:
                # the other side gave up before we answered. windows reports this here
                log.warning("CONNECTION_ABORTED error=%s", error)
                continue
            except OSError as error:
                log.error("ACCEPT_FAILED error=%s", error)
                notify("ERROR", f"Could not accept a connection. Try hosting again. ({error})")
                return None
            log.info("CONNECTION_ATTEMPT from=%s", peer[0])
            notify("INFO", f"Connection attempt from {peer[0]}.")
            try:
                connection = start_connection(sock, username, cancel)
                log.info("CONNECTED from=%s", peer[0])
                return connection
            except Cancelled:
                return None
            except (OSError, ValueError) as error:
                log.warning("REJECTED from=%s code=%s", peer[0], greeting_code(error))
                notify("WARNING", f"Rejected a connection from {peer[0]}: {error}. "
                                  "Still waiting for someone to join.")
    return None


def greeting_code(error):
    # what went wrong while trading usernames. the error itself can contain a username
    if isinstance(error, TimeoutError):
        return "PEER_TIMEOUT"
    return "CONNECTION_LOST" if isinstance(error, OSError) else "PROTOCOL_MISMATCH"


def connect(ip, port, cancel):
    # like socket.create_connection, but ctrl+c and cancel work while it waits
    address = socket.getaddrinfo(ip, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setblocking(False)
        error = sock.connect_ex(address)
        if error in (errno.EINPROGRESS, errno.EWOULDBLOCK):
            deadline = time.monotonic() + SOCKET_TIMEOUT
            finished = failed = []
            while not finished and not failed:
                if cancel.is_set():
                    raise Cancelled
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


def check_host_address(ip):
    # raises ValueError for addresses that can never work
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return    # not a number, but it could be the name of a computer
    if address.version == 6:
        raise ValueError(f"'{ip}' is not a valid address here, because PyChat only uses IPv4. "
                         "It should look like 192.168.1.20")
    if address.is_unspecified or address.is_multicast or ip == "255.255.255.255":
        raise ValueError(f"'{ip}' is not a valid address to join. Use the IP on the host's screen")


def join_chat(ip, port, username, notify, cancel=None):
    # connect to a host. returns a Connection, or None if it failed or was cancelled
    cancel = cancel or threading.Event()

    def fail(code, text):
        log.error("JOIN_FAILED code=%s tcp to=%s port=%s", code, ip, port)
        notify("ERROR", text)

    try:
        check_host_address(ip)
    except ValueError as error:
        return fail("INVALID_ADDRESS", f"{error}.")
    log.info("JOINING tcp to=%s port=%s", ip, port)
    notify("INFO", f"Connecting to {ip}:{port}...")
    try:
        sock = connect(ip, port, cancel)
    except Cancelled:
        return None
    except (socket.gaierror, UnicodeError):
        return fail("INVALID_ADDRESS",
                    f"'{ip}' is not a valid address. Check the host's IP address.")
    except ConnectionRefusedError:
        return fail("REFUSED", f"Connection refused. The computer at {ip} answered, but nothing "
                    f"is hosting on TCP port {port}. Check the port, and make sure the host is "
                    "waiting.")
    except TimeoutError:
        return fail("PEER_TIMEOUT", f"Connection timed out. Nothing answered at {ip}, TCP port "
                    f"{port}. Check that this is the IP on the host's screen, that the host is "
                    "still waiting, and that both computers are on the same network." + (
                        "" if not is_usable(ip) or is_private(ip) else " This looks like an internet "
                        "address. PyChat can't get through a home router by itself."))
    except OSError as error:
        if error.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH):
            return fail("UNREACHABLE", f"Could not connect. This computer has no network path to "
                        f"{ip}. Make sure both computers are on the same network. ({error})")
        return fail("CONNECT_FAILED",
                    f"Could not connect. Check the host address and your network. ({error})")
    try:
        connection = start_connection(sock, username, cancel)
        log.info("CONNECTED to=%s", ip)
        return connection
    except Cancelled:
        return None
    except (OSError, ValueError) as error:
        return fail(greeting_code(error), f"Could not start the chat: {error}.")


# --- messaging: send what the user types and pass on what the other user sends ---
def save_message(message, connection, notify):
    # a full disk or locked file shouldn't end the chat
    try:
        save_history(message, connection)
    except OSError as error:
        notify("WARNING", f"Could not save this message to local history. ({error})")


def prepare_message(connection, text):
    # make a message that's ready to send. raises ValueError if the text isn't allowed
    message = create_message(connection.username, text)
    connection.set_state(message["id"], SENDING)
    return message


def transmit_message(connection, message, notify):
    # returns True if the message was handed to the network
    if connection.closed.is_set() or connection.broken:
        connection.close("Connection lost")
        connection.set_state(message["id"], NOT_SENT)
        notify("ERROR", "Message not sent because you are not connected. Host or join again.")
        return False
    try:
        connection.send(message)
    except OSError:
        # some of it may have gone out, so we can't say whether it arrived
        connection.close("Connection lost")
        connection.set_state(message["id"], UNCONFIRMED)
        notify("WARNING", "Connection lost. Delivery of your last message is uncertain.")
        return False
    connection.sent += 1
    connection.set_state(message["id"], SENT)
    save_message(message, connection, notify)
    return True


def send_message(connection, text, notify):
    # both steps at once. returns the message, or None if it wasn't sent
    try:
        message = prepare_message(connection, text)
    except ValueError as error:
        notify("WARNING", f"Message not sent: {error}.")
        return None
    return message if transmit_message(connection, message, notify) else None


def send_acks(connection, acks):
    # runs in its own thread, because the thread that receives must never wait to send. if
    # both users' receivers stopped reading in order to send, the chat would get stuck
    while (message_id := acks.get()) is not None:
        try:
            connection.send(create_ack(message_id))
        except OSError:
            return    # the receiving thread finds out about lost connections by itself


def receive_messages(connection, on_message, notify):
    # runs in the background until the connection closes, calling on_message for each one.
    # returns True if the other side ended it, or False if we closed it ourselves
    seen = set()
    lost = ""
    acks = queue.Queue()    # ids of messages to acknowledge
    acker = threading.Thread(target=send_acks, args=(connection, acks), daemon=True)
    acker.start()
    while not connection.closed.is_set():
        connection.check_deadlines()
        try:
            line = connection.read_line()
        except TimeoutError as error:
            if error.errno is None:
                continue    # nothing arrived yet, keep waiting
            lost = str(error)
            break
        except OSError as error:
            lost = str(error)
            break
        if line is None:
            break

        try:
            data = read_json(line)
            if isinstance(data, dict) and data.get("type") == "ack":
                connection.set_state(check_ack(data), DELIVERED)
                continue
            message = check_message(data)
            if message["username"] != connection.peer:
                raise ValueError("wrong username")
        except ValueError as error:
            notify("WARNING", f"Ignored an invalid message from {connection.peer}: {error}.")
            continue

        # repeats are acknowledged again, in case our first answer got lost
        acks.put(message["id"])
        if message["id"] in seen:
            continue
        seen.add(message["id"])
        connection.received += 1
        on_message(message)
        save_message(message, connection, notify)

    acks.put(None)    # tells the other thread to finish
    if connection.closed.is_set():
        return False    # we closed it ourselves, so there's nothing to report
    if lost:
        connection.close("Connection lost")
        unsure = " Delivery of your last message is uncertain." if connection.has_unconfirmed() else ""
        notify("WARNING", f"Connection lost.{unsure} ({lost})")
    else:
        connection.close("Disconnected")
        notify("INFO", f"{connection.peer} disconnected.")
    return True

# peer-to-peer chat: one user hosts, the other joins, and they talk directly over tcp.
# flow: pick a username -> host or join -> chat -> leave

import json
import os
import socket
import sys
import threading
import unicodedata
import uuid
from datetime import datetime
from textwrap import fill


# --- settings: limits and defaults used throughout the program ---
HISTORY_FILE = "chat_history.txt"
DEFAULT_PORT = 5050
MAX_MESSAGE_LENGTH = 500
MAX_USERNAME_LENGTH = 30
MAX_LINE_BYTES = 8192    # biggest line we accept from the other user
SOCKET_TIMEOUT = 5       # seconds to wait when connecting or sending

# both threads print and save, so only let one do it at a time
print_lock = threading.Lock()
history_lock = threading.Lock()


# --- message format: each message is one line of json, checked before it's sent or shown ---
def clean_text(value, name, limit):
    # check a username or message. raises ValueError if it isn't allowed
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    value = value.strip()
    if not value:
        raise ValueError(f"{name} cannot be empty")
    if len(value) > limit:
        raise ValueError(f"{name} cannot be longer than {limit} characters")
    # control characters could mess up the other user's terminal
    if any(unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp") for char in value):
        raise ValueError(f"{name} contains characters that are not allowed")
    return value


def check_message(message):
    # make sure a message has every field and that each one is valid
    if not isinstance(message, dict) or message.get("type") != "message":
        raise ValueError("not a chat message")
    clean = {
        "type": "message",
        "id": message.get("id"),
        "username": clean_text(message.get("username"), "username", MAX_USERNAME_LENGTH),
        "text": clean_text(message.get("text"), "message", MAX_MESSAGE_LENGTH),
        "timestamp": message.get("timestamp"),
    }
    if not isinstance(clean["id"], str) or not isinstance(clean["timestamp"], str):
        raise ValueError("id and timestamp must be text")
    if str(uuid.UUID(clean["id"])) != clean["id"]:
        raise ValueError("invalid message id")
    try:
        date = datetime.fromisoformat(clean["timestamp"])
        date.astimezone()
    except (OverflowError, OSError):
        raise ValueError("invalid timestamp")
    if date.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return clean


def read_json(line):
    # turn bytes into python data. anything broken becomes a ValueError
    try:
        return json.loads(line.decode("utf-8"))
    except RecursionError:
        raise ValueError("json is nested too deeply")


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

    def read_line(self):
        # tcp can split or join messages, so keep reading until there's a full line.
        # returns None when the other user disconnects
        while b"\n" not in self.buffer:
            if len(self.buffer) > MAX_LINE_BYTES:
                raise ConnectionError("the other user sent too much data")
            chunk = self.sock.recv(4096)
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
        connection.send({"type": "hello", "username": username})
        line = connection.read_line()
        if line is None:
            raise ConnectionError("the other side closed the connection")
        hello = read_json(line)
        if not isinstance(hello, dict) or hello.get("type") != "hello":
            raise ValueError("the other side is not running this chat")
        connection.peer = clean_text(hello.get("username"), "username", MAX_USERNAME_LENGTH)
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

        print("\nwaiting for someone to join. press ctrl+c to cancel")
        print(f"  ip:   {get_local_ip()}")
        print(f"  port: {port}")
        # a short timeout lets ctrl+c work while we wait
        server.settimeout(0.5)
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
            except (OSError, ValueError):
                print(f"ignored a bad connection from {address[0]}")


def join_chat(ip, port, username):
    # connect to a host. returns a Connection, or None if it didn't work
    print(f"\nconnecting to {ip}:{port}...")
    try:
        sock = socket.create_connection((ip, port), timeout=SOCKET_TIMEOUT)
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
def send_message(connection, username, text):
    # returns the message, or None if the text isn't allowed.
    # raises OSError if the connection is lost
    try:
        message = create_message(username, text)
    except ValueError as error:
        print(f"error: {error}")
        return None
    connection.send(message)
    save_history(message)
    return message


def receive_messages(connection, prompt):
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
            with print_lock:
                print(f"\r(ignored a bad message: {error})")
                print(prompt, end="", flush=True)
            continue

        if message["id"] in seen:
            continue
        seen.add(message["id"])
        with print_lock:
            print("\r", end="")
            show_message(message)
            save_history(message)
            print(prompt, end="", flush=True)

    # if we closed it ourselves, there's nothing to report
    if not connection.closed.is_set():
        connection.close()
        with print_lock:
            print(f"\r\n--- {reason} ---")
            print("press enter to go back to the menu", flush=True)


# --- display and input: print messages and ask the user for details ---
def show_message(message):
    timestamp = datetime.fromisoformat(message["timestamp"]).astimezone()
    print(f"\n{message['username']} | {timestamp:%b %d, %Y at %I:%M %p}")
    print(fill(message["text"], width=68, initial_indent="  ", subsequent_indent="  "))
    print()


def ask_username():
    while True:
        try:
            return clean_text(input("enter your username: "), "username", MAX_USERNAME_LENGTH)
        except ValueError as error:
            print(error)


def ask_port():
    while True:
        answer = input(f"port (press enter for {DEFAULT_PORT}): ").strip()
        if not answer:
            return DEFAULT_PORT
        try:
            port = int(answer)
        except ValueError:
            port = 0
        if 1 <= port <= 65535:
            return port
        print("the port must be a number from 1 to 65535")


# --- chat loop: runs while two users are connected ---
def chat(connection, username):
    # talk until someone leaves. returns True if this user wants to quit the program
    prompt = f"[{connection.peer}] > "
    print(f"\n--- connected to {connection.peer} ---")
    print("type a message and press enter to send it. type /help for commands\n")
    listener = threading.Thread(target=receive_messages, args=(connection, prompt), daemon=True)
    listener.start()
    try:
        while True:
            text = input(prompt)
            if connection.closed.is_set():
                if text.strip() == "/quit":
                    return True
                if text.strip():
                    print("not sent, the other user already left")
                return False
            result = handle_command(text)
            if result == "quit":
                return True
            if result == "send":
                message = send_message(connection, username, text)
                if message:
                    with print_lock:
                        show_message(message)
    except OSError:
        print("\n--- connection lost, your message was not sent ---")
        return False
    except (KeyboardInterrupt, EOFError):
        return True
    finally:
        connection.close()
        listener.join(timeout=2)


# --- start menu: the program begins here and comes back after each chat ---
def main():
    # don't crash if the terminal can't show an emoji
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print("\n----------------------------------------")
    print("python chat")
    print("----------------------------------------")
    try:
        username = ask_username()
        while True:
            print(f"\nsigned in as: {username} | not connected")
            print("\n  1. host a chat\n  2. join a chat\n  3. quit\n")
            choice = input("choose an option (1-3): ").strip()
            if choice in ("3", "/quit"):
                break
            if choice not in ("1", "2"):
                print("choose 1, 2, or 3")
                continue

            try:
                if choice == "1":
                    connection = host_chat(ask_port(), username)
                else:
                    ip = input("host's ip address: ").strip()
                    if not ip:
                        print("the ip address cannot be empty")
                        continue
                    connection = join_chat(ip, ask_port(), username)
            except KeyboardInterrupt:
                print("\ncancelled")
                continue

            if connection and chat(connection, username):
                break
    except (KeyboardInterrupt, EOFError):
        pass
    print("\ngoodbye!")


# --- new messages: add an id and timestamp to what the user typed ---
def create_message(username, text):
    return check_message({
        "type": "message",
        "id": str(uuid.uuid4()),
        "username": username,
        "text": text.replace("\t", " "),
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
    })


# --- commands: run anything starting with /, otherwise send it as a message ---
def handle_command(text):
    text = text.strip()
    if text == "/help":
        print("\n--- commands ---\n")
        print("  /help          show commands\n")
        print("  /history       view messages saved on this computer\n")
        print("  /search hello  find messages containing hello\n")
        print("  /user alex     show messages from alex\n")
        print("  /clear         clear the history on this computer only\n")
        print("  /quit          leave the chat\n")
        return "skip"
    parts = text.split(maxsplit=1)
    if parts and parts[0] in ("/search", "/user"):
        if len(parts) < 2:
            print("example: /search hello or /user alex")
        elif parts[0] == "/search":
            view_history(search=parts[1])
        else:
            view_history(username=parts[1])
        return "skip"
    if text == "/history":
        view_history()
        return "skip"
    if text == "/clear":
        clear_history()
        return "skip"
    if text == "/quit":
        return "quit"
    if not text:
        print("no message entered")
        return "skip"
    if text.startswith("/"):
        print("unknown command. type /help for commands")
        return "skip"
    return "send"


# --- history: save, view, and clear the messages stored on this computer ---
def load_history():
    # each line is one message. the id check keeps the same message from showing twice
    messages = {}
    try:
        with open(HISTORY_FILE, "rb") as history:
            for line in history:
                try:
                    message = check_message(read_json(line))
                    messages.setdefault(message["id"], message)
                except ValueError:
                    continue    # skip blank or damaged lines
    except FileNotFoundError:
        pass
    return list(messages.values())


def save_history(message):
    try:
        with history_lock:
            if any(saved["id"] == message["id"] for saved in load_history()):
                return True
            with open(HISTORY_FILE, "ab+") as history:
                # if a crash cut off the last line, start on a new one
                if history.seek(0, os.SEEK_END) > 0:
                    history.seek(-1, os.SEEK_END)
                    if history.read(1) != b"\n":
                        history.write(b"\n")
                line = json.dumps(message, ensure_ascii=False) + "\n"
                history.write(line.encode("utf-8"))
        return True
    except OSError as error:
        print(f"could not save history: {error}")
        return False


def view_history(search="", username=""):
    try:
        with history_lock:
            messages = load_history()
    except OSError as error:
        print(f"could not read history: {error}")
        return
    if search:
        messages = [m for m in messages if search.casefold() in m["text"].casefold()]
    if username:
        messages = [m for m in messages if m["username"].casefold() == username.casefold()]

    with print_lock:
        print("\n----------------------------------------")
        print("chat history saved on this computer")
        if search:
            print(f"search: {search}")
        if username:
            print(f"user: {username}")
        print("----------------------------------------")
        print(f"messages: {len(messages)}")
        if not messages:
            print("no matching messages" if search or username else "no saved messages yet")
        for message in messages:
            show_message(message)


def clear_history():
    print("\n--- clear history ---\n")
    print("this deletes the history on this computer only.")
    print("the other user keeps their own copy.\n")
    answer = input("type yes to confirm, or press enter to cancel: ").strip().lower()
    if answer != "yes":
        print("history was not cleared")
        return False
    try:
        with history_lock:
            open(HISTORY_FILE, "w").close()
        print("history cleared")
        return True
    except OSError as error:
        print(f"could not clear history: {error}")
        return False


if __name__ == "__main__":
    main()

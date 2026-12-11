# peer-to-peer chat: one user hosts, the other joins, and they talk directly over tcp.
# flow: pick a username -> host or join -> chat -> leave

import sys
import threading

from display import ask, format_message, show
from history import clear_history, search_history
from messages import MAX_USERNAME_LENGTH, clean_text
from network import host_chat, join_chat, receive_messages, send_message


DEFAULT_PORT = 5050
PROMPT = "You > "
HELP = """
--- commands ---

  /help          show commands
  /history       view messages saved on this computer
  /search hello  find messages containing hello
  /user alex     show messages from alex
  /clear         clear the history on this computer only
  /quit          leave the chat (ctrl+c works too)
"""


# --- prompts: ask the user for details ---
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


# --- commands: run anything starting with /, otherwise send it as a message ---
def handle_command(text):
    text = text.strip()
    if text == "/help":
        show(HELP)
        return "skip"
    parts = text.split(maxsplit=1)
    if parts and parts[0] in ("/search", "/user"):
        if len(parts) < 2:
            show("example: /search hello or /user alex")
        elif parts[0] == "/search":
            view_history(text=parts[1])
        else:
            view_history(username=parts[1])
        return "skip"
    if text == "/history":
        view_history()
        return "skip"
    if text == "/clear":
        confirm_clear()
        return "skip"
    if text == "/quit":
        return "quit"
    if not text:
        show("no message entered")
        return "skip"
    if text.startswith("/"):
        show("unknown command. type /help for commands")
        return "skip"
    return "send"


def view_history(text="", username=""):
    try:
        messages = search_history(text, username)
    except OSError as error:
        show(f"could not read history: {error}")
        return
    line = "----------------------------------------"
    lines = ["", line, "chat history saved on this computer"]
    if text:
        lines.append(f"search: {text}")
    if username:
        lines.append(f"user: {username}")
    lines += [line, f"messages: {len(messages)}"]
    if not messages:
        lines.append("no matching messages" if text or username else "no saved messages yet")
    show("\n".join(lines + [format_message(message) for message in messages]))


def confirm_clear():
    show("\n--- clear history ---\n\nthis deletes the history on this computer only.\n"
         "the other user keeps their own copy.\n")
    answer = ask("type yes to confirm, or press enter to cancel: ").strip().lower()
    if answer != "yes":
        show("history was not cleared")
        return
    try:
        clear_history()
        show("history cleared")
    except OSError as error:
        show(f"could not clear history: {error}")


# --- chat loop: runs while two users are connected ---
def chat(connection, username):
    # talk until someone leaves. returns True if this user wants to quit the program
    print(f"\n--- connected to {connection.peer} ---")
    print("type a message and press enter to send it. type /help for commands\n")
    listener = threading.Thread(target=receive_messages, args=(connection,), daemon=True)
    try:
        listener.start()
        while not connection.closed.is_set():
            text = ask(PROMPT)
            if connection.closed.is_set():
                if text.strip() == "/quit":
                    return True
                if text.strip():
                    show("not sent, the other user already left")
                return False
            result = handle_command(text)
            if result == "quit":
                return True
            if result == "send":
                message = send_message(connection, username, text)
                if message:
                    show(format_message(message))
        return False
    except OSError:
        show("\n--- connection lost, your message was not sent ---")
        return False
    except (KeyboardInterrupt, EOFError):
        return True
    finally:
        connection.close()
        if listener.is_alive():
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

            if choice == "1":
                connection = host_chat(ask_port(), username)
            else:
                ip = input("host's ip address: ").strip()
                if not ip:
                    print("the ip address cannot be empty")
                    continue
                connection = join_chat(ip, ask_port(), username)

            if connection and chat(connection, username):
                break
    except (KeyboardInterrupt, EOFError):
        pass    # ctrl+c exits from anywhere. sockets were closed on the way here
    print("\ngoodbye!")


if __name__ == "__main__":
    main()

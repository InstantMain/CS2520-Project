# PyChat, terminal version: one user hosts, the other joins, and they talk
# directly over tcp. for the window version, run gui.py instead.
# flow: pick a username -> host or join -> chat -> leave

import sys
import threading
import time

from addresses import LOCAL_ONLY, usable_adapters
from diagnostics import start_logging
from display import ask, format_conversation, format_message, format_time, notify, show
from history import delete_conversation, list_conversations, list_sessions, search_history
from messages import MAX_USERNAME_LENGTH, clean_text
from network import (DEFAULT_PORT, DELIVERED, SENT, UNCONFIRMED, host_chat, join_chat, parse_port,
                     receive_messages, send_message)


PROMPT = "You > "
ACK_WAIT = 0.5    # seconds to wait for an acknowledgment before showing a message as sent
HELP = """
--- commands ---

  /help          show commands
  /info          show who is connected, for how long, and message counts
  /history       view saved messages with this user
  /search hello  find your saved messages containing hello
  /user alex     show your saved messages from alex
  /clear         delete saved messages with this user from this computer
  /quit          leave the chat (ctrl+c works too)
"""


# --- prompts: ask the user for details ---
def ask_username():
    while True:
        try:
            return clean_text(input("enter your username: "), "username", MAX_USERNAME_LENGTH)
        except ValueError as error:
            notify("WARNING", f"Invalid username: {error}. Try again.")


def ask_port():
    while True:
        try:
            return parse_port(input(f"port (press enter for {DEFAULT_PORT}): "))
        except ValueError as error:
            notify("WARNING", str(error))


# --- history: show and delete saved messages, connected or not ---
def show_messages(title, messages):
    line = "----------------------------------------"
    lines = ["", line, title, line, f"messages: {len(messages)}"]
    if not messages:
        lines.append("no saved messages found")
    show("\n".join(lines + [format_message(message) for message in messages]))


def search_mine(local, **filters):
    # this user's conversations, plus older messages that don't say whose they were
    return search_history(local="", **filters) + search_history(local=local, **filters)


def confirm_delete(local, peer):
    name = format_conversation(local, peer)
    count = len(search_history(local=local, peer=peer))
    show(f"\nthis permanently deletes {count} saved message(s) from this computer:\n  {name}")
    show("the other user keeps their own copy.\n")
    answer = ask("type yes to confirm, or press enter to cancel: ").strip().lower()
    if answer != "yes":
        notify("INFO", "Nothing was deleted.")
        return
    delete_conversation(local, peer)
    notify("INFO", f"Deleted saved messages: {name}.")


def browse_history():
    # pick a conversation, then a session
    conversations = list_conversations()
    if not conversations:
        notify("INFO", "No saved messages yet.")
        return
    print("\nsaved conversations:")
    for number, entry in enumerate(conversations, 1):
        name = format_conversation(entry["local"], entry["peer"])
        print(f"  {number}. {name} ({entry['count']} messages)")
    answer = input("\nchoose a number, type words to search, or press enter to go back: ").strip()
    if not answer:
        return
    if not answer.isdecimal() or not 1 <= int(answer) <= len(conversations):
        show_messages(f"search: {answer}", search_history(text=answer))
        return

    entry = conversations[int(answer) - 1]
    local, peer = entry["local"], entry["peer"]
    name = format_conversation(local, peer)
    sessions = list_sessions(local, peer) if peer else []
    for number, session in enumerate(sessions, 1):
        print(f"  {number}. {format_time(session['start'])} ({session['count']} messages)")
    answer = input("\npress enter to view everything, choose a session number, "
                   "or type delete: ").strip().lower()
    if answer == "delete":
        confirm_delete(local, peer)
    elif not answer:
        show_messages(name, search_history(local=local, peer=peer))
    elif answer.isdecimal() and 1 <= int(answer) <= len(sessions):
        session = sessions[int(answer) - 1]
        show_messages(f"{name}, {format_time(session['start'])}",
                      search_history(local=local, peer=peer, session=session["session"]))
    else:
        notify("WARNING", "That is not one of the choices.")


# --- commands: run anything starting with /, otherwise send it as a message ---
def handle_command(text, connection):
    text = text.strip()
    username, peer = connection.username, connection.peer
    parts = text.split(maxsplit=1)
    try:
        if text == "/quit":
            return "quit"
        if not text:
            notify("WARNING", "No message entered.")
        elif not text.startswith("/"):
            return "send"
        elif text == "/help":
            show(HELP)
        elif text == "/info":
            show("\n".join(f"  {name}: {value}" for name, value in connection.info().items()))
        elif text == "/history":
            show_messages(format_conversation(username, peer),
                          search_history(local=username, peer=peer))
        elif text == "/clear":
            confirm_delete(username, peer)
        elif parts[0] in ("/search", "/user") and len(parts) < 2:
            notify("WARNING", "Add what to look for, such as /search hello or /user alex.")
        elif parts[0] == "/search":
            show_messages(f"search: {parts[1]}", search_mine(username, text=parts[1]))
        elif parts[0] == "/user":
            show_messages(f"user: {parts[1]}", search_mine(username, username=parts[1]))
        else:
            notify("WARNING", "Unknown command. Type /help for commands.")
    except OSError as error:
        notify("ERROR", f"Could not use the saved history. ({error})")
    return "skip"


# --- chat loop: runs while two users are connected ---
def listen(connection):
    # runs in the background, showing messages as they arrive
    if receive_messages(connection, lambda message: show(format_message(message)), notify):
        show("press enter to go back to the menu")


def show_sent(connection, message, waiting):
    # the acknowledgment usually arrives right away, so wait a moment for it. terminal text
    # can't be changed later, so messages still waiting get a separate update
    message_id = message["id"]
    end = time.monotonic() + ACK_WAIT
    while connection.states[message_id] == SENT and time.monotonic() < end:
        time.sleep(0.02)
    waiting[message_id] = message["text"]
    state = connection.states[message_id]
    if state == DELIVERED:
        del waiting[message_id]
    show(format_message(message, state))


def chat(connection):
    # talk until someone leaves. returns True if this user wants to quit the program
    notify("INFO", f"Connected to {connection.peer}.")
    print("type a message and press enter to send it. type /help for commands\n")
    waiting = {}    # messages shown before they were acknowledged

    def on_state(message_id, state):
        if message_id in waiting:
            text = waiting[message_id]
            if state == DELIVERED:
                notify("INFO", f"Delivered: {text}")
            elif state == UNCONFIRMED:
                notify("WARNING", f"Unconfirmed, it may not have arrived: {text}")
    connection.on_state = on_state
    listener = threading.Thread(target=listen, args=(connection,), daemon=True)
    try:
        listener.start()
        while not connection.closed.is_set():
            text = ask(PROMPT)
            if connection.closed.is_set():
                if text.strip() == "/quit":
                    return True
                if text.strip():
                    notify("ERROR", "Message not sent because you are not connected. "
                                    "Host or join again.")
                return False
            result = handle_command(text, connection)
            if result == "quit":
                return True
            if result == "send":
                message = send_message(connection, text, notify)
                if message:
                    show_sent(connection, message, waiting)
        return False
    except (KeyboardInterrupt, EOFError):
        return True
    finally:
        connection.close()
        if listener.is_alive():
            listener.join(timeout=2)
        connection.check_deadlines(ended=True)


# --- start menu: the program begins here and comes back after each chat ---
def main():
    # don't crash if the terminal can't show an emoji
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print("\n----------------------------------------")
    print("pychat")
    print("----------------------------------------")
    try:
        username = ask_username()
        while True:
            print(f"\nsigned in as: {username} | not connected")
            print("\n  1. host a chat\n  2. join a chat\n  3. saved history\n  4. quit\n")
            choice = input("choose an option (1-4): ").strip()
            if choice in ("4", "/quit"):
                break
            connection = None
            if choice == "1":
                port = ask_port()
                address = None
                if not usable_adapters():
                    notify("WARNING", "No usable network connection was found.")
                    if input("type yes to host for this computer only: ").strip().lower() == "yes":
                        address = LOCAL_ONLY
                    else:
                        continue
                print("press ctrl+c to exit")
                connection = host_chat(port, username, notify, address=address)
            elif choice == "2":
                ip = input("host's ip address: ").strip()
                if ip:
                    connection = join_chat(ip, ask_port(), username, notify)
                else:
                    notify("WARNING", "The IP address cannot be empty.")
            elif choice == "3":
                try:
                    browse_history()
                except OSError as error:
                    notify("ERROR", f"Could not use the saved history. ({error})")
            else:
                notify("WARNING", "Choose 1, 2, 3, or 4.")

            if connection and chat(connection):
                break
    except (KeyboardInterrupt, EOFError):
        pass    # ctrl+c exits from anywhere. sockets were closed on the way here
    print("\ngoodbye!")


if __name__ == "__main__":
    start_logging()
    main()

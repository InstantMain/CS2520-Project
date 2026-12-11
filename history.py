# history: save, load, search, and clear the messages stored on this computer

import json
import os
import threading

from messages import check_message, read_json


HISTORY_FILE = "chat_history.txt"
history_lock = threading.Lock()    # both threads save, so only let one do it at a time


def load_history():
    # each line is one message. the id check keeps the same message from showing twice
    messages = {}
    try:
        with open(HISTORY_FILE, "rb") as file:
            for line in file:
                try:
                    message = check_message(read_json(line))
                    messages.setdefault(message["id"], message)
                except ValueError:
                    continue    # skip blank or damaged lines
    except FileNotFoundError:
        pass
    return list(messages.values())


def save_history(message):
    with history_lock:
        if any(saved["id"] == message["id"] for saved in load_history()):
            return
        with open(HISTORY_FILE, "ab+") as file:
            # if a crash cut off the last line, start on a new one
            if file.seek(0, os.SEEK_END) > 0:
                file.seek(-1, os.SEEK_END)
                if file.read(1) != b"\n":
                    file.write(b"\n")
            line = json.dumps(message, ensure_ascii=False) + "\n"
            file.write(line.encode("utf-8"))


def search_history(text="", username=""):
    # with no arguments, returns everything
    with history_lock:
        messages = load_history()
    if text:
        messages = [m for m in messages if text.casefold() in m["text"].casefold()]
    if username:
        messages = [m for m in messages if m["username"].casefold() == username.casefold()]
    return messages


def clear_history():
    with history_lock:
        open(HISTORY_FILE, "w").close()

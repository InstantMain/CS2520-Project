# history: save, load, search, and delete the messages stored on this computer.
# each conversation (your name + the other user's name) has its own file. every line in it
# is one message plus who was talking and which session it belongs to

import hashlib
import json
import os
import re
import threading

from messages import (MAX_USERNAME_LENGTH, check_id, check_message, check_timestamp,
                      clean_text, read_json)


HISTORY_FOLDER = "chat_history"
LEGACY_FILE = "chat_history.txt"    # from older versions, which didn't save who was talking
history_lock = threading.Lock()     # both threads save, so only let one do it at a time


def conversation_file(local, peer):
    # usernames can contain characters that aren't safe in a file name, so keep only simple
    # ones. the code at the end still gives every pair of names a different file
    if not peer:
        return LEGACY_FILE
    names = [local.casefold(), peer.casefold()]
    readable = "_".join(re.sub("[^a-z0-9]", "", name) for name in names)
    code = hashlib.sha256(json.dumps(names).encode()).hexdigest()[:16]
    return os.path.join(HISTORY_FOLDER, f"{readable}_{code}.jsonl")


def check_record(data):
    # check a saved message. raises ValueError if it's damaged
    record = check_message(data)
    for name in ("local", "peer"):
        record[name] = clean_text(data.get(name), name, MAX_USERNAME_LENGTH)
    if record["username"] not in (record["local"], record["peer"]):
        raise ValueError("the sender is not part of this conversation")
    record["session"] = data.get("session")
    record["session_start"] = data.get("session_start")
    check_id(record["session"])
    check_timestamp(record["session_start"])
    return record


def check_legacy(data):
    # we can't tell who was in these conversations, so leave those fields empty
    return {**check_message(data), "local": "", "peer": "", "session": "", "session_start": ""}


def check_saved(data, check):
    # a damaged date shouldn't hide the whole message, so leave the date empty instead
    if not isinstance(data, dict):
        raise ValueError("not a saved message")
    damaged = {}
    for name in ("timestamp", "session_start"):
        try:
            check_timestamp(data.get(name))
        except ValueError:
            damaged[name] = ""
    record = check({**data, **dict.fromkeys(damaged, "2000-01-01T00:00:00+00:00")})
    return {**record, **damaged} if damaged else record


def read_file(path):
    # the id check keeps the same message from showing twice
    check = check_legacy if path == LEGACY_FILE else check_record
    records = {}
    try:
        with open(path, "rb") as file:
            for line in file:
                try:
                    record = check_saved(read_json(line), check)
                    records.setdefault(record["id"], record)
                except ValueError:
                    continue    # skip blank or damaged lines
    except FileNotFoundError:
        pass
    return list(records.values())


def history_version():
    # changes whenever anything is saved or deleted, so we know when to load it again
    paths = [LEGACY_FILE]
    if os.path.isdir(HISTORY_FOLDER):
        paths += [os.path.join(HISTORY_FOLDER, name) for name in sorted(os.listdir(HISTORY_FOLDER))]
    version = []
    for path in paths:
        try:
            info = os.stat(path)
            version.append((path, info.st_mtime_ns, info.st_size))
        except FileNotFoundError:
            pass
    return version


def load_history():
    # everything saved on this computer, starting with the older messages
    with history_lock:
        records = read_file(LEGACY_FILE)
        if os.path.isdir(HISTORY_FOLDER):
            for name in sorted(os.listdir(HISTORY_FOLDER)):
                if name.endswith(".jsonl"):
                    records += read_file(os.path.join(HISTORY_FOLDER, name))
    return records


def save_history(message, connection):
    record = check_record({
        **message,
        "local": connection.username,
        "peer": connection.peer,
        "session": connection.session,
        "session_start": connection.session_start,
    })
    path = conversation_file(connection.username, connection.peer)
    with history_lock:
        if any(saved["id"] == record["id"] for saved in read_file(path)):
            return
        os.makedirs(HISTORY_FOLDER, exist_ok=True)
        with open(path, "ab+") as file:
            # if a crash cut off the last line, start on a new one
            if file.seek(0, os.SEEK_END) > 0:
                file.seek(-1, os.SEEK_END)
                if file.read(1) != b"\n":
                    file.write(b"\n")
            line = json.dumps(record, ensure_ascii=False) + "\n"
            file.write(line.encode("utf-8"))


def search_history(text="", username="", local=None, peer=None, session=None):
    # None means "any". with no arguments, returns everything
    found = []
    for record in load_history():
        if text and text.casefold() not in record["text"].casefold():
            continue
        if username and record["username"].casefold() != username.casefold():
            continue
        if local is not None and record["local"].casefold() != local.casefold():
            continue
        if peer is not None and record["peer"].casefold() != peer.casefold():
            continue
        if session is not None and record["session"] != session:
            continue
        found.append(record)
    return found


def list_conversations():
    # one entry for each pair of users, with how many messages are saved
    found = {}
    for record in load_history():
        key = (record["local"].casefold(), record["peer"].casefold())
        entry = found.setdefault(
            key, {"local": record["local"], "peer": record["peer"], "count": 0})
        entry["count"] += 1
    return list(found.values())


def list_sessions(local, peer):
    # one entry for each time these two users connected, oldest first
    found = {}
    for record in search_history(local=local, peer=peer):
        entry = found.setdefault(
            record["session"],
            {"session": record["session"], "start": record["session_start"], "count": 0})
        entry["count"] += 1
    return list(found.values())


def delete_conversation(local, peer):
    # an empty peer means the older messages
    with history_lock:
        try:
            os.remove(conversation_file(local, peer))
        except FileNotFoundError:
            pass

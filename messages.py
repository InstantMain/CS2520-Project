# messages: create them, check them, and read them from json.
# each message is one line of json, checked before it's sent or shown

import json
import unicodedata
import uuid
from datetime import datetime


MAX_MESSAGE_LENGTH = 500
MAX_USERNAME_LENGTH = 30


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


def create_message(username, text):
    return check_message({
        "type": "message",
        "id": str(uuid.uuid4()),
        "username": username,
        "text": text.replace("\t", " "),
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
    })


def read_json(line):
    # turn bytes into python data. anything broken becomes a ValueError
    try:
        return json.loads(line.decode("utf-8"))
    except RecursionError:
        raise ValueError("json is nested too deeply")

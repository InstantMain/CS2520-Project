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


def check_id(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("invalid id")


def check_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    try:
        date = datetime.fromisoformat(value)
        date.astimezone()
    except (OverflowError, OSError):
        raise ValueError("invalid timestamp")
    if date.tzinfo is None:
        raise ValueError("timestamp has no timezone")


def current_timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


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
    check_id(clean["id"])
    check_timestamp(clean["timestamp"])
    return clean


def create_ack(message_id):
    # an acknowledgment tells the other side that we received one of their messages
    return {"type": "ack", "id": message_id}


def check_ack(ack):
    # returns the id of the message it's about. raises ValueError if it isn't valid
    check_id(ack.get("id"))
    return ack["id"]


def create_message(username, text):
    return check_message({
        "type": "message",
        "id": str(uuid.uuid4()),
        "username": username,
        "text": text.replace("\t", " "),
        "timestamp": current_timestamp(),
    })


def read_json(line):
    # turn bytes into python data. anything broken becomes a ValueError
    try:
        return json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("not valid json")

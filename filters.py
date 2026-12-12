# filters: search, filter, and sort saved chats and messages. nothing here changes what's
# saved, it only makes new lists to show. a "chat" is everything saved with one person

import unicodedata
from datetime import date, datetime

from display import format_conversation


NEWEST = "Newest first"
OLDEST = "Oldest first"
A_TO_Z = "A–Z"
Z_TO_A = "Z–A"
CHAT_SORTS = (NEWEST, OLDEST, A_TO_Z, Z_TO_A)
MESSAGE_SORTS = (OLDEST, NEWEST, A_TO_Z, Z_TO_A)


# --- dates: what the user types and what's saved ---
def parse_date(text):
    # returns a date, or None if nothing was entered. raises ValueError if it isn't a date
    text = text.strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    raise ValueError(f"'{text}' is not a date. Use year-month-day, such as {date.today()}")


def local_time(timestamp):
    # in this computer's timezone, or None if the timestamp is missing or damaged
    try:
        return datetime.fromisoformat(timestamp).astimezone()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def local_date(timestamp):
    time = local_time(timestamp)
    return time.date() if time else None


def in_range(day, start, end):
    # both ends count. None means there's no limit on that side
    if start is None and end is None:
        return True
    return day is not None and (start is None or day >= start) and (end is None or day <= end)


# --- text ---
def normalize(text):
    # so that capital letters, extra spaces, and equivalent characters don't matter
    if not isinstance(text, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def sort_text(text):
    # None if there's nothing to alphabetize, such as a message with only emoji
    text = normalize(text)
    return text if any(char.isalnum() for char in text) else None


def sort_by(items, key, reverse=False):
    # items without a key go last either way. equal items always keep their order
    keyed = [(key(item), item) for item in items]
    found = [pair for pair in keyed if pair[0] is not None]
    found.sort(key=lambda pair: pair[0], reverse=reverse)
    return [item for _, item in found] + [item for value, item in keyed if value is None]


# --- messages ---
def filter_messages(records, text="", start=None, end=None):
    text = normalize(text)
    return [record for record in records
            if (not text or text in normalize(record.get("text")))
            and ((start is None and end is None)
                 or in_range(local_date(record.get("timestamp")), start, end))]


def sort_messages(records, order=OLDEST):
    if order in (A_TO_Z, Z_TO_A):
        return sort_by(records, lambda record: sort_text(record.get("text")), order == Z_TO_A)
    return sort_by(records, lambda record: local_time(record.get("timestamp")), order == NEWEST)


# --- chats ---
def chat_key(record):
    # usernames that only differ in capital letters are the same person
    return record["local"].casefold(), record["peer"].casefold()


def list_chats(records):
    # one entry for each pair of users, with the sessions inside it
    chats = {}
    for record in records:
        key = chat_key(record)
        if key not in chats:
            chats[key] = {"local": record["local"], "peer": record["peer"],
                          "title": format_conversation(record["local"], record["peer"]),
                          "people": set(), "count": 0, "days": set(), "last": None,
                          "sessions": {}}
        chat = chats[key]
        time = local_time(record.get("timestamp"))
        chat["people"].add(record["username"])
        chat["count"] += 1
        if time:
            chat["days"].add(time.date())
            chat["last"] = max(chat["last"] or time, time)
        if record["peer"]:
            session = chat["sessions"].setdefault(
                record["session"], {"session": record["session"],
                                    "start": record["session_start"], "count": 0, "days": set()})
            session["count"] += 1
            if time:
                session["days"].add(time.date())
    for chat in chats.values():
        chat["sessions"] = list(chat["sessions"].values())
    return list(chats.values())


def matches_dates(entry, start, end):
    # a chat or session matches if any of its messages do
    if start is None and end is None:
        return True
    return any(in_range(day, start, end) for day in entry["days"])


def filter_chats(chats, text="", start=None, end=None):
    text = normalize(text)
    return [chat for chat in chats
            if (not text or any(text in normalize(name) for name in
                                (chat["title"], chat["local"], chat["peer"], *chat["people"])))
            and matches_dates(chat, start, end)]


def sort_chats(chats, order=NEWEST):
    if order in (A_TO_Z, Z_TO_A):
        return sort_by(chats, lambda chat: normalize(chat["title"]), order == Z_TO_A)
    return sort_by(chats, lambda chat: chat["last"], order == NEWEST)

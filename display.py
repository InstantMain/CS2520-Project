# display: format messages and print without the two threads mixing their output

import threading
from datetime import datetime
from textwrap import fill


print_lock = threading.Lock()    # the only print lock. both threads print through show()
current_prompt = ""              # the question on screen right now, if any


def show(text):
    # print without mixing with the other thread. if the user is in the middle of typing,
    # leave that line alone, print below it, and show the prompt again
    with print_lock:
        prompt = current_prompt
        if prompt:
            print()
        print(text)
        if prompt:
            print(prompt, end="", flush=True)


def ask(prompt):
    # like input(), but show() knows which prompt to put back
    global current_prompt
    with print_lock:
        current_prompt = prompt
        print(prompt, end="", flush=True)
    try:
        return input()
    finally:
        current_prompt = ""


def format_message(message):
    # the name always comes from the message itself, never from who is typing
    timestamp = datetime.fromisoformat(message["timestamp"]).astimezone()
    header = f"{message['username']} | {timestamp:%b %d, %Y at %I:%M %p}"
    body = fill(message["text"], width=68, initial_indent="  ", subsequent_indent="  ")
    return f"\n{header}\n{body}\n"

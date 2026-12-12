# display: format messages for both versions of the program, and print in the terminal
# without the two threads mixing their output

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


def notify(level, text):
    # level is INFO, WARNING, or ERROR
    show(f"[{level}] {text}")


def format_time(timestamp):
    if not timestamp:
        return "unknown time"    # it was damaged in the saved history
    return f"{datetime.fromisoformat(timestamp).astimezone():%b %d, %Y at %I:%M %p}"


def format_conversation(local, peer):
    # messages saved by older versions didn't record who was in the conversation
    return f"{local} with {peer}" if peer else "Older messages (participants not recorded)"


def format_message(message, state=""):
    # the name always comes from the message itself, never from who is typing
    header = f"{message['username']} | {format_time(message['timestamp'])}"
    if state:
        header += f" | {state}"
    body = fill(message["text"], width=68, initial_indent="  ", subsequent_indent="  ")
    return f"\n{header}\n{body}\n"

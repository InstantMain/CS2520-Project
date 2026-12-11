import json
from datetime import datetime
from textwrap import fill


CHAT_FILE = "messages.json"
MAX_MESSAGE_LENGTH = 500


'''
person 1: set up the json file and handle reading and saving messages.
handle file errors and make sure messages aren't lost when both users save.
'''
def setup_file():
    pass


def load_messages():
    pass


def save_messages(messages):
    pass


'''
person 2: add messages to the json file and check for new ones.
use a background thread so users can still type while messages come in.
'''
def send_message(username, text):
    pass


def receive_messages():
    pass


'''
person 3: ask for a username and handle what the user types.
show messages and errors in the terminal.
'''
def show_message(message):
    timestamp = datetime.fromisoformat(message["timestamp"])
    print(f"\n{message['username']} | {timestamp:%b %d, %Y at %I:%M %p}")
    print(fill(message["text"], width=68, initial_indent="  ", subsequent_indent="  "))
    print()


def main():
    
    
    
    
    
    
    
    
    
    
    #test menu
    message = None
    message_saved = False
    try:
        print("\nchat features\n")
        username = input("enter your username: ").strip()
        while not username:
            print("username cannot be empty")
            username = input("enter your username: ").strip()
        while True:
            print("\n----------------------------------------")
            print("person 4 | chat features")
            print(f"signed in as: {username}")
            print("----------------------------------------")
            print("\n  1. create a message\n  2. try a command\n  3. save last message\n  4. exit\n")
            print("----------------------------------------")
            choice = input("\nchoose an option (1-4): ").strip()

            if choice == "1":
                print("\n--- create a message ---\n")
                print("example: hello team\n")
                text = input(f"message (max {MAX_MESSAGE_LENGTH} characters): ")
                try:
                    message = create_message(username, text)
                    message_saved = False
                    print("\nmessage created:")
                    show_message(message)
                except ValueError as error:
                    print(f"\nerror: {error}\n")
            elif choice == "2":
                print("\n--- try a command ---\n")
                print("examples:\n  /history\n  /search hello\n  /user alex\n  /help\n")
                result = handle_command(input("enter a command or message: "))
                if result == "cleared":
                    message_saved = False
                if result == "quit":
                    print("\ngoodbye!")
                    break
                if result == "send":
                    print("\nthis is a regular message, ready to send\n")
            elif choice == "3":
                print("\n--- save message ---\n")
                if message is None:
                    print("nothing to save yet. choose option 1 to create a message\n")
                elif message_saved:
                    print("this message has already been saved\n")
                elif save_history(message):
                    message_saved = True
                    print("\nmessage saved successfully to chat_history.txt")
                    show_message(message)
            elif choice == "4":
                print("\ngoodbye!")
                break
            else:
                print("choose 1, 2, 3, or 4")
            input("\npress enter to return to the menu...")
    except (KeyboardInterrupt, EOFError):
        print("\nexiting test menu")


'''
person 4: give each message a username, text, and timestamp.
handle empty messages, /help, /quit, and save chat history to a text file.
'''
def create_message(username, text):
    username = username.strip()
    text = text.strip()
    if not username or not text:
        raise ValueError("username and message cannot be empty")
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ValueError(f"message cannot be longer than {MAX_MESSAGE_LENGTH} characters")

    return {
        "username": username,
        "text": text,
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds")
    }


def handle_command(text):
    text = text.strip()
    if text == "/help":
        print("\n--- commands ---\n")
        print("  /help          show commands\n\n  /history       view saved messages\n\n  /search hello  find messages containing hello\n\n  /user alex     show messages from alex\n\n  /clear         clear saved history\n\n  /quit          leave the chat\n")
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
        if clear_history():
            return "cleared"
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


def save_history(message, filename="chat_history.txt"):
    try:
        with open(filename, "a", encoding="utf-8") as history:
            history.write(
                f"[{message['timestamp']}] {message['username']}: {message['text']}\n"
            )
        return True
    except OSError as error:
        print(f"could not save history: {error}")
        return False


def view_history(search="", username=""):
    print("\n----------------------------------------")
    print("saved chat history")
    if search:
        print(f"search: {search}")
    if username:
        print(f"user: {username}")
    print("----------------------------------------")
    try:
        with open("chat_history.txt", "r", encoding="utf-8") as history:
            text = history.read().strip()
        messages = text.splitlines()
        if search or username:
            matches = []
            for line in messages:
                content = line.partition("] ")[2]
                author, separator, body = content.partition(": ")
                if not separator:
                    continue
                if search and search.casefold() not in body.casefold():
                    continue
                if username and author.casefold() != username.casefold():
                    continue
                matches.append(line)
            messages = matches
            print(f"matching messages: {len(messages)}\n")
        else:
            print(f"saved messages: {len(messages)}\n")
        if not messages:
            print("no matching messages" if search or username else "no saved messages yet")
        for line in messages:
            timestamp, separator, message = line.partition("] ")
            try:
                date = datetime.fromisoformat(timestamp.removeprefix("["))
                if not separator:
                    raise ValueError
                print(f"{date:%b %d, %Y at %I:%M %p}")
                print(fill(message, width=68, initial_indent="  ", subsequent_indent="  "))
                print()
            except ValueError:
                print(f"{line}\n")
    except FileNotFoundError:
        print("saved messages: 0\n")
        print("no saved messages yet")
    except OSError as error:
        print(f"could not read history: {error}")


def clear_history():
    print("\n--- clear history ---\n")
    print("this will delete all saved messages.\n")
    answer = input("type yes to confirm, or press enter to cancel: ").strip().lower()
    if answer != "yes":
        print("history was not cleared")
        return False
    try:
        with open("chat_history.txt", "w", encoding="utf-8") as history:
            history.write("")
        print("history cleared")
        return True
    except OSError as error:
        print(f"could not clear history: {error}")
        return False


if __name__ == "__main__":
    main()

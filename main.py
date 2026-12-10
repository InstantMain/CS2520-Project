import json
from datetime import datetime


CHAT_FILE = "messages.json"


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
    print(message["text"])


def main():



    
    #test menu
    message = None
    try:
        while True:
            print("\n----------------------------------------")
            print("person 4 | chat features")
            print("----------------------------------------")
            print("1. create a message\n2. try a command\n3. save last message\n4. view history\n5. exit")
            print("----------------------------------------")
            choice = input("choose an option (1-5): ").strip()

            if choice == "1":
                print("\ncreate a message")
                print("example: username = alex, message = hello team\n")
                username = input("username: ")
                text = input("message: ")
                try:
                    message = create_message(username, text)
                    print("\nmessage created:")
                    show_message(message)
                except ValueError as error:
                    print(error)
            elif choice == "2":
                print("\ntry a command")
                print("example: /help shows commands; /quit exits\n")
                result = handle_command(input("enter a command or message: "))
                if result == "quit":
                    print("\ngoodbye!")
                    break
                if result == "send":
                    print("this is a regular message, ready to send")
            elif choice == "3":
                if message is None:
                    print("\nnothing to save yet. choose option 1 to create a message")
                    continue
                if save_history(message):
                    print("\nmessage saved successfully to chat_history.txt")
                    show_message(message)
            elif choice == "4":
                view_history()
            elif choice == "5":
                print("\ngoodbye!")
                break
            else:
                print("choose 1, 2, 3, 4, or 5")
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

    return {
        "username": username,
        "text": text,
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds")
    }


def handle_command(text):
    text = text.strip()
    if text == "/help":
        print("\ncommands\n  /help  show commands\n  /quit  leave the chat")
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


def view_history():
    print("\n----------------------------------------")
    print("saved chat history")
    print("----------------------------------------")
    try:
        with open("chat_history.txt", "r", encoding="utf-8") as history:
            text = history.read().strip()
        if not text:
            print("no saved messages yet")
        for line in text.splitlines():
            timestamp, separator, message = line.partition("] ")
            try:
                date = datetime.fromisoformat(timestamp.removeprefix("["))
                if not separator:
                    raise ValueError
                print(f"{date:%b %d, %Y at %I:%M %p} | {message}\n")
            except ValueError:
                print(f"{line}\n")
    except FileNotFoundError:
        print("no saved messages yet")
    except OSError as error:
        print(f"could not read history: {error}")


if __name__ == "__main__":
    main()

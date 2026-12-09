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
    pass


def main():
    message = None
    try:
        while True:
            print("person 4 test menu\n1. create a message\n2. try a command\n3. save the last message to chat_history.txt\n4. exit")
            choice = input("choose an option: ").strip()

            if choice == "1":
                print("example: username: alex, message: hello team")
                username = input("username: ")
                text = input("message: ")
                try:
                    message = create_message(username, text)
                    print(json.dumps(message, indent=2, ensure_ascii=False))
                except ValueError as error:
                    print(error)
            elif choice == "2":
                print("example: /help shows commands, /quit exits, hello is a message")
                result = handle_command(input("enter a command or message: "))
                print(f"result: {result}")
                if result == "quit":
                    break
            elif choice == "3":
                if message is None:
                    print("nothing to save yet. choose option 1 to create a message")
                    continue
                if save_history(message):
                    print("message saved successfully to chat_history.txt")
                    print(f"{message['username']}: {message['text']}")
            elif choice == "4":
                print("exiting test menu")
                break
            else:
                print("choose 1, 2, 3, or 4")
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
        print("/help - show commands\n/quit - leave the chat")
        return "skip"
    if text == "/quit":
        return "quit"
    if not text:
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


if __name__ == "__main__":
    main()

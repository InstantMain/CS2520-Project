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
    pass


'''
person 4: give each message a username, text, and timestamp.
handle empty messages, /help, /quit, and save chat history to a text file.
'''
def create_message(username, text):
    pass


def handle_command(text):
    pass


def save_history(message):
    pass


if __name__ == "__main__":
    main()

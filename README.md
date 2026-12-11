# Peer-to-Peer Chat

A terminal chat program written in Python for CS 2520. Two people on the same Wi-Fi or
local network talk directly to each other: one hosts, the other joins. There is no
separate server, no account, and nothing to install besides Python.

## Features

- Direct connection between two computers over TCP
- Send and receive messages at the same time
- Chat history saved on each computer, with search
- Clear messages for wrong addresses, busy ports, and lost connections
- Checks every message before sending or showing it

## Requirements

- Python 3.13 or newer (tested on 3.14)
- Two computers on the same network, or two terminals on one computer

The program only uses modules that come with Python, so there is no `requirements.txt`.

## Quick start

Try it on one computer first. Open two terminals in the project folder and run this in
each one:

```
python main.py
```

| Step | Terminal 1 (host) | Terminal 2 (join) |
| --- | --- | --- |
| 1 | Enter a username | Enter a different username |
| 2 | Choose `1` | |
| 3 | Press Enter to use port 5050 | |
| 4 | | Choose `2` |
| 5 | | Enter `127.0.0.1` as the IP |
| 6 | | Press Enter to use port 5050 |

Both terminals should now say `connected to` and the other user's name. Type a message
and press Enter to send it. Every message is shown with its sender's name and the time:

```
You > hello

alex | Dec 11, 2026 at 02:30 PM
  hello
```

Running both from the same folder makes them share one history file, so `/clear` in either
one deletes it for both. To keep them separate, run the second copy from another folder with
`python path/to/main.py`.

## Chat between two computers

1. Connect both computers to the same network.
2. **Host:** choose `1` and pick a port. The program shows your IP and port.
3. **Host:** if Windows Firewall asks about Python, allow it on the type of network you
   are using (private or public).
4. **Join:** choose `2` and enter the host's IP and port.

Press Ctrl+C at any time to close the program, including while waiting for someone to join.
Once two users are connected, nobody else can join.

### Finding the host's IP

The IP shown by the program is usually right, but a VPN can make it wrong. To check it:

| System | Command |
| --- | --- |
| Windows | `ipconfig`, then find "IPv4 Address" under the Wi-Fi adapter |
| Mac | `ipconfig getifaddr en0` |
| Linux | `hostname -I` |

## Commands

Use these while connected. Anything that doesn't start with `/` is sent as a message.

| Command | What it does |
| --- | --- |
| `/help` | Show the list of commands |
| `/history` | Show all saved messages |
| `/search hello` | Show saved messages containing "hello" |
| `/user alex` | Show saved messages from alex |
| `/clear` | Delete the history on this computer, after asking you to confirm |
| `/quit` | Leave the chat and close the program (Ctrl+C does the same) |

History is saved in `chat_history.txt`, in the folder you run the program from. Each
computer keeps its own copy, so `/clear` doesn't affect the other user.

## How it works

1. **Connect:** the host listens on a port and the other user connects to it.
2. **Greet:** both sides send their username.
3. **Chat:** the main thread waits for typing while a background thread receives messages.
4. **Save:** each computer saves the messages it sends and receives.
5. **Leave:** when one user leaves, the other is told and can return to the menu.

Each message is one line of JSON:

```json
{"type": "message", "id": "0b9f6c1e-4c0e-4f0e-9a51-2f6d3c8a7b10", "username": "alex", "text": "hello", "timestamp": "2026-12-11T14:30:00-08:00"}
```

- **One line per message:** TCP can split or join data, so the newline marks where each
  message ends.
- **Unique ID:** keeps the same message from being saved twice, while still allowing the
  same text to be sent again.
- **Limits:** usernames can be up to 30 characters and messages up to 500. Invalid messages
  are ignored.
- **Different names:** two users with the same name can't connect, so it is always clear who
  sent a message.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| No answer | Check the IP, that both computers are on the same network, and the host's firewall |
| Connection refused | Check that the ports match and the host is still waiting |
| Port already in use | Host on another port, such as 5051, and have the other user enter it too |
| Both users have the same name | One user restarts the program and picks another name |
| Not a valid address | Check the IP for typos |
| Nothing works on campus Wi-Fi | Guest and campus networks often block this, so use a phone hotspot or home Wi-Fi |

## Limitations

- Only two users can chat at a time.
- Both users must be on the same network.
- Messages are not encrypted, so don't send anything private.
- If a message arrives while you are typing, it appears below what you typed and a new
  `You >` prompt is shown. The new prompt looks empty, but your text is kept and is sent
  when you press Enter. Python's `input()` can't redraw unfinished text.
- There are no delivery receipts. A message sent just as the other user loses connection is
  saved in your history even if they never got it.

## Demo

1. Connect two users and send messages both ways.
2. Send an emoji, then press Enter on an empty line to show the error.
3. Run `/history`, `/search`, and `/user`.
4. Close one terminal to show the other user being notified.
5. Host and join again on the same port.

## Tests

```
python -m unittest -v
```

The tests cover message checks, connections, history, Ctrl+C, sender names, and full
conversations between copies of the program on one computer.

All tests should pass in about 10 seconds. They need to create temporary folders and use local ports. A `PermissionError` about a
temporary folder means the computer or sandbox is blocking that. It is not a chat bug.

## Project files

| File | Purpose |
| --- | --- |
| `main.py` | Menus, prompts, commands, and the chat loop. Run this one |
| `network.py` | Hosting, joining, sending, and receiving |
| `messages.py` | Creating and checking messages |
| `history.py` | Saving, loading, searching, and clearing history |
| `display.py` | Formatting messages and printing safely from two threads |
| `test_main.py` | Automated tests |
| `chat_history.txt` | Your saved messages, created when you chat and not uploaded to GitHub |

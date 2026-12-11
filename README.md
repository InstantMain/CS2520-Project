# PyChat

A peer-to-peer chat program written in Python for CS 2520, with a window or a terminal
interface. Two people on the same Wi-Fi or local network talk directly to each other: one
hosts, the other joins. There is no separate server, no account, and nothing to install
besides Python.

## Features

- Direct connection between two computers over TCP
- Send and receive messages at the same time
- A window styled like an old internet forum, or a plain terminal version
- Chat history saved on each computer, sorted by who you talked to, with search
- Live info: who is connected, for how long, and how many messages were sent and received
- Shows whether each message was delivered
- Clear `[INFO]`, `[WARNING]`, and `[ERROR]` messages that say what to do next
- Checks every message before sending or showing it

## Requirements

- Python 3.13 or newer (tested on 3.14)
- Two computers on the same network, or one computer to try it out

The program only uses modules that come with Python, so there is no `requirements.txt`.
The window uses Tkinter, which is included with Python on Windows. On Linux you may need to
run `sudo apt install python3-tk`. The terminal version doesn't need it.

## How to start it

| Version | Command |
| --- | --- |
| Window | `python gui.py` |
| Terminal | `python main.py` |

Both versions can talk to each other.

## Quick start

Try it on one computer first. Open two terminals in the project folder and run
`python gui.py` in each one.

| Step | Window 1 (host) | Window 2 (join) |
| --- | --- | --- |
| 1 | Click **Host a chat** | Click **Join a chat** |
| 2 | Enter a username | Enter a different username |
| 3 | Click **Start hosting** | Enter `127.0.0.1` as the host's IP address |
| 4 | | Click **Connect** |

Leave the port empty to use the default, 5050.

Type a message and press Enter to send it. Every message is shown with its sender's name and
the time. Your own messages also say "(you)" and whether they were
[delivered](#message-states).

## Chat between two computers

Both computers need the same version of PyChat.

1. Connect both computers to the same network.
2. **Host:** start hosting. The program shows your IP and port.
3. **Host:** if Windows Firewall asks about Python, allow it on the type of network you
   are using (private or public).
4. **Join:** choose to join, then enter the host's IP and port.

Once two users are connected, nobody else can join.

### Finding the host's IP

The IP shown by the program is usually right, but a VPN can make it wrong. To check it:

| System | Command |
| --- | --- |
| Windows | `ipconfig`, then find "IPv4 Address" under the Wi-Fi adapter |
| Mac | `ipconfig getifaddr en0` |
| Linux | `hostname -I` |

## The window

There are three screens:

1. **Welcome:** choose to host or join, or open your saved history.
2. **Setup:** enter your details. **Back** returns to the first screen.
3. **Chat:** opens while you wait or connect. If connecting fails or you cancel, you go back to
   setup with everything you entered still there. After a chat ends, the messages stay until
   you click **Back to setup**.

The chat screen has these areas, and Status is on every screen:

| Area | What it does |
| --- | --- |
| Connection | Shows what's happening, the host's IP and port while waiting, and the Cancel or Disconnect button |
| Conversation | Shows messages and has the box you type in, plus the **Saved history** and **Hide info** buttons |
| Info | Your name, who you're connected to, for how long, and message counts. Hide it to give the conversation more room |
| Status | Warnings, errors, and connection events. Its title bar always shows the connection status: Not connected, Connecting (or Waiting for someone to join), or Connected |

| Shortcut | What it does |
| --- | --- |
| Enter | Send the message, or connect from the setup screen |
| F2 | Open saved history |
| Ctrl+Q | Close the window |

You can only send while connected. Text you haven't sent yet stays in the box when messages
arrive or the connection ends.

## The terminal

Run `python main.py`, enter a username, then choose `1` to host, `2` to join, or `3` to read
saved history. Press Ctrl+C at any time to close the program.

### Commands

Use these while connected. Anything that doesn't start with `/` is sent as a message.

| Command | What it does |
| --- | --- |
| `/help` | Show the list of commands |
| `/info` | Show who is connected, for how long, and message counts |
| `/history` | Show saved messages with this user |
| `/search hello` | Find your saved messages containing "hello" |
| `/user alex` | Show your saved messages from alex |
| `/clear` | Delete saved messages with this user, after asking you to confirm |
| `/quit` | Leave the chat and close the program (Ctrl+C does the same) |

## Message states

Each message you send shows what is known about it:

| State | Meaning |
| --- | --- |
| Sending | Waiting to be sent |
| Sent | Handed to the network, no answer yet |
| Delivered | The other program confirmed it got the message |
| Unconfirmed | No answer after 10 to 15 seconds, or the connection ended first. It may or may not have arrived |
| Not sent | It was never sent. The window puts the text back in the box if it's empty |

A late answer changes Unconfirmed to Delivered. The terminal can't change text it already
printed, so it waits half a second for an answer and prints any later change as a new line.

## Saved history

Messages are saved automatically in a `chat_history` folder, in the folder you run the
program from. There is one file for each pair of usernames, and each message is labeled with
the session (connection) it came from. You can read and search history without being connected:

- **Window:** click **Saved history** or press F2.
- **Terminal:** choose `3` from the menu.

Deleting a conversation always asks first and removes every session with that user. It only
affects this computer, because the other user keeps their own copy.

Messages saved by older versions stay in `chat_history.txt`. They didn't record who was in the
conversation, so they are listed as "Older messages". Neither is uploaded to GitHub.

Usernames are only labels. There are no passwords, so anyone can use any name.

## How it works

1. **Connect:** the host listens on a port and the other user connects to it.
2. **Greet:** both sides send their username.
3. **Chat:** a background thread receives messages, so they can arrive while you type.
   In the window version they put events in a queue, and the window checks it 10 times a
   second, because Tkinter can only be used from the main thread.
4. **Save:** each computer saves the messages it sends and receives.
5. **Leave:** when one user leaves, the other is told and can start another chat.

Each message is one line of JSON:

```json
{"type": "message", "id": "0b9f6c1e-4c0e-4f0e-9a51-2f6d3c8a7b10", "username": "alex", "text": "hello", "timestamp": "2026-12-11T14:30:00-08:00"}
```

- **Acknowledgments:** when a message arrives, the program answers with
  `{"type": "ack", "id": "..."}` so the sender knows. These aren't shown, saved, or counted.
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
| Connection timed out | Check the IP, that both computers are on the same network, and the host's firewall |
| Connection refused | Check that the ports match and the host is still waiting |
| Could not use port | Host on another port, such as 5051, and have the other user enter it too |
| Both users have the same name | Pick another name. In the window, change it on the setup screen. In the terminal, restart the program |
| Not a valid address | Check the IP for typos |
| Every message says Unconfirmed | Make sure both computers have the same version of PyChat |
| No window opens | Run `gui.py`, not `main.py` |
| No module named 'tkinter' | On Linux or WSL, run `sudo apt install python3-tk` |
| Nothing works on campus Wi-Fi | Guest and campus networks often block this, so use a phone hotspot or home Wi-Fi |

## Limitations

- Only two users can chat at a time.
- Both users must be on the same network.
- Messages are not encrypted, so don't send anything private.
- Terminal only: if a message arrives while you are typing, a new `You >` prompt is shown. It
  looks empty, but your text is kept and is sent when you press Enter. The window version
  doesn't have this problem.
- "Delivered" means the other program received the message. It doesn't mean the person read
  it or that it was saved to their history.
- Unconfirmed messages are not sent again automatically.
- A lost connection can take about 20 seconds to notice if Wi-Fi or power goes out.

## Demo

1. Open two windows, connect, and send messages both ways. Point out "Delivered".
2. Start typing in one window, then send a message from the other. The typed text stays.
3. Point out the Info panel, then disconnect, go back to setup, and reconnect to show the
   counts reset.
4. Disconnect and open Saved history to browse and search.
5. Host in one window, then join from the other with the same username to show the error.

## Tests

```
python -m unittest -v
```

The tests cover message checks, connections, history, statistics, warnings, delivery states,
Ctrl+C, sender names, the window, and full conversations between copies of the program on one computer.

All tests should pass in under a minute. The window tests are skipped if there is no
display. The tests need to create temporary folders and use local ports. A `PermissionError` about a
temporary folder means the computer or sandbox is blocking that. It is not a chat bug.

## Project files

| File | Purpose |
| --- | --- |
| `gui.py` | The window version |
| `main.py` | The terminal version: menus, prompts, commands, and the chat loop |
| `network.py` | Hosting, joining, sending, receiving, and delivery states |
| `messages.py` | Creating and checking messages |
| `history.py` | Saving, loading, searching, and deleting history |
| `display.py` | Formatting messages and printing safely from two threads |
| `test_main.py` | Automated tests for everything except the window |
| `test_gui.py` | Automated tests for the window |
| `chat_history/` | Your saved messages, created when you chat and not uploaded to GitHub |

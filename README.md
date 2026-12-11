# PyChat

A peer-to-peer chat program written in Python for CS 2520, with a window or a terminal
interface. Two people on the same Wi-Fi or local network talk directly to each other: one
hosts, the other joins. There is no separate server, no account, and nothing to install
besides Python.

## Features

- Direct connection between two computers over TCP
- Send and receive messages at the same time
- A window styled like an old internet forum, or a plain terminal version
- Chat history saved on each computer, with search, date filters, and sorting
- Live info: who is connected, for how long, and how many messages were sent and received
- Shows whether each message was delivered
- Clear `[INFO]`, `[WARNING]`, and `[ERROR]` messages that say what to do next
- Checks every message before sending or showing it

## Requirements

- Windows desktop. This is the supported platform. Mac and Linux are only used for
  development, and there is no mobile version
- Python 3.13 or newer for Windows, from [python.org](https://www.python.org/downloads/).
  Don't use the Python inside WSL to host, because other computers usually can't reach it
- Two computers on the same network, or one computer to try it out

## Install

Download or clone this folder. There is nothing else to install: the program only uses modules
that come with Python, including Tkinter for the window. On Windows, if `python` doesn't work
in the commands below, use `py` instead.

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

Both computers need the same version of PyChat and must be on the same network.

1. **Host:** choose to host, then start hosting. Wait until it says "Waiting for someone to
   join". The IP and port are only shown once people can really connect.
2. **Join:** choose to join, then enter exactly the IP and port on the host's screen.

Once two users are connected, nobody else can join.

### How the host's address is chosen

The program listens on every IPv4 network the computer is connected to (shown as `0.0.0.0`),
using TCP. `0.0.0.0` isn't an address anyone can join, so it shows a real one to share:

- Disconnected networks, and addresses that only work inside the computer, are never shown.
- A real Wi-Fi or Ethernet adapter comes before a VPN or virtual machine.
- A private address on an adapter with a router comes first.

If that guess is wrong, choose another one under **Address to share** on the setup screen. If
two look equally good, the Status area lists the other one too. The choice only changes what
is shown, because the program listens on all of them. **This computer only** is different: it
only accepts connections from the same computer, for testing.

If you switch networks while waiting, the address on the screen is updated.

### Local network or internet?

Addresses that start with `192.168.`, `10.`, or `172.16.` to `172.31.` only work inside your
own network, and these are what PyChat is made for. To reach a home from the internet, traffic
has to get through its router, and PyChat can't arrange that.

## The window

There are three screens:

1. **Welcome:** choose to host or join, or open your saved history.
2. **Setup:** enter your details, and when hosting, the address to share. **Back** returns to the first screen.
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
- **Terminal:** choose `3` from the menu. Filters and sorting are only in the window.

### Filter and sort

The **Chats** side finds conversations, and the **Messages** side finds messages inside the one
you select. "All conversations" shows the messages from every chat in the list.

| Control | Chats | Messages |
| --- | --- | --- |
| Search | Title, or the name of anyone in the chat | Message text |
| Dates | Chats with a message on those days | Messages from those days |
| Sort by date | **Newest first** (normal) or **Oldest first** | **Oldest first** (normal) or **Newest first** |
| Sort by letter | **A–Z** or **Z–A** by title | **A–Z** or **Z–A** by text |

- **Dates:** choose **On date** for one day or **Date range** for several. Type dates like
  `2026-12-05`. The first and last days are included, and either can be left empty. Days are in
  your computer's timezone.
- **Sorting by letter** ignores capital letters. Messages with no letters or numbers, such as
  only emoji, go last.
- The line under the controls says how many match, which filters are on, and how it's sorted.
- **Reset filters** clears that side's search, dates, and sorting.
- Filters stay on while you switch chats, until you close the program.
- Long chats show 200 messages at a time. Click **Show more messages** for the rest.

Sorting never changes the saved files.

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

| Message | What it means |
| --- | --- |
| Could not use port ... already using it | Another program or PyChat window has that port. Host on another one, such as 5051, and have the other user enter it too |
| Could not use port ... the system reserves it | Windows keeps that port for itself. Use another one |
| No usable network connection was found | The host isn't on Wi-Fi or Ethernet. Connect, or choose **This computer only** to test |
| The network address ... is not available | The host left that network. Choose another address |
| Running inside WSL | Run PyChat with Python for Windows instead |
| Connection timed out | Nothing answered at all. Usually the IP is wrong, the computers are on different networks, or the network or the host's computer blocks incoming connections |
| Connection refused | The computer answered, but nothing is hosting on that port. Check the port, and that the host is still waiting |
| No network path | This computer can't reach that network. Check that both are on the same one |
| Not a valid address | Check the IP for typos. Only IPv4 addresses work |
| The other side did not answer like this chat program | Something else is using that port, or the versions don't match |
| Both users have the same name | Pick another name. In the window, change it on the setup screen. In the terminal, restart the program |
| Every message says Unconfirmed | Make sure both computers have the same version of PyChat |
| No window opens | Run `gui.py`, not `main.py` |

To see where a connection fails, watch the host while the other user joins. If it never says
"Connection attempt from", nothing reached the program, so the problem is the address or
something between the computers.

### Logs

Details are saved in `pychat.log`, in the folder you run the program from. It has network
addresses, ports, and error codes such as `PORT_IN_USE`, `NO_USABLE_ADDRESS`, `PEER_TIMEOUT`,
`REFUSED`, and `PROTOCOL_MISMATCH`. It never has messages or usernames.

## Limitations

- Only two users can chat at a time.
- Both users must be on the same network. PyChat can't get through home routers (NAT).
- Guest and campus networks often stop computers from reaching each other, and some computers
  block incoming connections. PyChat can't detect or change either one.
- Only IPv4 is supported.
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
| `addresses.py` | Choosing which of the host's addresses to show |
| `diagnostics.py` | Writing the log file |
| `filters.py` | Filtering and sorting saved history |
| `messages.py` | Creating and checking messages |
| `history.py` | Saving, loading, searching, and deleting history |
| `display.py` | Formatting messages and printing safely from two threads |
| `test_main.py` | Automated tests for messages, connections, history, and the terminal |
| `test_hosting.py` | Automated tests for hosting and network errors |
| `test_filters.py` | Automated tests for filtering and sorting |
| `test_gui.py` | Automated tests for the window |
| `pychat.log` | The log file, not uploaded to GitHub |
| `chat_history/` | Your saved messages, created when you chat and not uploaded to GitHub |

# PyChat

PyChat is a two-person peer-to-peer chat for a local network. One user hosts and the other
joins, and they talk directly over TCP. There is no server, no account, and nothing to
install besides Python. It has a window interface (Tkinter) and an optional terminal interface,
and the two can talk to each other.

CS 2520 – Python for Programmers, final project.

### Team members

Sebastian Legaspi, Ismael Perez, Brett Waldherr, Alexander Nguyen

## Features

- Direct TCP connection between two computers. Messages can arrive while you type
- A window styled like an old internet forum, and a plain terminal version
- A delivery state for every message you send (Sent, Delivered, Unconfirmed...)
- Live info: who is connected, for how long, and message counts
- History saved on each computer, one file per pair of users, with search, date filters,
  and sorting
- Clear `[INFO]`, `[WARNING]`, and `[ERROR]` messages that say what to do next
- Every message is checked before it is sent or shown

## Requirements

- Windows with Python 3.13 or newer from [python.org](https://www.python.org/downloads/).
  Mac and Linux were not tested. The Python inside WSL has no Tkinter, and other computers
  usually can't reach it
- Only the Python standard library is used. There is nothing else to install
- Two computers on the same network, or one computer to try it out

## Running it

| Version | Command |
| --- | --- |
| Window (default) | `python pychat.py` |
| Terminal (optional) | `python pychat_cli.py` |

`python gui.py` also opens the window. On Windows, use `py` if `python` doesn't work.

### Quick start on one computer

Run `python pychat.py` in two terminals.

1. Window 1: **Host a chat**, enter a username, **Start hosting**.
2. Window 2: **Join a chat**, enter a different username and the IP `127.0.0.1`, **Connect**.

Leave the port empty to use 5050. Type a message and press Enter.

### Two computers

Both need the same version of PyChat and must be on the same network. The host starts hosting
and waits for "Waiting for someone to join", then shares the IP and port shown. The other user
enters exactly those. Only two people can be connected at once.

The host listens on every IPv4 network the computer is on. It shows the best address to share
(a real Wi-Fi or Ethernet address before a VPN or virtual machine), and **Address to share** on
the setup screen picks another. **This computer only** accepts local connections, for testing.

### Using the window

- **Screens:** Welcome (host, join, or saved history) → Setup → Chat. If connecting fails, you
  return to Setup with your entries kept.
- **Chat screen:** the connection row (status, IP and port, Cancel or Disconnect), the
  conversation, an Info panel that can be hidden, and a Status area for warnings and errors.
- **Shortcuts:** Enter sends (or connects from setup), F2 opens saved history, Ctrl+Q closes.

### Using the terminal

Enter a username, then choose `1` host, `2` join, `3` saved history, or `4` quit. Ctrl+C closes
the program at any time. While connected, anything not starting with `/` is sent as a message.

| Command | What it does |
| --- | --- |
| `/help` | List the commands |
| `/info` | Who is connected, for how long, and message counts |
| `/history` | Saved messages with this user |
| `/search hello` | Your saved messages containing "hello" |
| `/user alex` | Your saved messages from alex |
| `/clear` | Delete saved messages with this user (asks first) |
| `/quit` | Leave and close the program |

### Message states

| State | Meaning |
| --- | --- |
| Sending | Waiting to be sent |
| Sent | Handed to the network, no answer yet |
| Delivered | The other program confirmed it got the message |
| Unconfirmed | No answer within 10–15 seconds, or the connection ended first. It may have arrived. A late answer changes it to Delivered |
| Not sent | It was never sent. The window puts the text back in the box if the box is empty |

### Saved history

Messages are saved in a `chat_history` folder in the folder you run PyChat from, one file per
pair of usernames. Open it with **Saved history** or F2 in the window, or `3` in the terminal.
The window can search, filter by date (`2026-12-05`, one day or a range, in local time), and
sort conversations and messages by date or A–Z. Sorting never changes the files. Deleting a
conversation asks first and only affects this computer. Messages from older versions are in
`chat_history.txt`, listed as "Older messages".

## Design

The program is split into small modules:

| File | Purpose |
| --- | --- |
| `pychat.py` | Starts the program (opens the window) |
| `gui.py` | Window version (Tkinter) |
| `pychat_cli.py` | Terminal version: menus, commands, and the chat loop |
| `network.py` | Hosting, joining, sending, receiving, and delivery states |
| `messages.py` | Creating and checking messages |
| `history.py` | Saving, loading, searching, and deleting history |
| `filters.py` | Filtering and sorting saved history |
| `addresses.py` | Choosing which of the host's addresses to show |
| `display.py` | Formatting messages and printing safely from two threads |
| `diagnostics.py` | Writing the log file |
| `test_*.py` | Automated tests (see below) |

**Flow:** the host listens on a port and the other user connects. Both send their username
(two users with the same name are refused). Then a background thread receives messages while
the user types. Each computer saves the messages it sends and receives. When one user leaves,
the other is told and can start a new chat.

**Threads:** sockets block, so networking runs in background threads. Tkinter can only be used
from the main thread, so in the window those threads put events in a queue that the window
checks 10 times a second. Blocking calls wait in short steps so Ctrl+C works on Windows.

**Protocol:** each message is one line of JSON, because TCP can split or join data and the
newline marks where each message ends:

```json
{"type": "message", "id": "0b9f6c1e-4c0e-4f0e-9a51-2f6d3c8a7b10", "username": "alex", "text": "hello", "timestamp": "2026-12-11T14:30:00-08:00"}
```

The receiver answers with `{"type": "ack", "id": "..."}`, which marks the message Delivered.
The unique ID stops a message being saved twice while still allowing the same text to be sent
again. Usernames can be up to 30 characters and messages up to 500. Invalid messages are
ignored.

**Logging:** `pychat.log` records network events and error codes such as `PORT_IN_USE` and
`PEER_TIMEOUT`, but never messages or usernames.

## Testing

```
python -m unittest -v
```

159 tests cover message checks, connections, delivery states, history, filters, hosting and
network errors, Ctrl+C, the window, which file starts which version, and full conversations
between two copies of the program on one computer. They pass in under a minute. One timezone
test is skipped on systems that can't change their timezone, and the window tests are skipped
without a display.

Tested on Windows 10 on one computer, including the window and terminal versions talking to
each other.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| Port already in use or reserved | Host on another port, such as 5051, and have the other user enter it too |
| Connection timed out | Wrong IP, different networks, or a firewall blocking the host. Allow Python through Windows Firewall |
| Connection refused | Nothing is hosting on that port. Check the port and that the host is still waiting |
| No usable network connection | Connect to Wi-Fi or Ethernet, or choose **This computer only** |
| Did not answer like this chat program | Something else is on that port, or the versions don't match |
| Both users have the same name | Pick another name |
| No window opens | Run `pychat.py`, not `pychat_cli.py`, with Python for Windows (not WSL) |

## Limitations

- Two users at a time, on the same local network. PyChat can't get through home routers
  (NAT), and guest or campus networks often block computers from reaching each other.
- IPv4 only. Messages are not encrypted and usernames have no passwords.
- Delivered means the other program got the message, not that the person read it.
  Unconfirmed messages are not resent automatically.
- A dropped connection (Wi-Fi or power lost) can take about 20 seconds to notice.
- Terminal only: when a message arrives while you type, the new `You >` prompt looks empty,
  but your text is kept and sent when you press Enter.

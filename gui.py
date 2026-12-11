# PyChat, window version. for the terminal version, run main.py instead.
#
# tkinter only works from the main thread, so all networking happens in background threads.
# they never touch the window. instead they put events in a queue, and poll() reads the
# queue ten times a second and updates the window.

import queue
import signal
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import messagebox, ttk

from addresses import LOCAL_ONLY, usable_adapters
from diagnostics import start_logging
from display import format_conversation, format_time
from filters import (CHAT_SORTS, MESSAGE_SORTS, chat_key, filter_chats, filter_messages, list_chats,
                     matches_dates, parse_date, sort_chats, sort_messages)
from history import delete_conversation, history_version, load_history, search_history
from messages import MAX_USERNAME_LENGTH, clean_text
from network import (DEFAULT_PORT, DELIVERED, NOT_SENT, SENDING, SENT, UNCONFIRMED,
                     host_chat, join_chat, parse_port, prepare_message,
                     receive_messages, transmit_message)


APP_NAME = "PyChat"
POLL_MS = 100            # how often to check for events from the background threads
FILTER_WAIT_MS = 250     # how long to wait for a pause in typing before searching
MESSAGES_PER_PAGE = 200  # how many saved messages to show at once
EVENTS_PER_POLL = 100    # a busy chat shouldn't freeze the window

# --- colors, fonts, and spacing: warm beige and dark blue, like an old internet forum ---
PAGE = "#cfc5b1"
PANEL = "#e4dac6"
POST = "#f4ecdd"
FIELD = "#fcf7ec"
DISABLED = "#d9cfba"
BUTTON = "#d6cab2"
BUTTON_HOVER = "#ded3bd"
BUTTON_PRESSED = "#c5b799"
NAVY = "#1f3a5f"
MY_HEADER = "#c6ced6"
PEER_HEADER = "#dacbac"
BORDER = "#a39679"
TEXT = "#26231d"
MUTED = "#625a48"
LEVEL_COLORS = {"INFO": NAVY, "WARNING": "#754a00", "ERROR": "#9a0000"}
STATE_COLORS = {SENDING: MUTED, SENT: MUTED, DELIVERED: "#2c5530",
                UNCONFIRMED: LEVEL_COLORS["WARNING"], NOT_SENT: LEVEL_COLORS["ERROR"]}
# the dot beside the connection status, which sits on a dark blue header
DOT_COLORS = {"idle": "#b5b5b5", "connecting": "#ffc94d", "connected": "#7ddc84",
              "stopping": "#ffc94d", "failed": "#b5b5b5"}
FAMILY = "Verdana"
FONT = (FAMILY, 9)              # messages, labels, buttons, and boxes
BOLD = (FAMILY, 9, "bold")      # headers
TITLE = (FAMILY, 12, "bold")    # page titles
GAP = 10    # space between panels
PAD = 8     # space inside them



def set_styles(root):
    # ttk widgets (buttons, scrollbars, and the history list) get their colors from here.
    # "clam" is the built-in theme that lets us change all of them
    style = ttk.Style(root)
    style.theme_use("clam")
    flat = {"lightcolor": BUTTON, "darkcolor": BUTTON, "bordercolor": BORDER}
    style.configure("TButton", background=BUTTON, foreground=TEXT, font=FONT, padding=(12, 3),
                    focuscolor=NAVY, **flat)
    style.map("TButton",
              background=[("disabled", DISABLED), ("pressed", BUTTON_PRESSED),
                          ("active", BUTTON_HOVER)],
              foreground=[("disabled", MUTED)], lightcolor=[("disabled", DISABLED)],
              darkcolor=[("disabled", DISABLED)])
    # the two big choices on the first screen. the one picked last is dark blue
    style.configure("Card.TButton", padding=(24, 32), anchor="center")
    style.configure("Chosen.Card.TButton", background=NAVY, foreground="white",
                    lightcolor=NAVY, darkcolor=NAVY, focuscolor="white")
    style.map("Chosen.Card.TButton", background=[("active", NAVY)])
    # small buttons that sit inside a dark blue header
    style.configure("Header.TButton", padding=(8, 0))
    style.configure("TCombobox", fieldbackground=FIELD, foreground=TEXT, arrowcolor=TEXT,
                    selectbackground=FIELD, selectforeground=TEXT, padding=2, **flat)
    style.configure("TCombobox", background=BUTTON)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)],
              bordercolor=[("focus", NAVY)], lightcolor=[("focus", NAVY)],
              darkcolor=[("focus", NAVY)])
    # the list that drops down from a combobox
    for option, value in (("background", FIELD), ("foreground", TEXT), ("font", FONT),
                          ("selectBackground", NAVY), ("selectForeground", "white")):
        root.option_add(f"*TCombobox*Listbox.{option}", value)
    style.configure("TScrollbar", background=BUTTON, troughcolor=PANEL, arrowcolor=TEXT,
                    gripcount=0, **flat)
    style.map("TScrollbar", background=[("disabled", PANEL), ("active", BUTTON_HOVER)],
              arrowcolor=[("disabled", BORDER)])
    row_height = tkfont.Font(root=root, font=FONT).metrics("linespace") + 8
    style.configure("Treeview", background=POST, fieldbackground=POST, foreground=TEXT, font=FONT,
                    rowheight=row_height, borderwidth=0, bordercolor=POST, lightcolor=POST,
                    darkcolor=POST)
    style.map("Treeview", background=[("selected", NAVY)], foreground=[("selected", "white")])


# --- building blocks shared by both windows ---
def make_panel(parent, title):
    # a bordered box with a dark blue title. returns the box and the area inside it
    box = tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightcolor=BORDER,
                   highlightthickness=1)
    box.header = tk.Frame(box, bg=NAVY)
    box.header.pack(fill="x")
    tk.Label(box.header, text=title, bg=NAVY, fg="white", font=BOLD, padx=PAD, pady=4).pack(
        side="left")
    inside = tk.Frame(box, bg=PANEL, padx=PAD, pady=PAD)
    inside.pack(fill="both", expand=True)
    return box, inside


def make_border(parent):
    # a thin line around whatever is packed inside
    return tk.Frame(parent, bg=BORDER, padx=1, pady=1)


def make_label(parent, text):
    return tk.Label(parent, text=text, bg=PANEL, fg=TEXT, font=FONT, anchor="w", padx=0)


def make_button(parent, text, command):
    return ttk.Button(parent, text=text, command=command, width=0)


def make_entry(parent, width):
    # the flat 4 pixel border is the same color as the field, so it acts as padding
    return tk.Entry(parent, width=width, font=FONT, bg=FIELD, fg=TEXT, insertbackground=TEXT,
                    disabledbackground=DISABLED, disabledforeground=MUTED, relief="flat", bd=4,
                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=NAVY)


def add_placeholder(entry, text):
    # gray text shown while the entry is empty. it's a label on top of the entry, so it can
    # never be mistaken for something the user typed
    label = tk.Label(entry, text=text, bg=FIELD, fg=MUTED, font=FONT, padx=0, pady=0,
                     cursor="xterm")
    label.bind("<Button-1>", lambda event: entry.focus_set())
    value = tk.StringVar(entry)

    def update(*args):
        if value.get():
            label.place_forget()
        else:
            label.place(x=3, rely=0.5, anchor="w")
    value.trace_add("write", update)
    entry.config(textvariable=value)
    label.value = value    # tkinter forgets the value unless something keeps it
    update()
    return label


def make_text(parent, height, width=40):
    # a scrollable area the user can read and copy from, but not type in
    border = make_border(parent)
    border.pack(fill="both", expand=True)
    text = tk.Text(border, height=height, width=width, font=FONT, bg=POST, fg=TEXT, wrap="word",
                   relief="flat", bd=0, highlightthickness=0, state="disabled", padx=PAD, pady=6)
    bar = ttk.Scrollbar(border, command=text.yview)
    text.config(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    for tag, color in (("mine", MY_HEADER), ("theirs", PEER_HEADER)):
        text.tag_config(tag, background=color, font=BOLD, spacing1=3, spacing3=3,
                        lmargin2=6)
    text.tag_config("body", lmargin1=12, lmargin2=12, rmargin=8, spacing1=5, spacing3=10)
    text.tag_config("note", foreground=MUTED, justify="center", spacing1=6, spacing3=8)
    for level, color in LEVEL_COLORS.items():
        text.tag_config(level, foreground=color)
    for state, color in STATE_COLORS.items():
        text.tag_config(state, foreground=color, font=FONT)
    return text


def add_text(text, *parts):
    # parts are text, tag, text, tag... only scroll down if the user was already at the bottom
    at_bottom = text.yview()[1] > 0.99
    text.config(state="normal")
    text.insert("end", *parts)
    text.config(state="disabled")
    if at_bottom:
        text.see("end")


def clear_text(text):
    text.config(state="normal")
    text.delete("1.0", "end")
    text.config(state="disabled")


def message_parts(message, number, mine, note=""):
    # one forum-style post. the name always comes from the message itself
    name = message["username"] + (" (you)" if mine else "")
    header = f" #{number}  {name}  |  {format_time(message['timestamp'])}{note}\n"
    return header, "mine" if mine else "theirs", message["text"] + "\n", "body"


def add_my_post(text, message, number):
    # like any other post, plus its state. the state gets its own tag so we can find it later
    header, tag, body, body_tag = message_parts(message, number, True)
    add_text(text, header.rstrip("\n") + "  |  ", tag,
             SENDING, (tag, SENDING, "state-" + message["id"]), "\n", tag, body, body_tag)


def change_state(text, message_id, state):
    # replace the state shown beside a message
    tag = "state-" + message_id
    where = text.tag_ranges(tag)
    if where:
        text.config(state="normal")
        text.replace(where[0], where[1], state, ("mine", state, tag))
        text.config(state="disabled")


# --- background threads: everything here runs outside the main thread ---
class Worker:
    # looks after one connection from start to finish
    def __init__(self, events, open_connection):
        self.events = events
        self.open_connection = open_connection    # host_chat or join_chat, ready to call
        self.cancel = threading.Event()
        self.outgoing = queue.Queue()             # messages waiting to be sent
        self.connection = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def notify(self, level, text):
        self.events.put(("status", (level, text)))

    def run(self):
        sender = threading.Thread(target=self.send_waiting, daemon=True)
        try:
            self.connection = self.open_connection(self.notify, self.cancel)
            if self.connection is None or self.cancel.is_set():
                return
            self.connection.on_state = self.on_state
            self.events.put(("connected", self.connection))
            sender.start()
            receive_messages(self.connection, self.show_message, self.notify)
        except Exception as error:
            self.notify("ERROR", f"Something unexpected went wrong. Try reconnecting. ({error})")
        finally:
            if self.connection:
                self.connection.close()
            self.outgoing.put(None)    # tells the sender to finish
            if sender.is_alive():
                sender.join()
            if self.connection:
                self.connection.check_deadlines(ended=True)
            self.events.put(("ended", None))

    def send_waiting(self):
        while (message := self.outgoing.get()) is not None:
            transmit_message(self.connection, message, self.notify)

    def on_state(self, message_id, state):
        self.events.put(("state", (message_id, state)))

    def show_message(self, message):
        self.events.put(("message", message))

    def stop(self):
        # safe to call from the main thread. the threads notice and finish on their own
        self.cancel.set()
        if self.connection:
            self.connection.close()


# --- main window ---
class ChatWindow:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.worker = None
        self.connection = None    # the current or most recent connection, for the info panel
        self.history = None
        self.history_settings = {}    # filters and sorting, remembered until the program ends
        self.addresses = [None]       # what each choice in the address box stands for
        self.posts = 0
        self.unsent = {}          # message id -> text, until it's sent
        self.closing = False
        self.interrupted = False  # set by ctrl+c
        self.timer = None

        root.title(APP_NAME)
        set_styles(root)
        root.configure(bg=PAGE, padx=GAP, pady=GAP)
        root.geometry("860x720")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F2>", lambda event: self.open_history())
        root.bind("<Control-q>", lambda event: self.close())

        # the window shows one of three pages, with the status area always below it
        self.build_status_panel()
        self.start_page = tk.Frame(root, bg=PAGE)
        self.setup_page = tk.Frame(root, bg=PAGE)
        self.chat_page = tk.Frame(root, bg=PAGE)
        self.build_start_page()
        self.build_setup_page()
        # in the chat page, fixed-size areas come first so they never get squeezed out
        self.build_connection_panel()
        self.build_info_panel()
        self.build_chat_panel()
        # don't let the window get too small to show everything, even with long usernames
        root.update_idletasks()
        root.minsize(720, 660)
        self.mode = "host"
        self.set_state("idle")
        self.show_page(self.start_page, self.cards["host"])
        self.add_status("INFO", f"Welcome to {APP_NAME}. Host a chat or join one to begin.")
        self.poll()

    def build_start_page(self):
        box, inside = make_panel(self.start_page, f"Welcome to {APP_NAME}")
        box.place(relx=0.5, rely=0.5, anchor="center")
        inside.config(padx=24, pady=20)
        make_label(inside, "Chat directly with someone on the same network.").grid(
            row=0, column=0, columnspan=2)
        self.cards = {}
        for column, (mode, text) in enumerate((
                ("host", "Host a chat"),
                ("join", "Join a chat"))):
            card = make_button(inside, text, lambda mode=mode: self.choose(mode))
            card.config(style="Card.TButton", width=16)
            card.grid(row=1, column=column, sticky="nsew", pady=16,
                      padx=(0, GAP // 2) if column == 0 else (GAP // 2, 0))
            card.bind("<Return>", lambda event, mode=mode: self.choose(mode))
            self.cards[mode] = card
        inside.columnconfigure((0, 1), weight=1, uniform="cards")
        make_button(inside, "Saved history (F2)", self.open_history).grid(
            row=2, column=0, columnspan=2)

    def build_setup_page(self):
        box, inside = make_panel(self.setup_page, "Set up your chat")
        box.place(relx=0.5, rely=0.5, anchor="center")
        inside.config(padx=24, pady=20)
        self.setup_title = tk.Label(inside, bg=PANEL, fg=NAVY, font=TITLE, padx=0)
        self.setup_title.grid(row=0, column=0, columnspan=2, sticky="w")
        self.setup_hint = tk.Label(inside, bg=PANEL, fg=MUTED, font=FONT, justify="left",
                                   wraplength=340, padx=0)
        self.setup_hint.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 14))
        self.username = make_entry(inside, 28)
        self.ip = make_entry(inside, 28)
        self.port = make_entry(inside, 28)
        self.port_hint = add_placeholder(self.port, f"{DEFAULT_PORT} (default)")
        self.ip_label = make_label(inside, "Host's IP address:")
        # only someone hosting needs to choose an address. it goes where the ip box would be
        self.address_label = make_label(inside, "Address to share:")
        self.address = ttk.Combobox(inside, state="readonly", font=FONT, width=28)
        self.address.bind("<<ComboboxSelected>>",
                          lambda event: self.address.selection_clear())
        self.address_label.grid(row=3, column=0, sticky="w", padx=(0, 12), pady=(0, PAD))
        self.address.grid(row=3, column=1, sticky="ew", pady=(0, PAD))
        for row, label, entry in ((2, make_label(inside, "Username:"), self.username),
                                  (3, self.ip_label, self.ip),
                                  (4, make_label(inside, "Port:"), self.port)):
            label.grid(row=row, column=0, sticky="w", padx=(0, 12), pady=(0, PAD))
            entry.grid(row=row, column=1, sticky="ew", pady=(0, PAD))
            entry.bind("<Return>", lambda event: self.connect())
        buttons = tk.Frame(inside, bg=PANEL)
        buttons.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(PAD, 0))
        make_button(buttons, "Back", self.back_to_start).pack(side="left")
        self.connect_button = make_button(buttons, "Connect", self.connect)
        self.connect_button.pack(side="right")

    def build_connection_panel(self):
        # says what's happening with the connection, and has the one button to get out of it
        box, inside = make_panel(self.chat_page, "Connection")
        box.pack(fill="x", pady=(0, GAP))
        self.leave_button = make_button(inside, "Disconnect", self.leave)
        self.leave_button.pack(side="right", padx=(PAD, 0))
        # what the other person needs to join. it's beside the button, on the right
        self.details = tk.Label(inside, bg=PANEL, fg=NAVY, font=FONT, anchor="e", padx=0)
        self.details.pack(side="right", padx=(PAD, 0))
        # the message gets all the space that's left, and wraps if that isn't enough
        self.banner = tk.Label(inside, bg=PANEL, fg=NAVY, font=FONT, anchor="w", justify="left",
                               padx=0)
        self.banner.pack(side="left", fill="x", expand=True)
        self.banner.bind("<Configure>",
                         lambda event: self.banner.config(wraplength=event.width))

    def build_status_panel(self):
        box, inside = make_panel(self.root, "Status")
        box.pack(side="bottom", fill="x", pady=(GAP, 0))
        # the connection status is in the header, so it's visible on every page
        self.state_label = tk.Label(box.header, bg=NAVY, fg="white", font=BOLD, padx=0)
        self.state_label.pack(side="right", padx=(0, PAD))
        self.state_dot = tk.Label(box.header, text="\u25cf", bg=NAVY, font=BOLD, padx=0)
        self.state_dot.pack(side="right", padx=(0, 4))
        self.status = make_text(inside, 4)

    def build_info_panel(self):
        box, inside = make_panel(self.chat_page, "Info")
        self.info_box = box
        self.info = {}
        for name in ("Your name", "Other user", "Status", "Time connected", "Messages sent",
                     "Messages received", "Total messages"):
            tk.Label(inside, text=name, bg=PANEL, fg=MUTED, font=FONT, padx=0, pady=0).pack(
                anchor="w")
            value = tk.Label(inside, text="-", bg=PANEL, fg=NAVY, font=FONT, anchor="w",
                             justify="left", width=20, wraplength=150, padx=0, pady=0)
            value.pack(anchor="w", pady=(0, 4))
            self.info[name] = value

    def build_chat_panel(self):
        box, inside = make_panel(self.chat_page, "Conversation")
        box.pack(side="left", fill="both", expand=True)
        self.chat_box = box
        self.info_button = make_button(box.header, "Hide info", self.toggle_info)
        history_button = make_button(box.header, "Saved history (F2)", self.open_history)
        for button in (self.info_button, history_button):
            button.config(style="Header.TButton")
            button.pack(side="right", padx=(0, 4), pady=3)
        self.toggle_info()    # starts out showing
        composer = tk.Frame(inside, bg=PANEL)
        composer.pack(side="bottom", fill="x", pady=(PAD, 0))
        make_label(composer, "Press Enter to send").pack(anchor="w", pady=(0, 2))
        self.send_button = make_button(composer, "Send", self.send)
        self.send_button.pack(side="right", fill="y", padx=(PAD, 0))
        self.composer = tk.Text(composer, height=3, width=20, font=FONT, bg=FIELD, fg=TEXT,
                                wrap="word", relief="flat", bd=0, padx=6, pady=5,
                                insertbackground=TEXT, highlightthickness=1,
                                highlightbackground=BORDER, highlightcolor=NAVY)
        self.composer.pack(side="left", fill="x", expand=True)
        self.composer.bind("<Return>", self.send)
        self.composer.bind("<KP_Enter>", self.send)
        area = tk.Frame(inside, bg=PANEL)
        area.pack(fill="both", expand=True)
        self.conversation = make_text(area, 10)

    # --- moving between pages ---
    def show_page(self, page, focus):
        for other in (self.start_page, self.setup_page, self.chat_page):
            other.pack_forget()
        page.pack(fill="both", expand=True)
        focus.focus_set()

    def choose(self, mode):
        # host or join was picked on the first page
        self.mode = mode
        for name, card in self.cards.items():
            card.config(style="Chosen.Card.TButton" if name == mode else "Card.TButton")
        hosting = mode == "host"
        self.setup_title.config(text="Host a chat" if hosting else "Join a chat")
        self.setup_hint.config(
            text="Next, you'll get an IP address and port to give to the other person."
            if hosting else "Ask the host for the IP address and port shown on their screen.")
        self.connect_button.config(text="Start hosting" if hosting else "Connect")
        # someone joining enters an address, and someone hosting chooses one to share
        for widget, wanted in ((self.ip_label, not hosting), (self.ip, not hosting),
                               (self.address_label, hosting), (self.address, hosting)):
            if wanted:
                widget.grid()
            else:
                widget.grid_remove()
        if hosting:
            self.list_addresses()
        self.show_setup()

    def list_addresses(self):
        # fill the address box, keeping the same choice if it's still there
        old = self.addresses[max(self.address.current(), 0)]
        adapters = usable_adapters()
        names = ["Automatic: " + (adapters[0].ip if adapters else "no network found")]
        names += [f"{adapter.ip} ({adapter.name})" for adapter in adapters]
        self.address.config(values=names + ["This computer only (for testing)"])
        self.addresses = [None] + [adapter.ip for adapter in adapters] + [LOCAL_ONLY]
        self.address.current(self.addresses.index(old) if old in self.addresses else 0)

    def show_setup(self):
        # start in the first box that still needs something
        empty_ip = self.mode == "join" and self.username.get() and not self.ip.get()
        self.show_page(self.setup_page, self.ip if empty_ip else self.username)

    def back_to_start(self):
        self.show_page(self.start_page, self.cards[self.mode])

    def leave(self):
        # cancel, disconnect, or go back, depending on what's happening
        if self.state == "idle":
            self.show_setup()
        else:
            self.disconnect()

    def toggle_info(self):
        # hidden or not, the numbers keep updating. the conversation fills any free space
        if self.info_box.winfo_manager():
            self.info_box.pack_forget()
            self.info_button.config(text="Show info")
        else:
            self.info_box.pack(side="right", fill="y", padx=(GAP, 0), before=self.chat_box)
            self.info_button.config(text="Hide info")

    # --- what the buttons and shortcuts do ---
    def connect(self):
        if self.state != "idle":
            return
        hosting = self.mode == "host"
        try:
            username = clean_text(self.username.get(), "username", MAX_USERNAME_LENGTH)
            port = parse_port(self.port.get())
            ip = self.ip.get().strip()
            if not hosting and not ip:
                raise ValueError("Enter the host's IP address.")
        except ValueError as error:
            self.show_error(f"Could not start: {error}")
            return
        if hosting:
            address = self.addresses[max(self.address.current(), 0)]

            def on_listening(ip, real_port):
                self.events.put(("details", f"IP: {ip}  |  Port: {real_port}"))

            def open_connection(notify, cancel):
                return host_chat(port, username, notify, cancel, address=address,
                                 on_listening=on_listening)
        else:
            def open_connection(notify, cancel):
                return join_chat(ip, port, username, notify, cancel)
        self.connection = None
        self.set_state("connecting")
        self.show_page(self.chat_page, self.composer)
        self.worker = Worker(self.events, open_connection)

    def disconnect(self):
        if self.state in ("connecting", "connected"):
            self.set_state("stopping")
            self.worker.stop()

    def send(self, event=None):
        # returning "break" stops the enter key from also adding a new line
        if self.state != "connected":
            self.add_status("ERROR", "Message not sent because you are not connected. "
                                     "Host or join first.")
            return "break"
        # pasted text can have line breaks, which messages don't allow
        text = " ".join(self.composer.get("1.0", "end").split("\n"))
        try:
            message = prepare_message(self.connection, text)
        except ValueError as error:
            self.add_status("WARNING", f"Message not sent: {error}.")
            return "break"
        # show it before it's sent, so its state is always there to be updated
        self.posts += 1
        add_my_post(self.conversation, message, self.posts)
        self.unsent[message["id"]] = message["text"]
        self.worker.outgoing.put(message)
        self.composer.delete("1.0", "end")
        return "break"

    def open_history(self):
        if self.history and self.history.window.winfo_exists():
            self.history.window.lift()
            self.history.refresh()
        else:
            self.history = HistoryWindow(self.root, self.history_settings)

    def close(self):
        # close sockets and let the background threads finish before the window goes away
        if self.closing:
            return
        self.closing = True
        if self.timer:
            self.root.after_cancel(self.timer)
        self.root.withdraw()
        if self.worker:
            self.worker.stop()
            self.worker.thread.join(timeout=2)
        self.root.destroy()

    # --- keeping the window up to date ---
    def set_state(self, state):
        # idle, connecting, connected, stopping, or failed. only idle allows a new connection.
        # failed means connecting didn't work, but the background thread hasn't finished yet
        self.state = state
        self.state_label.config(text=self.state_text())
        self.state_dot.config(fg=DOT_COLORS[state])
        words = {"idle": "Back to setup", "connecting": "Cancel", "failed": "Cancel"}
        self.leave_button.config(text=words.get(state, "Disconnect"),
                                 state="disabled" if state in ("stopping", "failed") else "normal")
        self.send_button.config(state="normal" if state == "connected" else "disabled")
        if state != "connecting":
            self.details.config(text="")
        if state == "connecting":
            self.banner.config(text="Starting...")
        elif state == "connected":
            self.banner.config(text=f"Connected to {self.connection.peer}")
        elif state == "stopping":
            self.banner.config(text="Disconnecting..." if self.connection else "Cancelling...")
        elif state == "failed":
            self.banner.config(text="Not connected")
        elif self.connection:
            self.banner.config(text=f"{self.connection.status}. Your chat with "
                                    f"{self.connection.peer} has ended.")
        self.update_info()

    def state_text(self):
        # the connection status in words
        if self.state == "connecting":
            return "Waiting for someone to join" if self.mode == "host" else "Connecting..."
        if self.state == "connected":
            return f"Connected to {self.connection.peer}"
        if self.state == "stopping":
            return "Disconnecting..." if self.connection else "Cancelling..."
        return "Not connected"

    def update_info(self):
        if self.connection:
            for name, value in self.connection.info().items():
                self.info[name].config(text=value)
            return
        for value in self.info.values():
            value.config(text="-")
        self.info["Your name"].config(text=self.username.get().strip() or "-")
        self.info["Status"].config(text=self.state_text())

    def add_status(self, level, text):
        add_text(self.status, f"{datetime.now():%I:%M:%S %p}  [{level}] {text}\n", level)
        # keep only recent lines so it can't grow forever
        if int(self.status.index("end-1c").split(".")[0]) > 200:
            self.status.config(state="normal")
            self.status.delete("1.0", "2.0")
            self.status.config(state="disabled")

    def show_error(self, text):
        self.add_status("ERROR", text)
        messagebox.showerror(APP_NAME, text, parent=self.root)

    def poll(self):
        try:
            if self.interrupted:
                self.close()
                return
            for _ in range(EVENTS_PER_POLL):
                try:
                    kind, data = self.events.get_nowait()
                except queue.Empty:
                    break
                self.handle_event(kind, data)
            if not self.closing:
                self.update_info()
        finally:
            if not self.closing:
                self.timer = self.root.after(POLL_MS, self.poll)

    def handle_event(self, kind, data):
        if kind == "status":
            level, text = data
            # an error while connecting means it failed, so the user has to do something
            if level == "ERROR" and self.state == "connecting":
                # the popup waits for a click, so stop saying "connecting" before it opens
                self.set_state("failed")
                self.show_error(text)
            else:
                self.add_status(level, text)
                if level == "INFO" and self.state == "connecting":
                    hosting = self.mode == "host"
                    self.banner.config(text="Waiting for someone to join" if hosting else text)
        elif kind == "details":
            if self.state == "connecting":
                self.details.config(text=data)
        elif kind == "connected" and self.state == "connecting":
            self.connection = data
            self.posts = 0
            self.set_state("connected")
            self.add_status("INFO", f"Connected to {data.peer}.")
            add_text(self.conversation, f"--- Connected to {data.peer} ---\n", "note")
            self.composer.focus_set()
        elif kind == "message":
            self.posts += 1
            add_text(self.conversation, *message_parts(data, self.posts, False))
        elif kind == "state":
            message_id, state = data
            change_state(self.conversation, message_id, state)
            if state != SENDING:
                text = self.unsent.pop(message_id, "")
                # give the text back, unless the user has already typed something else
                if state == NOT_SENT and not self.composer.get("1.0", "end").strip():
                    self.composer.insert("1.0", text)
        elif kind == "ended":
            if self.state == "stopping":
                self.add_status("INFO", "Disconnected." if self.connection else "Cancelled.")
            # anything sent too late for the background thread to notice
            while not self.worker.outgoing.empty():
                message = self.worker.outgoing.get()
                if message:
                    transmit_message(self.connection, message, self.add_status)
            self.worker = None
            self.set_state("idle")
            if self.connection:
                add_text(self.conversation, "--- Conversation ended ---\n", "note")
            else:
                self.show_setup()    # it never connected. everything entered is still there


# --- saved history window: works whether or not you're connected ---
ANY_DATE = "Any date"
ON_DATE = "On date"
DATE_RANGE = "Date range"


class FilterBar:
    # boxes to search, filter by date, and sort. used for the list of chats and for messages.
    # settings is a dictionary that remembers the choices after the window closes
    def __init__(self, parent, search_label, sorts, settings, on_change):
        self.sorts = sorts
        self.settings = settings
        self.on_change = on_change
        self.defaults = {"search": "", "dates": ANY_DATE, "start": "", "end": "",
                         "sort": sorts[0]}
        self.frame = tk.Frame(parent, bg=PANEL)
        self.frame.pack(fill="x", pady=(0, 4))
        self.frame.columnconfigure(1, weight=1)
        self.values = {name: tk.StringVar(self.frame, settings.get(name, value))
                       for name, value in self.defaults.items()}

        self.search = self.add_row(0, search_label, make_entry(self.frame, 20), "search")
        self.dates = self.add_row(1, "Dates:", self.make_choice((ANY_DATE, ON_DATE, DATE_RANGE)),
                                  "dates")
        self.start_label = make_label(self.frame, "")
        self.start = self.add_row(2, self.start_label, make_entry(self.frame, 12), "start")
        self.end_label = make_label(self.frame, "To:")
        self.end = self.add_row(3, self.end_label, make_entry(self.frame, 12), "end")
        self.sort = self.add_row(4, "Sort:", self.make_choice(sorts), "sort")
        make_button(self.frame, "Reset filters", self.reset).grid(
            row=4, column=2, padx=(PAD, 0), pady=(0, 4))
        # says what's being shown, so a filter that's on is never a surprise
        self.summary = tk.Label(parent, bg=PANEL, fg=MUTED, font=FONT, anchor="w",
                                justify="left", padx=0)
        self.summary.pack(fill="x", pady=(0, 4))
        self.summary.bind("<Configure>",
                          lambda event: self.summary.config(wraplength=event.width))

        self.timer = None
        self.show_date_boxes()
        for value in self.values.values():
            value.trace_add("write", self.changed)
        for entry in (self.search, self.start, self.end):
            entry.bind("<Return>", lambda event: self.apply())
        self.frame.bind("<Destroy>", lambda event: self.stop_timer())

    def make_choice(self, choices):
        box = ttk.Combobox(self.frame, values=choices, state="readonly", font=FONT, width=14)
        # show the choice normally instead of highlighting it like selected text
        box.bind("<<ComboboxSelected>>", lambda event: box.selection_clear())
        return box

    def add_row(self, row, label, widget, name):
        if isinstance(label, str):
            label = make_label(self.frame, label)
        label.grid(row=row, column=0, sticky="w", padx=(0, PAD), pady=(0, 4))
        widget.config(textvariable=self.values[name])
        widget.grid(row=row, column=1, sticky="ew", pady=(0, 4),
                    columnspan=1 if name == "sort" else 2)
        return widget

    def show_date_boxes(self):
        # only show the boxes that are needed
        mode = self.values["dates"].get()
        self.start_label.config(text="Day:" if mode == ON_DATE else "From:")
        for widgets, wanted in (((self.start_label, self.start), mode != ANY_DATE),
                                ((self.end_label, self.end), mode == DATE_RANGE)):
            for widget in widgets:
                if wanted:
                    widget.grid()
                else:
                    widget.grid_remove()

    def changed(self, *args):
        # wait for a pause in typing, so long histories don't get sorted for every letter
        for name, value in self.values.items():
            self.settings[name] = value.get()
        self.show_date_boxes()
        self.stop_timer()
        self.timer = self.frame.after(FILTER_WAIT_MS, self.apply)

    def stop_timer(self):
        if self.timer:
            self.frame.after_cancel(self.timer)
            self.timer = None

    def apply(self):
        self.stop_timer()
        self.on_change()

    def reset(self):
        for name, value in self.defaults.items():
            self.values[name].set(value)
        self.apply()

    def text(self):
        return self.values["search"].get().strip()

    def order(self):
        return self.values["sort"].get()

    def date_range(self):
        # returns the first and last day, where None means no limit. raises ValueError
        mode = self.values["dates"].get()
        if mode == ANY_DATE:
            return None, None
        start = parse_date(self.values["start"].get())
        if mode == ON_DATE:
            return start, start
        end = parse_date(self.values["end"].get())
        if start and end and start > end:
            raise ValueError("The first date is after the last date")
        return start, end

    def is_active(self):
        return bool(self.text()) or self.date_range() != (None, None)

    def show_summary(self, text):
        start, end = self.date_range()
        parts = [text]
        if self.text():
            parts.append(f'matching "{self.text()}"')
        if start and start == end:
            parts.append(f"on {start}")
        elif start or end:
            parts.append(f"from {start or 'the beginning'} to {end or 'now'}")
            if self.values["dates"].get() == DATE_RANGE:
                parts[-1] += " (inclusive)"
        elif self.values["dates"].get() != ANY_DATE:
            parts.append("enter a date as year-month-day")
        parts.append(self.order())
        self.summary.config(text="  |  ".join(parts), fg=NAVY if self.is_active() else MUTED)

    def show_problem(self, error):
        self.summary.config(text=f"{error}.", fg=LEVEL_COLORS["ERROR"])


class HistoryWindow:
    def __init__(self, parent, settings=None):
        settings = {} if settings is None else settings
        self.window = tk.Toplevel(parent, bg=PAGE, padx=GAP, pady=GAP)
        self.window.title("Saved history")
        self.window.geometry("1000x680")
        self.window.minsize(860, 560)
        self.records = []      # everything saved, in the order it was saved
        self.version = None    # what the saved files looked like when we loaded them
        self.visible = set()   # the chats in the list
        self.rows = {"all": {}}
        self.found = []        # the messages that match, in the order to show them
        self.shown = 0         # how many of them are on screen so far
        self.choice = {}

        list_box, inside = make_panel(self.window, "Chats")
        list_box.pack(side="left", fill="y", padx=(0, GAP))
        list_box.pack_propagate(False)    # long filter summaries shouldn't make it wider
        list_box.config(width=340)
        self.chat_bar = FilterBar(inside, "Title or name:", CHAT_SORTS,
                                  settings.setdefault("chats", {}), self.show_chats)
        buttons = tk.Frame(inside, bg=PANEL)
        buttons.pack(side="bottom", fill="x", pady=(PAD, 0))
        make_button(buttons, "Refresh", self.refresh).pack(side="left", padx=(0, PAD))
        self.delete_button = make_button(buttons, "Delete conversation...", self.delete)
        self.delete_button.pack(side="left", fill="x", expand=True)
        border = make_border(inside)
        border.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(border, show="tree", selectmode="browse", height=4)
        bar = ttk.Scrollbar(border, command=self.tree.yview)
        self.tree.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self.show())

        box, inside = make_panel(self.window, "Messages")
        box.pack(side="left", fill="both", expand=True)
        self.message_bar = FilterBar(inside, "Text:", MESSAGE_SORTS,
                                     settings.setdefault("messages", {}), self.show)
        self.search = self.message_bar.search
        self.count = self.message_bar.summary
        self.more_button = make_button(inside, "Show more messages", self.show_more)
        area = tk.Frame(inside, bg=PANEL)
        area.pack(fill="both", expand=True)
        self.area = area
        self.text = make_text(area, 10)
        self.refresh()

    # --- loading ---
    def load(self):
        # returns False if the saved files couldn't be read
        try:
            version = history_version()    # first, so we never miss a change while loading
            if version != self.version:
                self.records = load_history()
                self.version = version
            return True
        except OSError as error:
            self.version = None
            self.records = []
            messagebox.showerror("Saved history", f"Could not read the saved history.\n\n{error}",
                                 parent=self.window)
            return False

    def refresh(self):
        self.version = None
        self.load()
        self.show_chats()

    # --- the list of chats. each row remembers which messages it stands for ---
    def show_chats(self):
        bar = self.chat_bar
        try:
            start, end = bar.date_range()
        except ValueError as error:
            bar.show_problem(error)
            return
        chats = list_chats(self.records)
        matching = sort_chats(filter_chats(chats, bar.text(), start, end), bar.order())
        self.visible = {chat_key(chat) for chat in matching}
        self.rows = {"all": {}}
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", "all", text="All matching conversations" if bar.is_active()
                         else "All conversations")
        for chat in matching:
            people = {"local": chat["local"], "peer": chat["peer"]}
            row = self.tree.insert("", "end", open=True, text=f"{chat['title']} ({chat['count']})")
            self.rows[row] = people
            for session in chat["sessions"]:
                if matches_dates(session, start, end):
                    child = self.tree.insert(
                        row, "end", text=f"{format_time(session['start'])} ({session['count']})")
                    self.rows[child] = {**people, "session": session["session"]}
        if not chats:
            bar.show_summary("No saved chats yet")
        elif not matching:
            bar.show_summary("No chats match these filters")
        else:
            bar.show_summary(f"{len(matching)} of {len(chats)} chats")
        # stay on the same chat if it's still in the list
        row = next((row for row, choice in self.rows.items() if choice == self.choice), "all")
        self.tree.see(row)
        self.tree.selection_set(row)    # this also calls show()

    def selected(self):
        rows = self.tree.selection()
        return self.rows.get(rows[0], {}) if rows else {}

    # --- the messages in the selected chat ---
    def in_choice(self, record):
        key = chat_key(record)
        if not self.choice:
            return key in self.visible
        return (key == chat_key(self.choice)
                and self.choice.get("session", record["session"]) == record["session"])

    def show(self):
        self.choice = self.selected()
        self.delete_button.config(state="normal" if self.choice else "disabled")
        bar = self.message_bar
        try:
            start, end = bar.date_range()
        except ValueError as error:
            # don't leave another chat's messages on screen while the date is being fixed
            self.found, self.shown = [], 0
            clear_text(self.text)
            self.more_button.pack_forget()
            bar.show_problem(error)
            return
        if not self.load():
            return
        # a chat that started after the list was made should still count as visible
        if not self.chat_bar_active():
            self.visible = {chat_key(record) for record in self.records}
        records = [record for record in self.records if self.in_choice(record)]
        self.found = sort_messages(filter_messages(records, bar.text(), start, end), bar.order())
        self.shown = 0
        clear_text(self.text)
        self.show_more()
        self.text.see("1.0")
        if not self.found:
            empty = "No messages match these filters." if records else "No saved messages."
            add_text(self.text, f"\n{empty}\n", "note")

    def chat_bar_active(self):
        try:
            return self.chat_bar.is_active()
        except ValueError:
            return True    # still typing a date

    def show_more(self):
        # only add some at a time, because thousands of messages would freeze the window
        page = self.found[self.shown:self.shown + MESSAGES_PER_PAGE]
        parts = []
        for number, record in enumerate(page, self.shown + 1):
            # when looking at everything, say which conversation each message is from
            note = ("" if self.choice else
                    f"  |  {format_conversation(record['local'], record['peer'])}")
            mine = record["username"] == record["local"]
            parts += message_parts(record, number, mine, note)
        if parts:
            top = self.text.index("@0,0")
            add_text(self.text, *parts)
            self.text.yview(top)    # stay where the user was reading
        self.shown += len(page)
        total = len(self.found)
        self.message_bar.show_summary(
            "No messages" if not total else f"{total} messages" if self.shown == total
            else f"Showing {self.shown} of {total} messages")
        if self.shown < total:
            self.more_button.pack(side="bottom", pady=(PAD, 0), before=self.area)
        else:
            self.more_button.pack_forget()

    def delete(self):
        choice = self.selected()
        if not choice:
            return
        local, peer = choice["local"], choice["peer"]
        try:
            count = len(search_history(local=local, peer=peer))
            if messagebox.askyesno(
                    "Delete conversation",
                    f"Permanently delete all {count} saved message(s) in this conversation, "
                    f"from every session?\n\n{format_conversation(local, peer)}\n\n"
                    "This only affects this computer.",
                    icon="warning", default="no", parent=self.window):
                delete_conversation(local, peer)
                self.refresh()
        except OSError as error:
            messagebox.showerror("Saved history", f"Could not delete the conversation.\n\n{error}",
                                 parent=self.window)


def main():
    start_logging()
    root = tk.Tk()
    window = ChatWindow(root)

    def on_ctrl_c(signum, frame):
        window.interrupted = True    # poll() notices this and closes the window
    signal.signal(signal.SIGINT, on_ctrl_c)
    root.mainloop()


if __name__ == "__main__":
    main()

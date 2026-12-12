'''
run with: python -m unittest -v
searching, filtering, and sorting saved history, with and without the window
'''
import copy
import json
import os
import time
import unittest
from datetime import date
from unittest import mock

import filters
import gui
import history
import messages
from test_gui import WindowTest
from test_main import make_connection


def record(text, when="2026-12-05T12:00:00+00:00", local="seb", peer="alex", sender=None,
           session="s1"):
    return {"text": text, "timestamp": when, "local": local, "peer": peer,
            "username": sender or local, "session": session, "session_start": when}


def day(number):
    return f"2026-12-{number:02}T12:00:00+00:00"


def texts(records):
    return [record["text"] for record in records]


def titles(chats):
    return [chat["title"] for chat in chats]


class TimezoneTest(unittest.TestCase):
    def use_timezone(self, name):
        if not hasattr(time, "tzset"):
            self.skipTest("this system can't change its timezone")

        def restore():
            patch.stop()
            time.tzset()
        patch = mock.patch.dict(os.environ, {"TZ": name})
        patch.start()
        time.tzset()
        self.addCleanup(restore)


class DateTests(TimezoneTest):
    def test_typing_dates(self):
        for text in ("2026-12-05", " 2026-12-05 ", "12/05/2026"):
            self.assertEqual(filters.parse_date(text), date(2026, 12, 5))
        self.assertIsNone(filters.parse_date("  "))
        for text in ("2026-13-01", "2026-02-30", "yesterday", "2026"):
            with self.assertRaisesRegex(ValueError, "is not a date"):
                filters.parse_date(text)

    def test_local_timezone(self):
        # the same moment is a different day in different places
        moment = "2026-12-05T03:00:00+00:00"
        for zone, expected in (("America/Los_Angeles", date(2026, 12, 4)),
                               ("Asia/Tokyo", date(2026, 12, 5))):
            self.use_timezone(zone)
            self.assertEqual(filters.local_date(moment), expected)
            found = filters.filter_messages([record("hi", moment)], "", expected, expected)
            self.assertEqual(len(found), 1)

    def test_bad_timestamps(self):
        for value in (None, "", "soon", 5, "0001-01-01T00:00:00+14:00"):
            self.assertIsNone(filters.local_date(value))


class MessageFilterTests(unittest.TestCase):
    def setUp(self):
        self.records = [record("three", day(3)), record("one", day(1)), record("two", day(2))]

    def dated(self, start, end):
        return texts(filters.filter_messages(
            self.records, "", start and date(2026, 12, start), end and date(2026, 12, end)))

    def test_dates(self):
        self.assertEqual(self.dated(2, 2), ["two"])
        self.assertEqual(self.dated(1, 2), ["one", "two"])    # both ends count
        self.assertEqual(self.dated(2, None), ["three", "two"])
        self.assertEqual(self.dated(None, 1), ["one"])
        self.assertEqual(self.dated(8, 9), [])
        self.assertEqual(self.dated(None, None), ["three", "one", "two"])

    def test_search(self):
        records = [record("Hello   World"), record("HELLO"), record("bye")]
        self.assertEqual(texts(filters.filter_messages(records, "hello")),
                         ["Hello   World", "HELLO"])
        self.assertEqual(len(filters.filter_messages(records, "hello world")), 1)
        self.assertEqual(filters.filter_messages(records, "nope"), [])

    def test_sort_by_time(self):
        self.assertEqual(texts(filters.sort_messages(self.records)), ["one", "two", "three"])
        self.assertEqual(texts(filters.sort_messages(self.records, filters.NEWEST)),
                         ["three", "two", "one"])

    def test_missing_times_go_last(self):
        records = [record("x", None), *self.records, record("y", "soon")]
        for order, expected in ((filters.OLDEST, ["one", "two", "three", "x", "y"]),
                                (filters.NEWEST, ["three", "two", "one", "x", "y"])):
            self.assertEqual(texts(filters.sort_messages(records, order)), expected)
        self.assertNotIn("x", texts(filters.filter_messages(records, "", date(2000, 1, 1))))
        self.assertIn("x", texts(filters.filter_messages(records)))

    def test_sort_by_text(self):
        records = [record("banana"), record("🎉"), record("Apple"), record("cherry"),
                   record(None), record("   ")]
        self.assertEqual(texts(filters.sort_messages(records, filters.A_TO_Z)),
                         ["Apple", "banana", "cherry", "🎉", None, "   "])
        self.assertEqual(texts(filters.sort_messages(records, filters.Z_TO_A)),
                         ["cherry", "banana", "Apple", "🎉", None, "   "])

    def test_ties_keep_their_order(self):
        records = [record(text, sender=str(number))
                   for number, text in enumerate(("same", "SAME", " same ", "same"))]
        for order in filters.MESSAGE_SORTS:
            found = filters.sort_messages(records, order)
            self.assertEqual([item["username"] for item in found], list("0123"), order)

    def test_originals_are_unchanged(self):
        before = copy.deepcopy(self.records)
        for order in filters.MESSAGE_SORTS:
            filters.sort_messages(filters.filter_messages(self.records, "o"), order)
        self.assertEqual(self.records, before)

    def test_large_history(self):
        records = [record(f"message {number % 1000}", day(number % 28 + 1))
                   for number in range(20_000)]
        start = time.perf_counter()
        for order in filters.MESSAGE_SORTS:
            filters.sort_messages(filters.filter_messages(
                records, "message", date(2026, 12, 2), date(2026, 12, 20)), order)
        self.assertLess(time.perf_counter() - start, 5)


class ChatFilterTests(unittest.TestCase):
    def setUp(self):
        self.chats = filters.list_chats([
            record("a", day(1), peer="Zed"), record("b", day(9), peer="Zed", session="s2"),
            record("c", day(5), peer="bob"), record("d", day(3), peer="Amy"),
            record("e", day(2), local="", peer="", sender="torch", session="")])

    def found(self, *arguments):
        return [chat["peer"] for chat in filters.filter_chats(self.chats, *arguments)]

    def test_listing(self):
        zed = self.chats[0]
        self.assertEqual((zed["title"], zed["count"]), ("seb with Zed", 2))
        self.assertEqual([item["session"] for item in zed["sessions"]], ["s1", "s2"])
        self.assertEqual(self.chats[-1]["sessions"], [])

    def test_search(self):
        self.assertEqual(self.found("SEB WITH z"), ["Zed"])    # title
        self.assertEqual(self.found("amy"), ["Amy"])           # participant
        self.assertEqual(self.found("torch"), [""])            # participant of an older chat
        self.assertEqual(self.found("nobody"), [])

    def test_dates(self):
        self.assertEqual(self.found("", date(2026, 12, 1), date(2026, 12, 1)), ["Zed"])
        self.assertEqual(self.found("", date(2026, 12, 3), date(2026, 12, 5)), ["bob", "Amy"])
        # zed's messages are before and after this, but not during
        self.assertEqual(self.found("", date(2026, 12, 6), date(2026, 12, 8)), [])

    def test_sorting(self):
        def ordered(order):
            return titles(filters.sort_chats(self.chats, order))
        by_date = ["seb with Zed", "seb with bob", "seb with Amy", self.chats[-1]["title"]]
        by_title = [self.chats[-1]["title"], "seb with Amy", "seb with bob", "seb with Zed"]
        self.assertEqual(ordered(filters.NEWEST), by_date)
        self.assertEqual(ordered(filters.OLDEST), by_date[::-1])
        self.assertEqual(ordered(filters.A_TO_Z), by_title)
        self.assertEqual(ordered(filters.Z_TO_A), by_title[::-1])


class FilterWindowTests(WindowTest):
    def save(self, text, when=None, peer="alex", connection=None):
        message = messages.create_message("seb", text)
        message["timestamp"] = when or message["timestamp"]
        history.save_history(message, connection or make_connection(peer=peer))

    def open_history(self):
        window = self.open()
        window.open_history()
        self.pump()
        return window.history

    def shown(self, window):
        self.pump()
        return [line for line in window.text.get("1.0", "end").splitlines()
                if line and not line.startswith(" #")]

    def chats(self, window):
        self.pump()
        return [window.tree.item(row, "text") for row in window.tree.get_children()][1:]

    def set(self, bar, **values):
        for name, value in values.items():
            bar.values[name].set(value)
        bar.apply()
        self.pump()

    def choose(self, window, peer):
        window.tree.selection_set(next(row for row, choice in window.rows.items()
                                       if choice.get("peer") == peer))
        self.pump()

    def test_chats(self):
        self.save("x", day(1), peer="zed")
        self.save("y", day(5), peer="Amy")
        window = self.open_history()
        bar = window.chat_bar
        self.assertEqual(self.chats(window), ["seb with Amy (1)", "seb with zed (1)"])
        self.set(bar, sort=filters.Z_TO_A)
        self.assertEqual(self.chats(window), ["seb with zed (1)", "seb with Amy (1)"])
        self.set(bar, search="amy")
        self.assertEqual(self.chats(window), ["seb with Amy (1)"])
        self.assertIn("1 of 2 chats", bar.summary.cget("text"))
        self.assertIn('"amy"', bar.summary.cget("text"))
        # "all" now means all of the chats in the list
        self.assertEqual(self.shown(window), ["y"])
        self.set(bar, search="nobody")
        self.assertIn("No chats match", bar.summary.cget("text"))
        self.assertEqual(self.chats(window), [])
        bar.reset()
        self.assertEqual(self.chats(window), ["seb with Amy (1)", "seb with zed (1)"])
        self.set(bar, dates=gui.DATE_RANGE, start="2026-12-05", end="2026-12-06")
        self.assertEqual(self.chats(window), ["seb with Amy (1)"])
        self.assertIn("from 2026-12-05 to 2026-12-06", bar.summary.cget("text"))

    def test_messages(self):
        for text, number in (("banana", 2), ("Apple", 3), ("cherry", 1)):
            self.save(text, day(number))
        window = self.open_history()
        bar = window.message_bar
        for order, expected in ((filters.OLDEST, ["cherry", "banana", "Apple"]),
                                (filters.NEWEST, ["Apple", "banana", "cherry"]),
                                (filters.A_TO_Z, ["Apple", "banana", "cherry"]),
                                (filters.Z_TO_A, ["cherry", "banana", "Apple"])):
            self.set(bar, sort=order)
            self.assertEqual(self.shown(window), expected)
            self.assertIn(order, bar.summary.cget("text"))
        self.set(bar, dates=gui.ON_DATE, start="2026-12-02")
        self.assertEqual(self.shown(window), ["banana"])
        self.assertIn("on 2026-12-02", bar.summary.cget("text"))
        self.set(bar, start="2020-01-01")
        self.assertEqual(self.shown(window), ["No messages match these filters."])
        bar.reset()
        self.assertEqual(self.shown(window), ["cherry", "banana", "Apple"])
        self.assertEqual(texts(history.load_history()), ["banana", "Apple", "cherry"])

    def test_bad_dates(self):
        self.save("hi")
        window = self.open_history()
        bar = window.message_bar
        for start, end, problem in (("2026-1", "", "is not a date"),
                                    ("2026-12-09", "2026-12-01", "after the last date")):
            self.set(bar, dates=gui.DATE_RANGE, start=start, end=end)
            self.assertIn(problem, bar.summary.cget("text"))
            self.assertEqual(self.shown(window), [])
        bar.reset()
        self.assertEqual(self.shown(window), ["hi"])

    def test_date_boxes_only_show_when_needed(self):
        bar = self.open_history().message_bar
        for mode, expected in ((gui.ANY_DATE, (False, False)), (gui.ON_DATE, (True, False)),
                               (gui.DATE_RANGE, (True, True))):
            self.set(bar, dates=mode)
            self.assertEqual((bool(bar.start.winfo_manager()), bool(bar.end.winfo_manager())),
                             expected)

    def test_choices_are_remembered(self):
        self.save("one", peer="alex")
        self.save("two", peer="sam")
        window = self.open_history()
        self.set(window.message_bar, sort=filters.Z_TO_A, search="o")
        self.choose(window, "alex")
        self.assertEqual(self.shown(window), ["one"])
        self.choose(window, "sam")
        self.assertEqual(self.shown(window), ["two"])
        window.window.destroy()
        owner = self.windows[0]
        owner.open_history()
        self.pump()
        self.assertEqual(owner.history.message_bar.order(), filters.Z_TO_A)
        self.assertEqual(owner.history.message_bar.text(), "o")

    def test_typing_waits_before_searching(self):
        self.save("hi")
        window = self.open_history()
        with mock.patch.object(window.message_bar, "on_change") as search:
            for letter in "hello":
                window.search.insert("end", letter)
            self.assertEqual(search.call_count, 0)
            self.wait_for(lambda: search.call_count)
            self.assertEqual(search.call_count, 1)

    def test_refresh_stays_on_the_same_chat(self):
        self.save("one", peer="alex")
        self.save("two", peer="sam")
        window = self.open_history()
        self.choose(window, "sam")
        window.refresh()
        self.assertEqual(self.shown(window), ["two"])

    def test_new_messages_appear(self):
        self.save("one")
        window = self.open_history()
        self.save("two", peer="sam")
        window.show()
        self.assertEqual(sorted(self.shown(window)), ["one", "two"])

    def test_large_history_is_shown_in_parts(self):
        os.mkdir(history.HISTORY_FOLDER)
        connection = make_connection()
        with open(history.conversation_file("seb", "alex"), "w") as file:
            for number in range(450):
                file.write(json.dumps({
                    **messages.create_message("seb", f"message {number}"), "local": "seb",
                    "peer": "alex", "session": connection.session,
                    "session_start": connection.session_start}) + "\n")
        window = self.open_history()
        self.assertEqual(len(self.shown(window)), 200)
        self.assertIn("200 of 450", window.count.cget("text"))
        window.more_button.invoke()
        self.assertEqual(len(self.shown(window)), 400)
        window.more_button.invoke()
        self.assertEqual(len(self.shown(window)), 450)
        self.assertEqual(window.more_button.winfo_manager(), "")

    def test_damaged_date_is_still_shown(self):
        self.save("good")
        path = history.conversation_file("seb", "alex")
        with open(path, encoding="utf-8") as file:
            saved = json.loads(file.read())
        saved.update(id=messages.create_message("seb", "x")["id"], text="bad date",
                     timestamp="soon")
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(saved) + "\n")
        window = self.open_history()
        self.assertEqual(self.shown(window), ["good", "bad date"])
        self.assertIn("unknown time", window.text.get("1.0", "end"))


class HostAddressTests(WindowTest):
    def test_choosing_an_address(self):
        from test_hosting import ETHERNET, WIFI
        window = self.open("seb")
        with mock.patch.object(gui, "usable_adapters", return_value=[ETHERNET, WIFI]):
            window.choose("host")
            self.assertEqual(window.address.get(), f"Automatic: {ETHERNET.ip}")
            window.address.current(2)
            window.choose("host")    # going back and forth keeps the choice
        with mock.patch.object(gui, "host_chat", return_value=None) as start:
            window.connect()
            self.wait_for(lambda: window.state == "idle")
        self.assertEqual(start.call_args.kwargs["address"], WIFI.ip)
        self.assertTrue(window.address.winfo_manager())
        window.choose("join")
        self.assertFalse(window.address.winfo_manager())

    def test_no_network(self):
        window = self.open("seb")
        with mock.patch.object(gui, "usable_adapters", return_value=[]):
            window.choose("host")
        self.assertEqual(window.address.get(), "Automatic: no network found")


# the imported class would otherwise run its own tests again here
del WindowTest

if __name__ == "__main__":
    unittest.main()

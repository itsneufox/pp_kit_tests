"""Real players for tests on a local open.mp server.

    def players(server):
        john = server.join("John")
        assert john.ask("/heal") == ["Usage: /heal <target>"]
"""

import json
import subprocess
import threading
import time

from setup import CLIENT


class Player:
    def __init__(self, client, slot, name):
        self.client, self.slot, self.name = client, slot, name
        self.id = None
        self.events = []  # everything that came in, oldest first
        self._read = 0

    def _send(self, action, text=""):
        line = f"{action} {self.slot} {text}".encode("latin-1")
        if b"\n" in line:
            raise ValueError("a line break can't be sent")
        self.client.process.stdin.write(line + b"\n")
        self.client.process.stdin.flush()

    def command(self, text):
        """Use a command. The text starts with the slash."""
        self._send("command", text)

    def chat(self, text):
        self._send("chat", text)

    def spawn(self):
        self._send("spawn")

    def ride(self, vehicle, seat=0):
        """Be in a vehicle. Seat 0 is the driver. The player has to be spawned, and near the vehicle."""
        self._send("ride", f"{vehicle} {seat}")

    def walk(self):
        """Be on foot, also to leave a vehicle."""
        self._send("walk")

    def respond(self, dialog, button=1, item=-1, text=""):
        """Answer a dialog: button 1 is the left one, 0 the right one or ESC."""
        self._send("dialog", f"{dialog['id']} {button} {item} {text}")

    def quit(self):
        self._send("quit")

    def drop(self):
        """Disappear without telling the server."""
        self._send("drop")

    def wait(self, event, timeout=5, contains=""):
        """Return the next unread event of this type, and skip the ones before it."""
        deadline = time.monotonic() + timeout
        with self.client.changed:
            while True:
                while self._read < len(self.events):
                    found = self.events[self._read]
                    self._read += 1
                    if found["event"] == event and contains in found.get("text", ""):
                        return found
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"{self.name}: no {event} with {contains!r}. Got: {self.events[-5:]}")
                self.client.changed.wait(left)

    def collect(self, seconds=0.3):
        """Wait, then return all unread events."""
        time.sleep(seconds)
        with self.client.changed:
            new = self.events[self._read:]
            self._read = len(self.events)
        return new

    def ask(self, text, seconds=0.3):
        """Use a command and return the texts of the messages that came back."""
        self.collect(0)
        self.command(text)
        return [event["text"] for event in self.collect(seconds) if event["event"] == "message"]


class Client:
    def __init__(self, port):
        self.players = {}
        self.changed = threading.Condition()
        self.process = subprocess.Popen([str(CLIENT), str(port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        for line in self.process.stdout:
            event = json.loads(line)
            with self.changed:
                player = self.players.get(event["slot"])
                if player:
                    if event["event"] == "joined":
                        player.id = event["player"]
                    player.events.append(event)
                self.changed.notify_all()

    def join(self, name, timeout=10, wait=True):
        slot = max(self.players, default=-1) + 1
        if slot > 63:
            raise RuntimeError("one Client can have 64 players")
        player = self.players[slot] = Player(self, slot, name)
        player._send("join", name)
        if wait:
            # The messages of OnPlayerConnect arrive before "joined", so leave them unread.
            player.wait("joined", timeout)
            player._read = 0
        return player

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

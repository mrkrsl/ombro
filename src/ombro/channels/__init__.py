"""Chat apps: talking to Ombro from Telegram (and, later, others), through `ombro serve`.

A chat app is a supporting way in, not the main interface. The bridge (bridge.py) runs inside
whichever serve owns the home: the desktop app's own serve while the app runs, or a server's,
always. It is one more listener on the relay: what Ombro says goes out as chat messages, and what
you send comes in as the same calls the app makes.

- base.py: what an adapter for one chat app does, and the messages that pass through it.
- telegram.py: the Telegram Bot API, over plain HTTPS with long polling (no public address).
- fake.py: an adapter for tests.
- store.py: the bot's settings and state, kept with the home (so a bot follows its home).
- words.py: how Ombro's words and events read in a chat app.
"""

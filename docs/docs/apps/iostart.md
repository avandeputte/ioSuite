---
description: ioStart, the start page of the ioThing suite.
---

# ioStart <small>start page</small>

A self-hosted home page for the family: a tile per installed app, with what matters today on it. **It is optional**:
every app works without it. It earns its place once you run two or more apps.

[The ioStart page on the website, with more screenshots →](https://iosuite.iothing.net/ioStart/)
{ .md-button }

[![Download ioStart on the App Store](../img/app-store-badge.svg){ width="120" height="40" }](https://apps.apple.com/app/iostart/id6834241241)

![The ioStart start page: a tile per app with today on it, birthdays, the week ahead and bookmarks](../img/iostart.jpg)

## What it does

- **A tile per app**, found by itself: every app registers in the suite's list of apps, so there is nothing to type.
  An app that isn't installed has no tile.
- **A glimpse of each app**: ioPix's photos from this day in earlier years, ioCalendar's rest of today, ioTask's tasks due today, ioHealth's
  steps, rings and sleep, ioMoney's bills due this week (with a warning when an account is about to run low or a bank
  link is behind), ioDocs' documents to renew; each person sees only what that app shows them.
- **The week ahead**: a Birthdays card (ioContact) and a This week card (ioCalendar).
- **A search box** (⌘K / Ctrl-K) across the apps and bookmarks (people, events, tasks, recipes, notes, things,
  payees and transactions, the people, albums and places of your photos), asked all at once and ranked together with
  the best matches first, the web as a fallback, and **Quick add**:
  "dinner fri 19:00" makes an event, "t buy milk sat" a task, "n the gate code is 4411" a note.
- **Tidy up** on the Bookmarks page: finds the links that no longer work, the ones that moved (the new address is one
  click away) and the same address kept twice.
- **Weather** (AccuWeather, a free key), **Home Assistant** entities you can switch from the page, and **bookmarks**.
- **A wall display** for a tablet: photos behind a big clock, the weather, today's and the coming days' events.
- **E-ink panels**: the start page installs and runs Tesserae, a server for e-ink dashboards, with widgets of the
  suite's own (the month, the weather, tasks, bills, photos). Admins find it under Settings › Tesserae; see
  [E-ink panels](tesserae.md).
- **Your own page**: each person hides and orders tiles and cards.
- **One MCP server for the whole suite** (off until a suite admin turns it on under Settings › Apps): connect an AI
  assistant here once and it gets every app's tools, each app still deciding what you may do there. See
  [AI assistants](../run/assistants.md).
- **The suite's address**: the start page answers at the address itself and every app in a folder of it
  (`…/calendar/`, `…/notes/`), so one name and one certificate reach them all. See
  [Reverse proxy and HTTPS](../run/reverse-proxy.md#one-address-for-the-suite).

## Bookmarks in your browser

The **ioStart Bookmarks** extension keeps a browser's own bookmarks the same as the start page's, both ways: the
bookmarks bar, Other bookmarks (and Firefox's bookmarks menu) match folders on the start page, and an add, change or
delete in one browser reaches every other browser within a minute.

- **Chrome, Edge, Vivaldi, Brave, Opera**: [install it from the Chrome Web Store](https://chromewebstore.google.com/detail/iosuite-bookmarks/nldealkpbjiholobfadimblcmdlphkoe).
- **Firefox**: the extension is not on Firefox's add-ons site. It runs there as a temporary add-on, or signed with an
  addons.mozilla.org key of your own; its [README](https://github.com/avandeputte/iosuite/tree/main/iostart/static/extension) has the steps.

Then type the start page's address in the extension (away from home: the suite's
[address for devices](../reference/configuration.md#the-three-ports)), your name and password, choose how the first sync goes,
and sign in: it gets an app password of its own, for bookmark sync only, and does not keep what you typed. *Ask the
start page instead* signs in without a password typed there: you say yes in a tab at the start page (for an account
that signs in with a passkey or through a proxy; it needs the pages' address to be reachable). What it sends and keeps: [privacy policy](../privacy/iostart-bookmarks.md).

## The suite's inbox by email

Give the suite a mailbox of its own (a new Gmail, Fastmail or iCloud address will do) and forward mail to it. A
suite admin sets it up from the gear › **Inbox** › the settings button: the IMAP server, port 993, the user name and
an app password, which is kept with the suite's keys and tokens. The suite reads it every five minutes and leaves the
messages there, marked read.

- A **receipt** goes on the matching ioMoney transaction: money out of the same amount, a few days around the mail.
  If the bank has not sent the transaction yet, the suite tries again every hour for ten days.
- A **PDF or a scan** becomes a new ioDocs document that only you see, until you share it there.
- An **invitation** goes into your own ioCalendar calendar, or the one you pick under Your addresses.
- A **booking without an invitation** goes there too, read from the mail's text: a flight confirmation becomes one
  event per flight, from take-off to landing, each time in its airport's own time zone, with the seat and the
  confirmation number in the notes. When the ticket names someone of the family, the events are tagged with them. A
  hotel's check-in and check-out days become one event, and a message with a single day and time (an appointment, a
  table) an event then. Flights are found by themselves; for the others, send to `+calendar` or tap **Add to
  ioCalendar**.
- **Add to ioCalendar** asks which calendar: yours or one you share, such as the Family calendar. The one your mail
  goes to by itself is chosen already (you pick it under Your addresses). On a shared calendar, a flight is tagged
  with the family member who travels.
- A message these rules cannot make out (a school letter with three dates, a booking in an unusual layout) is read
  by the suite's **AI model, on your own server**, when it has one: the same small model ioRecipe reads web pages
  with (installed with `iosuite install --extras local-ai`). Nothing is sent to an AI service. It reads mail sent to `+calendar`, or
  a message you tap **Add to ioCalendar** on, which takes a minute or so and shows what it found before you add it.
  Of the model's answer, only events on a day and at a time that the message itself spells out are kept, so it
  cannot make up when something is. Without the model, such a message is left for you.
- Anything else waits on the Inbox page, with the reason it waits, to be filed with a tap or let go.

Mail is yours when it comes from your account's address or from another address you add under **Your addresses**.
Nobody else sees it, admins included. Mail from an address nobody has waits for a suite admin to give it to
someone. Filing happens as you, so ioMoney's private accounts and the calendars you may write work as they always do.
The suite files mail by itself only when the mail server says the sender really is who the From line says (DMARC or
DKIM passed). Otherwise you file it with a tap. To say where something goes, send to `inbox+money@…`, `+docs` or
`+calendar`. To keep it on the page, use `+inbox`.

## With the other apps

ioStart is all about them: it shows a tile and widgets for each app it finds, asks each app with the viewer's own
sign-in, and leaves a tile as it was when its app is down.

## Install

ioStart is the suite's start page, and it answers at the suite's address itself. A server installed with the [installer](../start/linux-mac.md), [Docker](../start/docker.md) or [Proxmox](../start/proxmox.md) runs it unless you untick it.

| | |
| --- | --- |
| Address | the suite's address itself (`https://home.example.com/`) |
| Devices | bookmark sync and the iPhone app's Today screen and widgets at `/dav/…` (the browser extension, the iPhone app), and the iPhone app's feed reader at `/api/news…`, at the [address for devices](../reference/configuration.md#the-three-ports), which serves nothing else of the start page. E-ink screens, the wall display and scripts ask `/api/…` at the pages' address |
| MCP | `/mcp` at the address for MCP ([AI assistants](../run/assistants.md)) |
| Source | [iosuite/iostart](https://github.com/avandeputte/iosuite/tree/main/iostart) |

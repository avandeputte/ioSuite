---
description: Connect phones, Macs, calendar, reminders and contacts apps to ioSuite, and the address they use.
---

# Phones, Macs and other apps

## Every app, in the browser

Every web app has a phone layout and installs like an app: in Safari on the iPhone, Share › Add to Home Screen; in
Chrome on Android, the menu › Install app. Light, dark or the device's theme, kept with your account. Installing needs
HTTPS (or `localhost`).

## The address for devices

People open the suite's pages at one address, and what syncs in the background uses another: the **address for
devices** (port 8443 of the server, or the name your reverse proxy gives it: `SYNC_URL`). That goes for calendar,
reminders and contacts accounts, the ioPix, ioNote, ioStart, ioRecipe, ioMoney, ioDocs, ioThings and ioHealthSync apps, the iPhone widgets and the browser
extension. They sign in there with an app password; a browser's sign-in is not read on that port. An app that asks
for your name and password (the browser extension; a native app) sends them there once, with the code of two-step
sign-in when your account has it, and gets an app password of its own, which it keeps in place of what you typed:
Settings › Account lists it under the app's name, and signing out in the app removes it. The iPhone and iPad apps
share that sign-in: once one of them is signed in, another one opened for the first time signs itself in with it
(it hands the server the first app's password and gets one of its own), so you type the address, your name and
password once per device. AI assistants have a third address, for MCP (port 8444).

That port is the one to open to the internet for phones, and it serves what they use and nothing else: calendar,
reminders and contacts sync, bookmark sync, ioHealth's uploads, and of each app's API only the calls its native apps
make, each one named in the app's manifest (`devices` in its `app.json`). No page, no script of the pages, no
reference of the API, no suite settings, and nothing at all of an app that has no native app (ioDNS, ioBackup). Everything else is answered "not served at this port".

**Settings › Apps and devices** in each app shows the exact addresses to type. A calendar or contacts account set up
with the pages' address is answered there too. An e-ink screen, the wall display or a script is given the pages'
address: an app password or the device's own key is taken for an app's `/api/` there. See
[The three ports](../reference/configuration.md#the-three-ports).

## Native apps

| App | Device | What it does | Source |
| --- | --- | --- | --- |
| **ioPix** | iPhone, iPad, Mac, Apple TV | your photos, people and places in a native app; Send to ioPix from the share sheet, the camera roll or a Mac menu bar uploader | [iosuite-apps/iopix](https://github.com/avandeputte/iosuite-apps/tree/main/iopix) |
| **ioNote** | Mac, iPhone, iPad | the clipboard Inbox and screenshots on the Mac, notes everywhere, synced with the ioNote server and usable offline | [iosuite-apps/ionote](https://github.com/avandeputte/iosuite-apps/tree/main/ionote) |
| **ioHealthSync** | iPhone, iPad | copies Apple Health data to the ioHealth server from an iPhone (everything or the types you pick, incremental, in the background), and has the pages of the web app: dashboard, days, metrics, workouts and their map, sleep, glucose, correlations, records, medicines with reminders, the emergency card | [iosuite-apps/iohealth](https://github.com/avandeputte/iosuite-apps/tree/main/iohealth) |
| **ioStart** | iPhone, iPad | the start page's bookmarks: browse, search and edit them, and bookmark a page from any browser's share sheet; your day (events, tasks, birthdays, bills) and your news feeds | [iosuite-apps/iostart](https://github.com/avandeputte/iosuite-apps/tree/main/iostart) |
| **ioRecipe** | iPhone, iPad | the family's recipes to cook from: amounts for the servings you want, ingredients to tick off, the screen kept on; add, edit and photograph a recipe, import one from a web page (also from a browser's share sheet), pasted text or a photo | [iosuite-apps/iorecipe](https://github.com/avandeputte/iosuite-apps/tree/main/iorecipe) |
| **ioMoney** | iPhone, iPad | the household's money to look at: net worth, accounts and their forecast, transactions (search, category, notes, tags, receipts from the camera), spending, bills and the portfolio, behind Face ID | [iosuite-apps/iomoney](https://github.com/avandeputte/iosuite-apps/tree/main/iomoney) |
| **ioDocs** | iPhone, iPad | the family's papers: scan a passport, a license or a policy and the server reads it in (a passport's machine-readable lines, a license's barcode, the text); what is to renew, by person, the number shown on demand, renew one, behind Face ID | [iosuite-apps/iodocs](https://github.com/avandeputte/iosuite-apps/tree/main/iodocs) |
| **ioThings** | iPhone, iPad | everything you own: find a thing, where it is and whose, its photos, manual and receipt from the camera, its warranty; the places; the upkeep that is due, done in a tap, and the maintenance log | [iosuite-apps/iothings](https://github.com/avandeputte/iosuite-apps/tree/main/iothings) |

ioPix, ioNote, ioHealthSync and ioStart are on the App Store:

- **ioPix** [![Download ioPix on the App Store](../img/app-store-badge.svg){ width="120" height="40" }](https://apple.co/3XBqfTQ)
- **ioNote** [![Download ioNote on the App Store](../img/app-store-badge.svg){ width="120" height="40" }](https://apps.apple.com/app/ionote/id6828201341)
- **ioHealthSync** [![Download ioHealthSync on the App Store](../img/app-store-badge.svg){ width="120" height="40" }](https://apps.apple.com/app/iohealthsync/id6832069715)
- **ioStart** [![Download ioStart on the App Store](../img/app-store-badge.svg){ width="120" height="40" }](https://apps.apple.com/app/iostart/id6834241241)

ioRecipe and ioMoney, and any of them if you would rather, are built from source with Xcode and XcodeGen (`brew install xcodegen`, then `xcodegen generate`) from the
[iosuite-apps](https://github.com/avandeputte/iosuite-apps) repository; each app's README has the steps. They sign in with your suite account. Behind Cloudflare, the address for devices stays outside Access (see
[Cloudflare](../run/cloudflare.md)).

## Calendars, tasks and contacts on every device

ioCalendar, ioTask and ioContact speak the standards phones and desktop apps already use. Settings › Apps and devices in each
app shows the exact addresses to type.

| On | ioCalendar | ioTask | ioContact |
| --- | --- | --- | --- |
| iPhone, iPad, Mac | CalDAV, or the **configuration profile** from Settings › Apps and devices (one tap, with a device-only app password inside) | Apple Reminders over CalDAV, or its configuration profile | CardDAV, or its configuration profile |
| Android | CalDAV with DAVx⁵ | CalDAV with DAVx⁵ and Tasks.org or jtx Board | CardDAV with DAVx⁵ |
| Thunderbird, Evolution, GNOME, KDE | CalDAV | CalDAV (to-dos) | CardDAV, LDAP |
| Google Calendar, Outlook | a private `webcal://` subscription link (read-only) | | vCard export |
| Mail apps, desk phones, printers | | | the LDAP directory (read-only) |

Sign these in with your user name and an **app password** (Settings › Account › App passwords), one per device, so
losing a phone means revoking one password. An app password can be limited to the sync protocols only; the ones in the
Apple profiles always are. Away from home, phones need HTTPS: see [Reverse proxy and HTTPS](../run/reverse-proxy.md).

---
description: E-ink dashboards in the ioThing suite. The start page installs and runs Tesserae, a server for e-ink panels, and joins it to the suite with widgets of its own.
---

# E-ink panels <small>Tesserae, run by the start page</small>

The start page installs and runs [Tesserae](https://github.com/dmellok/tesserae), a server for e-ink dashboards, and
joins it to the suite: the suite's own widgets and the family's calendars on the panels Tesserae holds.

Tesserae is a program of its own, by another author (AGPL-3.0-or-later): it draws dashboards for e-ink panels, has
firmware for many boards, a catalog of community widgets, touch, and panels that stay awake. The start page fetches
it, runs it beside the suite and keeps it running. It is not an app of the suite with a tile of its own: its admins
find it in the start page's **Settings › Tesserae**.

## Turning it on

It is on unless you turn it off: Settings › This app › **Tesserae: run it on this machine**. The installer adds the
system libraries a headless browser needs. When the start page first starts, it fetches Tesserae, makes a Python
environment for it, installs its packages and downloads the browser it draws with. That takes a few minutes and about
1 GB of disk; Settings › Tesserae says which step it is at, and then **Running**. The start page itself is there
from the first moment. In the [Docker Compose builder](https://iosuite.iothing.net/compose/) it is a tick under the
start page's own questions, which also publishes Tesserae's port.

Tesserae then answers on **port 8765** of the same machine: its own pages, and where its panels ask.

## What you do where

| To | Go to |
| --- | --- |
| See whether Tesserae runs, start it again, read what it said last | Start page › Settings › **Tesserae** |
| Open Tesserae's own pages | Settings › Tesserae › **Open Tesserae**, then its admin password (**Show** on the same page) |
| Add a panel | Tesserae's own pages › Devices: it shows a code to type on the panel |
| Show the family's calendars in Tesserae's calendar widgets | Settings › Tesserae › **Calendars** |
| Build a dashboard from widgets, or add one from the catalog | Tesserae's own pages |

## Its sign-in

Tesserae has one admin, with a password of its own. The suite makes that password when it first starts Tesserae,
keeps it with its keys and tokens and shows it to suite admins under Settings › Tesserae. Tesserae does not accept a sign-in
sent from another site, so you type (or paste) it once per browser. If the password was changed in Tesserae and
nobody knows it any more, **Make a new password** there clears it and makes a new one; dashboards,
screens and settings stay.

## The family's calendars

The **Calendars** box of Settings › Tesserae lists the calendars ioCalendar shares with everyone. **Add** makes each one a Calendar Feed in
Tesserae, in the calendar's own colour, read with a read-only account the suite keeps for this. Tesserae's calendar
widgets then show them, the built-in ones and those from its catalog (*Month Ahead*, for one). **Take out** removes
the feed. Nobody's private calendar is offered.

## The start page's weather

Tesserae's own weather widgets (now, forecast, hourly and the scenic one), and the widgets built on them such as
*Month Ahead*, show the start page's weather: its place and its source, set once under the start page's Settings ›
Weather. Settings › Tesserae says so under **Its weather**, with the place.

- A place must still be picked on each weather widget in Tesserae, because the widget asks for one. It is not used.
- The start page has five days and the next twelve hours. A widget that asks for more (48 hours, say) shows those.
- A widget from the catalog that fetches a weather service itself keeps its own source.
- Settings › This app › **Tesserae: the suite's weather in it**, turned off, gives the widgets Tesserae's own source
  (Open-Meteo) and the place set on each again.

This is for the Tesserae the suite runs. One that runs elsewhere keeps its own weather.

## ioSuite Month Ahead

The start page adds widgets of the suite's own to the Tesserae it runs. The first is **ioSuite Month Ahead**, found among the widgets
when you edit a dashboard in Tesserae. It is the catalog's *Month Ahead* drawn from the suite:

- The events are ioCalendar's: the calendars shared with the family. Each event has the round badge, in the
  person's colour with their initials, of whom it is for. An event for nobody in particular has none.
- A birthday is a small cake with candles before the name, in the place of the word "birthday".
- The weather is the start page's, in its units: today's high and low, and the next four days. The widget's
  **Current temperature** option adds the temperature, feels-like and wind of the moment it was drawn; it is off
  at first, because a panel is redrawn seldom.
- The side panel lists today, tomorrow and the days after until it is full, with the weather of now and of the
  next four days above or below it.

It is drawn in the panel's own inks and nothing between them: black, white, red, yellow, blue and green on a
colour panel, each event in the ink nearest its calendar's colour. With Tesserae's own firmware or its Raspberry Pi
client the widget's part of the screen is not dithered, so type is sharp and white stays white. Lines are solid.
The widget's **Event text** option draws the events a fifth larger, which reads more cleanly on a panel.

On the widget you choose the look, colour or black and white, four to six weeks, the first day of the week, how
many events a day shows, and whether to show the badges. *Calendars* takes names separated by commas (Family,
School) when only some should show. Nothing is set up in Tesserae's Calendar Feeds for it.

## ioSuite Photos

A second widget: **ioSuite Photos** shows one of ioPix's photos over its whole cell, and another at
each refresh of the dashboard. On the widget you choose:

- **Photos**: rediscovered from the whole library, taken on this day in earlier years, or one of ioPix's albums or
  smart albums. Photos kept out of memories and walls in ioPix stay out of the first two.
- **Scale**: fill the cell (cropped), the whole photo, or the whole photo on a blurred copy of itself.
- **Year**: the year in a corner, or "5 years ago" for On this day. Off unless you turn it on.

A photo of the cell's shape is preferred, and one of the last twelve shown is not picked again while there are
others. ioPix may run on another machine of the suite.

## ioSuite Weather

A third widget: **ioSuite Weather** draws the start page's weather in the panel's six solid inks, with
no dithering, so it stays sharp on e-ink. It fits any cell, from a small corner to a whole panel. On the widget you
choose:

- **Show**: today, the hours ahead and the days ahead together, or one part alone (today, the hours, the days, or
  today with the days).
- **Ground**: white or black.
- **Colour**: the panel's six inks, or black and white.
- **Current temperature**: off unless you turn it on. Off, today shows its high and low, which stay right on a
  panel that is drawn seldom.
- **Sunrise, sunset, UV, wind and air**, and the **place name**: each can be left out.

A weather warning for your place is a red band across the top. The weather is the one set under the start page's
Settings, Weather; there is nothing to set up in Tesserae.

## The smaller ioSuite widgets

Eight more widgets come with it, each for one thing, to arrange on a dashboard as you like. All are drawn in the
panel's six solid inks with no dithering, fit any cell (a wide cell flows its list into a second column), and have a
**Title bar**, **Text** (normal or large), **Ground** (white or black) and **Colour** (inks, or black and white)
choice. There is nothing to set up in Tesserae: each reads the suite as the month widget does, so it shows what
everyone shares and nobody's private lists, calendars, accounts or address books.

- **ioSuite Tasks**: ioTask's open tasks on the shared lists, the late ones first, then today and day by day, each
  with whom it is for. Show late and today, the week ahead as well, or every open task.
- **ioSuite Agenda**: today and the days after it from ioCalendar (one day to two weeks), each event with its time
  and whom it is for, whole-day events as solid blocks, a birthday with its cake, and the day's weather beside its
  name.
- **ioSuite Bills**: the household's bills in ioMoney that fall due within a week, two weeks, a month or two. It says
  what is due and when. **Amounts** is off unless you turn it on, so no money shows on the wall by itself.
- **ioSuite Birthdays**: the birthdays and other dates of ioContact's shared address books that come up next, with
  ages if you want them. A birthday whose "Remind me" box is unchecked is left out.
- **ioSuite On This Day**: Wikipedia's On this day as a plain list, with the year, the name of each event in large
  type and the sentence that tells it in small, and no pictures or timeline. Events, births, deaths or holidays.
- **ioSuite Headlines**: the newest headlines of the feeds people keep on their start page's headlines card, every
  feed once, or one feed alone. Nothing is marked as read by it.
- **ioSuite Hourly Weather**: the next 6, 8 or 12 hours as a graph, the temperature as a line and the chance of rain
  as bars.
- **ioSuite Week Weather**: the days ahead, a row a day, with low and high on one scale and the chance of rain.

In the widget picker of Tesserae's page editor these widgets are under a heading of their own, **ioSuite**, first in the list. The suite adds that heading to the Tesserae it runs before each start; with a Tesserae that runs elsewhere each widget is under the subject of Tesserae's it fits best. The catalog of community widgets (Browse catalog) is not changed: the suite's widgets are not in it.

An app that is not installed, or does not answer, shows as one line in its widget's place.

## For other programs

Tesserae's management API (widgets, dashboards, screens, rotations, schedules, previews) is passed on by the suite at
`/api/tesserae/t/…`, for a suite admin signed in or with an app password:

```bash
curl -u alex:APP-PASSWORD https://home.example.com/api/tesserae/t/devices
```

So a script of yours drives Tesserae with the suite's accounts, without a token of Tesserae's own.

## Behind a reverse proxy

When Tesserae has a name of its own, such as `https://dash.example.com` at a reverse proxy that passes on to port
8765, give that name under Settings › This app (*Tesserae's own address*). **Open Tesserae** then leads there, and
Tesserae is told the name as its own Public URL, so the links it builds carry it and the forms of pages opened at
that name are taken. Tesserae starts again by itself to take a new name. The panels can go on asking at port 8765.

## A Samsung EM32DX panel

Samsung's 32 inch colour e-paper sign, the EM32DX, shows Tesserae's dashboards with the
[tesserae.em32dx](https://github.com/partridgeworks/tesserae.em32dx) app: a signed app that runs on the panel, built
and signed on your own computer for your own panel. The panel fetches that app, and every later version of it, from
one address, and the suite can be that address:

```
http://192.168.1.20/em32dx/install
```

Type it as the **Custom app URL** in Samsung's E-Paper app, with the address of the machine the start page runs on.
Use that machine's own address with `http://`, not a name at a reverse proxy that sends everyone on to `https://`,
and keep it: a panel given another address installs the app afresh and has to be registered in Tesserae again.

Admins see it under **Settings › Tesserae**, in the box *A Samsung EM32DX panel*: the version kept here for the
panel, the address to type on it, and for each such panel among Tesserae's screens the version it runs, its battery
and when it was last heard from. **Put a new version here** takes the package the build makes (`TessEM32dx.wgt`);
the panel installs it the next time it wakes, when its version is newer than the one it has.

A script sends the two files the build makes instead, the package first, with an app password:

```bash
curl -u alex:APP-PASSWORD -T dist/TessEM32dx.wgt   http://192.168.1.20/api/tesserae/em32dx/TessEM32dx.wgt
curl -u alex:APP-PASSWORD -T dist/sssp_config.xml  http://192.168.1.20/api/tesserae/em32dx/sssp_config.xml
```

The panel is only told of a version once both files are here and fit together, so it never fetches half an update.
A package that is not signed is refused. `GET /api/tesserae/em32dx` says which version the panel finds, and
`POST /api/tesserae/em32dx/publish` takes the package alone, as the page sends it. Anyone in
your network can fetch the two files without signing in, because the panel cannot sign in; the package only installs
on the panel it was signed for. They are kept in the start page's data folder, so updating the suite keeps them.

## A Tesserae that runs elsewhere

If Tesserae already runs on another machine or in a container of its own, give its address under Settings › This app
(*A Tesserae that runs elsewhere*). The suite then installs and runs nothing. Type a token from Tesserae's Agent page
and its admin password under Settings › Keys.

## If you ran ioTesserae

Tesserae was first run by an app of its own, ioTesserae. The start page does it now. To keep the Tesserae that app
ran (its dashboards, its paired screens, its admin password), carry it over once, with the suite stopped:

```bash
cd /opt/iosuite
systemctl stop iosuite
.venv/bin/python tools/tesserae_into_start.py            # says what it would do
.venv/bin/python tools/tesserae_into_start.py --write
systemctl start iosuite
```

It moves Tesserae's folder into the start page's data folder, keeps its password and key with the start page's, takes
over the settings you had changed and removes ioTesserae's tile. A Tesserae the start page began on its own in the
meantime is set aside beside it, not deleted.

## Good to know

- **Tesserae and the widgets you add to it run as the suite's account on the machine.** A widget from its catalog is
  a program: add the ones you trust, or run Tesserae elsewhere and give its address. With the setting off, nothing of
  Tesserae is fetched or started.
- **Port 8765 is open to your network**: the panels ask there. Keep it to the home network.
- **It needs the internet at its first start**, and again for a newer Tesserae. The suite installs the version it
  was tested with. When Tesserae has a newer release Settings › Tesserae says so, and **Update to** that version puts it
  in place beside the one that runs, then starts Tesserae again on it. What Tesserae keeps is not touched, and a
  version that cannot be installed changes nothing. The suite's widgets and weather were run against the version
  the suite came with, so look at your screens after an update.
- **Back up** the folder `iostart/tesserae/data` in the suite's data folder: Tesserae keeps its dashboards and screens
  there, in files, not in the suite's databases.

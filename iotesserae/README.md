# ioTesserae

*An admin tool of ioSuite: it installs and runs [Tesserae](https://github.com/dmellok/tesserae), a server for e-ink
dashboards, and joins it to the suite ([ioStart](../iostart/), [ioCalendar](../iocalendar/)).*

Tesserae is somebody else's program (Dylan Mellok's, AGPL-3.0-or-later): a server that draws dashboards for e-ink
panels, with firmware of its own for many boards, a catalog of community widgets, touch, and panels that stay awake.
ioTesserae does not copy any of it. It fetches the release the suite was tested with, puts it in a Python
environment of its own, starts it beside the suite, watches it, and puts the suite's sign-in, calendars and screens in
front of it. FastAPI and a single-page vanilla JS app, built the same way as the other io apps, signed in with the
suite's shared accounts ([`iosuite_shared`](../iosuite_shared/)). It keeps no database.

Only suite admins can open it (the start page's gear menu, under Admin tools, and the app switcher).

## What it does

- **Installs Tesserae.** `iosuite install --add iotesserae` (or tick it in the installer, or in the Docker Compose
  builder). The installer adds the system libraries a headless browser needs. At its first start the app fetches
  Tesserae's source (the release tagged `v<version>` on GitHub), makes a Python environment for it under the app's
  data folder, installs its packages there and has Playwright download the Chromium it draws with. That takes a few
  minutes and about 1 GB of disk; the app's page says which step it is at. Nothing of it is installed as root, and
  Tesserae's packages never meet the suite's.
- **Runs it.** Tesserae is started with the app and stopped with it, on port 8765 (the setting *Tesserae's port*).
  One that ends is started again, a little later each time it ends soon after its start. What it writes goes to the
  suite's log, and the last lines are on the app's page. *Start it again* and *Put its program in place again* are
  there too.
- **Updates it.** The suite comes with the Tesserae version it was run against (`iotesserae/config.py`, `VERSION`)
  and installs that one at first. The app looks every few hours for Tesserae's newest release on GitHub, and when
  there is a newer one its page says so and offers *Update to <version>* to admins. The new version is put in place
  beside the one that runs, which goes on until the new one is whole; then Tesserae is started again on it and the
  old one is removed. One that cannot be put in place changes nothing, and the page says why. What Tesserae keeps
  (dashboards, screens, widgets, settings) is not touched. A newer suite that names a newer version than the machine
  has moves to it at its next start. Tesserae's own "update" button is not the way: it does not know where the
  suite put the program.
- **Keeps its sign-in.** Tesserae has one admin with a password of its own, and it refuses a sign-in sent from
  another site, so the suite cannot sign a browser in. The suite makes that password when it first starts Tesserae,
  keeps it with its keys and tokens (Settings › Keys) and shows it to suite admins on the app's page. *Make a new
  password* is offered when the suite cannot sign in (the password was changed in Tesserae and forgotten).
- **The suite's calendars as Calendar Feeds** (the *Calendars* page). The calendars ioCalendar shares with everyone
  are offered; *Add* makes each a feed in Tesserae, read with a read-only account the suite keeps for this, with the
  calendar's own colour. Tesserae's calendar widgets then show them: the built-in ones, and *Month Ahead* and others
  from its catalog. Nobody's private calendar is offered.
- **The suite's weather in its weather widgets.** Tesserae's own weather widgets (now, forecast, hourly, scenic)
  fetch Open-Meteo themselves, and the widgets built on them (*Month Ahead* from the catalog, for one) show what they
  got. For the Tesserae this machine runs, the suite writes its own address in the place of Open-Meteo's in those
  four widgets before it starts Tesserae, and answers there as Open-Meteo does, from the start page's weather
  (`iotesserae/weather.py`). So they show the start page's place and source, whatever place is set on the widget
  (one must still be set: the widgets ask for it). The start page has five days and the next twelve hours; a widget
  that asks for more gets those. The address carries a key the suite makes and keeps with its keys and tokens. The
  setting *The suite's weather in Tesserae* turns it off, and each file is as Tesserae shipped it again. A catalog
  widget that fetches a weather service itself keeps its own source. The files are changed again after every
  update of Tesserae; a widget whose file is no longer as this version of the suite knows it is left alone and
  named on the app's page.
- **A widget of the suite's own: ioSuite Month Ahead.** The app puts it into the Tesserae it runs at each start
  (`iotesserae/widgets.py`, the widget in `iotesserae/tesserae_widgets/iosuite_month/`), where it is picked like any
  other widget. It is the catalog's *Month Ahead* (github.com/dmellok/tesserae-widget-month-ahead, AGPL-3.0, with
  its looks and fonts) changed to draw from the suite: the events are ioCalendar's, as the suite's reader sees them
  (the calendars shared with the family), each with the round badge of whom it is for; the weather is the start
  page's. Its side panel lists the coming days until it is full, and shows the weather large without a frame. Its
  server part asks this app at `/api/widget/<key>/month` (`iotesserae/month.py`), with the same key as the weather.
  Options on the widget: look, colour, weeks, week start, the calendars by name, events per day, badges, bin days.
- **And ioSuite Photos.** A second widget put in the same way (`tesserae_widgets/iosuite_photos/`): one of ioPix's
  photos over its whole cell, a new one at each refresh. It asks this app at `/api/widget/<key>/photo`
  (`iotesserae/photos.py`), which picks as the start page does for a wall (of the cell's shape first, not one of the
  last twelve again) and sends the photo inside the answer, no larger than the cell. ioPix is read as the suite's
  reader. Options: rediscover, on this day, an album or a smart album of ioPix's; fill, fit or fit on a blurred
  copy; the year in a corner.
- **And ioSuite Weather.** A third widget put in the same way (`tesserae_widgets/iosuite_weather/`): the start
  page's weather in the panel's six solid inks, not dithered. It asks this app at `/api/widget/<key>/weather`
  (`iotesserae/outlook.py`): today's high and low, the next hours, the next days and the weather warnings, in the
  start page's units. Options: show all of it or one part (today, hours, days, today and days); a white or black
  ground; colour or black and white; the current temperature (off: a panel drawn seldom shows a high and low that
  stay right); sunrise, sunset, UV, wind and air; the place name. Its icons are drawn in the widget, and its blocks
  size themselves to the cell.
- **A name of its own.** Behind a reverse proxy (`https://dash.example.com`), the setting *Tesserae's own address*
  makes the page link there and tells Tesserae the name as its Public URL (iotesserae/public.py).
- **And seven smaller ones.** `iosuite_tasks`, `iosuite_agenda`, `iosuite_bills`, `iosuite_dates`,
  `iosuite_headlines`, `iosuite_onthisday` (Wikipedia's On this day as a plain list), `iosuite_hourly` and `iosuite_daily`: one thing each, to arrange on a dashboard. What they show
  is made in `iotesserae/cards.py` (GET `/api/widget/<key>/card/<name>`; the two weather ones ask `/weather`), read
  from ioTask, ioCalendar, ioMoney, ioContact and the start page as the suite's reader: what everyone shares. Their
  folders hold a manifest and a page script only; `tesserae_widgets/_kit/` has what they share (one `server.py`,
  which asks by the name of the folder it is put in, the page scripts' `kit.js` and the face), and
  `widgets.files()` puts it into each as it is installed. A widget is installed again when any of its files changes,
  the kit's included (`widgets.stamp`). Bills show no amounts unless the cell asks. Headlines are the start page's
  GET `/api/news/family`, which answers the suite's own apps only.
- **Tesserae's API behind the suite's sign-in.** Tesserae's management API (its widgets, dashboards, screens,
  rotations, schedules, previews: `/api/mcp/…` there) is passed on at `api/t/…` here, for a suite admin signed in or
  with an app password: `GET /tesserae/api/t/devices`, `POST /tesserae/api/t/pages/<id>/push`. Reading takes the
  admin role, changing takes the right to change. This is how another program of yours drives Tesserae without a
  token of Tesserae's own.

A screen is still added on Tesserae's own pages (Devices), where it shows the code to type on the panel, and a
screen's own settings (how often it wakes, its calibration) are set there.

## A Tesserae that runs elsewhere

Settings › This app › *A Tesserae that runs elsewhere*: its address (`http://tesserae.example.com:8765`). The suite
then installs and runs nothing; the app looks whether it answers, and the calendars, the pass-through API and the
start page use that one. It needs a token from Tesserae's Agent page and its admin password, both typed under
Settings › Keys. *Run Tesserae on this machine* turned off does the same without an address: nothing runs.

## What to know before turning it on

- **Tesserae and the widgets added to it run as the suite's account on this machine.** A widget from its catalog is
  a program: add the ones you trust. Tesserae is started with an environment of its own (no database names or
  passwords of the suite in it), but it can read what the suite's account can read. To keep them apart, run Tesserae
  on another machine or in a container of its own and give its address here.
- **Port 8765 is open to the network.** The panels ask there, without the suite in between, and Tesserae's own pages
  are there. Its admin pages take its password; give the port to the home network only.
- **About 1 GB of disk** for the program and its browser, and a few hundred MB of memory while it draws.
- **It needs the internet at the first start** (github.com, pypi.org, cdn.playwright.dev), and again when the suite
  names a newer version. A browser already on the machine can be named instead of the download (the setting
  *A Chromium of this machine*).

## Settings (Settings › This app)

| Setting | |
| --- | --- |
| Run Tesserae on this machine (`RUN`) | on by default; off: nothing is started here |
| A Tesserae that runs elsewhere (`ADDRESS`) | its address; empty: the suite installs and runs it |
| Tesserae's port (`TESSERAE_PORT`) | 8765 |
| A Chromium of this machine (`CHROMIUM`) | the path of a browser already on the machine; empty: Playwright's download |

Keys (Settings › Keys): Tesserae's admin password, made by the suite for the one it runs; a token of its Agent page,
for one that runs elsewhere.

## Where things are

```
<data folder>/iotesserae/program-<version>/src     Tesserae's source, as released
<data folder>/iotesserae/program-<version>/venv    its Python environment
<data folder>/iotesserae/browsers                  the Chromium it draws with
<data folder>/iotesserae/data                      what Tesserae keeps: back this folder up
```

```
config.py     the version the suite names, where things are
program.py    putting Tesserae in place: fetch, environment, packages, browser
runner.py     starting it, watching it, starting it again, stopping it
client.py     talking to it: its management API, its admin session
feeds.py      ioCalendar's shared calendars as its Calendar Feeds
api.py        the app's own API, and Tesserae's passed on at api/t/
keys.py       the admin password and the token, with the suite's keys
static/       the page
tests/        with a stand-in for Tesserae (tests/fake.py): none is fetched in the tests
```

## Licence

ioSuite is AGPL-3.0-or-later, as Tesserae is. ioTesserae ships none of Tesserae's code: it downloads it from its
author's repository at run time.

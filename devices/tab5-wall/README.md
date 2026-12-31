# The wall on an ESP32-P4 touch screen

Firmware that puts the start page's wall (`#/wall`) on its own screen, on USB power and always on. For two boards
(the same firmware, built for each):

- [M5Stack Tab5](https://docs.m5stack.com/en/core/Tab5): 5 inch, 1280 × 720.
- [Waveshare ESP32-P4-WIFI6-Touch-LCD-7B](https://www.waveshare.com/esp32-p4-wifi6-touch-lcd-7b.htm): 7 inch,
  1024 × 600. The wall is laid out the same, at four fifths of the Tab5's sizes.

- **The wall:** clock and date, the weather now with the coming hours and days and a rain note, today's events
  with their places ("6:00 PM Dinner @ Nan Xiang Dumpling"), a badge for each member of the family an event is for,
  and the week's (a tap on Week), birthdays,
  today's tasks, Home Assistant tiles, and ioPix photos behind it all (or a sky, or black: the start page's wall
  setting).
- **Views a swipe away:** swipe left or right on the wall for the house, the calendar, the weather, the headlines,
  today's tasks and the papers to renew, each over the photo, darkened. Money and health are never on a wall display, not even as
  views to turn on: whoever walks by reads a wall. Tasks and documents are the start page's TRMNL screens (`/api/trmnl/<screen>`), so a view is there when
  the person signed in may see its app. Settings on the device chooses which are swiped to; a view left alone for
  three minutes goes back to the wall.
- **The calendar:** the five weeks from this one, each day with what is on it and whose it is (an initial in the
  person's colour, the calendar's colour for an event of nobody's). The arrows beside its name turn to whole months,
  Today comes back. A tap on a day opens it, with its events in full; a tap on an event opens it, and Add an event
  adds one for that day (`/api/wall/days`, six weeks at a time).
- **The weather:** now, with what it feels like, and the day's facts (high, low, wind, humidity, UV, air, sunrise,
  sunset); the next twelve hours as a line with the chance of rain under it; the coming days with how far each
  one's temperature goes within the week's; the warnings in force (`/api/weather`).
- **The headlines:** the newest articles of the feeds the person signed in follows on the start page (its Feeds
  page, `/api/news`), the newest one large and the others down the side. A tap opens one to read, as far as its
  feed gives it, with a code to go on with it on a phone. Words only, no pictures; nothing is marked read from a
  wall. The view is there when the person follows a feed.
- **The house (Home):** the Home Assistant things chosen for this display, a tile each, under their rooms' names: a
  tap switches a light, a switch or a fan and runs a scene; a light's tile has its brightness and a fan's its speed,
  a thermostat's − and +, a blind's Open, Stop and Close. The corner of a tile opens the thing whole: a
  thermostat's modes, presets, fan and range, a light's white and color, a blind's position and tilt, a purifier's
  speed, modes and swing, a vacuum, and what else its device has in Home Assistant (a child lock, a filter). A media
  player is a tile that says how it is, and no more. **Choose**, beside the view's name, picks what the display
  shows: rooms whole, which are Home Assistant's own areas and go on following them, and single things from any
  room or from none, so a display between two rooms has things of both. The start page keeps the choice for the
  display (`/api/ha/display`), and switches only what an admin chose for a display; a lock or a blind only where the
  admin, signed in on the display, lit "A tap switches it".
- **Touch:** tap an event for its details, tick a task done, tap a Home Assistant tile to switch it, tap the
  background for the next photo and the bar, whose Favorite makes the photo a favorite in ioPix. Add a task or an event with the
  on-screen keyboard.
- **Timers and an alarm clock** on the board's speaker (four of each; alarms by weekday or once, snooze). The
  timers are the family's (the start page's kitchen timers, `/api/timers`): one started here counts down on every
  start page and wall, one started elsewhere is here within seconds with who started it, and Stop where it rings
  dismisses it everywhere. With no start page to take it, a timer is this display's alone.
- **“Hey Jarvis”** on the Waveshare 7B (not on a revision 3 chip, not yet on the Tab5): say “Jarvis”, wait for the
  beep, and ask Home Assistant; the answer shows on the screen and is said on the speaker (one has to be plugged
  into the board's speaker header). The wake word is heard on the device, by Espressif's WakeNet; only the question
  after it is sent, to the start page, which passes it to Home Assistant's assistant (the start page's Settings ›
  Home page › Ask Home Assistant). Off until switched on in the display's Settings, where Ask now does the same
  without the wake word and a line shows what the microphone hears. Timers and alarms are understood on the display
  from the words Home Assistant heard, since they are not Home Assistant's: "set a timer for ten minutes for the
  pasta", "cancel the timer", "set an alarm for 6:45 a.m. on weekdays", "wake me up at seven tomorrow", "what
  alarms are set", "cancel the seven o'clock alarm". What rings is stopped the same way: "Jarvis" is listened for
  between its beeps, the ring keeps quiet for the question, and "stop" ends it ("snooze": a timer gets a minute
  more, an alarm rings again later).
- **The time** comes from the network: the time server the router's DHCP names, the internet's, the router itself,
  and the start page's feed until one of them answers. So after a power cut the clock is right, and alarms ring,
  as soon as the Wi-Fi and the start page are back, with or without the internet. The board keeps no time while it has no power.
- **Night:** from 22:00 to 06:00 by default the screen is off. A touch lights it for 30 seconds, at the night's
  brightness, and shows the clock of a dark room: the hour and the minute as large as the screen, with every alarm
  that is on under them. A touch on that clock brings the wall. An alarm or a timer that rings lights the screen
  as by day. The hours, the brightness, and the wall at once instead of the clock are in Settings on the device.
- **A photo frame:** left alone for ten minutes (Settings: another time, or never) the wall with a photo on it
  shows the photo by itself, with a small clock, the weather and the year it was taken. A touch brings the wall
  back. Not while a timer runs or the house has something to say.
- **Its own photos:** the photos are those the start page's Customize says for wall displays, until the display
  picks its own in Settings › Photos: at random, of this day, the favorites, or up to twelve albums and smart
  albums of ioPix together (`/api/wall/photos`; the start page keeps the choice for the display).
- **On its battery** (Tab5): how full it is, beside the date, while the battery is in use (with a charge mark
  while USB power fills it). The Waveshare board has nothing that measures its battery.
- **Updates itself** at 3 AM from the release `wall-latest` (Settings turns that off). A firmware that does not
  run for a minute is rolled back.

## Install it

From Chrome or Edge on a computer: **[iosuite.iothing.net/wall/](https://iosuite.iothing.net/wall/)**.

1. Connect the Tab5 with a USB-C cable that carries data.
2. Hold the reset button about two seconds, until the green light inside blinks fast (download mode).
3. Press Install, pick the port, wait about a minute, then press reset once.
4. On the Tab5: pick the Wi-Fi, type the start page's address (`192.168.1.20`, or `https://start.example.com`
   when no sign-in page such as Cloudflare Access stands in front of it), then let it in. Scan the QR code with
   your phone, or open the start page at `#/pair` and type the code. Or sign in on the Tab5 with your name and
   password. The Tab5 gets an app password of yours ("Wall display (Tab5)", in Settings › Account), so it sees what
   you see. Remove that password and the Tab5 goes back to setting up. Another Wi-Fi or another person later: the
   last row of the display's Settings, Wi-Fi and sign-in.

**The Waveshare board** installs from the same page: connect one of its USB-C ports (the one for USB to UART is the
easier), press the Install that fits its chip, and press RESET when it is done. If it cannot connect, hold BOOT,
press RESET, let go of BOOT, and try again. The board comes with an ESP32-P4 of revision 1 or, on newer boards, of
revision 3, and each runs only its own build: with the wrong one the screen stays dark, and you install the other.
Its app password is called "Wall display (Waveshare 7B)".

Without a browser that writes to USB: `esptool.py --chip esp32p4 write_flash 0x0 iowall-full.bin` with the file
from the [release](https://github.com/avandeputte/iosuite/releases/tag/wall-latest) (`iowall-waveshare7b-full.bin` or
`iowall-waveshare7b-rev3-full.bin` for the Waveshare board).

## Build it

ESP-IDF 5.4 (`.github/workflows/tab5-wall.yml` builds it with 5.4.4; 5.4.2 lacks what the USB host component the board package pulls in needs):

```sh
cd devices/tab5-wall
idf.py set-target esp32p4
idf.py build flash monitor

# the Waveshare board, in a build folder of its own (WALL_CHIP=rev3 as well for a revision 3 chip)
WALL_BOARD=waveshare7b idf.py -B build-7b -D SDKCONFIG=sdkconfig.7b build flash monitor
```

The board is `WALL_BOARD` when the build folder is first made (`tab5` when it is not set). It picks the board's
package (`main/idf_component.yml`), its settings (`sdkconfig.<board>` on top of `sdkconfig.defaults`) and what
`main/board.h` says of it: the screen's size, which way it turns, the name of its file in the release.

Only what the screens use is built: `sdkconfig.defaults` leaves out LVGL's widgets that are never made (its theme
would keep each of them in the firmware), the drawing of picture formats no screen has, and the half of TLS that
answers calls. A widget or a format taken into use later is switched on there and in `tools/sim/stub/lv_conf.h`,
which says the same for the simulator.

The components come from Espressif's registry (`main/idf_component.yml`): the board's package (Espressif's for the
Tab5, Waveshare's 1.0 for the 7B: the last that draws through esp_lvgl_port), LVGL 9.3, and ESP-Hosted 1.4 with
esp_wifi_remote for the Wi-Fi on the board's ESP32-C6. A build made by hand is version `dev` and
never updates itself; `WALL_VERSION=1.2 idf.py build` gives it a version.

| File | What |
|---|---|
| `main/main.c` | starts everything |
| `main/board.h` | what differs between the boards |
| `main/settings.c` | what is kept across restarts (NVS) |
| `main/net.c` | Wi-Fi, the clock (time servers of the network and the internet) |
| `main/api.c` | HTTP to the start page with the device's app password |
| `main/feed.c` | `/api/wall/feed` every minute, the photos (`/api/wall/photo/<id>.jpg`, the P4's JPEG decoder), taps |
| `main/ui_views.c` | the views beside the wall (`/api/trmnl/<screen>`) and the swipe between them |
| `main/ui_month.c` | the calendar by the week and the month (`/api/wall/days`), drawn as one part |
| `main/ui_weather.c` | the weather in full (`/api/weather`): the hours and the days each drawn as one part |
| `main/ui_news.c` | the headlines (`/api/news/items`) and an article opened; the list drawn as one part |
| `main/ui_rest.c` | the wall at rest: the photo frame and the night's clock |
| `main/ui_home.c`, `ui_home_thing.c`, `ui_home_choose.c` | the house's view (`/api/ha/display`): its tiles, one thing whole, and what the display shows chosen |
| `main/ui_photos.c` | which photos the display shows, chosen on it (`/api/wall/photos`) |
| `main/home_icons.c` | the tiles' icons (Material Icons, Apache 2.0: `main/fonts/MaterialIcons-LICENSE.txt`), made by `tools/make_home_icons.py` |
| `main/ui.c`, `ui_wall.c`, `ui_setup.c`, `ui_panels.c` | the screens (LVGL), laid out for 1280 × 720; `P()` brings each size to the board's screen |
| `main/alarm.c` | timers (the family's, `/api/timers`), alarms, the sound, and what is asked of them by voice |
| `main/words.c` | timers and alarms in the words heard: how long, for when, on which days (`tools/words_test.c` checks it on a PC) |
| `main/voice.c` | “Jarvis”: the microphone, the wake word (its model packed into the app by `main/CMakeLists.txt`), the question sent and the answer played |
| `main/power.c` | the battery's level (the Tab5's INA226) |
| `main/wall_blend.h` | see-through drawing: the loops LVGL uses in place of its own |
| `main/send.c` | a turned screen's frames, turned and put on the panel by a task of their own |
| `main/bench.c` | the screen measured on the board, in a build made for that (`WALL_BENCH=1`) |
| `main/ota.c` | updates from the release `wall-latest` (each board its own file) |
| `main/icons.c` | the weather icons, made by `tools/make_icons.py` |
| `main/fonts/` | Inter (SIL Open Font License, `OFL.txt`) |
| `tools/sim/` | the screens on a PC: what each touch costs to draw, and pictures of every screen |

The server side is in the start page: `iostart/wall.py`.

## What keeps it quick

The screen is drawn in software, a whole area at a time, into memory that is slow for its size (on the 7B a screen
of pixels is filled in 8 ms and copied in 17); what a touch costs is how many pixels are drawn for it, and how. LVGL
draws, for every area that changed, the topmost thing that covers the area and all that is above it. What follows from
that, and is worth keeping when a screen is added or changed:

- **A panel is part of the screen it opens over** (`kit_panel`), not of LVGL's top layer: nothing on the top layer
  ever counts as covering, so a panel there would have the photo and the whole wall drawn again under it at every
  frame of a scroll. What scrolls in a panel is a plain rectangle in the card's colour: round corners cover nothing.
- **A panel's rows are drawn once and kept as a picture** (`kit_panel` in `ui.c`), as wide and as tall as all of
  them. A frame of a scroll is then a copy of the part in view and the drawing of the strip that comes into view, not
  every text, slider and button a few pixels further up. A row that changes (a switch, a text, the cursor) is drawn
  again where it is: LVGL says which area is no longer right. Only the rows in view are kept right, and a picture
  there is no memory for is done without (the log says so). `kit_panel_keep(false)` draws every row each time, to
  compare.
- **One layer behind the wall's text.** A photo's shades (darker where the text is, as dark as the photo is bright)
  are worked into its pixels once, when it is decoded (`wall_shade_photo`), on the photos' task. The sky and its two
  see-through shades are drawn only while no photo fills the screen.
- **Only what changed is made again.** The feed comes every minute and mostly says the same: the wall compares each
  part's share of it with what it drew (`ui_wall_feed_changed`) and leaves the rest alone, and a view does the same
  with its answer. A text or a colour set to what it already is still draws the thing again in LVGL, as does showing
  what is shown: `kit_set_text` and `kit_show` look first.
- **A text that changes every second has a width of its own** (a running timer): a label that grows by a pixel lays
  out and draws everything around it.
- **A key pressed draws that key**, not the keyboard (`kit_keyboard`).
- **Nothing slow on the screen's task:** settings are written to the flash by a task of their own, the network and
  the photos have theirs.
- **See-through drawing has loops of its own** (`main/wall_blend.h`, which LVGL's blending code includes: LVGL's
  hook for assembly). LVGL mixes two colours in a function it calls for every pixel: black at 3/4 over a photo, as
  under a view, takes about 130 ms a screen on the board that way. The loops here draw the same to the bit: a view's and a
  panel's darkening, a photo fading in, every letter and every round corner.
- **A turned screen's frames are turned beside the drawing of the next** (`main/send.c`). The P4's pixel processor
  turns what was drawn before the panel shows it: by a quarter on the Tab5, whose panel stands on its side, and by
  half on a 7B mounted the other way round. Measured on the 7B, that is 27 ms a screen, and the board package's LVGL
  port has the screen's task wait for it, then copies the result into the panel's frame. Here a task of its own turns
  each frame straight into the panel's frame while LVGL draws the next into its other buffer: a scroll comes as
  fast as the slower of the two, not as their sum. A quarter turn is the pixel processor's; half a turn is the same
  pixels in the opposite order, which a loop on the second core writes. The first frames of each turn are
  compared with what was drawn, and the port's way is gone back to if they differ. The 7B's driver chip, an EK79007,
  has a command to scan the other way round, but the glass on this board ignores it, so the half turn stays a loop.
- **Each object keeps which style properties it has set** (`CONFIG_LV_OBJ_STYLE_CACHE`): LVGL asks for dozens of
  them for every object it lays out and draws, and goes through the object's styles for each. Without the cache that is
  a fifth of a swipe to a view on the board.
- **Nothing is drawn under a panel's card that the card hides** (`on_cull` in `main/ui.c`). LVGL draws an area that
  changed from the topmost thing that covers all of it; the whole screen, as when a panel opens or the next photo
  comes behind it, is covered by nothing, so the photo, the wall and the panel's shade would be drawn under the card
  too. Such an area is cut into the part within the card and the strips around it before the frame is drawn.
- **A weather icon is made once at the size it is shown at** (`kit_icon`): the 7B shows the icons at four fifths of
  the size they are drawn at, both boards show the hours' at half, and LVGL resized each at every redraw of it.
- **A view shown again is not made again** while the start page has said nothing new for it: each view keeps its
  parts as they were laid out while another view or the wall shows, and they are only drawn. They are made anew when
  the view comes on after ten minutes, so that "5 min ago" is never an hour old.
- **A connection to the start page is kept between calls.** Over https a new connection is two seconds of the chip
  agreeing on keys with the server, and the screen is slower meanwhile; on a kept one a call takes 10 to 150 ms
  (measured on the 7B). A call goes out on the connection used last, so the timers' call of every ten seconds keeps
  it open at the server for the feed and the photo of every minute; two calls at once are on two connections. A
  connection the server has closed shows at the next call, which is then made once more on a new one.
- **A photo fading in is mixed with the one under it in one pass** (`wall_blend.h`, `fade_pass` in `ui_wall.c`):
  LVGL copies the lower photo to the screen and mixes the upper one with what it reads back, at every frame of the
  fade; the lower one is left out and read straight from its own pixels. The same picture to the bit.
- **Behind a view the photo is darkened once,** on the photos' task, and kept beside the photo itself; a view's
  cards over it are one colour, the one they would have over the photo's mean. A see-through black over the whole
  screen and see-through cards over that were a pixel of the photo read, mixed and written for every pixel of
  everything a view drew: 40 ms for a screen of it on the 7B, when one colour fills it in 9.
- **A touch is on the screen.** The touch driver counts a mirrored edge as one pixel past the last, LVGL writes a
  warning to the log for every reading of such a point and goes on reading it after the finger is gone: measured on
  the board, writing those lines is three quarters of what the screen's task does until the next touch elsewhere.
  `touch_read` in `main/ui.c` brings what the panel reports onto the screen first.

`tools/sim/run.sh` builds LVGL and the firmware's screens for a PC, goes through the wall, the panels and the views
with scripted touches, and prints for each step how many frames it took and how many screens' worth of pixels were
filled, copied and blended in them (`./run.sh 7b` for the Waveshare's size, `MAIN=… ./run.sh` for another copy of
`main/`, to compare). The pictures of what it passed are in `tools/sim/out/`. It counts work, not time: how long a
frame takes on the board is what the board's own measuring says (below). Its clock stands still at one day, so two runs draw the
same. `./run.sh 7b check` goes through the script and a few hundred touches more on every panel twice, with a panel's
rows kept as a picture and with every row drawn, and fails when a frame of the one is not, pixel for pixel, that of
the other: run it after a change to a panel or to `kit_panel`. It also draws every frame once more with LVGL's
own see-through drawing in place of `wall_blend.h`, and once with everything under a panel's card drawn, and fails
when any of them differs. `SIM_LOG=1` shows the firmware's
own log lines.

On the board, `main/bench.c` does the same touches with a finger that is not there and times every frame; its lines
are in the log (`bench: Settings scrolled: 150 frames of 61%, …`). It
opens Settings with and without the wall drawn under it, and
scrolls Settings three times over: as it is, with every row drawn each time, and with the screen turned around. Only a
build made to measure has any of this in it (version `bench.…`: Actions › Tab5 wall › Run workflow with the
measuring ticked, or `WALL_BENCH=1 idf.py build` in a new build folder), and runs it by itself half a minute after it
starts: a board on a cable is measured by restarting it and reading its log. The build a wall runs, a pull request's
too, never touches the screen by itself. A measuring build also says where the time went: a timer notes two thousand times a
second where the screen's task is, the places follow each scene's line as `bench: where:` lines, and
`tools/where.py serial.log iowall-….sym` names the functions (the `.sym` file is in the run's artifact, beside the
`.bin`). Each place says what the task was at: laying out, a panel's rows, drawing, sending or between frames (where
a panel or a view is put together), and each scene's line splits its frames' time the same way. The line ends with
what a frame was made of in pixels, counted as the simulator counts them (screens filled, copied and blended, and
in how many pieces): a scene that is slower on the board than its count on a PC is then either drawing more than
the PC did, or the same pixels slower. Each scrolling scene begins at the top of Settings, wherever the glides of
the one before it ended: they go further the longer a frame takes.

Between the scenes the board itself is probed (`The board with Settings open: …`): on the screen's task, a sum that
needs no memory, bytes read from all over the PSRAM, a megabyte of it filled and the open panel's rows drawn into
their picture, three times each, with the memory left inside. After each scene and each probe a `bench: beside it`
line names the tasks each processor ran meanwhile, from the same timer. When the same pixels are drawn several times
slower in one run than in another, these tell the reasons apart: a slower sum is the processor taken away, a
slower read the memory, and the tasks at work beside it are named. Twice the probe is made with something set going
on the other processor on purpose (memory copied, then a sum), and once the rows are drawn over and over while the
wall fetches its next photo. While it measures, the feed, the photos and the look for a newer version wait: what is
fetched beside a scene is the measuring's own to ask for.

A `Memory …` line says what malloc has left of each kind of memory inside (the P4's own RAM, the LP RAM, TCM, and
the pool kept for drivers, which "free inside" adds up as one), how long each kind takes to fill, and where a small
block comes from at that moment; each scene's line says where the masks it drew through were kept. It shows why
the LP RAM is kept out of the heap: ESP-IDF adds it to the heap, the P4's own RAM is used up once a panel is open, and
a byte of the LP RAM takes 130 ns to write where one inside takes 2. With half of LVGL's masks in it a frame of rows
takes 75 ms and not 31, and which run is slow depends on what is being fetched beside. `sdkconfig.defaults`
keeps it out of the heap (`CONFIG_ESP_SYSTEM_ALLOW_RTC_FAST_MEM_AS_HEAP=n`): malloc goes on to the PSRAM, which
costs nothing that could be measured.

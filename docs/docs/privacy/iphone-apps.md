# Privacy policy: the Apple apps

*Last updated 30 November 2026.*

This policy covers the ioSuite apps for iPhone and iPad: **ioPix**, **ioStart**, **ioNote**, **ioHealthSync**,
**ioRecipe** and **ioMoney**, and ioPix for Mac and Apple TV. Each one is an app for an ioSuite server: a self-hosted program that you, or
someone in your household, runs on your own computer or server. The apps' author does not run a server for them.

## In short

The apps send what you keep in them to one place only: the ioSuite server whose address you type when you sign in.
Nothing is sent to the apps' author or to anyone else. Nothing is sold, shared, or used for advertising. The author
collects no data at all.

## Signing in

You type your server's address for apps, your account name and your password (and, when your account has two-step
sign-in, the code from your code app). They are sent once to that server, which checks them and answers with an
app password made for this device. The app keeps only that app password, in the iPhone's Keychain, and sends it
with every request to your server. Your password and code are not kept. You can see and remove the app password on
the start page under *Settings › Account*; *Sign out* in the app removes it too.

## What each app handles

- **ioPix**: your photo library as your server shows it to you (photos, videos, people, places, albums), the edits you
  make, and the photos and videos you choose to send to the library, from the share sheet or the photo library (or,
  when you turn it on, from the new ones it lists for you to pick). It reads only the photos you pick or allow. When
  you search for a place to set a photo's location, the text is sent to Apple's Maps service, under
  [Apple's privacy policy](https://www.apple.com/legal/privacy/). On a Mac, the photos you choose to keep offline are
  kept as files in your Pictures folder.
- **ioStart**: your bookmarks, the start page's Today list (events, tasks, birthdays and bills from the other apps on
  your server), your news feeds and their articles. Pages you open from a bookmark or an article are loaded directly
  from that website, which sees your visit as it would in Safari. A copy of what the start page said last is kept on
  the device so the app and its widgets work offline.
- **ioNote**: your notes, folders, tags and the images and files in them. A full copy is kept on the device, so
  reading, searching and writing work offline; changes are sent to your server when it can be reached. Text in
  images is read on the device with Apple's Vision framework.
- **ioHealthSync**: the Apple Health data you allow it to read, all of it or only the types you pick. It reads that
  data and copies it to your own server; it never writes to Health. Health data is used only for that copy: it is
  not used for advertising or marketing, not shared with anyone other than your own server, and not stored
  anywhere in iCloud by the app.
- **ioRecipe**: the family's recipes, their photos, your favourites and ratings. A photo you take or pick (of a dish,
  or of a recipe to import) is sent to your server. A copy of what the server said last is kept on the device so the
  recipes can be read offline.
- **ioMoney**: the household's accounts, transactions, spending, bills and portfolio, as your server shows them to
  you, and receipts you add from the camera, the photo library or a file. Nothing of the money is kept on the device:
  every screen asks the server, and an opened receipt is a temporary file removed at the next start. Face ID or the
  passcode is asked by iOS; the app never sees your face or passcode.

## Where it goes

- **To your server only**, at the address you typed, over the connection that address uses (HTTPS when it starts
  with `https://`).
- **Nobody else.** No analytics, no telemetry, no crash reports, no advertising, no tracking and no third-party
  services, apart from Apple's Maps service for ioPix's place search, above. The apps' author receives nothing.

What happens to your data on the server is up to whoever runs that server; it stays in its database.

## Deleting your data

Signing out removes the app password and what the app keeps on the device; deleting the app removes everything it
kept on the device. Your data on the server is deleted from the server's web pages, or by its administrator, who can
also delete your whole account (*Settings › People*).

## Changes

If an app ever handles other data or sends it anywhere else, this page will say so first, with a new date at the
top.

## Contact

Questions about this policy: open an issue at
[github.com/avandeputte/iosuite/issues](https://github.com/avandeputte/iosuite/issues). The apps' source is at
[github.com/avandeputte/iosuite-apps](https://github.com/avandeputte/iosuite-apps).

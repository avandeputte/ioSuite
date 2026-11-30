# How ioPix works

ioPix is a web app of ioSuite: a server with a web app on top. It sits next to your digiKam library and does three
things.

## It reads your library as it is

ioPix reads digiKam's database for the photo list, albums, tags, people and face regions, ratings, captions, dates
and places, and reads the photo files themselves to make thumbnails and previews. There is no import step and no
second copy of your photos.

When digiKam changes something, ioPix notices within about 20 seconds and rebuilds its search index. A change you
make in ioPix (a rating, a tag, a title, a face) rewrites only the rows of the photos it touched, so it shows at once
however large the library is.

## It keeps its own data separately

Everything ioPix builds lives in its own **data folder**, never inside your photo or digiKam folders:

* thumbnails and previews,
* the search index,
* downloaded models,
* backups of anything it changed.

Its own records (favorites, its own albums, the edit log, the results of AI analysis, and its copy of the library)
live in a **database of its own** on the suite's MariaDB or MySQL server; accounts and settings are the suite's, in
the Shared ioSuite database. See [ioPix's own database](../connect/iopix-database.md) and
[Backups and the data folder](../admin/backups.md).

## It writes back only when you ask

When an editor changes a photo, ioPix writes the change the way digiKam would:

1. to the photo's **XMP sidecar**,
2. optionally into the **image file** itself,
3. and into **digiKam's database**, in one guarded transaction.

Every change is recorded in the [edit log](../edit/edit-log.md) with Undo. Details are in
[How editing works](../edit/how-editing-works.md).

## What runs where

```
 browser / phone / TV app
          │  HTTPS (through your reverse proxy, or the suite's own certificate)
          ▼
 ┌────────────────────┐      reads, and writes on request
 │  ioSuite with      │ ───────────────────────────────▶  digiKam's database (SQLite or MariaDB)
 │  ioPix, at /pix/   │ ───────────────────────────────▶  photo folders and sidecars
 │                    │
 │  data folder:      │ ───────────────────────────────▶  ioPix's database and the Shared ioSuite
 │  thumbnails, index,│                                     database (MariaDB or MySQL)
 │  models, backups   │
 └────────────────────┘
```

## Privacy

ioPix does not phone home. The only outside requests it makes are model downloads when you turn a feature on, the
suite's daily check for a new version, place search on OpenStreetMap, the height of a place you set, and Google's
services if you add a Google key. The AI analysis runs on your machine. See the [privacy policy](https://iopix.net/privacy/).

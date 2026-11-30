# FAQ and troubleshooting

## General

**Does ioPix replace digiKam?**
It works alongside it. ioPix covers browsing, searching and the everyday editing (ratings, captions, tags, faces, dates, places, files) from any device. Everything it writes is in digiKam's format, so you can keep using both.

**Do I need digiKam?**
No. With just a folder of photos, ioPix keeps the library itself and finds new photos on its own. See [Using ioPix without digiKam](../connect/no-digikam.md).

**Does it copy or move my photos?**
No. It reads them where they are. It only writes when someone with editor rights changes something, and then as digiKam would.

**Does it need the internet?**
No. Model downloads, the suite's daily update check, OpenStreetMap place search and map tiles, the height of a place you set, and Google's services (if you add a key) are the only outside requests. See the [privacy policy](https://iopix.net/privacy/).

**Can I try it without any risk?**
Yes: mount the library read-only (Docker), and turn `DB_WRITE` off (`iosuite set iopix DB_WRITE 0`) so nothing is written to digiKam's database.

## Setup

**ioPix starts but shows no photos.**
Check the album roots: digiKam recorded the folders with the paths on its own machine. Map each to where ioPix sees it under **Settings › Library › Album roots**.

**Thumbnails are missing for some photos.**
The files are not where ioPix looks, or not readable by its user (uid 1000 in Docker). Check the photo mount and its permissions.

**"Add to Home Screen" does not give a full-screen app.**
The browser only allows that over HTTPS. Put the suite behind a [reverse proxy](https://iosuite.iothing.net/docs/run/reverse-proxy/), or let it [ask for its own certificate](https://iosuite.iothing.net/docs/run/https/).

**In Docker, ioPix cannot write its data folder or the photos.**
The suite runs as uid 1000 in the container. A folder Docker made by itself belongs to root: give it to uid 1000 (`chown -R 1000:1000` on the host).

**Dates on MariaDB look a few hours off.**
Set `DIGIKAM_MYSQL_DATES` to `local` or `utc`; see [digiKam on MariaDB](../connect/mariadb.md).

**ioPix only shows a page saying its database does not answer.**
The suite's MariaDB or MySQL server is down or unreachable. Start it (or wait for it) and press **Retry**; API calls answer 503 meanwhile. See [ioPix's own database](../connect/iopix-database.md).

## Editing

**I changed a photo in ioPix but digiKam does not show it.**
If digiKam was open, the change waits in the sidecar and in iopix. Close digiKam, or use **Tools › Edits waiting for digiKam › Apply to digiKam database**.

**A face shows up twice for the same person.**
That usually comes from a rounding round trip in some digiKam versions. **Tools › Metadata quality** finds and removes these duplicates.

**How do I undo something?**
Every change is in the [edit log](../edit/edit-log.md), with Undo. The message after each change also has an Undo button.

## AI

**Content search finds nothing.**
The model may still be indexing; **Settings › AI** shows progress. Search switches on when the index is complete.

**The server is busy for hours after install.**
The first pass over a large library takes time. Jobs run one at a time on half the cores by default; lower it in **Settings › AI**.

**A job in Settings › AI says "paused".**
It was stopped twice in a row, almost always because it needed more memory than the server could give it; the line under its progress says which. The web app kept running. Pick a smaller model for that feature, give the server more memory or lower the cores per job, then click **Try again**. See [Memory](../ai/overview.md#memory).

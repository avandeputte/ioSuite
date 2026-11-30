# Settings

**Settings** is one page in tabs, in the order every app of the suite uses: **Account** and **Display** for every
signed-in account; **Editing**, **Library**, **AI** and **This app** for ioPix's admins; **People**, **Apps**,
**Servers** and **Keys** for suite admins. Each tab has its own address (`#/settings?tab=display`), and every setting
saves as soon as you change it. The checks, suggestions and clean-up pages are on [Tools](#tools).

## Account

Your display name, email and password (the same panel in every app of the suite), two-step sign-in, the person from
People your account is linked to, and your app passwords: one per app or device (an MCP client, a script), revoked one
at a time.

## Display

| Setting | Does |
| --- | --- |
| Name | what ioPix calls itself: the top of the page, the browser tab, the installed app. Left empty it shows the wordmark **ioPix** |
| Theme | light, dark, or follow the device (the default) |
| Units | Automatic (from your region), Kilometres or Miles, for distances and altitude |
| Thumbnail badges | faces, place and favorite badges on thumbnails |
| Info panel | which sections the viewer's info panel shows |
| Map provider | OpenStreetMap, or Google Maps with your key (see [Google Maps and Cloud Vision](../integrations/google.md)) |

Display choices are saved with your account when signed in, else in the browser.

## Editing

| Setting | Does |
| --- | --- |
| Write metadata into image files | also write changes into JPEG, PNG, TIFF and WebP files, not only sidecars |
| Sidecar file names | `photo.jpg.xmp` (digiKam's default) or `photo.xmp` |
| Metadata templates | creator, copyright and contact templates |

## Library

| Setting | Does |
| --- | --- |
| digiKam database | none, a SQLite folder or a MariaDB/MySQL server, with **Test connection** |
| Album roots | where each of digiKam's photo folders is found on this machine |
| ioPix database | whether ioPix's own database answers, with **Retry** when it does not (see [ioPix's own database](../connect/iopix-database.md)) |
| Sync with digiKam | on, off, and the merge choices when turning it back on |
| File scanner | pick up files added, changed or removed outside ioPix: on or off, how often, **Scan now** |
| Download a backup | **digiKam database**: a consistent copy of `digikam4.db` as it is right now, or a fresh dump for MariaDB; **ioPix data (zip)**: `iopix.sql`, a `mysqldump` of ioPix's own database, the content-search embeddings files, and a README with the restore steps |

## AI

The content-search model, background threads (how many cores a job may use) and the switches for each analysis job;
then one row per feature with its model or models (download, switch, remove, compare) and every background job with
progress, **Check for new photos now** and **Run again from scratch**. See [AI analysis](../ai/overview.md).

## This app

Where to get ioPix for iPhone and iPad, and ioPix's own settings that no other tab sets: the folder layout imports go
into, the thresholds of the background jobs, thumbnail and preview sizes, the caches. Each is listed in the
[configuration reference](../reference/configuration.md).

## People, Apps, Servers and Keys

For suite admins, the same in every app of the suite:

* **People**: people and their role in every app, family, roles, app passwords, and sign-in at the proxy (see
  [Users and sign-in](users.md)),
* **Apps**: the apps (default role, sign-in required, the MCP server switch) and every app's settings,
* **Servers**: updates, the certificate, the jobs and the log,
* **Keys**: the keys and tokens the whole suite uses, such as the Google key.

The ioSuite guide's [Configuration](https://iosuite.iothing.net/docs/reference/configuration/) has the suite's side.

## Tools

**Tools** (in the sidebar's Manage group, admins) gathers the checks, suggestions and clean-up, each summarised in a line with a link to its page.

| Tool | Does |
| --- | --- |
| Metadata consistency | compare database, sidecar and file, and fix what disagrees |
| Metadata quality | missing locations, face problems, and more |
| Duplicate files | sets of byte-identical files, from digiKam's fingerprints, and the space the extras take |
| Damaged files | read every file and find JPEGs that stop early, lack their end marker or hold damaged data, damaged PNGs, and pictures that cannot be decoded; a repair where there is one (the file copied first, undo in the edit log) |
| Date suggestions | a year for each photo marked Date unknown (see [AI results](../ai/results.md#date-suggestions)) |
| Place suggestions | a position for each photo without one, from the photos around it in time |
| Jersey numbers | the player a shirt number points to where the face is not named |
| Clothing matches | who is probably in a photo by what they wear, within one event |
| Wrongly rotated | photos that read as on their side or upside down; **Rotate** turns the file losslessly |
| Place tags | create `Places/Country/Region/Town` tags from GPS positions |
| Rescan the library | rebuild the search index |
| Edits waiting for digiKam | changes in sidecars not yet in digiKam's database, with **Apply to digiKam database** |
| Pick labels | how many photos carry digiKam's Rejected, Pending and Accepted labels (ioPix never sets them), and **Clear…** to take the chosen ones off |
| Tag cover photos | choose a picture for every tag automatically |

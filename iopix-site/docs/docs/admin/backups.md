# Backups and the data folder

ioPix's own records (favorites, albums, the edit log, AI results, its copy of the library) live in its [own database](../connect/iopix-database.md); accounts and settings are the suite's, in the Shared ioSuite database. Everything else it writes lives in its **data folder**: `iopix/` in the suite's data folder (`/opt/iosuite/data/iopix` with the installer, `iopix/` on the `/data` volume in a container). It must not be inside your photo or digiKam folders; ioPix refuses to start if it is.

## What is in it

| Path | Contents | Safe to delete? |
| --- | --- | --- |
| `index.db` | the search index, rebuilt in seconds | yes |
| `library-base.sqlite` | the snapshot Sync with digiKam compares against, rebuilt when needed | yes |
| `cache/` | thumbnails, previews and face crops | yes |
| `embeddings*.npz` | content-search vectors | yes, recomputed |
| `models/`, `geonames/` | downloaded models | yes, downloaded again |
| `secret` | signs session cookies; deleting it signs everyone out | yes |
| `sidecar-backups/` | each sidecar as it was before ioPix first changed it | your call |
| `file-backups/` | each image file as it was before ioPix first wrote into it | your call |
| `history/` | sidecar copies for the edit log's Restore | your call |
| `deleted-photos/` | photos deleted for good, with a record of what they were | your call |
| `db-backups/` | copies of digiKam's database before destructive changes (the last 10 of each kind are kept), and the downloads made under Settings › Library › Download a backup | your call |

Sidecar and file backups are never deleted automatically. Allow disk space for them.

## Backing ioPix up

Back up the database server and the data folder with the rest of your server ([ioBackup](https://iosuite.iothing.net/docs/apps/iobackup/), the suite's admin tool, backs up the databases), or use **Settings › Library › Download a backup › ioPix data (zip)**, which gives `iopix.sql`, a `mysqldump` of ioPix's database, plus the content-search embeddings files and the restore steps.

To restore: stop the suite, load the dump into an empty database (`mariadb iopix < iopix.sql`) on the suite's database server, copy the other files into ioPix's data folder, and start the suite again. The accounts and settings are in the Shared ioSuite database, backed up with that.

## Rolling back digiKam's database

ioPix copies digiKam's database before destructive changes (deleting photos, deleting a tag, merging). To roll back, quit digiKam and copy a backup over `digikam4.db`, or restore the dump on MariaDB.

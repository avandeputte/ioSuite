# ioPix's own database

ioPix keeps its own data (favorites, its own albums, saved searches, the edit log, AI results, and its copy of the
library) in a database of its own, separate from digiKam's: `iopix`, on the suite's MariaDB or MySQL server. Accounts
and every setting are the suite's, in the Shared ioSuite database beside it. Both are reached with the suite's one
login. digiKam's database is not affected: it may be the `digikam4.db` file or a server of its own.

The suite's database server may also hold digiKam's database, but ioPix never keeps its own data in digiKam's.

## Creating the database

The installer creates it when you give it a MariaDB administrator (the administrator's password is used once and not
kept). By hand, on your MariaDB or MySQL server:

```
CREATE DATABASE iopix CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
GRANT ALL ON iopix.* TO 'iosuite'@'app-host';
```

`iosuite` is the suite's login and `app-host` the machine the suite runs on (`localhost` when MariaDB is on the same
machine). The login needs full rights on that one database: ioPix creates its tables at the first start and adds what
later versions need by itself. The setting `DB_NAME` names another database. How the suite reaches its database
server is in the ioSuite guide's [Databases](https://iosuite.iothing.net/docs/reference/databases/).

## While the database does not answer

The web app shows only a page that says so, with a **Retry** button, and API calls answer 503 with
`needsDatabase: true`. ioPix waits for the database; it does not fall back to anything else.

## Backups

**Settings › Library › Download a backup › ioPix data (zip)** (admins) gives `iopix.sql`, a `mysqldump` of the ioPix
database, plus the content-search embeddings files and a `README.txt` with the restore steps. To restore, create an
empty database and load the dump into it:

```
mariadb iopix < iopix.sql
```

If you already back the database server up, that covers ioPix too. The accounts are in the Shared ioSuite database,
backed up with that. See [Backups and the data folder](../admin/backups.md).

## What stays in the data folder

Two cache files are SQLite files in the data folder and need no server: the search index (`index.db`) and the
merge-base snapshot (`library-base.sqlite`) used by [Sync with digiKam](sync.md). Both are rebuilt when needed and can
be deleted.

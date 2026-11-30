# digiKam on MariaDB or MySQL

digiKam can keep its database on a MariaDB or MySQL server, which suits a library shared by several computers. ioPix supports this fully, for reading and writing.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `DIGIKAM_DB_TYPE` | `none` | `mysql` for MariaDB or MySQL |
| `DIGIKAM_DB_HOST` | `127.0.0.1` | server address |
| `DIGIKAM_DB_PORT` | `3306` | server port |
| `DIGIKAM_DB_NAME` | `digikam` | database name |
| `DIGIKAM_DB_USER` | `digikam` | account |

The password is set under **Settings › Library › digiKam database**, which also sets the rest and tests the connection
before saving. It is kept with the suite's keys and tokens, written and never shown back.

The same server can also hold ioPix's own database and the Shared ioSuite database, each a database of its own. Do not
give ioPix digiKam's database for its own data.

!!! note "Server on the Docker host"
    From a container, `host.docker.internal` as the host reaches a MariaDB server on the same machine.

## Backups before writes

Before anything destructive (deleting photos, deleting a tag, merging changes back), ioPix takes a full dump of digiKam's database with `mysqldump` or `mariadb-dump`. The Docker image and the installers include it.

| Variable | Meaning |
| --- | --- |
| `DIGIKAM_DB_BACKUP=auto` | a dump before destructive operations (default); without a dump tool, those operations are refused |
| `DIGIKAM_DB_BACKUP=skip` | never; your server is backed up another way |
| `DIGIKAM_DB_DUMP` | a command that writes a full dump to standard output, used instead of `mysqldump`, for example through `docker exec` |

## Dates and times

digiKam's source writes UTC times on MySQL, but many real libraries hold local time there. ioPix measures which one yours uses when it starts, by comparing digiKam's recorded file times with the files themselves. If it cannot see the files, set `DIGIKAM_MYSQL_DATES` to `local` or `utc`.

## Account rights

For browsing, the account only needs to read. For editing it needs to insert, update and delete rows in digiKam's tables, the same rights digiKam itself has. Using digiKam's own account is simplest.

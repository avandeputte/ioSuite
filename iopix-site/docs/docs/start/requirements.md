# What you need

## A digiKam library, or just your photos

!!! note "No digiKam?"
    A folder of photos is enough: ioPix then keeps the library itself. See [Using ioPix without digiKam](../connect/no-digikam.md).

ioPix is built around digiKam's own database and does not need digiKam itself to be running. It has been checked
against **digiKam 9.1**.

* **Database:** SQLite (the `digikam4.db` file) or MariaDB/MySQL. Both are fully supported for reading and writing.
* **Photos:** the folders digiKam calls album roots. One or several roots work.
* **Sidecars:** if digiKam writes XMP sidecars (`photo.jpg.xmp` or `photo.xmp`), ioPix reads and writes them the same way.

ioPix can also keep running when digiKam's database is unreachable, from its own copy of the library. See
[Sync and working without digiKam](../connect/sync.md).

## A MariaDB or MySQL server

ioPix keeps its own data (favorites, albums, the edit log, AI results, its copy of the library) in a database of its
own, `iopix`, on the suite's MariaDB or MySQL server, beside the Shared ioSuite database that holds the accounts and
every setting. The installer creates both when you give it a MariaDB administrator, and can install MariaDB first.
See [ioPix's own database](../connect/iopix-database.md).

## A machine to run it on

|  | Minimum | Comfortable |
| --- | --- | --- |
| CPU | 2 cores | 4 cores or more (AI jobs use half by default) |
| Memory | 2 GB for browsing | 4 GB with content search and objects; 8 GB with photo descriptions |
| Disk for ioPix's data | a few GB for thumbnails | plus about 1.6 GB for the default AI models, and room for backups |
| System | Linux (amd64 or arm64), or Docker |  |

The AI features run on the CPU. A graphics card is not needed.

## A browser

Any current browser: Safari, Chrome, Edge or Firefox, on desktop or phone. To install ioPix as an app on a phone, it
must be served over HTTPS.

# Quick start

This page gets ioPix running against your photos with the fewest decisions. Every step links to a fuller page.

## 1. Check what you have

You need:

* A **digiKam library**: the folder with your photos and digiKam's database. The database is either a file called
  `digikam4.db` (SQLite, digiKam's default) or a MariaDB/MySQL server.
* Or, if you don't use digiKam, just the **folder with your photos**: see [Using ioPix without digiKam](../connect/no-digikam.md).
* A **computer that can see them**, which stays on: a home server, a NAS that runs Docker, a Proxmox host.
* A **MariaDB or MySQL server** for the suite's data: the installer can install one for you, the Docker stack brings
  one along, and any server you already run will do.

See [What you need](requirements.md) for the details.

## 2. Install

On a Debian or Ubuntu server, as root:

```sh
curl -fsSL https://raw.githubusercontent.com/avandeputte/iosuite/main/install.sh | bash -s -- --apps iopix
```

It asks for the database server, the first admin, the suite's address, the photo folder and, if you use digiKam,
the folder of digiKam's database. Docker and Proxmox VE are on [Installing](install.md).

## 3. Open it

Go to `http://<your-server>/pix/` in a browser. The first visit builds the thumbnails in the background; you can
browse straight away while it works.

The sidebar has three groups: **Explore, Photos, People and Places** at the top; **Library** (Favorites, Folders,
Albums, Tags, Map, Events & trips), which everyone sees; and, for admins only, **Manage** (Import, Trash, Detected
content, the Edit log and Tools). Settings sits at its foot; the suggestion and check pages (Metadata quality,
Duplicate files, Date and Place suggestions, Jersey numbers, Clothing matches, Wrongly rotated, Damaged files) open
from **Tools**, each summarised there in a line. On a phone the main pages are in the bottom bar and the rest under
**More**.

!!! tip "Use it from anywhere"
    The suite speaks plain HTTP. To use ioPix away from home, or to install it on a phone, put the suite behind HTTPS:
    see [Reverse proxy and HTTPS](https://iosuite.iothing.net/docs/run/reverse-proxy/).

## 4. Sign in and set up

1. Sign in with the admin account from the person icon.
2. Open **Settings › Display** to choose the theme, the name ioPix shows, and the map provider.
3. Open **Settings › AI** to download the features you want, such as content search or places.
4. Create accounts for the family under **Settings › People**, and link each to their person in photos there too.

## 5. Turn on editing when you are ready

ioPix writes nothing to your library until someone with editor rights makes a change. Read
[How editing works](../edit/how-editing-works.md) before you start, so you know where each change goes and how to
undo it.

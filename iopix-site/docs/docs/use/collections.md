# Folders, albums and tags

ioPix shows three kinds of collections. They are easy to mix up, so here is the difference.

|  | What it is | Where it lives |
| --- | --- | --- |
| **Folders** | digiKam's albums: the real folders on disk | your photo folders |
| **Albums** | groupings you make in ioPix, and smart albums from saved searches | ioPix's own database only |
| **Tags** | digiKam's keyword tags, as a tree | digiKam's database and the sidecars |

## Folders

![Folders](../img/folders.jpg)

The folder tree as it is on disk. Each folder can have a caption, a date, a category and a cover photo, stored in digiKam's own album record so digiKam shows the same. Editors can create, rename and move folders, and import photos into them.

Folders that sync tools and NAS systems keep beside your photos are left out, with everything in them: GoodSync's `_gsdata_` (its backup copies of changed and deleted files are in `_gsdata_/_saved_`), a Synology's `@eaDir`, recycle bins such as `#recycle` and `$RECYCLE.BIN`, snapshot folders, and folders whose name starts with a dot. ioPix does not show, search, analyse or scan them, and leaves them as they are on disk and in digiKam.

## Albums

Your own groupings, which never move or copy a file.

* **Shared albums** are seen by everyone who can browse. Editors and admins create and fill them.
* **Private albums** are seen only by the account that made it. Any signed-in account can make one.
* An editor or admin can share a private album, or make a shared one private.
* **Smart albums** are saved searches that update themselves.

## Tags

The full tag tree, with a picture for each tag. Click a tag to see its photos. Editors can manage tags with the [Tag manager](../edit/tag-manager.md).

## Favorites

Press `L` in the viewer, or the heart on a selection. Favorites are kept in ioPix, never in digiKam.

Every account has its own favorites: what you mark is yours, and nobody else sees it or changes it. They follow you to another browser and to the apps. Someone who is not signed in has no favorites while accounts exist. With no accounts at all there is one list for everyone.

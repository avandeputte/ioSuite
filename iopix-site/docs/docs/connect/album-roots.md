# Album roots and folders

digiKam records the full path of each album root, for example `/Users/you/Pictures/Photos` on the Mac where it runs. When ioPix runs somewhere else (a NAS, a container), the same folder is usually at a different path, such as `/library/photos`.

## One root

With a single album root, set the photo folder (the installer asks for it; in Docker it is `/library/photos`, and the stack file sets `PHOTOS_ROOT` to it) and ioPix maps digiKam's root to it.

## Several roots

**Settings › Library › Album roots** lists every root digiKam recorded, with a field for where it is mounted here. A saved mapping overrides `PHOTOS_ROOT`. ioPix rebuilds its index after a change.

## Folders and digiKam's albums

What digiKam calls an album is a folder on disk, and ioPix shows them under **Folders**. The albums you create in ioPix are something else: groupings that live only in ioPix and never touch the disk. See [Folders, albums and tags](../use/collections.md).

## The data folder must be separate

ioPix refuses to start if its data folder is inside a photo folder or digiKam's database folder, so its thumbnails and backups can never end up in your library.

---
description: ioPix, the photo app of the ioThing suite.
---

# ioPix <small>photos</small>

A web app for a photo library, for browsing, searching and managing photos from any browser. Point it at a folder of
photos and it keeps the library itself.

[The ioPix page on the website, with more screenshots →](https://iosuite.iothing.net/ioPix/)
{ .md-button }

[![Download ioPix on the App Store](../img/app-store-badge.svg){ width="120" height="40" }](https://apple.co/3XBqfTQ)

![ioPix Explore: library totals, photos from this day in past years and a shuffle of older ones](../img/iopix-explore.jpg)

**The full ioPix reference is its [README](https://github.com/avandeputte/iosuite/tree/main/iopix)**; this page is the short version.

## What it does

- **Browse** by date, folder, album, person, place and tag; a viewer with an info panel (rating, caption, faces,
  tags, location); a map of every geotagged photo; places worked out offline from GPS positions.
- **Add** photos from the browser, the iPhone's share sheet or a Mac's menu bar, or drop them into the folder with
  any sync tool: ioPix finds what was added, changed or removed there by itself.
- **Search** by what is in the photos (content search), by text in them, by objects and faces, with models that run on
  your own server. Each feature is optional and downloads its model when you turn it on.
- **Edit** ratings, titles, captions, tags, dates, locations and faces: each change is kept in the library and written
  to an XMP sidecar, or into the file, where other programs read it, with an edit log and undo for every change.
  Deleted photos go to a trash, to restore from or to empty.
- **People**: faces in new photos are found as they arrive, and where a face clearly matches someone already named,
  the name is suggested for you to confirm; with ioContact, a person can be a contact's photo.
- **A library of one's own**: beside the family's library, which editors and admins look after, every account has
  its own, which only that person sees and changes. A Family / Mine switch chooses the one on screen; photos of
  one's own are given to the family, or offered for an editor to accept.

![The ioPix viewer with its info panel](../img/iopix-viewer.jpg)

![A library of one's own in ioPix: the Family / Mine switch on Mine](../img/iopix-mine.jpg)

## On its own

ioPix is a complete photo app. It needs the photos (a folder it can write to, for the sidecars, imports and the trash; read-only is enough to browse), a MariaDB or MySQL
database for what it builds, and the Shared ioSuite database for its accounts.

## With the other apps

- **ioContact** can link a contact to a person named in ioPix; the face becomes the contact's photo.
- **ioStart** shows photos taken on this day in earlier years on the ioPix tile, and a strip of photos under the
  tiles.
- The start page's search box finds the people, albums, folders and places of your photos, and searches ioPix too.

## Install

ioPix is one of the suite's apps: tick it in the [installer](../start/linux-mac.md), the [Docker Compose builder](../start/docker.md) or the [Proxmox script](../start/proxmox.md), or add it later to a server that runs the suite:

```sh
iosuite install --add iopix
```

| | |
| --- | --- |
| Address | `/pix/` at the suite's address (`https://home.example.com/pix/`), and a name of its own if you give it one |
| Devices | the iPhone, iPad, Mac and Apple TV apps, at the [address for devices](../reference/configuration.md#the-three-ports): of `/pix/api/…` it serves the calls they make to browse, edit and upload, and the pictures and videos themselves (`/pix/thumb/…`, `/pix/preview/…`, `/pix/face/…`, `/pix/video/…`). An admin's settings and maintenance, and scripts with an app password, use the pages' address |
| MCP | `/pix/mcp` at the address for MCP ([AI assistants](../run/assistants.md)) |
| Source | [iosuite/iopix](https://github.com/avandeputte/iosuite/tree/main/iopix) |

The installer asks for the photos folder; the Proxmox script bind-mounts it into the container. ioPix can run in a [copy of its own](../start/several-apps.md), so that a scan of a large library never slows the other apps. See the [ioPix README](https://github.com/avandeputte/iosuite/tree/main/iopix) for the AI models and the library's folders.

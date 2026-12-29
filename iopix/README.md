# ioPix

*The family's photo library, in the browser.*

<a href="https://apple.co/3XBqfTQ"><img src="static/icons/app-store-badge.svg" alt="Download ioPix on the App Store" height="40"></a>

A photo library you run yourself, for browsing, searching and managing photos from any browser: FastAPI + a single-page vanilla JS app. It keeps the library (photos, folders, tags, people and faces) in a database of its own, reads the photos from the folder you name, and writes every edit into an XMP sidecar beside the photo as well, so what you add stays with your files. Everything it builds is kept in its own `data/` folder.

## What it does

![Explore: library totals, photos from this day in past years and a shuffle of older ones](docs/screenshots/explore.jpg)

| | |
| --- | --- |
| ![The photo viewer with its info panel: rating, title, caption, named faces, tags and details](docs/screenshots/viewer.jpg) | ![People: everyone named in the library](docs/screenshots/people.jpg) |
| **Viewer** with the info panel: rating, caption, faces, tags, location | **People** named on the faces in the photos |
| ![Search: the photos whose tags, titles, captions, folders or places say temple](docs/screenshots/search.jpg) | ![Map: every geotagged photo in clusters](docs/screenshots/map.jpg) |
| **Search** across tags, captions, people, places and folders | **Map** of every geotagged photo |
| ![Places: countries, then regions and towns, worked out offline from each photo's GPS position](docs/screenshots/places.jpg) | ![Folders: the photo folders as they are on disk](docs/screenshots/folders.jpg) |
| **Places** worked out offline from GPS positions | **Folders** as they are on disk |
| ![The edit log: every change with its before and after values, undo and the backups](docs/screenshots/edit-log.jpg) | ![Photos: the whole library as one timeline, grouped by day, with the year scrubber](docs/screenshots/photos.jpg) |
| **Edit log** with undo for every change | **Photos**: the whole library as a timeline |
| ![Mine: the Family / Mine switch on Mine, showing one person's own library](docs/screenshots/mine.jpg) | ![Offers: photos people offer the family from their own libraries, each with Accept and Decline](docs/screenshots/offers.jpg) |
| **Mine**: a library of one's own, beside the family's | **Offers**: photos offered to the family, to accept or decline |

<p>
<img src="docs/screenshots/phone-explore.jpg" width="24%" alt="Explore on a phone">
<img src="docs/screenshots/phone-viewer.jpg" width="24%" alt="The viewer on a phone">
<img src="docs/screenshots/phone-explore-dark.jpg" width="24%" alt="Explore on a phone, dark theme">
</p>

The screenshots show the suite's demo library (the Calloways, a made-up family); its photos are credited in
[docs/screenshots/CREDITS.md](docs/screenshots/CREDITS.md).

## Run

ioPix is one of the apps of [ioSuite](../README.md), one program that runs the apps it is told to. Install the suite
with ioPix in it, alone or with the others, on any Linux machine:

```sh
curl -fsSL https://raw.githubusercontent.com/avandeputte/iosuite/main/install.sh | bash -s -- --apps iopix
```

It asks for the MariaDB server, the first admin and the suite's address, and for ioPix the folder with the photos;
then it starts the service. Leave `--apps` out for the
list of every app, to tick. On a server that already runs the suite:

```sh
iosuite install --add iopix          # --remove iopix stops running it; what it stored stays
iosuite install --extras iopix-ai    # the packages of the AI features: content search, text in photos, objects and faces
```

In Docker, the stack file ([docker-compose.yml](../docker-compose.yml)) mounts the photos folder at `/library/photos`,
and the image tagged `ai` has the AI packages (amd64 only). On Proxmox VE the container's script asks for the photos
folder and binds it into the container. The guide has each way in full:
[any Linux or Mac](../docs/docs/start/linux-mac.md), [Docker](../docs/docs/start/docker.md), [Proxmox VE](../docs/docs/start/proxmox.md)
and [one app or all of them](../docs/docs/start/one-or-all.md).

ioPix can run in a copy of the program of its own (a second service on the same machine, a container of its own,
another server), so that a scan of a large library never slows the other apps; it stays one suite, reached at the same
addresses: [Several copies and several servers](../docs/docs/start/several-apps.md).

| | |
| --- | --- |
| Address | `/pix/` at the suite's address (`https://home.example.com/pix/`), and a name of its own if you give it one |
| Devices | the iPhone, iPad, Mac and Apple TV apps, at the [address for devices](../docs/docs/reference/configuration.md#the-three-ports): of `/pix/api/…` it serves the calls they make to browse, edit and upload, and the pictures and videos themselves (`/pix/thumb/…`, `/pix/preview/…`, `/pix/face/…`, `/pix/video/…`, the originals at `/pix/orig/…`). An admin's settings and maintenance, and scripts with an app password, use the pages' address |
| MCP | `/pix/mcp` at the address for MCP ([AI assistants](../docs/docs/run/assistants.md)) |
| Database | `iopix`, beside the Shared ioSuite database (the accounts and every setting), both under the suite's one login; the tables are made on the first start and brought up to date by later versions by themselves |
| On the server | exiftool (metadata editing), ffmpeg (video thumbnails), `jpegtran` from libjpeg-turbo (lossless rotate and crop), libheif and the MariaDB client (the backup download); the installer, the Proxmox script and the container image have them |

With nothing set, ioPix starts on an empty library, the photos in a folder beside its data. The setting
`PHOTOS_ROOT` (below) names the folder a new library starts in; the installer stores what you answer. From then on
the library keeps the list of its folders itself: Settings › Library › Library folders adds a folder, names one,
points one at where it now is, and takes one with no photos off the list. At each start, and every few
minutes after, the file scanner adds the photos and videos it finds there, with what the files and their sidecars
already carry: dates, camera, GPS position, titles, captions, keywords, ratings and face regions written by other programs.

- **Models** are not part of the program. Turn a feature on under Settings › AI and its model is downloaded into
  ioPix's data folder (`iopix/models` in the machine's `DATA_DIR`; on the `/data` volume in a container, so a new image
  does not fetch them again), or name them in the setting `AUTO_MODELS` (`siglip2,yolox,geonames`, about 1.6 GB) and
  they are fetched one after another at the next start, the library browsable meanwhile. From a shell:
  `.venv/bin/python -m iopix.ai.models download <key>` (the keys are those of Settings › AI: `clip`, `siglip2`,
  `jinaclip`, `blip`, `blip_large`, `florence2`, `yolox`, `yolox_m`, `yolox_l`, `yolox_x`, `yunet`, `scrfd`,
  `retinaface`, `sface`, `arcface`, `aesthetic`, `eyes`, `mivolo`, `parakeet`, `whisper_base`, `geonames`, `ocr`).
- **Editing** needs the photos folder writable by the account the suite runs as (uid 1000 in a container): sidecars
  are written next to the photos, and in-file writing rewrites the photos themselves.

Accounts are the suite's: `iosuite admin NAME --app iopix` makes someone an admin of ioPix only (`iosuite admin NAME`: of
the whole suite), `iosuite password NAME` sets a password; see [Accounts and roles](../docs/docs/run/accounts.md).

## Configuration

ioPix has no file of settings. The machine's one file (`config.env` in the program folder) says how to reach the Shared
ioSuite database and which apps run here; everything else is kept in that database. Its admins change its own settings under
**Settings › This app**, suite admins every app's under
**Settings › Apps › All settings**, which has a section for the whole suite and one for ioPix, or from a shell;
a change takes hold at once, except for the few the screen marks, which apply when the app starts again:

```sh
iosuite settings iopix        # what may be set, with the value stored now
iosuite set iopix PUBLIC_URL https://photos.example.com    # no value: back to the default
```

| Setting | Meaning |
| --- | --- |
| `PUBLIC_URL`, `SYNC_URL`, `MCP_URL` | an address of its own for the pages, for devices and for MCP clients (`https://photos.example.com`), beside its folder at the suite's address |
| `DATA_DIR` | where the app writes on its own (`iopix/` in the machine's `DATA_DIR`) |
| `DB_NAME` | the name of its database (`iopix`) |
| `PHOTOS_ROOT` | photos folder of a new library. Where the library starts, at the first start only; afterwards its folders are listed under Settings › Library › Library folders. Empty: a folder named photos in the data folder |
| `PERSONAL_ROOT` | folder for people's own libraries: each gets a folder in here, named after the account, the first time its owner opens it. Empty: a folder named personal in the data folder |
| `APP_NAME` | what it calls itself on its pages. Empty: ioPix |
| `WRITE_FILES` | write metadata into the picture files as well, not only into the sidecars (`1` or `0`; off by default) |
| `SCAN_INTERVAL` | minutes between folder passes (`15`) |
| `AUTO_FACES` | faces in new photos are found, and likely names suggested, without anyone asking (`1` or `0`; on by default) |
| `SEARCH_MODEL` | the model behind search (`clip`, `siglip2`, `jinaclip`): Settings › AI picks one of those installed |
| `FACE_DETECTOR`, `OBJECT_MODEL`, `CAPTION_MODEL`, `FACE_VECTORS`, `SPEECH_MODEL` | which model each feature runs on. Empty: the first one installed |
| `NEAR_DUPS_LEVEL` | how alike near duplicates must be (`strict`, `normal`, `loose`) |
| `IMPORT_LAYOUT` | the folder layout imports go into. Empty: the first one ioPix offers |
| `MAP_PROVIDER` | who draws the map (`osm` or `google`; Google needs a key) |
| `EDIT_TEMPLATES` | the owner name and contact the Edit panel offers: Settings › Editing writes it |
| `EDITING` | allow metadata edits (`1` or `0`; on by default) |
| `PREWARM` | build all grid thumbnails in the background (`1` or `0`; on by default) |
| `SEMANTIC` | search by content (`1` or `0`; on by default) |
| `ANALYSIS` | analyse photos in the background (`1` or `0`; on by default) |
| `CAPTIONS` | describe every photo in a sentence (`1` or `0`; on by default) |
| `AUTO_MODELS` | models to download when missing. For example siglip2,yolox,geonames |
| `BG_THREADS` | cores a background job may use. Empty: half the machine |
| `PREWARM_WORKERS` | threads for thumbnails. Empty: the cores above |
| `ANALYSIS_WORKERS` | threads for analysis. Empty: the cores above |
| `JOBS_PROCESS` | run AI jobs in a process of their own (`1` or `0`; on by default) |
| `JOBS_MEMORY_MB` | most memory the job process may hold (MB). Empty: 60% of the machine's. 0: no limit |
| `MEMORY_RESERVE_MB` | free memory the server keeps (MB). Empty: 8% of the machine's |
| `THUMB_HEIGHT` | thumbnail height (`360`) |
| `THUMB_MAX_WIDTH` | thumbnail width at most (`1080`) |
| `THUMB_QUALITY` | thumbnail quality (`76`) |
| `PREVIEW_SIZE` | preview size (longest edge) (`2560`) |
| `PREVIEW_QUALITY` | preview quality (`86`) |
| `PREVIEW_CACHE_MAX_MB` | preview cache at most (MB) (`8000`) |
| `VARIANT_CACHE_MAX_MB` | cut-down thumbnails cache at most (MB) (`2000`) |
| `INDEX_PATCH` | update the search index in place after small changes (`1` or `0`; on by default) |
| `SCANNER_LOOP` | file scanner runs by itself (`1` or `0`; on by default) |
| `EXIFTOOL` | exiftool to use. Empty: the one on the PATH |

The suite's own settings (its address, the domain the sign-in is shared on, the time zone, how long deletions are kept), the
machine's file and the three ports are in the guide's [Configuration](../docs/docs/reference/configuration.md).

### Google API keys

The Google Maps key (Settings › Map provider) reaches every browser in the tile and Street View URLs, so restrict it by HTTP referrer to the viewer's address. The APIs called from the server (Geocoding, Places, Elevation, Cloud Vision) can use a second key restricted by API and IP address: enter it as the server key in the same setting; without one, the first key is used for both.

## Updates

The suite is one program with one version, so every app is updated together: **Settings › Servers › Updates**
(suite admins, in any app) shows the installed version and the newest one, with one **Update** button; from a shell it is
`update.sh` in the program folder, and in Docker the image is pulled. See [Updates](../docs/docs/run/updates.md).

The suite runs one version, so **Settings › Servers › Updates** shows it with a line and a **Restart** button for each server the suite runs on. The log is one for the whole copy of the program,
each line marked with its app: suite admins read it under **Settings › Servers › Logs**.

## Reverse proxy and HTTPS

ioPix is reached through the suite's three ports: the pages (80), devices (8443) and MCP (8444). A reverse proxy gives each
a name and HTTPS, for the whole suite at once, and can make people sign in first (Cloudflare Access, Authelia, oauth2-proxy):
[Reverse proxy and HTTPS](../docs/docs/run/reverse-proxy.md) and [Cloudflare Tunnel and Access](../docs/docs/run/cloudflare.md) in the
guide have the set-up, with Caddy and nginx examples, sign-in at the proxy and the optional check of app passwords at
Cloudflare's edge ([cloudflare/edge-auth](../cloudflare/edge-auth/README.md)).

HTTPS also makes the browser treat ioPix as a secure context, which "Add to Home Screen" / "Install app" and the service worker need from any machine other than localhost. The iPhone, iPad, Mac and Apple TV apps use the address for devices, which stays outside a sign-in at the proxy: they sign in there with the account's name and password, and it serves the calls they make and the pictures, nothing else. Scripts with an app password use the pages' address.

## Users and permissions

Accounts are the **suite's shared accounts** in the **Shared ioSuite database** (the suite's shared library, [iosuite_shared/](../iosuite_shared/); a MariaDB database shared with ioNote, ioContact and the other apps, holding accounts, sessions, roles, the suite-wide settings and the list of apps): one name, password and session for every app, so someone signed in at `photo.example.com` is signed in at `notes.example.com` too when the apps share a domain (`COOKIE_DOMAIN`). What is ioPix's own is kept per app: the role an account holds here, its display settings and the person it is linked to. A *suite admin* is admin in every app; an app admin manages this app's settings and the accounts' roles here. The machine's file (`config.env` in the program folder) says how to reach that database; its tables are created at start.

Until the first account exists, ioPix is open to anyone on the home network who can reach it. The installer asks for the admin account; Settings offers **Create the admin account** later (or `ADMIN_USER` and `ADMIN_PASSWORD` in a container's environment, or `iosuite admin NAME` from a shell). Once an account exists, everyone signs in (**Sign-in required**, below, is on by default):

| Who | Can |
| --- | --- |
| Not signed in | with Sign-in required turned off: browse and search the family's library, read-only; display settings stay in the browser |
| **viewer** | the same, plus their display settings kept on the server; only looks at the family's library, and has a library of their own (below) |
| **member** (the default) | plus their own favorites and private albums kept on the server (they follow the user to another device) |
| **without a password** | signs in with one click from the account picker (like a media-server profile). An account with no password can never be more than a member |
| **editor** | plus every write to the family's library: edits, tags, faces, folders, uploads, GPS tracks, metadata sync |
| **admin** | plus settings, maintenance, models and backups (people, roles and updates are the suite admins', under Settings › People and Servers) |

**Albums are shared or private.** A shared album is seen by everyone who can browse, and only editors and admins create, rename, fill, share or delete it. A private album is seen and changed only by the account that made it, (admins do not see other people's private albums); any member, editor or admin can make one. An editor or admin can share their private album, or make a shared album private, which makes it theirs. With no accounts yet, every album is shared. An album belongs to the library it was made in: albums made in Mine hold that library's photos and are always their owner's.

**Settings › People, Apps, Servers and Keys** (suite admins) are the suite's admin panel, the same as on the start page and in every io app (iosuite_shared's `/api/suite-admin/ui.js`): people and their role in every app, app passwords and sign-in at the proxy; the apps (default role, sign-in required) and all their settings; updates, the certificate, the jobs and the log; the keys and tokens.

**Sign-in required** (Settings › Apps › The apps, on by default): visitors get the sign-in screen and nothing else; no thumbnail, preview or API answer is served without an account. Turned off, anyone who can reach ioPix browses the family's library, read-only. An MCP client always signs in with an app password (Settings › Account › App passwords), whether or not sign-in is required: `Authorization: Bearer <app password>` (in Claude Desktop's `mcp-remote` config: `"args": ["mcp-remote", "https://…/mcp", "--header", "Authorization: Bearer <app password>"]`).

**ioPix's own database**: ioPix keeps everything it knows (the library itself, settings, favorites, its albums, the edit log, AI results) in a database of its own (`iopix`; the setting `DB_NAME` names another) on the suite's MariaDB server, under the suite's one login. The installer creates it when given a MariaDB administrator; by hand: `CREATE DATABASE iopix CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; GRANT ALL ON iopix.* TO 'iosuite'@'app-host';`. While that database does not answer, the web app shows only a page that says so, with Retry, and API calls answer 503 with `needsDatabase: true`.

Each account can be linked to a person from People by a suite admin (Settings › People › People › Person in photos, in any io app: the panel reads ioPix's People through the suite's app link; an admin can also link their own account from the account dialog; the link is kept in the Shared ioSuite database). Only admins link accounts, because a linked person's face is shown on the sign-in screen. That person's face badge becomes the account's avatar in the account picker and the menu. Each account can also carry an optional email address (Settings › People › People). A reverse proxy that authenticates users (Authelia, Authentik, Cloudflare Access…) is mapped onto these accounts by the email it passes (see Sign-in at the proxy).

Sign in from the person icon at the top right: the dialog shows a tile per account; a passwordless account signs in with one click, the others ask for their password. A suite admin can take an account off that list (Settings › People › People › On the sign-in list, for instance the admin account itself): it then signs in through the “Other” tile, by name and password. Sessions are random tokens in an HttpOnly cookie (`iothing_session`, shared by the apps on the domain) valid for 30 days and renewed in use; Sign out ends this browser's session, and a suite admin can end all of an account's sessions under Settings › People › People. Each session records where it began and was last seen (the visitor's address, whether it came through Cloudflare, the web app or which native app, the User-Agent): `GET /api/auth/sessions` lists your own (`DELETE /api/auth/sessions/<id>` ends one), suite admins see any account's at `GET /api/suite-admin/users/<id>/sessions`. Passwords are Argon2id-hashed and never stored in clear. The server enforces all of it: write endpoints answer 401/403 regardless of what the page shows.

## Everyone's own library

Beside the family's library, every account has a library of its own: photos only that person sees and changes. The
family's library stays as it is, changed by editors and admins only; in their own library anyone with an account adds,
edits, tags, names faces, makes folders and albums, and empties the trash, whatever their role (a viewer included).

**Family / Mine.** A switch at the top of every page chooses the library on screen, and each page (Explore, Photos,
Folders, People, Tags, Places, Map, Search, Albums, Import, Trash, the Edit log) then shows that one library. The
choice is the browser tab's. What is added lands in the library on screen: uploads, imports, and photos sent from the
share sheet. A link copied in Mine (to a photo, an album, a search) says which library it is for, so it opens in Mine
again; it shows its photos to their owner only.

**Private.** Nobody else sees a person's library in ioPix: not the other accounts, not the admins, not a visitor.
Its photos are never on the start page, on a photo wall, in the family's memories, in the suite's search or in an
assistant's answers (the MCP server always works on the family's library). Every route and every tool is held to
that by a test that asks for one person's photos, folders, faces and tags as everybody else
(`tests/test_library_scope.py`). The files themselves are plain files on the server: whoever can read its disk can
read them.

**People and tags.** A person's library uses the family's people and tags as they are, and adds their own, which only
they see (marked with a lock in the Tag manager, "only yours" on People). The family's tags and people are changed in
the family's library.

**For the family.** In Mine, **Give to the family** (the selection bar and the viewer's menu) copies or moves photos
into the family's library, with their date, place, rating, title, caption, the family's tags and the family's people
on their faces; a person's own tags and people stay behind. An editor or admin gives directly. Everybody else
**offers**: the photos wait on the **Offers** page, where an editor or admin accepts or declines each, and the one who
offered sees the answer on their own Offers page and can take an offer back while it waits.

**Where the files are.** Each library is a folder of its own, apart from the family's folders: `personal/<account>`
in the data folder, or in the folder the setting `PERSONAL_ROOT` names, made the first time that person opens Mine.
Photos dropped into that folder by a sync tool or a file share are picked up like the family's. Settings › Library ›
**People's own libraries** (admins) lists each library with its number of photos, its size and its folder, and points
one at another folder (one it was moved to by hand, or a share on a NAS); it shows no photos. When an account is
removed, the list offers to take its library out of ioPix; the files stay on the server until they are deleted there.

Background analysis (thumbnails, faces, search by content, duplicates) runs on every library; each has its own search
index (`index-personal/<account id>.db` in the data folder), as disposable as the family's.

## MCP server

The viewer is also an [MCP](https://modelcontextprotocol.io) server, on the suite's port for MCP (8444), at `/pix/mcp` (streamable HTTP), the same in every app of the suite, so an assistant such as Claude can search and inspect the library through the running app; nothing is installed or downloaded. It is **off by default**: switch it under Settings › Apps; while off, `/mcp` answers 404. Every assistant signs in with an **app password** (Settings › Account › App passwords), as HTTP Basic or `Authorization: Bearer <app password>`, and acts as that account. The library tools are read-only and answer any account (they show what that account sees in the web app): `library_overview`, `search_photos` (every filter the web app has, plus `looks_like` text and `similar_to` a photo), `count_by`, `get_photo`, `list_people`, `list_tags`, `list_albums`, `list_places`, `list_app_albums`, `find_duplicates` and `view_photo` (the picture itself); results carry links into the viewer (`PUBLIC_URL`). The tools for operating it take an admin, because they reveal paths, log lines and settings or change the library: `diagnostics` (version, platform, database, external tools, disk, job queue, models, settings without secrets), `server_log` (ioPix's lines of the copy's log, filterable), `job_queue`, `photo_file` (one photo's files, sidecar, cache and backups), and the maintenance tools (reports, suggestions, edits and jobs the web app's pages offer). Treat an admin's app password as a secret, and revoke it when in doubt.

    claude mcp add --transport http iopix http://<server>:8444/pix/mcp --header "Authorization: Bearer <app password>"
    claude mcp add --transport http iopix https://mcp.example.com/pix/mcp --header "Authorization: Bearer <app password>"    # behind the reverse proxy

**Claude Desktop on another computer** (same network): Claude Desktop's "custom connectors" are reached from Anthropic's servers, so a LAN address cannot be added there. Use the `mcp-remote` bridge in its local configuration instead, which needs Node.js on that computer. Edit `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`), replacing the address with the viewer's host name or IP, then restart Claude Desktop:

    {
      "mcpServers": {
        "iopix": {
          "command": "npx",
          "args": ["-y", "mcp-remote", "https://mcp.example.com/pix/mcp",
                   "--header", "Authorization: Bearer <app password>"]
        }
      }
    }

That is the form behind the reverse proxy; without one, use `http://<server>:8444/pix/mcp` and add `"--allow-http"` to the arguments, since the suite itself speaks plain HTTP. The tools then appear in Claude Desktop's tool menu. Every request signs in, so behind the HTTPS proxy the endpoint can be reached from outside the home network.

Other clients that take an MCP URL use `http://<server>:8444/pix/mcp` directly (set `PUBLIC_URL` if links in results should use a different address). Clients that only spawn stdio servers on the machine running the viewer can use `iosuite mcp iopix --user NAME` (or the setting `MCP_USER`) in the program folder; it is the same code, acting as that account.

## Optional features

All chosen under Settings › AI; each is a package (`iosuite install --extras iopix-ai` installs them; the container image tagged `ai` has them) plus a model downloaded into ioPix's data folder:

| Feature | What it adds | Download |
| --- | --- | --- |
| Content search | find photos by what is in them; "Detected content" | SigLIP 2 base ~1.5 GB, CLIP ViT-B/32 ~600 MB or Jina CLIP v1 ~900 MB |
| Places | town, region, country for GPS positions, offline | GeoNames ~30 MB |
| Object detection | people, animals, vehicles, everyday objects with boxes | YOLOX-S 35 MB (or M 101 MB, L 217 MB, X 396 MB) |
| Text in photos | signs, jerseys, documents searchable | RapidOCR ~60 MB |
| Face grouping | look-alike unnamed faces grouped, with "looks like" guesses, and a name suggested on the photo where one person clearly matches | SFace 37 MB (or ArcFace ResNet-50 174 MB) |
| Face detection | faces nothing has marked yet, added as unnamed faces: in new photos by itself, or on request | YuNet 0.2 MB (or SCRFD 10G 17 MB, RetinaFace ResNet-50 104 MB) |
| Photo descriptions | one sentence per photo (BLIP) or a short paragraph (Florence-2), searchable | BLIP base ~950 MB (or BLIP large ~1.9 GB) plus PyTorch (CPU build ~1 GB), or Florence-2 base ~1.1 GB without PyTorch |
| Photo quality | an aesthetic score, "Best looking first", a better best frame per burst | LAION aesthetic predictor on CLIP ViT-L/14 ~1.2 GB |
| Closed eyes | closed eyes on faces seen from the front, for likely rejects and bursts | ViT eye-state classifier 343 MB (plus a face detection model) |
| Date suggestions | a year for photos marked "Date unknown", from the ages of the named people in them | MiVOLO v2 age ~118 MB |

Where a feature can run on more than one model, the default is the small, fast one and the menu in the Model column of Settings › AI switches to a larger, more accurate one (downloaded once; the sizes and speeds are shown there):

| Feature | Default | Alternatives | What changes when you switch |
| --- | --- | --- | --- |
| Content search | CLIP ViT-B/32 (SigLIP 2 when that is the first search model downloaded) | SigLIP 2 base (generally more accurate, 4x slower to index), Jina CLIP v1 (longer, more natural queries, 3x slower) | the library is indexed again with the new model in the background; search stays on the current index until that finishes |
| Object detection | YOLOX-S (40 AP on COCO) | YOLOX-M (47 AP, 3x slower), -L (50 AP, 6x), -X (51 AP, 10x) | new photos use it at once; "Run again" redoes the whole library |
| Face detection | YuNet (80% on the hard WIDER Face set) | SCRFD 10G (95%, 10x slower; InsightFace), RetinaFace ResNet-50 (84% hard, the slowest) | the next detection run uses it |
| Face grouping | SFace (128-d, on the raw crop) | ArcFace ResNet-50 (512-d, WebFace600K; InsightFace), each face aligned on its eyes, nose and mouth first with the chosen face detector; much better at telling people apart (on a sample of confirmed faces, mean cosine similarity: same person 0.71 vs different people 0.05, where SFace gives 0.75 vs 0.38), 5x slower | every face is embedded again in the background |
| Photo descriptions | BLIP base | BLIP large (richer sentences, 3x slower), Florence-2 base (a short paragraph per photo, far more searchable detail; CPU only, no PyTorch, several times slower than BLIP base) | new photos use it at once; "Run again" redoes the whole library |

SCRFD and ArcFace come from InsightFace's `buffalo_l` pack (a 289 MB zip); only the one file each needs is kept.

## Browsing

The viewer is a web app that installs like an app on a phone or tablet (PWA): open it in the browser and choose "Add to Home Screen" (iOS Safari) or "Install app" (Android Chrome, desktop Chrome/Edge). The layout adapts to narrow screens: the top bar and dialogs stay clear of the notch and the home indicator, the bottom bar carries Photos, Explore, People and Search with the rest (Favorites, Folders, Albums, Tags, Places, Settings) under More, dialogs open as sheets from the bottom, the selection bar shows its actions as icons, and photos are swiped through; a service worker keeps the app shell available, but photos and search always come from the server, so nothing shown is ever stale. Settings › Name sets what the viewer calls itself (the top bar, the tab title and the installed app's name; the default is ioPix).

- **Photos**: the whole library as one virtualised timeline grouped by day, with a year scrubber, three tile sizes and several sort orders.
- **Search**: instant suggestions for people, tags, albums, cameras, lenses, photographers, places, years and months; Enter for full-text search across file names, folders, titles, captions, tags, people, places, cameras, recognised text and descriptions. Every pick becomes a chip; chips combine. With content search on, "Photos that look like…" searches by description.
- **Filters**: every piece of metadata for the current results with live counts: type, rating, date range, years, people, tags, albums, location, camera, lens, ISO / aperture / focal length, photographer, file type, plus the analysis filters below.
- **Explore, People, Folders, Albums, Tags, Places, Map**: face-crop avatars from the photos' face regions, the folder tree (the photo folders on disk; editors can create folders and upload photos into them), the viewer's own albums (groupings that live only in the viewer), the full tag tree, places from country to town, and a clustered map of geotagged photos ("Day's trail" draws a day's route).
- **Explore** also lists: Duplicate files (files of one size and one fingerprint; an editor keeps one copy of a set, or the first copy of every set, and each other copy is compared with the one kept byte for byte before it goes to the trash, so a file that only looked the same stays), Bursts & best shots, Events & trips, Detected content.
- **Viewer**: zoom and pan (switches to the original file when zoomed in), keyboard and swipe navigation, a film strip of the neighbouring photos along the bottom edge, slideshow, face boxes, object boxes, video playback, download, Share (the device's own share sheet with the picture attached where the browser has one, else a menu with the links) and an info panel with all metadata, each value a link to matching photos: your own title and caption first, then date, file, people, tags and location; the camera, lens and exposure low in the panel in small type; everything the models produced (description, detected content, objects, text, sharpness, similar photos) together at the end under "AI analysis". Settings › Display › Info panel, or the gear at the top of the panel, chooses which sections show, saved with the account.
- **Appearance**: Settings › Display chooses light, dark or the device's theme and whether thumbnails carry badges (faces, GPS, favorite); saved with the account when signed in, else in the browser. Following the device is the default. Units (Automatic, Kilometres or Miles) are saved the same way.
- **Smart albums**: any filter combination can be saved from the bar above the grid ("Save search") and appears under Albums as a smart album that updates itself (the start page's wall display and the ioSuite Photos widget on e-ink panels can show one, as `smart:<id>`); the timeline rail on the right shows a density ribbon (how many photos each month has), a marker naming the month you are at, and on hover a preview of that month with a few thumbnails; it also shows months when the list spans a few years, and a date box in the bar jumps to a day.
- **Keyboard tagging in the viewer**: 0–5 rate, L favorites, T opens the tag dialog (recent tags first), P names the next unnamed face (or lets you draw one), F/O toggle faces and objects, I the info panel.
- **Similar photos** (Explore › Duplicate files): resized, re-saved or burst-neighbour copies found from the content-search embeddings at a chosen strictness, sharpest copy first; the sets of identical files stay above it. These are different files, so they are only shown: nothing is moved to the trash for you.
- **Face grouping and suggestions** (People › Faces › Unnamed faces): with the SFace model (Settings › AI, 37 MB) the unnamed faces are shown in look-alike groups, each named or ignored in one go, and each group or face carries the viewer's own "looks like" guess (from the most recent confirmed faces of every named person) with a one-click name. Where one person matches a face clearly and well ahead of everyone else, the name is kept on the photo as a suggestion (People › Faces › Suggestions, grouped by person, to confirm or reject; "Name?" in the viewer). Nobody is named until you confirm, a person is suggested once per photo, and a name you rejected for a face is not suggested for it again. With automatic faces turned off (Settings › AI), a guess is written nowhere until you accept it.
- **Select, favorite, collect**: hover a tile and click its check mark (shift-click for a range, the check on a day header for the whole day, or "Select all"). The selection bar can favorite, add to an app album, tag, edit, set a location or download. Favorites and "My albums" are each account's own, kept in ioPix's database and never written into the photos' metadata.
- **Download as zip**: "Download" zips the originals of the current search, album or selection, keeping the album folder structure, optionally with XMP sidecars, streamed without temp files. The whole library is never offered as one download. Large downloads are split into parts of 1, 2, 4 or 8 GB (2 GB by default; the API accepts `part_mb` from 100 to 16000) that unzip into one folder.

## AI analysis and background jobs

All analysis runs locally and its results are stored in ioPix's own database; none of it is written into the photos or their sidecars. New and changed photos are picked up automatically. Settings › AI shows every job with progress, "Check for new photos now" and "Run again from scratch".

Heavy work runs through one queue, one job at a time, in this order: thumbnails, sharpness/exposure/objects, content-search embeddings, text and face quality, face grouping, similar photos (when asked for), descriptions, photo quality, ages for date suggestions. Each job may use `BG_THREADS` cores (default half the machine, changeable in Settings; a change applies when the next job starts), so the viewer and other apps stay responsive.

The jobs that load models do their work in a process of their own, started when the first one needs it and ended when the queue is empty (which also hands the models' memory back). The web app watches it once a second against the server's memory limit (the container's, where there is one): a job that takes more than its share (`JOBS_MEMORY_MB`, 60% of the limit by default), or that runs while the server has less than its reserve free (`MEMORY_RESERVE_MB`, 8%), is stopped before the system has to stop something itself, and no job starts while memory is that short. The web app stays up either way. A stopped job is tried once more and goes on from what it had finished; stopped a second time it is paused, and Settings › AI says why and offers "Try again". The same page shows the memory in use and the last job that was stopped. The queue is one of the server's jobs: Settings › Servers › Jobs lists it as "analysis", with when it last worked, what it ran and how long that took.

| Job | What you get |
| --- | --- |
| Sharpness and exposure | measured on a ~1000 px decode: Sharpest / Blurry / Very dark / Very bright filters, "Sharpest first" sort; sharpness shown as a rank within your library |
| Object detection | YOLOX (S by default; M, L or X as an option), 80 everyday object types with boxes; Objects and "people in the picture" filters; O in the viewer |
| Content search | SigLIP 2, CLIP or Jina CLIP embeddings: text search by description, "More photos like this", Detected content, tag cover photos |
| Text in photos and face quality | RapidOCR text, searchable from the search box and kept to what reads as words (numbers, words in the English, French, Dutch or German word lists, the library's own names, titles and places, and words read in three or more photos; misreadings like "NIVHITY" are left out, the text as read stays stored); face quality as the sharpness of the face regions. |
| Face grouping and suggestions | SFace (or ArcFace, aligned on the landmarks) embeddings of every face that has no name yet (whoever marked it) and of each person's recent confirmed faces: look-alike groups on People › Faces with a "looks like" guess and one-click naming, and a suggestion kept on the photo where one person clearly matches (unless automatic faces are off) |
| Face detection | YuNet (OpenCV, 0.2 MB, onnxruntime; or SCRFD 10G or RetinaFace ResNet-50, chosen in Settings › AI) finds faces nothing has marked yet. New and changed photos are looked at by themselves, right after they arrive (the Automatic switch on this row in Settings › AI turns that off); on request it looks at a photo (info panel › People › detect faces), a folder (the face button on its row in Folders, subfolders included) or the whole library (Settings › AI › Run). Every existing face region, named, unknown, suggested or ignored, whichever program wrote it, is honoured: a detection that overlaps one (centre inside it, or a third of the smaller box covered) is the same face and is not added, even when the rectangles differ. New faces are added to the library as unnamed faces, so they appear under People › Unnamed faces with a "looks like" guess, and face grouping then suggests a name where it is sure. The library run remembers which photos it looked at and next time checks only new and changed ones; "Run again" looks at every photo again |
| Photo descriptions | one sentence per photo from BLIP base (or BLIP large), through PyTorch on an Apple GPU when there is one, else on the CPU; or a short paragraph from Florence-2 base (Microsoft; onnx-community's ONNX export, greedy decoding of its most detailed caption task, onnxruntime on the CPU). Searchable and shown in the info panel. Text in photos stays with RapidOCR (Florence-2's own text reading runs words together). `CAPTIONS=0` turns the job off |
| Similar photos | on request from Explore › Duplicate files: resized, re-saved and burst-neighbour copies found from the content-search embeddings |
| Photo quality | focus measured on the sharpest part of the frame (a 6x6 grid, so a soft background does not count against a sharp subject); with its models, an aesthetic score (LAION's improved aesthetic predictor on CLIP ViT-L/14, about 1-10: light, colour, composition, clarity; it rates the picture, not the moment) and closed eyes on faces seen from the front (eyes found with the face detector's landmarks, each classified by a ViT-base eye-state model run in numpy from its weights). "Best looking first" sort, Best looking tenth / Someone's eyes closed / Likely rejects filters, a quality line in the info panel. A model installed later fills in only its own part. All CPU, onnxruntime; the aesthetic model is heavy, so its first run over a library is long |

Derived from these:

- **Detected content**: Explore › Detected content files photos under 752 everyday subjects in 13 groups (landscapes, buildings, rooms, people, events, soccer, other sports, animals, food, vehicles and travel, objects, documents, photo style). These are guesses from the embeddings, not stored labels.
- **Bursts & best shots**: frames taken within 2 seconds on the same camera that also look alike (embedding similarity ≥ 0.80 when content search is on) are grouped; the best frame is the one in focus with the sharpest faces and nobody's eyes closed, with a small say for the aesthetic score. "Show only the best frame of each burst" is a filter.
- **Damaged files** (Tools): on request, every photo's file is read and checked: JPEGs whose data stops before the end-of-image marker or holds damaged bytes (a stray marker inside the picture data: the file is complete and shows with a glitch; never repaired) (jpegtran tells a complete picture that only lacks the marker, as some phones' burst photos do, from one that was cut off), PNGs with bad chunk checksums, and pictures that cannot be decoded. Later runs look only at new and changed files. A JPEG whose bottom is missing (shown grey) can be cropped to the part above the damage: losslessly with jpegtran, which now accepts damaged input, or, when jpegtran refuses the file's structure, decoded and saved again with the file's own quantisation tables. The one repair, adding the missing end marker to a complete JPEG, keeps a copy of the file first, records the file's new size and fingerprint in the library, and is in the edit log with Undo. Thumbnails of such files are shown either way.
- **Date suggestions** (Explore, for editors): a year for each photo marked "Date unknown" (below), from how old its named people look. MiVOLO v2 estimates the age of every named face in those photos and of up to 60 faces of the same people in photos with a known date, spread over the years; each person's dated faces calibrate the estimates for that person (a line from estimated age to year, or with only a few photos their birth year as the model sees it). A birth year entered on the page stands in for someone with few dated photos. Photos dated to the month or year (a used suggestion, say) count in the calibration too, at a third of an exact date's weight, so used suggestions refine the next ones without confirming themselves; an entered birth year is a hard floor. Several people in one photo narrow the range. Each suggestion shows the people and ages it came from; "Use 1987" saves a year-only date, with undo in the edit log, and nothing is written before that.
- **Likely rejects** (Filters › Quality): photos blurred all over (the least sharp twentieth, with no sharp face), with closed eyes on most of the faces checked, clearly worse frames of a burst, or nearly black or blown out, each with its reason. Only a suggestion: no label is set on any photo.
- **Events & trips**: trips are runs of days photographed more than 75 km from the town where most of your photos are taken; events are other days with 20 or more photos, named after the title most of them share, else their main tag, else the town.
- **Search model**: SigLIP 2 is the suggested one (CLIP indexes about 4x faster): where `AUTO_MODELS` names it, it is downloaded first and used; with neither chosen the viewer uses CLIP. Switch between installed models under Settings › AI; the library is re-indexed in the background and search switches when complete. You can switch back at any time.

## Editing

Nothing is written until you act; `EDITING=0` removes the controls.

Rating, title, caption and keyword tags can be changed in the info panel, with keys in the viewer, or for a whole selection with Edit. Dates, locations, metadata templates, GPX tracks, faces and the tag manager (below) use the same engine.

**Where edits go, in order:**

1. **The library** (ioPix's database), in one transaction: the change shows at once on every page and is in the change log with Undo. The library is the record; the two below are copies of it that travel with the photo.
2. **XMP sidecar** (`photo.jpg.xmp`), written with exiftool in the fields photo programs read: rating (`xmp:Rating`), title and caption (`dc:title`, `dc:description`), always the complete keyword list (`dc:subject`) with its tree (`lr:hierarchicalSubject`, and the forms Microsoft, ACDSee and MediaPro read), dates, GPS position and face regions (`mwg-rs`, and Microsoft's `MP` regions). exiftool rewrites the whole sidecar in its own layout (same data, different formatting). A sidecar another program named `photo.xmp` is read, and kept up to date under that name.
3. **Image file** (optional, Settings › Editing › "Write metadata into image files"): embedded XMP plus the matching EXIF, IPTC and JPEG-comment fields. JPEG, PNG, TIFF and WebP only. Only the metadata block changes; pixels are untouched.

A sidecar or file that cannot be written (a folder without write access, a full disk) does not undo the edit: the library keeps it, and the message says how many photos have a sidecar or file that was not written. Tools › Metadata consistency lists them and writes their sidecars from the library. When ioPix rewrites a sidecar or a file it records the file's new time with the photo (and, for an image file it rewrote, the new size and fingerprint), so the file scanner does not take ioPix's own write for a change made elsewhere. Every change is recorded in the change log.

### Dates, locations, templates, GPX, faces

The location dialog has a place search: an address or landmark ("Mt Lebanon High School") is looked up on OpenStreetMap's Nominatim through the server (one request per second, results cached; only the typed text is sent), and the result is placed on the map; without a connection it falls back to the offline GeoNames towns. A pasted "latitude, longitude" pair fills both fields.

Maps use OpenStreetMap by default (nothing to set up). Settings › Map provider can switch to **Google Maps** with your own API key: create a key in the Google Cloud console with the *Map Tiles API* and the *Geocoding API* enabled and billing on, restrict it to the viewer's address (HTTP referrer), and paste it in Settings. The server then creates the tile session and the browser loads Google's tiles; place search goes to Google's geocoder; the "open in" link in the info panel points at Google Maps. The key is stored with the suite's keys and tokens (the Shared ioSuite database; Settings › Keys lists it) and never shown back; if Google refuses the session, the viewer says so and falls back to OpenStreetMap.

- **Approximate dates**: the date editor (info panel or Edit) asks how much of the date is known: the exact date, the month and year, the year only, or nothing. A year-only or month-only date is saved as a full placeholder date wherever a full date is required (the library, EXIF, IPTC and the XMP dates: 1 January of the year, or the 1st of the month), with how much of it is known stored beside the date in the library and only the known part in XMP `photoshop:DateCreated` (IPTC Core's Date Created, "1992" or "1992-05"; left out when nothing is known). An unknown date keeps the photo's date, so it stays where it sorts; that mark is the library's alone, as no standard field says it. The viewer then shows "1992", "May 1992" or "Date unknown" instead of a day, heads those photos' own sections in the grid that way, and leaves them out of On this day, events, bursts and the bad-date checks. Photos marked "Date unknown" are also left out of the Photos timeline (the whole library, with no filter), in either order, on the web and in the iPhone, iPad and Mac app; a folder, album, tag, person or search still lists them, and Filters › Date › Date unknown (also a quick filter in Explore, or "undated" in the search box; `dated=0`) lists exactly them, to give them a date. A selection can be marked at once; leaving the year empty keeps each photo's own year.
- **Memories and walls**: Settings › Display › Memories and walls (admins) lists tags, people and date ranges whose photos On this day, Rediscover, the start page's photos, its wall displays (the wall page, the Tab5 and 7B displays, ioWall tablets) and the e-ink panels never pick, for the whole family. A tag counts with the tags under it; a person counts whether named on a face or tagged. The photos stay in the library, in browsing, albums and search, and an album or smart album chosen for a wall still shows all of its photos. The picks ask with `surface=1` (`/api/random` always does unless it is given an album or a smart album); the rules are one setting, `NOT_SURFACED`.
- **Location**: info panel or Edit › Set location. Search by name or address (Google's Geocoding and Places APIs when Google is the map provider, OpenStreetMap otherwise and whenever Google finds nothing or refuses: a key restricted to browser referrers is refused by Google's server-side APIs, and the dialog says so), click the map, drag the pin, or paste coordinates. "Suggest location" lists the places of the photos taken nearest in time (within 6 hours; one entry per spot, with how long before or after), and on request asks Google Cloud Vision to recognise a landmark in the photo (a 1024 px preview is sent; needs the Cloud Vision API enabled and a key Google accepts from a server). The altitude fills in with the ground height at that point (Google's Elevation API, else Open-Meteo's terrain model) unless you type one.
- **The picture itself is never touched**: before a metadata write into an image file (Settings › Write metadata into image files), exiftool hashes the file's image data only (`ImageDataHash`, SHA-256: the compressed pixels, metadata excluded) and a copy is set aside; after the write the hash is taken again. A write that changed the image data is undone (the copy goes back), counted as failed, logged and recorded in the photo's change log. Verified hashes are kept in `pix_image_data_checksums`. Needs exiftool 12.58 or newer; older ones are noted in the log and writes proceed unverified.
- **Edit log**: every change the viewer makes to a photo is kept for good in `pix_photo_history`: when, who (the signed-in user), what, the values before and after. Edits, face changes, tag renames and deletions, syncs, uploads, deletions and restores all appear. The info panel shows a photo's last changes (section "Change log", one of the sections you can hide), `#/history` (Manage › Edit log) the whole library's. Each entry offers what can be brought back: **Undo** (the values from before, applied as a new edit), **Restore sidecar** (a copy of the sidecar taken just before that change, kept in `data/history/`), **Restore original file** (the image file as it was before the viewer first wrote into it, from `data/file-backups/`), **Restore from trash** (a photo that is still in the trash, put back where it was). A restore needs its backup to still be there and is itself logged.
- **File scanner** (Settings › Library › File scanner): looks in the photo folders for photos and videos added, changed or removed outside ioPix (Finder, Syncthing, a phone backup). New folders are added; new files are read in full (dimensions, format, camera and lens, position, title, caption and headline, copyright, keywords, rating, face regions, video details) and get a fingerprint of their contents (an MD5 over samples of the file, the same wherever the file is moved and however it is renamed); a file identical to a known one takes that photo's attributes; files whose time or size changed get their file details read again (their tags and ratings are left alone: the library is their record); files that vanished are taken out of the library, and so is a folder that is no longer on disk once it holds no photos. A root that is missing or empty, or a pass that would remove a large share of a folder tree, is skipped and reported (an unmounted disk must not empty the library). Runs at each start and every 15 minutes after (Settings sets from 5 minutes to once a day), and Scan now runs one on request. Photos added through Upload or Import are read in full this way at once.
- **Folder properties** (Folders › a folder's info button; editors): caption, date, category and cover photo, kept with the folder in the library. The caption and category appear under the folder's name; the chosen cover is the folder's picture (otherwise the best-rated photo). The viewer's info panel offers "Use as folder cover" for the photo on screen.
- **No interruptions**: a list page shows your own edits in place as you make them. What is changed elsewhere (another browser or tab, an app, an assistant) leaves the list you are looking at as it is and offers a "Show changes" note; what the file scanner or a background job brings shows without a note the next time the page is drawn. The map refreshes its markers without moving or closing the placing tray; pages with work in progress keep what is on screen. A new version of the viewer loads when the tab is in the background or at the next change of page, with a "Load it now" note meanwhile.
- **Satellite and Street View**: every map (the Map page, Set location, Place photos) has a Map / Satellite switch (Google imagery with labels when Google Maps is configured, otherwise Esri World Imagery), remembered. Street View is offered in Set location, in the info panel's location and on a found place's pin: embedded when the Google key has the Maps Embed API enabled, otherwise it opens Google Maps' Street View in a new tab.
- **Placing photos on the map** (Map › Place photos; editors): a tray lists the photos without a location (the current search and filters apply); find a place, landmark or address (the map zooms to street level and drops a pin; right-click elsewhere moves it), select photos (Shift for a range; a slider sets the thumbnail size) and click the map or the pin's button, or drag them onto the map. While placing, single markers can be dragged to a better spot. Every change is an ordinary location edit (the library, the sidecar, the change log) with Undo in the message.
- **Download** (the selection bar's Download, a folder's or search's download button): the zip download makes copies on request: resized (long edge 4096, 2048 or 1280 px), converted to JPEG (HEIC, PNG, TIFF, WebP), named by date (`2026-10-17_143205`, `2026-10-17_IMG_1234`, `2026-10-17_001`), all in one folder, and without the location (GPS and place names removed from photos and videos). Converted copies are upright and keep their dates, camera details, keywords and captions (exiftool copies them from the original). The library files never change; with no option chosen the originals go in as they are.
- **Rename by date** (selection bar; editors): renames the selected files in their folders by the date taken (date and time, date and original name, or date and number); each is an ordinary rename (id kept, sidecars along, change log), and Undo in the message puts all the names back.
- **All metadata** (viewer › info panel › File › All metadata): every EXIF, GPS, IPTC and XMP field of the file and of its sidecar, grouped and filterable, as exiftool reads them. Editors change values in place or add a field: XMP fields are written to the sidecar (and into the file when Settings › Write metadata into image files is on); EXIF, GPS and IPTC fields live only in the file, so they need that setting. File writes are backed up and checked by the pixel guard. Afterwards the photo's record in the library is read again from its metadata, and the change is in the change log with the sidecar and the original file kept for restore. "Reread from file" reads the photo's record again from its file and sidecar.
- **Copy metadata** (selection bar, two or more photos; editors): pick the photo to copy from and the fields (rating, title, caption, keywords, location, date taken, creator and copyright); they are applied to the others through the normal edit path, each change in the change log with undo.
- **Adjust as a new version** (viewer › rotate button › Adjust; editors): exposure, contrast, saturation, warmth, straighten and auto levels, previewed on screen and rendered at full size into `name_v1.jpg` beside the original (JPEG, quality 95, colour profile kept), with the original's metadata, sidecar and library attributes (face regions too unless straightened). The two are linked in the library (the version is recorded as derived from the original); the info panel lists the versions. The original file is never changed.
- **Import** (Folders › Import, Manage › Import, the More sheet on phones; editors): drop photos and videos, choose them, or take one. They go into folders by the date they were taken, under the library root, in the layout of your choice (`2006/200610`, `2006/10`, `2006/2006-10-16`, `200610` or `2006`; admins can make one the default). A file already in the library (same size and contents) is left out, with a link to the photo it duplicates. Each new file gets a sidecar holding its own metadata (`exiftool -tagsfromfile`), is read in full into the library at once and is in the change log. On Android the installed app is a share target: sharing photos to it opens Import with them ready. iOS has no share target for web apps; the Import page's picker reads the photo library instead.
- **Rotate, flip and crop without loss** (the rotate button in the viewer, `[` and `]`, or the selection bar's Rotate for many photos; editors): a JPEG's pixels are turned by `jpegtran` in the compressed domain (nothing decoded or re-encoded; first to upright if an orientation flag was set, then as asked; the flag becomes normal, the stale embedded thumbnail is dropped). Any other file (PNG, TIFF, WebP, HEIC, RAW, or a server without jpegtran) is turned by its orientation flag: in the library, in the sidecar and, for formats the viewer writes into, in the file under the pixel guard. Crop (viewer › rotate button › Crop…: drag a rectangle, adjust its corners, Crop) uses `jpegtran -crop` for JPEGs (the origin snaps to the 8 or 16 pixel block grid, so the result can be a few pixels larger than drawn; the far edges stay) and Pillow for PNG, TIFF (without loss), WebP (quality 95) and HEIC/HEIF (decoded and re-encoded at quality 92, as Apple Photos does on export, since HEVC cannot be cut without re-encoding; the toast and the change log say "re-encoded"), with the metadata copied back. RAW files and videos are never rewritten. Face regions turn, flip or shift with the picture (in the library and in the sidecar's regions); a face cropped out is removed, the person's tag stays, and undoing the crop brings that face back and gives a trimmed one its whole box again. The library gets the file's new size, orientation and fingerprint at once. Before each edit the file is copied to `data/file-backups/` (the true original once, plus a copy from just before this edit); the toast and the change log offer Undo, which puts the file, the rows and the regions back exactly.
- **Trash, move, rename** (editors): the trash button in the viewer, the Delete key, or the trash button in the selection bar move photos to the trash at once (no question; Undo in the message). Each library folder has its own trash, a hidden `.trash` folder inside it: the file and its sidecars go to `.trash/<photo id>/` under their own names, the library records where the photo was and when it left, and the photo stays in the library, marked as trashed, so a restore puts the file back where it was with the same id. The Trash page (Folders › Trash, Settings › Library › Trash) shows everything in it. "Move to a folder" (selection bar, info panel) and "Rename" (info panel) move the file and its sidecars and update the row, keeping the id so favorites, albums, edits and the change log stay attached; folders are renamed or moved from the Folders page, with their subfolders. Every move is in the change log with Undo.
- **Deleting photos for good**: from the Trash page, after a confirmation that says it cannot be undone: the trash is the safety net, and emptying it is final. One transaction removes the photos and every row about them from the library; then the files and sidecars are deleted from the trash, and ioPix forgets what it kept about them (favorites, albums, AI results, embeddings, thumbnails, offers). The edit log keeps the line that says they went. Whoever keeps the library: editors and admins for the family's, its owner for a library of their own.
- **Date and time**: info panel › "change", or Edit for a selection: set a date, or shift every photo by the same amount. Saved in the library, and written as the EXIF, IPTC and XMP date tags.
- **Location**: "Set location on the map" / "change" (one photo), or select any number of photos and use **Set location** in the selection bar to geotag them all at once: click or drag on a map, type coordinates and altitude, copy from the previous photo, or remove. Saved in the library, and written as the EXIF GPS block and its XMP equivalents.
- **Metadata templates**: Settings › Metadata templates defines them; "Apply a metadata template" in the info panel and Edit dialog. Dublin Core, Photoshop, IPTC Core contact and IPTC fields. Applying a template sets every field, so blanks clear.
- **Tagging**: "Tag" on the selection bar, with recent tags and creation of new tags ("Parent/New tag" + Enter).
- **GPX correlation**: Edit › "Correlate with GPS track": interpolates between track points, with camera UTC offset, clock correction and maximum gap; preview before writing.
- **Faces**: F in the viewer. Unnamed faces, suggestions ("Name?") and ignored faces are shown next to confirmed ones, each with actions: confirm, name (person picker that can create a new person), ignore, forget the name, remove, and "Add a face" to draw a region. Each is saved in the library and rewrites the sidecar's `mwg-rs` and `MP` region structures. The People page lists unnamed faces and suggestions to work through.

### Tag manager

Tags › "Manage tags" adds controls to create, rename, move (drag onto a parent or the "top level" zone), merge and delete keyword tags. Tag definitions live in the library, and each change is one transaction. Renaming, moving or deleting a tag also rewrites the tag path in the sidecar of every photo carrying it or a sub-tag; this runs in the background, resumes after a restart, and backs each sidecar up first. People are renamed and moved the same way; deleting a person leaves their faces on the photos as unnamed faces.

**Badge and thumbnail photos:** every person and tag shows a photo of its own. To choose it, show faces with F and click "use as badge", or use the photo button on a person or tag chip in the info panel.

### Metadata consistency checker

Tools › Metadata consistency compares rating, title, caption and tags across the library, the XMP sidecar and the metadata embedded in the image file. A value absent in one place only counts as a disagreement when another place has one. Results are stored in ioPix's database. "Check new and changed photos" scans what changed since the last check; "Re-check whole library" reads every sidecar and file; "Check the current search only" limits it to the active filters. The summary tiles are also the filter: photos that disagree, those that differ in one field, or those without a sidecar, which can get one written from the library (rating, title, caption, tags). A photo the viewer edits, or whose sidecar changes, is compared again automatically. To fix: select photos, choose the source copy, the targets and the fields, and press Sync. Writes go through the editing engine above (sidecar and file writes with backups).

## Backups and what the app writes

### ioPix's database

Everything ioPix keeps lives in one MariaDB database (see *ioPix's own database* under Users and permissions), in tables named for what they hold, each `pix_<name>` (the suite's naming convention, so every ioSuite app can share one database). Its tables, and any column a table lacks, are created at start.

| Group | Tables |
|---|---|
| The app | `pix_state`, `pix_schema_version` (accounts and settings live in the Shared ioSuite database) |
| Collections made in the viewer | `pix_favorite_photos`, `pix_albums`, `pix_album_photos`, `pix_saved_searches`, `pix_people_groups`, `pix_people_group_members`, `pix_offers` (photos offered to the family, and the answers) |
| The change log and the queues | `pix_photo_history` (every change, with the values before and after), `pix_tag_rewrite_queue` (sidecars to rewrite after a tag was renamed, moved or deleted), `pix_face_sidecar_queue` (sidecars to rewrite after faces changed) |
| AI results | `pix_ai_scans` (which version of each photo every job last looked at: quality, vision, objects, captions, facedetect, looks), `pix_ai_quality` (sharpness, exposure), `pix_ai_text` (text read in the picture), `pix_ai_face_count` (faces seen and their sharpness), `pix_ai_objects`, `pix_ai_descriptions`, `pix_ai_looks` (aesthetic score, focus, faces checked for closed eyes and how many had them), `pix_ai_face_ages` (estimated ages of faces, for date suggestions), `pix_person_births` (birth years entered for date suggestions), `pix_ai_face_embeddings`, `pix_ai_person_references` (the faces each person is recognised by), `pix_ai_similar_photos`, `pix_ai_person_looks`, `pix_ai_jerseys`, `pix_ai_rotation`, `pix_video_info`, `pix_date_hints`, `pix_dismissed_suggestions`, `pix_face_rejections` (a suggested name someone said no to, for that face) |
| Checks | `pix_metadata_check` (the metadata consistency results: one row per photo checked, the full comparison kept only where the copies disagree), `pix_quality_accepted` (Face quality findings accepted as they are), `pix_image_data_checksums` (the verified image-data hash of each file the viewer wrote into, by photo) |
| The library itself | `pix_library_info`, `pix_roots` (the folders on the server of the family's library, and of each person's own, by owner), `pix_folders`, `pix_photos`, `pix_photo_camera`, `pix_photo_positions`, `pix_photo_video`, `pix_photo_credits`, `pix_photo_properties`, `pix_photo_versions`, `pix_tags` (people are tags marked as a person; a tag or person of somebody's own carries its owner), `pix_photo_tags`, `pix_faces`, `pix_trash` |

The search index (`data/index.db`, and `data/index-personal/<account id>.db` for each person's own library) is separate and disposable: it is rebuilt from the tables above.

Everything the app writes outside the database and the photo folders lives in `data/` (`DATA_DIR`), which must not be inside the photo folder (the app refuses to start otherwise):

| Path | Contents | Safe to delete? |
| --- | --- | --- |
| `index.db`, `index-personal/` | search index of the family's library and of each person's own, built from the library and kept up to date as it changes | yes |
| `personal/` | people's own libraries, a folder of photos for each account (unless `PERSONAL_ROOT` names another place) | no: these are their photos |
| `cache/t`, `cache/p`, `cache/f` | grid thumbnails, viewer previews (pruned past `PREVIEW_CACHE_MAX_MB`), face crops | yes |
| `cache/c`, `cache/s`, `cache/vf` | cropped and small thumbnails, video chapter frames, in a fixed set of shapes and sizes (pruned past `VARIANT_CACHE_MAX_MB`) | yes |
| `secret` | the key that signs session cookies; deleting it signs everyone out | yes |
| `embeddings*.npz`, `concepts-*.npy` | content-search vectors per model | yes (recomputed) |
| `models/`, `geonames/`, `bin/` | downloaded models and data | yes (re-download) |
| `history/` | the copy of a sidecar taken just before each change to it, for the edit log's Restore sidecar | your call |
| `sidecar-backups/` | each sidecar as it was before the viewer's first change to it, mirroring the album folders; `tag-ops/<operation>/` for tag-manager rewrites (last 8 operations kept) | your call |
| `file-backups/` | the full original of each image file before its metadata was first rewritten (one per photo, never replaced) | your call |
| `db-backups/` | the `iopix-backup-<time>.zip` files made for the download below. The last 10 are kept | your call |

Every sidecar or file write goes through one function that refuses to proceed unless the backup exists and at least 2 GB of disk stays free. Undo applies the values from before as a new edit; the change log's Restore sidecar and Restore original file put those back byte for byte. Sidecar and file backups are never deleted automatically; budget disk space for them. To roll the whole library back, load a backup download into the database (its `README.txt` has the steps).

**Download a backup** (Settings › Library, admins): a zip with `iopix.sql`, a dump of ioPix's database (the library, albums, favourites, the change log and the analysis results; accounts and settings are in the Shared ioSuite database, backed up with that), the `embeddings*.npz` content-search index and a `README.txt` with the restore steps (stop ioPix, `mariadb <database> < iopix.sql` into an empty database, copy the other files into `data/`). The photos and their sidecars are not in it: they are the photo folders themselves. Each download is also kept in `db-backups/`. A backup made with ioSuite 4.24 or earlier holds the library in an older shape, which ioPix refuses and says so: start ioSuite 4.26.2 on it once, then the current version.

Photo and video files are only opened for reading, except by what says it changes the file: in-file metadata writing when it is on, rotate and crop, and the repairs.

**Metadata quality** (Tools › Metadata quality, admins): an overview with a row per check, and each check as its own report with its own link (`#/quality?check=nolocation` and the like); "Check again" re-runs the checks. The No location report lists photos and videos with no place recorded: set one, tick several (the photos of one trip or party) and set their location together, or accept the photo as it is. The face checks look at every face region in the library. A person's face stored twice a few pixels apart shows that person twice in the people list; this comes from programs that round a region differently each time they save it (regions are fractions of the image size in files and pixels in a database). "Remove duplicates" keeps one region of each group and rewrites those photos' sidecars (not the image files); each photo gets a change-log entry with its old sidecar. "Fix the image files too" then rewrites the regions inside the image files of those photos that still carry the duplicates (each original kept in `data/file-backups`, pixels checked unchanged). The same person in two separate places is listed for review. Photos where object detection sees people but no face is marked and no person is tagged are listed (find their faces, or accept the photo as it is), and so are photos with faces where none is named, with three ways out: name them, mark their faces as not faces to name, or accept the photo as it is (it leaves the list until its faces change; accepted photos can be listed again). A box that sticks out of its photo can be trimmed to the photo's edges (one, or all at once; empty boxes are removed), or moved and resized in the viewer (click the face, "Adjust the box"); both are face changes with undo. The viewer itself refuses to add or name a face that would give a person a second region on top of their first. The MCP tools `face_quality` and `face_cleanup` do the same, as an admin.

## Tests

```sh
pip install -e '.[all,test]'          # in the program folder, once
python -m pytest iopix/tests     # on a test MariaDB of its own: a Docker container it starts, or IOSUITE_TEST_DB=host:port:user:password
```

The suite needs a MariaDB server for ioPix's database: give one as `IOSUITE_TEST_DB=host:port:user:password`, or leave it unset and the suite starts one with Docker.

About 500 tests of the server in about 3 minutes, and about 100 browser tests in about 8. At start the suite makes a small library from scratch (`tests/synthetic.py`): about 90 photos in six folders (JPEG, HEIC, PNG and MP4) with Exif dates, cameras and GPS, sidecars, keyword tags, people with confirmed, unnamed, suggested and ignored faces, ratings and captions, the same on every run; every test runs against it with ioPix's data folder in a temporary directory. Covered: filters and search, the job queue, settings, the models registry (network stubbed), the read API, edits (the library, the sidecar and the file), tag and face writes, new folders and uploads, the file scanner, first-start model downloads and switching the search model, users and permissions, the library's folders, the database on MariaDB, map providers and place search, the MCP endpoint over HTTP, face detection against existing regions, the trash and restoring from it, the change log with undo, automatic faces and name suggestions, people's own libraries (and, for every route and tool, that nobody else reaches one), giving and offering photos to the family, the image-data checksum guard, location suggestions and the place search fallbacks, and browser tests with Playwright (headless Chromium; `python -m playwright install chromium` once, or `IOPIX_TEST_CHROMIUM` names another Chromium) for the grid, lightbox, face toggle, People rows and menus, the person picker, Settings, and the Family / Mine switch with the links copied from each library. The browser tests start their own server on a second copy of the library, so the two processes never reindex each other's edits. A test that needs `exiftool`, `jpegtran`, `ffmpeg` or Playwright skips when the tool is missing; `IOPIX_TEST_STRICT=1` turns those skips into failures, for a machine that is supposed to have them all.

## Layout

The package `iopix/` of the repository:

```
*.py            the server: main.py is the application (lifespan, the suite's middleware, status, mounts), access.py who may
                call a route, libraries.py which library a request works on (the family's or the asker's own),
                config.py the settings (the suite's standard names and ioPix's own); users, auth, thumbs, jobs and the MCP server beside them
routes/         the HTTP endpoints by area: browse, images, albums, editing, admin, review, organize, faces, sharing
library/        the library: its tables (tables), reading them (db) and the one path every change to them
                takes (writes); people's own libraries (personal), the check that an id a request names is in
                the library on screen (scope), giving and offering photos to the family (sharing)
data/           the viewer's own storage: its database (appdb), the search index (index), the query language, settings
photos/         what photos go through: edits, metadata, organizing, folders, import, the file scanner, lossless
                edits, versions, export, deletion, the edit log, the pixel guard, tags, consistency
faces/          face detection, recognition vectors, face regions, the quality checks
ai/             background analysis and models: quality, objects, text, descriptions, content search, near
                duplicates, events
geo/            places, address search, GPX tracks, map providers
static/         the web app: index.html, app.js (the entry) and js/ (one ES module per area: core, state, search, grid,
                actions, editing, download, pages, admin, map, filters, lightbox, library, main), app.css, icons, PWA manifest, service worker
tests/          pytest suite (API on a scratch library, browser tests with Playwright)
```

## License

AGPL-3.0-or-later (the GNU Affero General Public License, version 3 or later), see [LICENSE](../LICENSE).

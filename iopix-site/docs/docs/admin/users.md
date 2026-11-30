# Users and sign-in

Accounts are the suite's: one name, password and session for every app of ioSuite, kept in the Shared ioSuite
database. What is ioPix's own is the role an account holds here, its display settings and the person in your photos
it is linked to. The ioSuite guide's [Accounts and roles](https://iosuite.iothing.net/docs/run/accounts/) covers the
accounts themselves; this page is what they mean in ioPix.

## The first admin

The installer asks for the admin account. Settings offers **Create the admin account** while there is none, and a
container takes `ADMIN_USER` and `ADMIN_PASSWORD` in its environment. From a shell, in the program folder:

```
iosuite admin NAME              # admin of the whole suite
iosuite admin NAME --app iopix  # admin of ioPix only
iosuite password NAME           # set a password
```

## Roles

| Who | Can |
| --- | --- |
| Not signed in | browse and search everything, read-only, when sign-in is not required; display settings stay in the browser |
| **Viewer** | the same, plus display settings kept with the account; only looks |
| **Member** (the default) | plus favorites and private albums kept with the account, so they follow you to other devices |
| **Without a password** | signs in with one tap from the account picker, like a profile on a media server, on the home network only. Can never be more than a member |
| **Editor** | plus every change to the library: edits, tags, faces, places, GPS tracks, imports, moves, the trash, applying edits to digiKam's database |
| **Admin** | plus ioPix's settings, maintenance, models and backups. People, roles and updates are the suite admins', under Settings › People and Servers |

The server enforces all of this; hiding a button is never the only protection.

**Albums are shared or private.** A shared album is seen by everyone who can browse, and only editors and admins
create, rename, fill, share or delete it. A private album is seen and changed only by the account that made it (admins
do not see other people's private albums); any member, editor or admin can make one. An editor or admin can share
their private album, or make a shared album private, which makes it theirs. With no accounts yet, every album is
shared.

## Sign-in required

**Settings › Apps › The apps › Sign-in required** (suite admins) is on by default: visitors get the sign-in screen and
nothing else, and no thumbnail, photo or search result is served without an account. Turning it off for ioPix opens
browsing to visitors; keep it on for anything reachable from the internet.

## Managing accounts

A suite admin manages accounts under **Settings › People** (the same panel in every app of the suite). For each:

* **role** in ioPix and in every other app, and **password** (or none, for a one-tap account),
* **email address**, used to match sign-ins from a proxy such as Cloudflare Access,
* **sign-in list**: take an account off the tiles on the sign-in screen (it then signs in through **Other**, by name
  and password),
* **person in photos**: link the account to someone in People, so their face is the account's picture and "Photos of
  me" shows their photos. The panel reads People from ioPix, so this works from any app of the suite. Only admins
  link accounts, because a linked person's face is shown on the sign-in screen.

## Signing in

The person icon opens the sign-in dialog, with a tile per account. An account without a password signs in with one
tap; the others ask for their password, and for the code from a code app when the account turned two-step sign-in on.

Sessions last 30 days and renew as you use them; they are shared by the apps on the same domain. Sign out ends this
browser's session, and a suite admin can end all of an account's sessions under Settings › People. Passwords are
stored hashed, never in clear.

## From outside the house

A one-tap account works on the home network only. A reverse proxy that signs people in (Cloudflare Access, Authelia,
Authentik, oauth2-proxy) can sign them into ioPix too, matched by email address: see
[Cloudflare Tunnel and Access](https://iosuite.iothing.net/docs/run/cloudflare/) and
[Reverse proxy and HTTPS](https://iosuite.iothing.net/docs/run/reverse-proxy/) in the ioSuite guide.

## App passwords

Scripts and AI assistants sign in with an app password (**Settings › Account › App passwords**), sent as
`Authorization: Bearer <app password>`. The iPhone, iPad, Mac and Apple TV apps make one for themselves when you sign
in. See [MCP server](../integrations/mcp.md).

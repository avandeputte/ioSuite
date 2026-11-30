# Installing

ioPix is one of the apps of ioSuite, one program that runs the apps it is told to. You install ioSuite with ioPix in
it, alone or with the other apps. The [ioSuite guide](https://iosuite.iothing.net/docs/) has each way in full; this
page is what concerns ioPix.

=== "Linux"

    On a Debian or Ubuntu server, as root:

    ```sh
    curl -fsSL https://raw.githubusercontent.com/avandeputte/iosuite/main/install.sh | bash -s -- --apps iopix
    ```

    It asks for the MariaDB server, the first admin and the suite's address, and for ioPix the folder with the photos
    and, when you use digiKam with them, the folder of digiKam's database. Then it starts the service. Leave `--apps`
    out to pick other apps too. Guide: [Any Linux or Mac](https://iosuite.iothing.net/docs/start/linux-mac/).

=== "Docker"

    ```sh
    curl -fsSLO https://raw.githubusercontent.com/avandeputte/iosuite/main/docker-compose.yml
    # set the photo folder and the passwords (the CHANGE ME lines)
    docker compose up -d
    ```

    The stack file mounts the photo folder at `/library/photos`. The image tagged `ai` has ioPix's AI packages
    (amd64 only). The [Compose builder](https://iosuite.iothing.net/compose/) writes a stack file with nothing left to
    edit. Guide: [Docker](https://iosuite.iothing.net/docs/start/docker/).

=== "Proxmox VE"

    On the Proxmox VE host, as root:

    ```sh
    bash -c "$(curl -fsSL https://raw.githubusercontent.com/avandeputte/iosuite/main/proxmox/ct/iosuite.sh)"
    ```

    It creates a Debian container, asks for the folder of photos on the host and binds it into the container at
    `/mnt/photos`. Guide: [Proxmox VE](https://iosuite.iothing.net/docs/start/proxmox/).

## On a server that already runs the suite

```sh
iosuite install --add iopix          # --remove iopix stops running it; what it stored stays
iosuite install --extras iopix-ai    # the packages of the AI features
```

## What ioPix needs on the server

The installer, the Proxmox script and the container image bring all of it:

| Tool | Used for |
| --- | --- |
| exiftool | reading and writing metadata |
| ffmpeg | video thumbnails |
| jpegtran (libjpeg-turbo) | lossless rotate, flip and crop |
| libheif | HEIC photos |
| the MariaDB client | backups of a digiKam database on MariaDB, and of ioPix's own data |

## ioPix in a copy of its own

A scan of a large library takes the machine's cores for a while. ioPix can run in a copy of the program of its own (a
second service, a container of its own, another server), so the other apps never slow down; it stays one suite,
reached at the same addresses. See [Several copies and several servers](https://iosuite.iothing.net/docs/start/several-apps/).

## Its addresses

| | |
| --- | --- |
| Pages | `/pix/` at the suite's address (`https://home.example.com/pix/`), and a name of its own if you give it one |
| Devices | the iPhone, iPad, Mac and Apple TV apps use the suite's [address for devices](https://iosuite.iothing.net/docs/reference/configuration/#the-three-ports) (port 8443) |
| MCP | `/pix/mcp` at the address for MCP (port 8444), see [MCP server](../integrations/mcp.md) |

To use ioPix away from home, or to install it on a phone, put the suite behind HTTPS: see
[Reverse proxy and HTTPS](https://iosuite.iothing.net/docs/run/reverse-proxy/) or let the suite
[ask for its own certificate](https://iosuite.iothing.net/docs/run/https/).

## Updates

The suite is one program with one version, so ioPix is updated with the other apps: **Settings › Servers › Updates**
(suite admins) shows the installed version and the newest one, with an **Update** button. See
[Updates](https://iosuite.iothing.net/docs/run/updates/).

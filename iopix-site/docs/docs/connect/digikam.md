# Connecting to digiKam

ioPix needs two things from digiKam: the **database** and the **photo folders**.

## The database


=== "SQLite (digiKam's default)"

    digiKam keeps its database in a folder you chose in its first-run wizard, as `digikam4.db` (with `recognition.db`,
    `similarity.db` and `thumbnails-digikam.db` beside it). Give ioPix that folder:

    * the installer asks for it (`--digikam FOLDER` when you run it unattended),
    * the Proxmox script asks for it and binds it into the container,
    * in Docker, mount it into the container and name that path in **Settings › Library › digiKam database**,
    * or from a shell: `iosuite set iopix DIGIKAM_DB_DIR /srv/digikamDB`.

    In digiKam you can see the folder under **Settings › Configure digiKam › Database**.

=== "MariaDB / MySQL"

    Give ioPix the same server, database, user and password digiKam uses. See [digiKam on MariaDB or MySQL](mariadb.md).

You can change these later in **Settings › Library › digiKam database**, with a **Test connection** button.

## The photo folders

digiKam calls each top-level photo folder an **album root**. ioPix reads the paths digiKam recorded. If ioPix runs on another machine or in a container, the same folder is probably mounted somewhere else; map each root to where ioPix can see it. See [Album roots and folders](album-roots.md).

## Read-only to start

ioPix opens digiKam's database **read-only** unless an editor makes a change that belongs there. Photo files are only opened for reading unless you turn on writing metadata into image files.

!!! tip
    To be sure nothing is ever written to digiKam's database, set `DB_WRITE` off before you start: `iosuite set iopix DB_WRITE 0`, or under **Settings › Apps › All settings** (suite admins).

## Is digiKam running?

digiKam caches some of its database in memory, so ioPix prefers to write to digiKam's tables while digiKam is closed. On the same machine ioPix checks for the digiKam process before such a write. In a container, or with digiKam on another computer, it cannot see the process; there `DIGIKAM_CHECK=none` is set, and you should simply avoid editing the same photo in both programs at the same moment.

## Sidecar file names

digiKam writes a photo's sidecar as `photo.jpg.xmp`, or as `photo.xmp` with its "compatible file name" option. ioPix reads either. New sidecars are written the default way unless you choose **Use photo.xmp** in **Settings › Editing**, or set `SIDECAR_COMPAT` on.

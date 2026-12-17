"""Who may call a route, declared on the route itself: `dependencies=[access.admin]` (or member, editor, editor_write,
signed_in, public). The server's middleware only works out who is asking and whether sign-in is required at all;
every API route carries one of these markers, and a test fails when one is missing, so a new route can never be
open to everyone by mistake. The markers come from iosuite_shared (app.json), with ioPix's read-only switch.

- public: anyone the sign-in rule lets in (reads for everyone, and routes that decide finer inside)
- signed_in: an account, a viewer included (its own settings; saved searches, which check for an editor inside)
- member: a member or more (their own favorites and albums; a viewer only looks)
- editor: an editor or admin (what belongs to the whole family whichever library is on screen: the People groups)
- editor_write: a change to that (refused for everyone in read-only mode)
- keeper: whoever keeps the library the request is for (iopix/libraries.py): an editor or admin for the family's
  library, its owner for a library of their own. Reads that are not for everyone: the change log, metadata, the trash
- keeper_write: a change to that library (refused for everyone in read-only mode)
- member_or_owner: a member or more for the family's library (their favourites and albums of its photos), and
  anyone in a library of their own
- admin: settings, maintenance, users, logs, backups
- admin_write: a library change only admins make (merging a library, repairing files)
- downloads: the zip downloads (/api/zip*): anyone while there are no accounts, then signed-in accounts
The image routes (/thumb, /preview, /face, /orig, /facecrop) are public: the sign-in rule alone decides.
"""
from iopix import auth, libraries


def keeps(user) -> bool:
    """Whether this account keeps the library the request is for: an editor or admin for the family's, and its
    owner for a library of their own (a request is only ever for the asker's own: main sets it)."""
    from iopix import users
    if libraries.current.get() == libraries.FAMILY:
        return users.can_write(user)
    return bool(user) and int(user["id"]) == libraries.current.get()


def has_own_library(user) -> bool:
    """Whether this is an account: each has a library of its own beside the family's."""
    from iopix import users
    return bool(users.is_signed_in(user) and user and user.get("id") is not None)


def _keeps(user, _request) -> bool:
    return keeps(user)


def _member_or_owner(user, _request) -> bool:
    from iopix import users
    return users.is_member(user) if libraries.current.get() == libraries.FAMILY else keeps(user)


def _downloads_allowed(user, _request) -> bool:
    from iopix import users  # zips re-encode and ship whole folders: once accounts exist they are for signed-in users
    return not users.any_users() or users.is_signed_in(user)

public = auth.access.public
signed_in = auth.access.signed_in
member = auth.access.member
editor = auth.access.editor
editor_write = auth.access.editor_write
keeper = auth.access.custom("keeper", _keeps, message="Editors only")
keeper_write = auth.access.custom("keeper", _keeps, message="Sign in as an editor to make changes.", write=True)
member_or_owner = auth.access.custom("member_or_owner", _member_or_owner,
                                     message="A viewer can only look; ask an admin to make you a member to keep your own.")
admin = auth.access.admin
admin_write = auth.access.admin_write
downloads = auth.access.custom("downloads", _downloads_allowed, message="Sign in to download photos")  # /api/zip*
declared = auth.access.declared

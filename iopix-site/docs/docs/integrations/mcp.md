# MCP server for AI assistants

ioPix is also an [MCP](https://modelcontextprotocol.io) server, so an AI assistant such as Claude can search and look
at your library through the running app. It is at `/pix/mcp` on the suite's port for MCP (8444), the same in every app
of the suite. Nothing extra is installed. **Every request signs in with an app password** (**Settings › Account › App
passwords**), sent as `Authorization: Bearer <app password>` or as HTTP Basic with your user name; without one it
answers 401, whether or not sign-in is required. The assistant then acts as that account.

It is **off by default**: a suite admin turns it on for ioPix under **Settings › Apps**. While it is off, `/pix/mcp`
answers 404. The suite also offers every app's tools at once, at the start page's `/mcp`: see
[AI assistants](https://iosuite.iothing.net/docs/run/assistants/) in the ioSuite guide.

## Library tools (read-only)

What the web app shows that account, read-only:

| Tool | Does |
| --- | --- |
| `library_overview` | totals and what the library holds |
| `search_photos` | every filter the web app has, plus `looks_like` text and `similar_to` a photo |
| `count_by` | counts grouped by year, person, tag, place, camera… |
| `get_photo` | everything about one photo (the file's path for admins) |
| `view_photo` | the picture itself, so the assistant can look at it |
| `list_people`, `list_tags`, `list_albums`, `list_places`, `list_app_albums` | the collections |
| `find_duplicates` | duplicate files |

Results carry links into ioPix, at the suite's address (or ioPix's own, `PUBLIC_URL`).

## Admin tools

These take an **admin's account** (the app password of an admin), because they reveal paths, log lines and settings or change the library:

`diagnostics`, `server_log`, `job_queue`, `photo_file`, `date_suggestions` (the year suggestions for undated photos, with their clues), `set_date_hint` (a folder's earliest and latest possible year), `place_suggestions` (where photos without a position were probably taken), `jersey_suggestions` (players for the shirt numbers read on unnamed people), `clothing_suggestions` (people probably present, by their clothes), `rotation_findings` (photos stored on their side or upside down), and `run_analysis` (start a background analysis, as Settings › AI does).

!!! warning "Treat an admin's app password as a secret"
    These tools change the library and reveal what is on the server. Give the assistant its own app password and
    revoke it (Settings › Account › App passwords) if it was ever shared.

## Connecting Claude

=== "Claude Code"

    ```
    claude mcp add --transport http iopix https://mcp.example.com/pix/mcp --header "Authorization: Bearer <app password>"
    ```

=== "Claude Desktop"

    Claude Desktop reaches custom connectors from the internet, so for a server at home use the `mcp-remote` bridge
    (needs Node.js). Edit `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`, Windows:
    `%APPDATA%\Claude\`) and restart Claude Desktop:

    ```
    {
      "mcpServers": {
        "iopix": {
          "command": "npx",
          "args": ["-y", "mcp-remote", "https://mcp.example.com/pix/mcp",
                   "--header", "Authorization: Bearer <app password>"]
        }
      }
    }
    ```

    Without HTTPS, use `http://<server>:8444/pix/mcp` and add `"--allow-http"` to the arguments.

=== "On the server (stdio)"

    ```
    iosuite mcp iopix --user NAME
    ```

    serves the same tools on stdio, as that account, from the program folder.

## Exposing it safely

Nothing on the MCP port answers without an app password, so it can sit behind the same reverse proxy as the pages,
with a name of its own (`mcp.example.com`). Reverse proxies must not buffer it, because it streams. See
[Reverse proxy and HTTPS](https://iosuite.iothing.net/docs/run/reverse-proxy/).

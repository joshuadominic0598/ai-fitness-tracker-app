# Native macOS app and your own agent

Blaze Athletics can run in its own macOS window, with a Dock icon and no browser tab. This mode replaces the built-in Qwen coach with an external-agent handoff. The existing browser version remains available.

## Install

Requires macOS 12+, Python 3.10+, and Apple's Command Line Tools (`xcode-select --install`). From the checkout:

```sh
python3 scripts/install_macos_app.py --pin --open
```

If `python3` is Apple's older Python, use an installed Python 3.10+ executable instead. The native journal uses the standard library and Apple's AppKit/WebKit; it does not need Ollama, API keys, Electron or the optional research/voice dependencies. The build is signed locally for this Mac, not distributed as a notarized installer.

The installer copies the journal engine into `~/Applications/Blaze Athletics.app`. It uses an existing checkout's `data/fitness.sqlite3` when present; otherwise it creates `~/Library/Application Support/Blaze Athletics/data`. `--data-dir PATH` selects another journal. Keep the selected Python installation available. Existing app bundles are backed up under `~/Library/Application Support/Blaze Athletics/previous-apps`.

## Log using AI

Select **Log using AI**, choose the date and task, add optional notes, then open your agent. The app copies a dated request with the exact local journal-tool command. It does not send a message or save an estimate automatically. Return to the app after the agent saves; it refreshes the journal when activated. Manual logging, goals, history, insights and exports remain available.

In **Settings → Your agent**, choose Codex, Claude or another agent and optionally paste an existing chat's app/HTTPS link. Preferences live only in the journal folder's ignored `desktop-agent.json`. No account IDs, private chat links or journal records ship with the source.

- **Codex / ChatGPT desktop:** blank link opens a new local Codex chat with the workspace and request prefilled. An existing `codex://threads/<id>` link reopens that chat; paste the copied request there. Neither action sends the request. See the [official deep-link reference](https://learn.chatgpt.com/docs/reference/commands#deep-links).
- **Claude Code or another terminal agent:** it can use the supplied local journal command with the same read/search/save rules.
- **Claude Desktop or an MCP-capable agent:** enable the local stdio journal MCP server in that agent first. The app's settings show a ready-to-copy configuration using the installed engine and your journal path. Opening Claude by itself does not grant access to the journal. See [Claude local MCP setup](https://modelcontextprotocol.io/docs/develop/connect-local-servers).

Claude opens via its HTTPS chat link or the system's default browser; no undocumented Claude app deep links or automatic message injection are used. Codex's documented app links open its desktop app. An external agent may process information remotely according to its own account/privacy settings; only the journal window and database run locally.

## Journal tools

The handoff request and settings provide the actual installed paths. From a checkout:

```sh
python3 src/fitness_tracker/journal_agent.py --data-dir ./data state --date 2026-01-15
python3 src/fitness_tracker/journal_agent.py --data-dir ./data catalog --query 'hammer curls'
python3 src/fitness_tracker/journal_agent.py --data-dir ./data save --confirm < approved-entries.json
python3 src/fitness_tracker/journal_agent.py --data-dir ./data mcp
```

Save input is `{"request_id":"4f963168-0b26-478a-89ad-89b81a0ae540","entries":[{"kind":"meal","data":{"date":"2026-01-15","description":"Example meal","protein":20,"low":15,"high":25,"calories":400}}]}`. Generate a new UUID for each logging intent and reuse it for retries. This prevents duplicate retries while allowing two identical meals or home sessions to be logged separately. For edits, each item also needs `id` and `fingerprint` from the current state. Workout updates must contain every existing exercise/set to preserve; the bridge refuses implicit same-day workout replacement and stale edits. Writes validate the entire batch and commit atomically.

Agents must read before writing, honor explicit logging authorization, ask about essential missing workout details, state food assumptions, preserve every set, and verify the saved entry. Analysis stays read-only. The stdio MCP server exposes `journal_state`, `search_exercises`, and `save_entries`; tool access and approval are controlled by the chosen agent client.

## Lifecycle and backups

Clicking the window's close button hides the window; click its Dock icon to reopen. Quit with Cmd+Q. The app starts a loopback-only journal server and stops the server it owns when quitting. It reuses a server only after verifying the app identity and journal identity, and selects another port if its preferred port is occupied. Cmd+R refreshes; Cmd+L opens Your agent; Cmd+E exports a journal backup.

For a complete backup, quit all app/browser instances using that journal, then copy the full data folder. Reinstalling the window does not delete the journal, conversations, pending drafts or agent settings.

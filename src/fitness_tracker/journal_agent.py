"""Local agent bridge. Read the journal, find exercise IDs, and validate explicit saves."""

import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path

sys.dont_write_bytecode = True  # Keep an installed app bundle's signed resources unchanged.

# Also runnable by its absolute path from any local agent workspace.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fitness_tracker.exercise_matching import rank_exercises  # noqa: E402
from fitness_tracker.store import CATALOG, Store, valid_date, validate  # noqa: E402


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def journal_state(store, day=None):
    if day:
        day = valid_date(day)
    entries = store.entries()
    return {
        "profile": store.profile(),
        "entries": [
            {
                **e,
                "fingerprint": fingerprint({k: v for k, v in e.items() if k not in ("id", "kind")}),
            }
            for e in entries
            if not day or e["date"] == day
        ],
    }


def save_entries(store, payload):
    entries = payload.get("entries") if isinstance(payload, dict) else None
    if not isinstance(entries, list) or not 1 <= len(entries) <= 30:
        raise ValueError("Supply an entries array with 1–30 kind/data objects.")
    try:
        request_id = str(uuid.UUID(payload.get("request_id", "")))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(
            "Supply a unique request_id UUID; reuse it only when retrying the same save."
        ) from None
    digest = fingerprint(entries)
    clean = []
    for e in entries:
        if not isinstance(e, dict):
            raise ValueError("Each entry needs kind and data.")
        clean.append((e, validate(e.get("kind"), e.get("data"))))
    saved = []
    touched = set()
    with store.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "CREATE TABLE IF NOT EXISTS agent_save_requests (id TEXT PRIMARY KEY, digest TEXT NOT NULL, response TEXT NOT NULL)"
        )
        cached = con.execute(
            "SELECT digest,response FROM agent_save_requests WHERE id=?", (request_id,)
        ).fetchone()
        if cached:
            if cached[0] != digest:
                raise ValueError("That request_id was used for different entries; use a new UUID.")
            previous = json.loads(cached[1])
            if not all(
                con.execute("SELECT 1 FROM entries WHERE id=?", (entry["id"],)).fetchone()
                for entry in previous["saved"]
            ):
                raise ValueError(
                    "An entry from that request was removed. Read the journal before submitting a new save."
                )
            return {**previous, "replayed": True}
        for e, data in clean:
            kind, identifier = e["kind"], e.get("id")
            rows = con.execute("SELECT id,kind,data FROM entries").fetchall()
            if identifier:
                original = next((r for r in rows if r[0] == identifier), None)
                if not original or original[1] != kind:
                    raise ValueError("The original entry is missing or changed category.")
                if (
                    not e.get("fingerprint")
                    or fingerprint(json.loads(original[2])) != e["fingerprint"]
                ):
                    raise ValueError(
                        "The entry changed. Read its current fingerprint before editing."
                    )
                if identifier in touched:
                    raise ValueError("Edit each entry once per request.")
            else:
                if kind == "workout" and any(
                    r[1] == kind and json.loads(r[2])["date"] == data["date"] for r in rows
                ):
                    raise ValueError(
                        "A gym workout exists on that date. Read and preserve it, then edit using its ID and fingerprint."
                    )
            result = store.save(kind, data, identifier, _con=con)
            saved.append(result)
            touched.add(result["id"])
        con.execute(
            "INSERT INTO agent_save_requests VALUES (?,?,?)",
            (request_id, digest, json.dumps({"saved": saved})),
        )
    return {"saved": saved}


def mcp(store):
    """Minimal newline-delimited stdio MCP transport; stdout is protocol-only."""
    tools = [
        {
            "name": "journal_state",
            "description": "Read saved fitness records and profile. Optional date is YYYY-MM-DD.",
            "inputSchema": {"type": "object", "properties": {"date": {"type": "string"}}},
            "annotations": {"readOnlyHint": True},
        },
        {
            "name": "search_exercises",
            "description": "Find exact exercise catalog IDs from a name.",
            "inputSchema": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            "annotations": {"readOnlyHint": True},
        },
        {
            "name": "save_entries",
            "description": "Save only user-requested logs or approved estimates. Supply a unique request_id UUID for each intent; reuse it for retries. Input: entries [{kind,data,id?,fingerprint?}]. Read first, preserve existing workout sets. Edits require ID and fingerprint from journal_state.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "request_id": {
                        "type": "string",
                        "description": "A new UUID for this save, reused on retries.",
                    },
                    "entries": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 30,
                        "items": {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string"},
                                "data": {"type": "object"},
                                "id": {"type": "string"},
                                "fingerprint": {"type": "string"},
                            },
                            "required": ["kind", "data"],
                        },
                    },
                },
                "required": ["entries", "request_id"],
            },
            "annotations": {
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
            },
        },
    ]
    for line in sys.stdin:
        request = {}
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                request = {}
                raise ValueError("Use a JSON-RPC object.")
            if "id" not in request:
                continue
            method = request.get("method")
            if method == "initialize":
                requested_version = request.get("params", {}).get("protocolVersion")
                supported_versions = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
                result = {
                    "protocolVersion": requested_version
                    if requested_version in supported_versions
                    else "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "blaze-journal", "version": "1.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": tools}
            elif method == "tools/call":
                params = request.get("params", {})
                args = params.get("arguments", {})
                name = params.get("name")
                try:
                    if name == "journal_state":
                        output = journal_state(store, args.get("date"))
                    elif name == "search_exercises":
                        ids = rank_exercises(args.get("query", ""), limit=12)
                        output = [
                            {"id": e["id"], "name": e["name"]} for e in CATALOG if e["id"] in ids
                        ]
                    elif name == "save_entries":
                        output = save_entries(store, args)
                    else:
                        raise ValueError("Unknown journal tool.")
                    result = {"content": [{"type": "text", "text": json.dumps(output)}]}
                except (ValueError, TypeError, AttributeError) as error:
                    result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
            else:
                raise ValueError("Unsupported method.")
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        except (ValueError, TypeError, AttributeError) as error:
            response = {
                "jsonrpc": "2.0",
                "id": request.get("id"),
                "error": {"code": -32602, "message": str(error)},
            }
        print(json.dumps(response), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    state = commands.add_parser("state", help="Read journal and edit fingerprints")
    state.add_argument("--date")
    catalog = commands.add_parser("catalog", help="Find exact exercise IDs")
    catalog.add_argument("--query", default="")
    save = commands.add_parser("save", help="Validate and save entries JSON from stdin")
    save.add_argument("--confirm", action="store_true", required=True)
    commands.add_parser("mcp", help="Serve tools to Codex or Claude over stdio")
    args = parser.parse_args()
    store = Store(args.data_dir)
    try:
        if args.command == "mcp":
            return mcp(store)
        if args.command == "state":
            result = journal_state(store, args.date)
        elif args.command == "catalog":
            result = (
                rank_exercises(args.query, limit=20)
                if args.query
                else [{"id": e["id"], "name": e["name"]} for e in CATALOG]
            )
        else:
            result = save_entries(store, json.load(sys.stdin))
        print(json.dumps(result))
    except (ValueError, TypeError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()

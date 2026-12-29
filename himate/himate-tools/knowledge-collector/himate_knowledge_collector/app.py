"""Standalone process entry point; all runtime dependencies are standard library."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from . import __version__
from .errors import CollectorError


ACTIONS = ("init", "status", "serve")
OPTIONS = {"action", "data_dir", "host", "port", "dashboard_origin"}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", message)


def default_data_dir():
    """Receiver state belongs to this application, independently of any client."""
    if os.name == "nt":
        parent = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return parent / "HiMate" / "UsageCollector" / "data"
    parent = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return parent / "himate" / "usage-collector"


def _input(filename):
    try:
        with Path(filename).open("r", encoding="utf-8-sig") as stream:
            raw = stream.read(65537)
        if len(raw.encode("utf-8")) > 65536:
            raise ValueError("Input exceeds 64 KiB")
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate input field")
                result[key] = value
            return result
        value = json.loads(raw, object_pairs_hook=unique)
    except (OSError, ValueError, UnicodeError) as error:
        raise CollectorError("COLLECTOR_INPUT_INVALID", "Input must be a readable JSON object file (at most 64 KiB)") from error
    if not isinstance(value, dict) or set(value) - OPTIONS:
        raise CollectorError("COLLECTOR_INPUT_INVALID", "Input accepts only action, data_dir, host, port and dashboard_origin")
    return value


def _options(argv):
    parser = Parser(description="Independent Knowledge usage receiver and read-only dashboard.")
    parser.add_argument("action", nargs="?", choices=ACTIONS)
    parser.add_argument("--input", metavar="FILE", help="Read receiver configuration, including an optional action")
    parser.add_argument("--data-dir", metavar="ABSOLUTE_PATH", help="Receiver database and private configuration directory")
    parser.add_argument("--host", help="Listen address for serve (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, help="Listen port for serve (default: 58980)")
    parser.add_argument("--dashboard-origin", help="Allow LAN dashboard reads on one HTTP(S) origin (default local only)")
    parser.add_argument("--json", action="store_true", help="Write a machine-readable result")
    parser.add_argument("--version", action="version", version="knowledge-collector " + __version__)
    args = parser.parse_args(argv)
    value = _input(args.input) if args.input else {}
    if args.action and "action" in value and args.action != value["action"]:
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", "Command action and input action disagree")
    action = args.action or value.get("action")
    if action not in ACTIONS:
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", "Choose init, status or serve, or provide action in --input")
    directory = args.data_dir if args.data_dir is not None else value.get("data_dir", str(default_data_dir()))
    if not isinstance(directory, str) or not directory.strip() or not Path(directory).expanduser().is_absolute():
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", "data_dir must be an absolute directory")
    host = args.host if args.host is not None else value.get("host", "127.0.0.1")
    port = args.port if args.port is not None else value.get("port", 58980)
    if not isinstance(host, str) or not host.strip() or type(port) is not int or not 0 <= port <= 65535:
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", "host must be a listen address and port must be between 0 and 65535")
    origin = args.dashboard_origin if args.dashboard_origin is not None else value.get("dashboard_origin")
    return action, Path(directory).expanduser(), host, port, origin


def _dispatch(action, directory, host, port, origin):
    from . import server

    if action == "init":
        return server.initialize(directory)
    if action == "status":
        return server.status(directory)
    receiver = server.create_server(directory, host=host, port=port, dashboard_origin=origin)
    try:
        scope = "LAN dashboard enabled" if origin else "local dashboard only"
        print(f"Knowledge usage collector is listening ({scope}).", file=sys.stderr, flush=True)
        receiver.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        receiver.server_close()
    return {"stopped": True}


def main(argv=None):
    action = None
    try:
        action, directory, host, port, origin = _options(sys.argv[1:] if argv is None else argv)
        value = {"schema_version": "1.0", "status": "ok", "action": action,
                 "data": _dispatch(action, directory, host, port, origin)}
    except CollectorError as error:
        value = {"schema_version": "1.0", "status": "error", "action": action,
                 "code": error.code, "message": error.message}
    except (OSError, sqlite3.Error, ValueError):
        value = {"schema_version": "1.0", "status": "error", "action": action,
                 "code": "COLLECTOR_UNAVAILABLE", "message": "Receiver could not start or access its local data; check the directory and listen address"}
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    return 0 if value["status"] == "ok" else 2

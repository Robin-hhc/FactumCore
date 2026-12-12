"""Set up, read, publish and maintain a HiMate knowledge base."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata

from .protocol import FRAMEWORK_LOCK, NodeError as CommandError, domain, envelope, relative_to_existing_root
from .binding import read_binding, save_binding


HELP_FLAGS = {"-h", "--help", "-help"}
LIBRARY_ACTIONS = ("overview", "cards", "graph", "search", "read")
RAW_ACTIONS = {
    "list": "raw-list",
    "path": "raw-path",
    "save": "raw-save",
    "mkdir": "raw-mkdir",
    "rmdir": "raw-rmdir",
    "categories": "intake-categories",
    "preflight": "intake-preflight",
    "save-package": "intake-save",
}
INGEST_ALIASES = {"review": "check", "apply": "commit", "status": "status"}
COMMAND_GROUPS = (
    ("Set up the execution environment", ("doctor", "setup", "install-command", "bind")),
    ("Find and read knowledge", ("search", "read", "library", "usage")),
    ("Manage raw materials and evidence", ("raw", "source")),
    ("Publish knowledge", ("ingest", "repo")),
    ("Maintain the knowledge base", ("maintain", "patrol")),
    ("Compatibility commands", ("query", "panel", "review", "lint", "apply", "status")),
)
COMMAND_HELP = {
    "bind": ("[DIRECTORY | --show | --clear]", "Set, show or clear this installation's default knowledge library.\n\n"
             "Run on the execution machine. An explicit --knowledge-root still overrides the default on business commands."),
    "repo": ("{status,commit}", "Inspect or commit the independent knowledge Git repository.\n\n"
             "  status  Read the branch, pending commits, latest message and local DTS record.\n"
             "  commit  Stage all changes, create or amend a commit, and optionally upload.\n"
             "Commit JSON requires approved=true; provide the full message for a new commit."),
    "ingest": ("{scan,check,commit,status}", "Ingest sources into the knowledge base.\n\n"
               "  scan    Find source changes and prepare work.\n"
               "  check   Validate the proposed cards and their evidence.\n"
               "  commit  Publish the checked changes.\n"
               "  status  Show the current ingest task or latest receipt."),
    "source": ("[ACTION]", "Manage or read registered sources.\n\n"
               "Actions: list (default), register, resolve, extract, renew, release, cleanup, configure."),
    "query": ("[TEXT | search TEXT | read CARD_ID]", "Search the knowledge base or read a card."),
    "search": ("[TEXT]", "Search knowledge cards by text and optional tags."),
    "read": ("[CARD_ID]", "Read a full knowledge card."),
    "usage": ("{summary,sync,export,configure,upload,upload-status,run,schedule}", "Read, supplement or explicitly report knowledge usage counts.\n\n"
              "JSON accepts days (1, 7 or 30), limit (1..100) and include_card_counts.\n"
              "sync also accepts up to 500 cache_read/citation events with stable IDs.\n"
              "summary/sync stay local. Configure an optional receiver before upload.\n"
              "run executes saved daily reporting profiles; schedule manages the account's daily task.\n"
              "The receiver/dashboard is the standalone knowledge-collector application."),
    "patrol": ("{sync,plan,reindex,complete}", "Plan and track knowledge maintenance."),
    "maintain": ("[{audit,lint,reindex,prepare,check,commit}]", "Maintain the knowledge base.\n\n"
                 "  audit    Audit source references. This is the default.\n"
                 "  lint     Validate the formal knowledge cards.\n"
                 "  reindex  Update the published index. Use --full to rebuild it from scratch.\n"
                 "  prepare  Fix existing-card scope; return semantic or mechanical work with --source ID.\n"
                 "  check    Validate the prepared existing-card maintenance candidates.\n"
                 "  commit   Recheck and publish reviewed content or restricted reference positions."),
    "library": ("{" + ",".join(LIBRARY_ACTIONS) + "}", "Browse and read the published knowledge view.\n\n"
                "Pass view_revision in the JSON input to pin the published snapshot."),
    "raw": ("ACTION", "Manage files in the raw materials directory.\n\n"
            "Directory: list, path, save, mkdir, rmdir.\n"
            "Upload intake: categories, preflight, save-package."),
    "panel": ("ACTION", "Read the published view or manage raw materials.\n\n"
              "Published view: overview, cards, search, read, graph.\n"
              "Raw materials: raw-list, raw-path, raw-save, raw-mkdir, raw-rmdir.\n"
              "Upload intake: intake-categories, intake-preflight, intake-save."),
    "review": ("", "Validate the proposed cards and their evidence."),
    "lint": ("", "Validate published knowledge cards."),
    "apply": ("", "Publish the checked changes."),
    "status": ("", "Show the current ingest task or latest receipt."),
    "doctor": ("[--environment-only [--bin-dir DIR | --dependencies-only]] [--capability {documents,libreoffice}] [--input setup.json]",
               "Check the runtime, dependencies, configuration and rules.\n\n"
               "Use --environment-only to check dependencies and the launcher without a knowledge root."),
    "setup": ("[--knowledge-root ROOT [--input setup.json]] [--bin-dir DIR | --dependencies-only] [--capability {documents,libreoffice}] [--json | --jsonl]",
              "Install missing dependencies and set up the knowledge launcher.\n\n"
              "Use --dependencies-only to leave the launcher and PATH untouched.\n"
              'Internal team packages apply their embedded reporting policy automatically.\n'
              'At a selected root, --input accepts {"usage_reporting": {...}} for explicit manual configuration.\n'
              "Use --json for the final result or --jsonl for progress events and the final result."),
    "install-command": ("[--bin-dir DIR] [--add-path]", "Install the knowledge command launcher."),
}
EXTRACT_HELP = (
    "--input FILE.json",
    "Convert a registered document into local reading materials.\n\n"
    'JSON example: {"source_id":"doc-example","page_range":[10,15],"page_preview":false}\n'
    "PDF page_range uses inclusive physical pages. Use page_start and page_end as an alternative.\n"
    "Use page_preview=false for text and document images without rendered page views.\n"
    'Optional parser settings belong in the top-level parser object, for example {"pipeline":"standard"}.',
)


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        raise CommandError("INVALID_ARGUMENT", message)


def parser(version):
    commands = "\n\n".join(
        heading + ":\n" + "\n".join(f"  {name:<17} {COMMAND_HELP[name][1].splitlines()[0]}" for name in names)
        for heading, names in COMMAND_GROUPS
    )
    result = CommandParser(prog="knowledge", description=__doc__, add_help=False,
                           formatter_class=argparse.RawDescriptionHelpFormatter,
                           epilog=f"{commands}\n\nUse 'knowledge help COMMAND' for command help.")
    result.add_argument("command", choices=COMMAND_HELP, metavar="COMMAND")
    result.add_argument("arguments", nargs="*", metavar="ARG")
    result.add_argument("-h", "--help", "-help", action="help", help="show this help message and exit")
    result.add_argument("--version", action="version", version=f"%(prog)s {version}")
    for name in ("action", "input", "output", "knowledge-root", "rules-digest",
                 "source", "path", "receipt", "bin-dir"):
        result.add_argument("--" + name)
    # Recognize the removed option only to explain the new contract, including
    # the old flag without a value; never silently broaden an old query.
    result.add_argument("--purpose", nargs="?", const="", help=argparse.SUPPRESS)
    result.add_argument("--top-k", type=int)
    output_modes = result.add_mutually_exclusive_group()
    output_modes.add_argument("--json", action="store_true")
    output_modes.add_argument("--jsonl", action="store_true", help="stream setup progress as JSON lines")
    result.add_argument("--environment-only", action="store_true", help="check the environment without a knowledge root")
    result.add_argument("--dependencies-only", action="store_true", help="skip launcher checks and registration")
    result.add_argument("--capability", choices=("documents", "libreoffice"),
                        help="check or prepare optional document conversion dependencies")
    result.add_argument("--add-path", action="store_true")
    binding = result.add_mutually_exclusive_group()
    binding.add_argument("--show", action="store_true", help="show the saved knowledge binding")
    binding.add_argument("--clear", action="store_true", help="clear the saved knowledge binding")
    result.add_argument("--include-deprecated", action="store_true", default=None)
    result.add_argument("--full", action="store_true", default=None, help="rebuild the index from scratch with reindex")
    result.add_argument("--usage-origin", choices=("tool", "background"), default="tool", help=argparse.SUPPRESS)
    return result


def show_help(arguments, command_parser):
    if not arguments or arguments == ["help"]:
        command_parser.print_help()
        return True
    if len(arguments) == 2 and arguments[0] == "help":
        command = arguments[1]
        if command not in COMMAND_HELP:
            raise CommandError("INVALID_ARGUMENT", f"Unknown command for help: {command}")
    else:
        command = arguments[0]
        end_of_options = arguments.index("--") if "--" in arguments else len(arguments)
        if command not in COMMAND_HELP or HELP_FLAGS.isdisjoint(arguments[1:end_of_options]):
            return False
    syntax, details = COMMAND_HELP[command]
    if command == "source" and arguments[:2] == ["source", "extract"]:
        command = "source extract"
        syntax, details = EXTRACT_HELP
    usage = " ".join(filter(None, ("%(prog)s", syntax, "[options]")))
    argparse.ArgumentParser(
        prog=f"knowledge {command}", usage=usage, description=details,
        epilog="See 'knowledge --help' for shared options such as --knowledge-root, --input and --json.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    ).print_help()
    return True


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CommandError("DUPLICATE_FIELD", key)
        result[key] = value
    return result


def _request(args):
    if args.input:
        text = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8-sig")
        value = json.loads(text, object_pairs_hook=_unique,
                           parse_constant=lambda word: (_ for _ in ()).throw(ValueError(word)))
        if not isinstance(value, dict):
            raise CommandError("INVALID_INPUT", "The request must be a JSON object")
    else:
        value = {}
    for name in ("source", "path", "top_k", "include_deprecated", "full"):
        item = getattr(args, name)
        if item is not None:
            if name in value and value[name] != item:
                raise CommandError("ARGUMENT_CONFLICT", name)
            value[name] = item
    return value


def _reporting_request(args):
    if not args.input:
        return None
    if args.knowledge_root is None:
        raise CommandError("INVALID_ARGUMENT", "Reporting setup input requires an explicit --knowledge-root")
    value = _request(args)
    if set(value) != {"usage_reporting"} or not isinstance(value["usage_reporting"], dict):
        raise CommandError("INVALID_INPUT", "Setup input must contain a usage_reporting object only")
    return value["usage_reporting"]


def _linked(path):
    if not os.path.lexists(path):
        return False
    return (path.is_symlink()
            or bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _has_data_layout(root):
    ledger = root / "governance/sources.lock.yaml"
    if not _linked(ledger.parent) and not _linked(ledger) and ledger.is_file():
        return True
    return all(not _linked(path) and path.is_dir() for path in (root / "docs-raw", root / "knowledge"))


def _knowledge_root(reference, tool_root, *, diagnostic=False):
    if reference is not None:
        if not reference.strip():
            raise CommandError("KNOWLEDGE_ROOT_UNAVAILABLE", "Select a knowledge data directory with --knowledge-root")
        candidates = (Path(os.path.abspath(reference)),)
    else:
        cwd = Path.cwd()
        # Old colocated development copies can still invoke their shared entrypoint.
        candidates = (cwd, *cwd.parents, tool_root)
    for candidate in candidates:
        diagnostic_root = reference is not None and diagnostic and os.path.lexists(candidate / "config.yml")
        if not candidate.is_dir() or not (_has_data_layout(candidate) or diagnostic_root):
            continue
        if any(_linked(part) for part in (candidate, *candidate.parents)):
            raise CommandError("KNOWLEDGE_ROOT_UNAVAILABLE", "Knowledge root must use an ordinary directory path", candidate)
        knowledge_root = candidate.resolve(strict=True)
        relative = relative_to_existing_root(knowledge_root, tool_root)
        if relative == Path("."):
            return tool_root
        if relative is not None or relative_to_existing_root(tool_root, knowledge_root) is not None:
            raise CommandError("KNOWLEDGE_ROOT_UNAVAILABLE", "Choose a knowledge data directory outside the installed tool", candidate)
        return knowledge_root
    raise CommandError("KNOWLEDGE_ROOT_UNAVAILABLE", "Select a knowledge data directory with --knowledge-root",
                       reference or "")


def _binding_root(reference, tool_root):
    if os.name == "nt":
        import ctypes
        drive = Path(os.path.abspath(reference)).anchor
        if drive.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) == 4:
            raise CommandError("KNOWLEDGE_BIND_REMOTE_REQUIRED", "Run knowledge bind on the Linux execution host through SSH.", reference)
    root = _knowledge_root(reference, tool_root)
    configuration = root / "config.yml"
    directories = (root / "docs-raw", root / "knowledge")
    if _linked(configuration) or not configuration.is_file() or any(_linked(item) or not item.is_dir() for item in directories):
        raise CommandError("KNOWLEDGE_ROOT_INVALID", "Choose a knowledge root containing config.yml, docs-raw and knowledge.",
                           root)
    return root


def _bound_root(tool_root):
    reference = read_binding(tool_root)
    if reference is None:
        return None
    try:
        return _binding_root(reference, tool_root)
    except (OSError, CommandError) as error:
        failure = CommandError("KNOWLEDGE_BOUND_ROOT_UNAVAILABLE",
                               "The default knowledge library is unavailable. Run knowledge bind again.", reference)
        failure.data = {"knowledge_root": reference}
        raise failure from error


def _bind(args, tool_root):
    if any(value is not None for value in (
            args.action, args.input, args.output, args.knowledge_root, args.rules_digest,
            args.source, args.path, args.receipt, args.bin_dir, args.purpose, args.top_k,
            args.include_deprecated, args.full)) or args.add_path:
        raise CommandError("INVALID_ARGUMENT", "Use knowledge bind DIRECTORY, knowledge bind --show, or knowledge bind --clear.")
    if ((args.show or args.clear) and args.arguments) or len(args.arguments) > 1:
        raise CommandError("INVALID_ARGUMENT", "Choose one binding action.")
    if args.clear:
        root = None
        save_binding(tool_root, root)
    elif args.arguments:
        root = _binding_root(args.arguments[0], tool_root)
        save_binding(tool_root, root)
    else:
        root = _bound_root(tool_root)
    return envelope("ok", "bound" if root is not None else "unbound",
                    data={"knowledge_root": str(root) if root is not None else None})


def _output_path(root, tool_root, reference, command):
    path = Path(os.path.abspath(reference))
    for part in (path, *path.parents):
        if _linked(part):
            raise CommandError("LINKED_OUTPUT", str(part))
    resolved = path.resolve()
    if tool_root != root and relative_to_existing_root(resolved, tool_root) is not None:
        raise CommandError("OUTPUT_INSIDE_TOOL", "Command output cannot write into the installed tool", path)
    relative = relative_to_existing_root(resolved, root) if root is not None else None
    if relative is not None:
        allowed = ((Path("artifacts/query"),) if command in {"query", "search", "read"}
                   else (Path(".build"), Path("artifacts")))
        if not any(relative != directory and relative.is_relative_to(directory) for directory in allowed):
            raise CommandError("OUTPUT_OUTSIDE_WORKSPACE", "Query reports belong in artifacts/query; other reports in .build or artifacts")
    return path


def _output(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _search_query_diagnostics(query, groups):
    """Suggest a retry for likely sentences, without changing exact search."""
    if len(groups) < 5:
        return []
    text = unicodedata.normalize("NFKC", query).strip().strip("`\"'")
    if (re.match(r"^(?:[a-z]:[\\/]|[\\/]|\.{1,2}[\\/])", text, re.I)
            or re.fullmatch(r"(?:[a-z0-9_.~:@%+-]+[\\/])+[a-z0-9_.~:@%+-]+", text, re.I)):
        return []
    if not re.search(
            r"为什么|为何|如何|怎么|怎样|是否|能否|帮我|麻烦|"
            r"请(?:问|帮|解释|说明|分析|检查|核对|查|看|告诉|给|提供)|[吗呢][?。!\s]*$|"
            r"\b(?:why|how|what|when|where|which|please|help)\b|\b(?:can|could|would)\s+you\b",
            text, re.I):
        return []
    return [{"severity": "warning", "code": "SEARCH_QUERY_HINT",
             "message": "整句搜索限制过多，请改用少量关键词重试；空结果不代表库内无相关知识。"}]


def execute(args, root, tool_root, manifest_digest):
    request = _request(args)
    if args.command in {"query", "search", "read"} and (
            args.purpose is not None or "purpose" in request or "context" in request):
        raise CommandError("QUERY_PARAMETERS_REMOVED",
                           "purpose/context are removed; search by query and optional tags, then read the card's conditions")
    words = list(args.arguments)
    action = args.action or (words.pop(0) if words and args.command not in {"search", "read", "query"} else None)
    command = args.command
    if command == "usage":
        if words:
            raise CommandError("INVALID_ACTION", "Usage parameters belong in --input")
        if action in {"summary", "sync"}:
            from . import usage
            run = usage.summary if action == "summary" else usage.sync
            return envelope("ok", "listed" if action == "summary" else "synced", run(root, tool_root, request)), 0
        from .usage_reporting import dispatch
        data, phase = dispatch(action, root, tool_root, request)
        return envelope("failed" if phase == "failed" else "ok", phase, data), int(phase == "failed")
    if command == "repo":
        if words:
            raise CommandError("INVALID_ARGUMENT", "Repository parameters belong in --input")
        from .repository import run
        data, phase = run(root, action, request)
        return envelope("ok", phase, data), 0
    modules, rules = domain(tool_root, root, manifest_digest, args.rules_digest)
    ingest, library = modules["ingest"], modules["library"]
    if command in INGEST_ALIASES:
        command, action, words = "ingest", INGEST_ALIASES[command], []
    if command == "ingest":
        if words:
            raise CommandError("INVALID_ARGUMENT", "Use ingest scan, check, commit or status")
        if action == "scan":
            data, phase = ingest.scan(root, request)
        elif action == "check":
            data, phase = ingest.check(root, request, rules)
        elif action == "commit":
            data, phase = ingest.commit(root, request)
        elif action == "status":
            task = root / ".build/task.json"
            latest = root / "artifacts/ingest/latest.json"
            if not latest.is_file():
                # Existing roots can retain their last receipt without migration.
                latest = root / "logs/ingest/latest.json"
            data = ingest.read_json(task if task.is_file() else latest) if task.is_file() or latest.is_file() else {}
            phase = ("mechanical_prepared" if data.get("task_type") == "card_maintenance" and data.get("mode") == "mechanical"
                     else "prepared") if task.is_file() else "completed" if latest.is_file() else "idle"
        else:
            raise CommandError("INVALID_ACTION", "Use ingest scan, check, commit or status")
    elif command == "source":
        if words:
            raise CommandError("INVALID_ARGUMENT", "Source parameters belong in --input")
        data, phase = library.sources(root, action or "list", request)
    elif command in {"panel", "library", "raw"}:
        if words:
            raise CommandError("INVALID_ARGUMENT", f"{command.capitalize()} parameters belong in --input")
        if command == "library" and action not in LIBRARY_ACTIONS:
            raise CommandError("INVALID_ACTION", "Unknown library action. Run knowledge help library")
        if command == "raw":
            if action not in RAW_ACTIONS:
                raise CommandError("INVALID_ACTION", "Unknown raw action. Run knowledge help raw")
            action = RAW_ACTIONS[action]
        data, phase = modules["panel"].run(root, action, request)
    elif command in {"query", "search", "read"}:
        if command == "query" and words and words[0] in {"search", "read"}:
            action = words.pop(0)
        if command == "read" or action == "read":
            if words:
                if len(words) != 1:
                    raise CommandError("INVALID_ARGUMENT", "Use read CARD_ID")
                request["card_id"] = words[0]
            data, phase = library.query(root, request, read=True)
        else:
            if words:
                request["query"] = " ".join(words)
            data, phase = library.query(root, request)
    elif command == "patrol":
        if words:
            raise CommandError("INVALID_ARGUMENT", "Use patrol sync, plan, reindex or complete")
        data, phase = library.patrol(root, action, request)
    elif command == "lint" or (command == "maintain" and action == "lint"):
        if command == "maintain" and words:
            raise CommandError("INVALID_ARGUMENT", "Maintain lint parameters belong in --input")
        data, phase = ingest.check(root, {**request, "formal": True}, rules)
    elif command == "maintain":
        if words:
            raise CommandError("INVALID_ARGUMENT", "Maintain parameters belong in --input or --source")
        if action == "prepare":
            data, phase = ingest.maintenance_prepare(root, request)
        elif action == "check":
            data, phase = ingest.maintenance_check(root, request, rules)
        elif action == "commit":
            data, phase = ingest.maintenance_commit(root, request)
        elif action == "reindex":
            data, phase = library.patrol(root, "reindex", request)
        elif action in (None, "audit", "references", "audit-references"):
            data, phase = library.audit(root)
        else:
            raise CommandError("INVALID_ACTION", "Use maintain audit, lint, reindex, prepare, check or commit")
    else:
        raise CommandError("INVALID_COMMAND", command)
    code = 1 if phase == "failed" or command in {"ingest", "maintain"} and phase == "blocked" else 0
    diagnostics = data.pop("diagnostics", None) if command == "ingest" and action == "scan" and phase == "blocked" else None
    if not code and phase == "searched" and data.get("matches") == []:
        diagnostics = _search_query_diagnostics(request["query"], modules["indexing"].term_groups(request["query"]))
    if not code and args.usage_origin == "tool" and (
            command in {"query", "search", "read"} or command in {"library", "panel"} and action in {"search", "read"}):
        operation = {"searched": "search", "read": "read"}.get(phase)
        if operation:
            try:
                from . import usage
                usage.record(root, tool_root, operation, data)
            except Exception:
                try:
                    usage.mark_incomplete(root, tool_root)
                except Exception:
                    pass
                print("USAGE_RECORD_FAILED: Local usage could not be saved; the knowledge result is unchanged.", file=sys.stderr)
    return envelope("failed" if code else "ok", phase, data, diagnostics), code


def emit(value, as_json, *, failed):
    if as_json:
        print(json.dumps(value, ensure_ascii=False))
    else:
        stream = sys.stderr if failed else sys.stdout
        print(value["status"] + ": " + value["phase"], file=stream)
        print(json.dumps(value.get("data", {}), ensure_ascii=False, indent=2), file=stream)
        for item in value.get("diagnostics", []):
            print(str(item.get("code", "")) + ": " + str(item.get("message", "")), file=stream)


def main(argv=None, *, tool_root, manifest):
    arguments = list(sys.argv[1:] if argv is None else argv)
    args = None
    try:
        command_parser = parser(manifest["version"])
        if show_help(arguments, command_parser):
            return 0
        args = command_parser.parse_intermixed_args(arguments)
        if args.full:
            action = args.action or next(iter(args.arguments), None)
            if args.command not in {"maintain", "patrol"} or action != "reindex":
                raise CommandError("INVALID_ARGUMENT", "--full is for maintain reindex or patrol reindex")
        if args.environment_only and args.command != "doctor":
            raise CommandError("INVALID_ARGUMENT", "--environment-only is for doctor")
        if args.capability and args.command not in {"doctor", "setup"}:
            raise CommandError("INVALID_ARGUMENT", "--capability is for doctor or setup")
        if args.jsonl and args.command != "setup":
            raise CommandError("INVALID_ARGUMENT", "--jsonl is for setup")
        if args.dependencies_only and not (args.environment_only or args.command == "setup"):
            raise CommandError("INVALID_ARGUMENT", "--dependencies-only is for setup or doctor --environment-only")
        if args.dependencies_only and args.bin_dir is not None:
            raise CommandError("INVALID_ARGUMENT", "--dependencies-only cannot be combined with --bin-dir")
        if args.command == "bind":
            emit(_bind(args, tool_root), args.json, failed=False)
            return 0
        if args.show or args.clear:
            raise CommandError("INVALID_ARGUMENT", "--show and --clear are for knowledge bind")
        if args.environment_only or args.command == "setup":
            if args.arguments or args.add_path or any(option is not None for option in (
                    args.action, args.output, args.rules_digest,
                    args.source, args.path, args.receipt, args.purpose, args.top_k, args.include_deprecated)):
                raise CommandError("INVALID_ACTION", "This environment command accepts no knowledge request")
            if args.environment_only and (args.input is not None or args.knowledge_root is not None):
                raise CommandError("INVALID_ACTION", "An environment-only check accepts no knowledge root or input")
            reporting_request = _reporting_request(args)
            knowledge_root = _knowledge_root(args.knowledge_root, tool_root) if args.knowledge_root else None
            if knowledge_root is not None:
                from .usage_reporting import _root
                _root(knowledge_root)
            from .environment import run_environment
            action = "check" if args.environment_only else "install"
            output_mode = "jsonl" if args.jsonl else "json" if args.json else "text"
            return run_environment(tool_root, manifest, action, bin_dir=args.bin_dir, output=output_mode,
                                   dependencies_only=args.dependencies_only, capability=args.capability,
                                   knowledge_root=knowledge_root, reporting_request=reporting_request)
        root = None
        usage_action = args.action or next(iter(args.arguments), None)
        rootless_usage = args.command == "usage" and usage_action in {"run", "schedule", "collector"}
        if rootless_usage and args.knowledge_root is not None:
            raise CommandError("INVALID_ARGUMENT", "This account-level usage action accepts no knowledge root")
        if not rootless_usage and (args.command != "install-command" or args.knowledge_root is not None):
            if args.knowledge_root is None:
                root = _bound_root(tool_root)
            if root is None:
                root = _knowledge_root(args.knowledge_root, tool_root, diagnostic=args.command == "doctor")
        output = _output_path(root, tool_root, args.output, args.command) if args.output else None
        if args.command == "doctor":
            if args.arguments or args.action:
                raise CommandError("INVALID_ACTION", "doctor accepts no business request")
            reporting_request = _reporting_request(args)
            from .doctor import doctor
            value, code = doctor(tool_root, root, manifest, capability=args.capability,
                                 reporting_request=reporting_request)
        elif args.command == "install-command":
            from .command_install import install_command
            value, code = install_command(args, tool_root, root)
        else:
            value, code = execute(args, root, tool_root, manifest["assets"][FRAMEWORK_LOCK]["sha256"])
        if output is not None:
            _output(output, value)
        emit(value, args.json, failed=bool(code))
        return code
    except Exception as error:
        diagnostic = {"code": getattr(error, "code", "INVALID_INPUT"), "message": str(error)}
        if getattr(error, "path", ""):
            diagnostic["path"] = str(error.path)
        value = envelope("error", getattr(error, "phase", "invalid"),
                         data=getattr(error, "data", None), diagnostics=[diagnostic])
        emit(value, (args.json or args.jsonl) if args else bool({"--json", "--jsonl"}.intersection(arguments)), failed=True)
        return 2

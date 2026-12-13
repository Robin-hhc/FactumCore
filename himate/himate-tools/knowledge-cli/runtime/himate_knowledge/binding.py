"""The default library remembered by this Knowledge installation."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .execution import managed_home
from .protocol import NodeError


def _binding_file(tool_root):
    return managed_home(tool_root) / "state" / "binding.json"


def read_binding(tool_root):
    path = _binding_file(tool_root)
    try:
        if path.is_symlink():
            raise ValueError("Linked binding file")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or set(value) != {"knowledge_root"}:
            raise ValueError("Expected a binding record")
        root = value["knowledge_root"]
        if not isinstance(root, str) or "\0" in root or not Path(root).is_absolute():
            raise ValueError("Expected an absolute knowledge root")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise NodeError("KNOWLEDGE_BINDING_INVALID", "Cannot read the default knowledge library. Run knowledge bind again.",
                        path) from error
    return root


def save_binding(tool_root, root):
    path = _binding_file(tool_root)
    temporary = None
    try:
        if root is None:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".binding-", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({"knowledge_root": str(root)}, stream, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, path)
    except OSError as error:
        raise NodeError("KNOWLEDGE_BINDING_SAVE_FAILED", "Cannot save the default knowledge library.", path) from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

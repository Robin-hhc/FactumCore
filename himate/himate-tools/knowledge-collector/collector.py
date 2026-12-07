#!/usr/bin/env python3
"""Start the independent usage receiver from this directory or a copied release."""

from pathlib import Path
import sys

# -I intentionally omits the script directory. Load only this distribution's
# package; no Knowledge CLI, MCP, site package or repository path is required.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from himate_knowledge_collector.app import main


if __name__ == "__main__":
    raise SystemExit(main())

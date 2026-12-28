"""Helpers shared by the test modules."""

import atexit
import json
import shutil
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEED = PROJECT_ROOT / "data" / "demo.json"


def write_empty_library(path: Path) -> None:
    """Write the seed's subjects and folders without its documents.

    Tests add the documents they need, so the starter documents that ship
    in the seed can change without touching them.
    """
    library = json.loads(SEED.read_text("utf-8"))
    library["materials"] = []
    path.write_text(
        json.dumps(library, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )


# A seed for servers started by the tests: CS_PORTAL_SEED_FILE points here
# unless a test asks for the real one.
_directory = Path(tempfile.mkdtemp(prefix="portal-test-seed-"))
atexit.register(shutil.rmtree, _directory, ignore_errors=True)
EMPTY_SEED = _directory / "seed.json"
write_empty_library(EMPTY_SEED)

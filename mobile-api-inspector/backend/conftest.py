import os
import sys
import tempfile
from pathlib import Path

# Tests never touch the real database, capture spool, settings or reports under ./data.
_test_root = Path(tempfile.mkdtemp(prefix="mapi-tests-"))
os.environ["MAPI_DATA_DIR"] = str(_test_root / "data")

backend_root = Path(__file__).resolve().parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

from pathlib import Path
import os


# backend/
BACKEND_ROOT = Path(__file__).resolve().parents[2]

# backend/data/
DATA_DIR = Path(os.getenv("SOGAVKG_DATA_DIR", str(BACKEND_ROOT / "data"))).expanduser()

# An optional deployment-level default. Product flows should supply a source
# explicitly; the bundled sample database is not a platform assumption.
_sqlite_db_path = os.getenv("SQLITE_DB_PATH")
SQLITE_DB_PATH = Path(_sqlite_db_path).expanduser() if _sqlite_db_path else None

# Platform metadata (source profiles and ingestion-job history), distinct from
# any customer/source database being ingested.
PLATFORM_STATE_DB_PATH = Path(
    os.getenv("PLATFORM_STATE_DB_PATH", str(DATA_DIR / "platform_state.db"))
).expanduser()

# uip/semantic/mappings/
PROJECT_ROOT = BACKEND_ROOT.parent

MAPPING_DIR = (
    PROJECT_ROOT
    / "semantic"
    / "mappings"
)
PROJECT_MAPPING_ROOT = Path(os.getenv("SOGAVKG_PROJECT_MAPPING_DIR", str(PROJECT_ROOT / "semantic" / "projects"))).expanduser()

# Uploaded preflight files are kept separately from active project sources and
# are never included in graph queries until a later, explicit publish step.
PROJECT_IMPORT_ROOT = Path(os.getenv("SOGAVKG_PROJECT_IMPORT_DIR", str(DATA_DIR / "project_imports"))).expanduser()

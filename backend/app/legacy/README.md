# Archived query paths

The active AI retrieval entry point is `POST /query/ask`. It is being
standardized on adaptive, executor-validated steps.

The following public endpoints were removed because they bypassed that
orchestration model:

- `POST /query/`: direct one-shot `SemanticQuery` execution.
- `POST /query/plan/static`: caller-supplied complete static plans.

## Remaining Neo4j compatibility surface

The active Builder, projected graph, and AI retrieval flows do not require
Neo4j. The following code remains in place only so an existing deployment can
retire it deliberately rather than losing its old data path without warning:

- `POST /query/ingest` and `GET /query/ingest/{job_id}`: the former
  SQLite-to-Neo4j import job. The current replacement is Builder publication
  plus the read-only source projection endpoints.
- `GET /query/graph/stats`, `GET /query/graph/data`, and
  `POST /query/graph/deactivate`: Neo4j-only graph administration endpoints.
- `services/query_service.py`, `semantic/cypher_query_builder.py`, and the
  corresponding compatibility tests: legacy Cypher query execution.
- `frontend/src/pages/IngestPage.jsx` and `frontend/src/SemanticGraph.jsx`:
  unmounted legacy UI files retained as reference; current routes use
  `ProjectedGraph` / `LazyProjectedGraph` instead.

Before physically moving or deleting these files, remove the listed endpoints
from any external client and retire the Neo4j compatibility tests. The active
source-backed path is intentionally isolated from them.

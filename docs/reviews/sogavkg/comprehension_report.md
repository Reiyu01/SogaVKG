# Stage 6 · Comprehension Test

## What this proposes

SogaVKG gives teams a project workspace for turning tables from different systems into a browsable knowledge graph. Users define which source rows become entities, which columns become properties, and which keys create relationships. They can explore the resulting graph, ask natural-language questions, and use document extraction or automation to extend their workflows.

## How the existing system works, per this document

The React workspace calls FastAPI using a cookie session, while external integrations use project API keys. Builder saves the active Mapping as project YAML and records versions in platform SQLite. The graph and query services use that YAML to read source data through adapters, and source freshness depends on adapter caches or snapshots. Document publication registers extracted rows as a project source, and a separate worker uses platform state to pick up scheduled and data-change automation runs.

1. **Major — Lines 121–147 and 247–255, when Mapping changes go live.** The core diagram places validation, preview, and release before projection, which suggests that confirmation activates a Mapping. The risk table at line 91 explains that queries can pick up the saved YAML before confirmation and keep using it after cancellation or failure. Carry that distinction into the core diagram and the publishing instructions so readers know when their changes take effect.
2. **Major — Lines 151–181, first backend startup.** The quick-start block copies `.env` and immediately starts Uvicorn. The required first-start administrator settings appear later under production setup, so a local developer following the numbered steps can miss them. The development command also invokes generic `python3` immediately after specifying Python 3.12. Put the administrator settings before the launch command and select the required Python version explicitly.
3. **Major — Lines 47, 115, and 147, Identity Mapping.** The definition says that entities from two sources represent the same concept, but the example names two key fields. A reader cannot tell whether alignment connects entity types, matches records with equal key values, or does both, or what that means for nodes in the projected graph. Add one example showing what a reader sees after aligning two sources.
4. **Nit — Lines 116, 129, and 253–255, structured queries.** The overview names structured conditions as a way to query data, but the capabilities and operating instructions only identify graph browsing and natural-language queries. Name the entry point for structured queries or link directly to its usage instructions.

[Reviewed blueprint](../../../README.md)

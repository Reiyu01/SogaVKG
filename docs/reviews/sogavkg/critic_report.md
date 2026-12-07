# Stage 7 · Critic Review

Target: [SogaVKG repository blueprint](../../../README.md). Design and Structural each reported reviewing the full target and the 33-file baseline. The feature specification standard was used to assess current contracts and gaps. A current-state blueprint has no proposed work breakdown.

## Design

| Ref | Severity | Finding |
| --- | --- | --- |
| DC01 | Blocker | Cookie AI authorization and execution can resolve different projects. Bind both to the same authorized project before model or source work. [Authorization](../../../backend/app/api/auth.py#L309) · [Execution](../../../backend/app/api/query.py#L210) |
| DC02 | Major | Search, lists and edits may expose entire source rows. Enforce the contract for projected properties on all response paths. [Projection](../../../backend/app/services/graph_projection.py#L323) · [Edit response](../../../backend/app/api/query.py#L356) |
| DC03 | Major | Validation and preview have different coverage. Project validation checks structure. Affected mode checks columns. Neither performs the full quality scan associated with preview. [Validation](../../../backend/app/api/builder.py#L748) · [Preview](../../../backend/app/api/builder.py#L827) |
| DC04 | Major | Affected preview can fail on a relationship chain when its set of adapter dependencies is shallower than its iteration scope. [Scope](../../../backend/app/api/builder.py#L664) · [Quality preview](../../../backend/app/services/data_quality.py#L16) |
| DC05 | Major | Null keys after source paging can hide later graph nodes. [Graph pagination](../../../backend/app/services/graph_projection.py#L135) |
| DC06 | Major | Page-number HTTP JSON requests can differ from the page size used to calculate offsets. [JSON pagination](../../../backend/app/adapters/http_json_source_adapter.py#L334) |
| DC07 | Major | The query audit can attach a version that was never used by execution. [Query audit](../../../backend/app/api/query.py#L169) |
| DC08 | Major | The legacy adaptive tests mock a retired model path. Exercise both current query entry points with a controlled model. [Existing test](../../../backend/tests/test_adaptive_entrypoint.py#L15) · [Current query](../../../backend/app/services/nl_query_graph.py#L702) |
| DC09 | Major | The blueprint does not explain decision criteria for live projection or its expected freshness and capacity bounds. Preserve known rationale and identify missing historical evidence. [System overview](../../../README.md#system-overview) · [Legacy projection](../../../legacy/README.md) |

## Structural

| Ref | Severity | Finding |
| --- | --- | --- |
| ST01 | Major | Concurrent review and publish can regress document run state or duplicate rows. Record atomic transition expectations. [Review](../../../backend/app/api/pipelines.py#L312) · [Publish](../../../backend/app/api/pipelines.py#L337) |
| ST02 | Major | Source activation, version save and job completion commit independently. Explain how clients observe and recover partial publication. [Builder publication](../../../backend/app/api/builder.py#L2666) |
| ST03 | Major | Document nodes, required order, review/publish states and version-restore effects need a single contract. [Pipeline validation](../../../backend/app/api/pipelines.py#L65) · [Restore](../../../backend/app/api/builder.py#L840) |
| ST04 | Major | API reference omits the browser's usual affected scope and suggests full data validation. [API reference](../../../docs/API_SPEC.md#mapping驗證預覽及發布) · [Browser request](../../../frontend/src/pages/BuildPage.jsx#L928) |
| ST05 | Major | Global side-effect inventory omits read-time migration and deletion of managed project data. [Read-time migration](../../../backend/app/api/query.py#L51) · [Delete project](../../../backend/app/api/builder.py#L548) |
| ST06 | Major | Existing API documentation contradicts its own scopes and the Webhook has its own token boundary. [API scopes](../../../docs/API_SPEC.md#外部系統整合) · [Webhook](../../../backend/app/api/automation_flows.py#L287) |
| ST07 | Nit | Root verification and directory descriptions repeat. The legacy dependency statement omits the transitive LangGraph lock entry. [Root README](../../../README.md) · [Lock file](../../../backend/requirements.lock.txt#L587) |

## Style findings traced to source

| Ref | Severity | Finding |
| --- | --- | --- |
| SY01 | Major | Tool failure can appear as a green no-match result. [Result display](../../../frontend/src/pages/AskPage.jsx#L55) |
| SY02 | Major | A job polling failure can leave stale completion state and skip subsequent UI actions. [Polling](../../../frontend/src/pages/BuildPage.jsx#L746) |
| SY03 | Nit | Graph fetch failures, empty results and successful retries share state. [Graph list state](../../../frontend/src/LazyProjectedGraph.jsx#L321) |
| SY04 | Major | Build confirmation says that it creates nodes, while the UI already wrote the active Mapping and publication stores a version. State that timing at the confirmation boundary. [Confirmation](../../../frontend/src/pages/BuildPage.jsx#L918) |
| SY05 | Major | The local-cache inventory omits Builder drafts and prior chat content forwarded in follow-up requests. [Builder draft](../../../frontend/src/pages/BuildPage.jsx#L346) · [Follow-up request](../../../frontend/src/pages/AskPage.jsx#L100) |
| SY06 | Major | Existing API reference conflicts with runtime key scope, creator-level key management, AI budgets, SSE response and neighbor limits. [API reference](../../../docs/API_SPEC.md) · [Key handlers](../../../backend/app/api/auth.py#L214) · [Stream](../../../backend/app/api/query.py#L220) |
| SY07 | Nit | The CLI help promises completed batches cannot rerun, while rebuilding from the manifest can append them. [CLI help and resume](../../../tools/bulk_auto_build.py#L654) |
| SY08 | Major | Direct API development instructions mix localhost and 127.0.0.1 with a Lax session cookie. The Vite proxy or matching hostnames provide a usable development path. [Quick start](../../../README.md#快速開始) · [Cookie](../../../backend/app/api/auth.py#L111) |
| SY09 | Major | Source instructions use an outdated menu label and the Sources page's blanket read-only wording conflicts with graph writeback for eligible sources. [Sources page](../../../frontend/src/pages/SourcesPage.jsx#L65) · [Graph writeback policy](../../../backend/app/services/graph_projection.py#L102) |

The initial Style turn was interrupted by a usage limit. Its source-backed findings were checked and included above. The fresh-context retry completed after inspecting the target and all 33 baseline files.

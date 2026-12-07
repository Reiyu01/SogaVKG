# Stage 5 · Initial Zoom Out Review

Target: [SogaVKG repository blueprint](../../../README.md). Reviewers worked in separate conversation contexts. Zoom Out reported inspecting 32 baseline paths, and Inventive Catalyst reported reviewing all 33. Long source files were read around relevant call paths.

## Zoom Out findings

| Ref | Severity | Finding and required guarantee |
| --- | --- | --- |
| Z01 | Blocker | Graph lists and search return source rows that include unmapped fields. Select the response fields at a shared output boundary. [Graph list](../../../backend/app/services/graph_projection.py#L323) · [Graph search](../../../backend/app/services/graph_projection.py#L168) |
| Z02 | Blocker | A copied resource upload is marked applied despite missing adapter configuration. Its upload metadata also misses the source binding used by deletion guards. Verify the adapter and register the dependency as part of applying the resource. [Resource application](../../../backend/app/api/resource_library.py#L627) · [Adapter](../../../backend/app/adapters/source_adapter.py#L532) |
| Z03 | Major | Resource application writes files and sources before conflict checks, then passes a stale merge into a locked full replacement. Perform preflight first and serialize or compare the complete read-modify-write cycle. [Resource application](../../../backend/app/api/resource_library.py#L617) · [Mapping replacement](../../../backend/app/services/mapping_service.py#L225) |
| Z04 | Major | Prepared-dataset packages retain source-project identifiers. The recipient cannot rebind them through exact descriptor matching. Define supported package source types and destination rebinding. [Save package](../../../backend/app/api/resource_library.py#L528) · [Match sources](../../../backend/app/api/resource_library.py#L640) |
| Z05 | Major | Two requests can both publish the same reviewed run. Bind publication and approved rows to stable operation identities. [File publication](../../../backend/app/api/pipelines.py#L337) |
| Z06 | Major | Preview, confirmation, query execution and query audit can each refer to a different Mapping revision. Carry the exact revision between stages and record what actually ran. [Build UI](../../../frontend/src/pages/BuildPage.jsx#L940) · [Query setup](../../../backend/app/api/query.py#L129) · [Query audit](../../../backend/app/api/query.py#L169) |
| Z07 | Major | Case-sensitive conflict checks allow two entities that map to the same lowercase filename. Enforce one storage identity at each write boundary. [Builder](../../../backend/app/api/builder.py#L2488) · [Mapping filenames](../../../backend/app/services/mapping_service.py#L255) |
| Z08 | Major | Filtering null primary keys after paginating can hide the remainder of a graph table. Continue from the raw scan cursor or filter before slicing. [Pagination](../../../backend/app/services/graph_projection.py#L135) |

## Inventive Catalyst findings

| Ref | Severity | Finding, viable invariant and cost |
| --- | --- | --- |
| C01 | Major | Saving incomplete edits can invalidate an enabled flow and stop the shared scheduler. Keep the active definition validated and isolate bad records. Requires revision state or explicit replacement validation and a repair path. [Save flow](../../../backend/app/api/automation_flows.py#L208) · [Scheduler](../../../backend/app/repositories/platform_state.py#L1564) |
| C02 | Major | An inactive branch can execute external actions with empty input. Distinguish branch activation from a deliberate run-once action. Requires migration coverage for existing zero-row workflows. [Branch output](../../../backend/app/services/automation_executor.py#L290) · [External actions](../../../backend/app/services/automation_executor.py#L344) |
| C03 | Major | Run history can lose outcomes of individually successful external actions. Persist action intent and outcome and reconcile ambiguous delivery. Adds writes and provider-specific handling. [External actions](../../../backend/app/services/automation_executor.py#L344) · [Worker outcome](../../../backend/app/workers/automation_worker.py#L70) |
| C04 | Major | Approval commits before resume, which can load a changed definition. Bind continuation to the reviewed definition and persist it with the decision. Requires revision retention or a way to supersede approval. [Approval handler](../../../backend/app/api/automation_flows.py#L374) · [Resume logic](../../../backend/app/services/automation_executor.py#L167) |
| C05 | Major | Schedule advancement precedes execution and lacks a durable occurrence or overlap rule. Pair each claimed occurrence with recoverable state. Adds backlog and lease management. [Scheduler](../../../backend/app/repositories/platform_state.py#L1564) · [Worker](../../../backend/app/workers/automation_worker.py#L94) |
| C06 | Major | The first 500 rows can yield false deletions, and advancing the snapshot early can lose deltas. Use authoritative deletion evidence and persist the delta before the checkpoint. Adds source reads or feed support. [Snapshot comparison](../../../backend/app/workers/automation_worker.py#L55) |
| C07 | Major | Sheets can replay a committed build before its resume guard. Use stable operation IDs and reconcile ambiguous receipts in all modes. Requires retention and partial-write recovery. [Sheets retry](../../../tools/bulk_auto_build.py#L195) · [Receipt handling](../../../backend/app/api/builder.py#L1434) |

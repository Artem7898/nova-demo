# Scenario map

Each card runs the installed package against a bounded example. The Python tab shows
the key operations and a runnable Django shell call with default inputs. Temporary
catalog rows belong to the scenario and are removed after execution.

| Scenario | What it verifies | Scope |
|---|---|---|
| Model validation | NovaModel.save, Pydantic, Django clean, Decimal | Try both price presets |
| Serialization | to_dict, to_pydantic, schema registry variants, Django ↔ Pydantic | Unsaved model, 4 KiB file represented by its name |
| Query planner | build_query_plan and apply_plan, before and after SQL counts | Abstract projection with category and tags |
| Cache hit/miss | Two get_or_set calls with SQL counters | In-process memory |
| Commit and rollback | Real transactions and on_commit invalidation | One writer |
| Related models | Category updates invalidate a cached select_related result | Includes a confirmed hit before the update |
| Result isolation | Mutations to lists, models, nested JSON, joins and prefetches | Repeated read without SQL |
| Context | Nested scopes, gather, exception and cancellation | In-process asyncio tasks |
| Async ORM | Django aget and aexists on a Nova model | SQL runs on the worker thread |
| Tasks and retry | Controlled failure followed by success on the second attempt | In-process queue drained before responding |
| DRF | Generated serializer, create, PATCH and invalid price | The public catalog also restricts relations to its session |
| Admin | compile_admin, forms, UI schema | Staff login required for Django Admin |
| Tracing and metrics | nova_span, local exporter and MetricsRegistry | Sample timing input, no remote exporter |
| Redis backend | Synchronous health report, data round trip, TTL and generations | Live Redis, unique keys |
| Redis tools | Async health, competing locks, rate limit and Pub/Sub | Live Redis, bounded wait |
| Memcached | Detached values, expiry and generation rotation | Live Memcached, demo namespace |
| FastAPI projection | Router and ASGI request for OpenAPI | Preview of the generated contract |
| GraphQL projection | Strawberry type and execute_sync | Experimental, fixed read-only query |
| Migrations and router | Quoted index SQL in both directions and replica state reset | Preview only, no DDL |
| Partial saves | Reject a price update if the stored name became invalid | Local experiment rolls back |
| TypedField and CHECK | Parse an integer string, accept zero and reject a negative value | Column CHECK preview, actual DDL in test database only |
| Automatic planning | .auto() preserves explicitly requested fields and join keys | Read a product and its category in one query |
| Database routing | Replica-origin writes go to the primary, AsyncNovaManager reads the chosen alias | Experimental async wrappers, simulated replica origin |
| Safe caching | Real Redis and Memcached codecs, namespace-scoped clear | Local byte store, no network or global flush |
| Task limits | Queue saturation, completion and expiry | One pending job and a 50 ms result TTL |

## Additional pytest coverage

The browser suite checks stale writes, mutable JSON, generated types, database CHECK
enforcement, DRF many-to-many replacement and omission, explicit aliases and hints,
nested prefetches, replica lag, cache configuration and task scheduling.
Remote caches default to a data-only format. Tests use a private byte store to
verify that legacy pickle entries are treated as misses and unscoped Memcached
clears are refused. The task tests exercise capacity, eviction, TTL, retries,
keyword arguments and redaction in logs and telemetry. The default asyncio backend
allows 1,000 outstanding tasks and retains up to 1,000 results for up to one hour.

These examples measure individual runs. They do not establish package-wide
coverage, deployment scalability or high availability.

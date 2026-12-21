# Verification

The reference environment uses Python 3.12, Node.js 24, the locked dependencies
and the services in `docker-compose.yml`. The installed package code was compared
with the upstream release tag. See [the changelog](../CHANGELOG.md) for the pin.

| Check | Observed result |
|---|---|
| SQLite with Redis and Memcached | 153 passed, no failures or skips |
| PostgreSQL with Redis and Memcached | 153 passed, no failures or skips |
| Browser pytest suite, isolated SQLite | 57 passed, no external services |
| Laboratory with all services | 25 scenarios passed |
| JavaScript DOM tests | 9 passed |
| Ruff, formatting, Pyright for catalog and config | Passed |
| Django system checks and migration drift | No issues or pending model changes |
| Static collection and OpenAPI validation | Passed |
| Chromium with real pytest responses | Run, copy, rerun, Escape and focus return passed |
| Production profile | HTTPS redirect, secure cookies, catalog, languages and disabled pytest verified |

The two database rows run the same tests. The browser suite is a subset of each
row. It covers 17 model tests, 13 query and routing tests and 27 runtime tests.
It runs in a separate Python process without inheriting the application environment.
The pytest output contains a controlled task failure from the telemetry test. Use
the JUnit counts to distinguish this log message from a failed test.

## Reproduce the checks

Follow the [setup instructions](../README.md) and start the Compose services.
Use the Redis and Memcached variables from the README. Set `NOVA_DEMO_DB` to
`sqlite` or `postgres` and run migrations for the selected database.

```sh
uv run --locked pytest -q -rs -W error::pytest.PytestWarning
uv run --locked manage.py nova_smoke --require-services
npm ci --ignore-scripts --no-audit --no-fund
npm test
```

Without the optional caches, the four integration tests report explicit skips
for the Redis backend, Redis utilities, Memcached backend and joint health
check. In the lab, the three remote cards report missing connections. The
local safe caching example still exercises the package codecs.

For manual checks see the [interface checklist](UI-CHECKLIST.md). No documentation
generator is configured. The documentation consists of Markdown files.

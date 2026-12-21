# Nova Demo — interactive dogfooding lab

An interactive Django application for testing the published [Django Nova package](https://github.com/Artem7898/django-nova).

Live demo: **[https://novademo.tech](https://novademo.tech)** — hosted on a [Hostinger VPS](https://www.hostinger.com/).

The lab contains 25 executable scenarios, a CRUD catalog, a schema inspector,
connection statuses, a Swagger UI, and a closed Django Admin. Interface in Russian and English (RU / EN),
adaptive grid, keyboard navigation, JSON editor, error presets,
SQL query counts and a JSON export of the latest results. The catalog uses local SVG images.
If Google Fonts is unavailable, the browser uses system fonts.

## Try Django Nova

1. Select **Compare SQL**. The lab loads five products with their categories and tags
   twice, first with a regular Django queryset and then with a Nova query plan.
   The two bars show the actual number of queries. The percentage appears when
   the results match and the plan reduces the count. It measures query count, not elapsed time.
2. Change `rows` to an integer from 1 to 12 and run the scenario again. The
   comparison recalculates. **Compare SQL** always starts with five products.
3. Open **Quick start** to copy an installation command or a standalone Python
   example. Try the validation error preset, then compare a cache miss and a hit.
   The examples open in the editor and wait for you to run them.

Install the [package from PyPI](https://pypi.org/project/django-nova/) in your own
virtual environment with `python -m pip install django-nova`. See the
[Django Nova installation guide](https://github.com/Artem7898/django-nova/blob/main/docs/installation.md)
to add it to a Django project.

## Quick Launch: SQLite

Install Python 3.12 and uv, then run the following commands from the parent of the checkout.

```bash
cd nova-demo
uv sync --locked --all-extras --dev
uv run --locked manage.py migrate
uv run --locked manage.py runserver
```

Open **http://127.0.0.1:8000/**. The first entry creates your sandbox:
8 products and 3 categories. You don't need an account. Each browser session sees
its own records; the administrative part remains accessible only to staff.

Click "Run all scenarios". Without Redis/Memcached, three scripts will receive the status
"Skipped" with connection instructions. FastAPI and GraphQL are installed via
`--all-extras`; without extras, their scripts are also explicitly skipped.

Open "Demo" catalog → "Create product" for CRUD. A negative price will give an error
Nova, and the correct entry will appear in your sandbox. In Swagger, visit
the main page first: it creates a session and a CSRF cookie. POST/PATCH/DELETE requests
require the `X-CSRFToken` header. The catalog interface sends it automatically.

## Run release tests in the browser

The laboratory's **Run tests (pytest)** button runs the three release test modules
for models, queries and runtime behavior. Each run uses an isolated SQLite test
database. The integration and deployment suites remain available from the command line.
The Python tab on each scenario includes a command for the Django shell. Start it with
`uv run --locked manage.py shell` and paste the example there.

The button is available in debug mode. In a dedicated Linux demo deployment with
debug disabled, set `DEMO_ALLOW_TEST_RUN=true` to opt in. Leave it unset in production.
`NOVA_DEMO_ALLOW_RUNS=0` disables both laboratory and pytest runs.
The supplied Docker image includes just the release tests and their test dependencies.
For a local runtime installation without development tools, include `--group demo-tests`.

A CSRF-protected POST to `/lab/api/pytest/` accepts no options. It returns a job ID
with HTTP 202. The page polls `/lab/api/pytest/<id>/` using the same session.
The most recent job stays accessible for five minutes. A second concurrent run returns
409. The limit is five starts per minute across workers sharing the same temporary
directory. The process has 60 seconds and the page receives up to 64 KiB of sanitized
output. Closing the dialog leaves the run active.

Use a single application instance for this feature. Multiple containers have separate
locks and result files. Only enable it for trusted builds, since the tests execute
with the web worker's filesystem permissions. Keep HTTPS and edge rate limits in place.

## Interface language

The **RU / EN** switch is located on the right in the upper panel on all public
pages. The selection is stored in a cookie for a year and is valid for navigation,
scripts, test results, and interface messages. Changing the language returns
to the current page with the same URL parameters and saves the session sandbox.
Product names and other user data are not translated.
The browser language is taken into account before the first selection; the backup language is Russian.

The lab keeps the latest response per scenario and its editable inputs in this tab's
`sessionStorage`. Returning from the catalog or reloading restores these results.
The original check messages stay in the language used for that run. Run the scenario
again to get new messages in the current language. If storage is unavailable, results
stay in memory for the current page. **Clear history** removes saved lab results
without changing catalog records. Use sample data and keep private values out of the editor.

The translations are in `locale/en/LC_MESSAGES/`. Ready-made `.mo` files are included in the archive —
no installation is required to run gettext. After editing the `.po`
, rebuild them (the command requires GNU gettext):

```bash
uv run --locked manage.py compilemessages -l en \
  --ignore .venv --ignore node_modules --ignore staticfiles
uv run --locked pytest -q tests/test_i18n.py
```

Restart Django when updating a working installation. If the static
is served via the WhiteNoise/production server, run
`uv run --locked manage.py collectstatic --noinput`. There are no new migrations for RU/EN.

## PostgreSQL + Redis + Memcached

Compose uses ports 5433, 56379, and 51211, which are bound to localhost.
The test passwords from Compose are only suitable for the local demo.

```bash
docker compose up -d --wait
export NOVA_DEMO_DB=postgres
export PGHOST=127.0.0.1
export PGPORT=5433
export PGDATABASE=nova_demo
export PGUSER=nova
export PGPASSWORD=nova
export NOVA_DEMO_REDIS_URL=redis://127.0.0.1:56379/0
export NOVA_DEMO_MEMCACHED_SERVER=127.0.0.1:51211
uv run --locked manage.py migrate
uv run --locked manage.py runserver
```

Alternatively, copy `.env.example` to `.env`, fill in the values and use
`uv run --locked --env-file .env manage.py ...` for each command.
The settings do not automatically read `.env`.

Stop the services with `docker compose down`. This preserves `pgdata`. Avoid `down -v`
if you want to save PostgreSQL.

## Checks

```bash
uv run --locked pyright catalog config
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked manage.py check
uv run --locked manage.py makemigrations --check --dry-run
uv run --locked pytest -q -rs -W error::pytest.PytestWarning
uv run --locked manage.py nova_smoke --require-services
uv run --locked manage.py collectstatic --noinput
uv run --locked manage.py spectacular --validate --file /tmp/nova-demo-api.yaml
```

For DOM checks of the interface, a Node is needed.js 20+: `npm ci --ignore-scripts && npm test`.
They use real Django templates and responses, but they are not a substitute for visual browser validation.
For the normal launch of the Node website.js is not required.

`nova_smoke` accesses the configured database and real services. A normal run
without `--require-services` resolves the absence of optional services; an unsuccessful
check always terminates the command with a non-zero code. The entire pytest uses a separate
test database; the Postgres user needs CREATEDB permission. For SQLite, this is a temporary database.
CI runs an SQLite/PostgreSQL matrix with Redis and Memcached.

In "Tasks & retry", the first exception is called specifically. Message
`failed, retrying 1/1` in the log is expected: the final check requires SUCCESS and exactly
two attempts. This is a queue in the current process, completed before the HTTP response, not
a long-lasting distributed queue.

## Updating an existing demo

1. Save your folder and make a backup copy of the database/media.
2. Expand the new version next to it. Migrate your connection variables, media and
, if necessary, SQLite. The new quickstart uses `demo.sqlite3` rather than
   old `db.sqlite3`: the old file is not automatically replaced.
3. For the old PostgreSQL, specify the same NAME/USER/HOST/PORT and execute `migrate`.
4. Migrations 0001-0005 are saved. New ones add workspace and metadata; old ones
   The categories remain with workspace=NULL, are visible in Admin and are not given to visitors.
5. Previous monkeypatch files `catalog/nova_compat.py `and `catalog/bridge.py ` more
   not used. Do not copy them to the new version.

For the old SQLite, you can copy **a backup copy** of `db.sqlite3` under the name
`demo.sqlite3` to a new folder and perform migrate. Do not replace an already filled one
`demo.sqlite3` without a separate decision on data migration.

## Public deployment on Hostinger VPS

The public demo is hosted on a [Hostinger VPS](https://www.hostinger.com/):
**[https://novademo.tech](https://novademo.tech)**.
The `www` address is also available at **https://www.novademo.tech**.

Production releases come only from the protected `main` branch. Merge changes
through a pull request after the required checks pass. On the VPS, start with
a clean checkout of `main` in `/opt/nova-demo`. Run `git fetch origin`, review
the incoming commits, then run `git merge --ff-only origin/main`. Before building,
verify that `git rev-parse HEAD` matches the approved commit on `origin/main`.
Stop if the branch, working tree or commit differs from the expected release.

The deployment uses Ubuntu, Docker Compose, PostgreSQL 16, Redis 7,
Memcached 1.6, and Nginx with a Let's Encrypt certificate managed by Certbot.
The application container publishes only `127.0.0.1:8000`; Nginx handles
public HTTP/HTTPS traffic. PostgreSQL, Redis, and Memcached are accessible
inside the Compose network, without public host ports.

The deployed VPS uses this layout:

| Path | Purpose |
| --- | --- |
| `/opt/nova-demo` | Application repository and Docker build context |
| `/etc/nova-demo/compose.yaml` | VPS deployment configuration |
| `/etc/nova-demo/app.env` | Private Django secret key and PostgreSQL password; root-only access |
| `/var/lib/nova-demo/data` | Persistent application data; mounted as `/data` inside `web` |
| `/var/lib/nova-demo/data/media` | Uploaded files |
| `/etc/nginx/sites-available/novademo.tech` | Nginx configuration for the domain |
| `/usr/local/bin/nova-compose` | Server helper for the VPS Compose configuration |

`nova-compose` is a helper installed on the VPS, equivalent to:

```bash
docker compose --env-file /etc/nova-demo/app.env \
  -f /etc/nova-demo/compose.yaml "$@"
```

The repository's Compose file and localhost ports described above remain
the configuration for local development. PostgreSQL data on the VPS is stored
in the deployment's `pgdata` volume. Back up both PostgreSQL and the persistent
application data before updating the deployment.

The Docker image uses Python 3.12. Its existing `deploy/start.sh` runs migrations
and starts Gunicorn with one worker and one thread. Static files are collected
during the image build and served by WhiteNoise. Uploaded files are served
through Django's access-controlled view.

The existing `config.railway_settings` module is also used on this VPS;
its name does not require hosting on Railway. The deployment sets
`NOVA_DEMO_DATA_DIR=/data`, `NOVA_DEMO_DB=postgres`,
`NOVA_DEMO_REQUIRE_SERVICES=1`, and `NOVA_DEMO_ALLOW_RUNS=1`, together with
the PostgreSQL and cache connection variables.

Before publishing, set up a separate database, HTTPS, `DJANGO_DEBUG=0`, your own
`DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`.
For this domain, the VPS Compose configuration passes:

```dotenv
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=novademo.tech,www.novademo.tech,127.0.0.1,localhost
DJANGO_CSRF_TRUSTED_ORIGINS=https://novademo.tech,https://www.novademo.tech
```

Run these commands as root on the configured VPS to build/start the deployment
and check its health:

```bash
nova-compose up -d --build --wait --wait-timeout 180
nova-compose ps
nova-compose logs --tail=80 web db redis memcached
curl --fail --silent --show-error https://novademo.tech/healthz/
nova-compose exec web python manage.py nova_smoke --require-services
```

The health endpoint should return `{"status": "ok"}`.
The application does not contain a user login to Admin: create an administrator
on the VPS with:

```bash
nova-compose exec web python manage.py createsuperuser
```

Do not publish the administrator password or `/etc/nova-demo/app.env`.
HTTPS is configured for both domain names with HTTP-to-HTTPS redirects.
Certbot renews the certificate automatically. Check renewal with:

```bash
systemctl list-timers certbot.timer --no-pager
certbot renew --dry-run
```

Set up a reverse proxy with HTTPS and a shared rate limit. Built-in demo restrictions
(60 launches/min/IP, 120 API requests/min/IP, 50 products, 12 categories, 30 reports)
they do not replace the protection of a public service. The built-in throttle and memory cache are local
to the process; write limits are not designed to counter a competitive attack.
With multiple processes, an external write can disable the cache at the same
time as the demo check of the HIT — this result requires a restart.
Use PostgreSQL for concurrent users.

Sessions last 24 hours; delete outdated sandboxes on a schedule:

```bash
nova-compose exec web python manage.py prune_demo --days 7 --dry-run
nova-compose exec web python manage.py prune_demo --days 7
nova-compose exec web python manage.py clearsessions
```

The cleanup only affects DemoWorkspace and related records. The categories of the previous
directory with workspace=NULL are not deleted. The scripts do not invoke FLUSHDB/FLUSHALL;
the deleted keys have a unique namespace. Do not connect the production cache to the demo.
'NOVA_DEMO_ALLOW_RUNS=0` disables the lab; the catalog continues to work.

## What exactly is being demonstrated

See [scenario map](docs/CAPABILITIES.md), [interface verification](docs/UI-CHECKLIST.md)
, and [results of verification of this delivery](docs/VERIFICATION.md).
GraphQL remains an experiment. SQL migrations are shown without DDL execution.
Measurements in the UI include monitoring tools and are not a substitute for performance benchmarks.
The serialization/GC stage of the main django-nova remains a separate task.

# Design: Task C, outbound webhooks

What we built for Task C and why: the requirement, the vocabulary, the conventions followed, the test approach, and each design decision (D1–D8) with the alternatives rejected. It was written before the code and kept up to date as the work went on.

The work was done as a sequence of small change-sets, numbered 00 to 10, each one commit in this PR, in order. Where an implementation refined a decision, the text is marked *(amended in change NN)*.

## Requirement

From "Task C — Fullstack: Outbound webhooks" in the repo's `README.md`: let a company admin configure webhook destinations and receive events from the system.

- **Build:**
  - A data model for webhook endpoints: URL, secret, active/disabled state, and anything else that matters.
  - A configuration UI: create, edit, delete, and "send test event".
  - A delivery log in the UI: what fired, when, response code, attempt number.
  - Delivery for one system event of our choice, with the choice justified.
  - A versioned payload schema.
- **Be ready to explain:** sync or async delivery and how; retry policy; signing; receiver-side dedupe; a destination down for hours. Not all need building, but every cut needs a reason.
- **Graded on:** how we model an external integration boundary, how we reason about failure, and what we defer deliberately.
- **Constraints:** rough edges outside the chosen task needn't be fixed. Assume Tasks A and B get built later by someone else, so leave seams they can use.

## Ubiquitous language

One name per concept, used unchanged in code, database, API URLs, the UI and these notes.

- **Company admin** (`CompanyAdmin`): a user who manages their company's webhook endpoints; the only kind of user who can.
- **Receiver**: the external system behind an endpoint's URL.
- **Webhook endpoint** (`WebhookEndpoint`): a company's destination URL and signing secret for one event type; it receives that type's events while active.
- **Event**: something that happened which receivers are told about. Not a model: its id, type and payload live on each delivery.
- **Event type**: a dotted lowercase name, e.g. `timesheet.submitted`, `webhook.test`.
- **Event id**: the UUID of one event, the same across all its deliveries and retries; receivers dedupe on it.
- **Test event**: a fixed `webhook.test` event an admin sends to one endpoint to check it works.
- **Emit**: record an event, creating a delivery and a queue entry for each of the company's active endpoints for that event type, in the same transaction as the change that caused it.
- **Payload**: the JSON body sent: the envelope (`id`, `type`, `version`, `created_at`, `company_id`) around `data`.
- **Webhook delivery** (`WebhookDelivery`): the permanent record of one event sent to one endpoint: its payload, status and outcome.
- **Webhook delivery queue** (`WebhookDeliveryQueue`): the worker's to-do list. Each row (a *queue entry*) is one pending delivery and when it is next due, not one HTTP request.
- **Webhook delivery attempt** (`WebhookDeliveryAttempt`): one HTTP request made for a delivery, and its outcome (response code or error), whether it succeeded or not.
- **Worker**: the process that claims due queue entries and makes attempts.
- **Signature**: the HMAC of the request, computed with the endpoint's **secret**, that lets a receiver trust the request came from us.
- **Disable** / **delete**: disabling stops new deliveries and cancels pending ones; deleting does the same and hides the endpoint (a soft delete).

| Model | Database table | API URL |
|---|---|---|
| `WebhookEndpoint` | `webhooks_webhookendpoint` | `/api/webhook-endpoints/` |
| `WebhookDelivery` | `webhooks_webhookdelivery` | `/api/webhook-deliveries/` |
| `WebhookDeliveryQueue` | `webhooks_webhookdeliveryqueue` | not exposed |
| `WebhookDeliveryAttempt` | `webhooks_webhookdeliveryattempt` | nested in deliveries |

Table names are Django's defaults (`<app>_<model>`); URLs are the plural model name in kebab-case, as `/api/webhook-endpoints/` already is. Frontend types use the model names.

## Scope

### In scope

Everything in **Decisions**, in short:

- The endpoint (one event type each), delivery, queue and attempt models (D1, D2, D8).
- Asynchronous delivery through a transactional outbox and a polling worker, with retries over about 22 hours and auto-disable of failing endpoints (D2, D3, D4).
- The `timesheet.submitted` event with a versioned payload (D5).
- Signed requests and informative headers, following Standard Webhooks (D6).
- The developer settings UI: endpoint list, shared add/edit form, send test, delete, and the delivery log (D7).

### Deliberately deferred

- **Audit log of endpoint changes** (who created, edited, enabled, disabled or deleted what, and when). We keep only the current status and when it last changed (D1). A full history is a cross-cutting concern, better solved once for the whole app than inside webhooks. (D1)
- **Encrypting secrets at rest.** The secret is stored in plaintext because the raw value is needed to compute the HMAC; it can't be hashed. Production would encrypt it with a key held outside the database. (D1)
- **Secret rotation.** Editing an endpoint never changes its secret. Production would allow rotation with an overlap window, during which both the old and new secrets are valid; the `Webhook-Signature` header can carry both signatures. (D1, D6)
- **Asymmetric signatures.** We sign with a shared secret (HMAC). Standard Webhooks also defines Ed25519 signatures (`v1a`), so receivers hold only a public key. (D6)
- **SSRF protection on endpoint URLs.** We accept any http or https URL, including `localhost` and internal hosts, because the test receiver is one. Production would resolve the host and block private, loopback and link-local ranges, and re-check at delivery time. (D1)
- **Purging soft-deleted endpoints.** Deleted endpoints stay in the database so their delivery history survives. Production would hard-delete them, with their delivery rows, once the 30-day retention period has passed. (D1, D2)
- **Pruning old delivery rows.** The policy is to keep finished deliveries and their attempts for 30 days. The scheduled job that enforces it is not built; the tables simply grow. Production would run a daily prune. (D2)
- **Honouring `Retry-After`** on 429 and 503 responses. We follow our own schedule regardless. (D3)
- **Pause and resume.** Disabling an endpoint cancels its pending deliveries, and events while disabled are not recorded for it. Production would hold them and resume on re-enable, so a receiver catches up after an outage. (D3)
- **Concurrency inside one worker.** It sends one request at a time; we scale by running more worker processes, which `SKIP LOCKED` makes safe. Production would add a thread or async pool. (D4)
- **Instant wake-up.** The worker polls every 2 seconds. Production could use Postgres `LISTEN/NOTIFY` so a new event is sent at once. (D4)
- **A Docker Compose service for the worker.** The backend runs on the host, so the worker does too (`task worker`). In a containerised deployment it would be its own service. (D4)
- **Other event types** (`timesheet.approved`, `timesheet.rejected`, `contract.created`). The `emit_event` seam makes each one a few lines. (D5)
- **Several event types per endpoint.** Each endpoint receives exactly one event type, so a receiver wanting three types at one URL needs three endpoints, each with its own secret. Production might let one endpoint receive several (an array field or a subscription table); moving there from D8 is a contained migration. (D8)
- **Manual replay.** A failed or cancelled delivery can't be re-sent from the UI. Production would offer "resend", creating a new delivery with the same event id, so receivers still dedupe. (D3)
- **Per-endpoint version pinning.** Every endpoint receives the current version of each event type. Production would let an endpoint pin a version and upgrade deliberately. (D5)
- **A styled confirmation dialog.** Delete uses the browser's `window.confirm`. (D7)
- **Sending a sample of a real event type.** "Send test" sends only the fixed `webhook.test` event. Production might offer "send a sample `timesheet.submitted`" so receivers can test their real parsing. (D7)
- **Rate-limiting "send test".** Each test is a real request to the endpoint's URL, and nothing stops an admin queuing many. Production would throttle per endpoint. (D7, found in change 08's review)
- **Search and pagination in the delivery log.** It shows the 50 most recent deliveries, optionally filtered by endpoint. Production would add filters (status, event type, date range) and pagination. (D7)
- **Frontend automated tests.** Backend tests cover the system's behaviour; the frontend gets type checking and manual verification. Production would add component tests for the forms and the log. (Test approach)
- **Notifying admins when an endpoint is auto-disabled.** It would email every admin of the company, not just the creator, since endpoints are company-owned and `created_by` may be empty. Cheap to add later (Mailpit is in place), but not core to the brief. (D3)

## Conventions

Patterns in the existing code that new code follows, so the webhooks app reads like the rest of the codebase.

### Backend

- **Apps:** one Django app per domain. Webhooks code lives in `backend/webhooks/`. Each app has its own `urls.py`, included under `api/` in `config/urls.py` (already wired for webhooks).
- **Views:** DRF `APIView` classes, not ViewSets or routers. Permission checks are inline with `hasattr(user, 'company_admin')`. The company comes from the admin (`request.user.company_admin.company`), never from the request body. Not found, or not yours, returns `404` with `{'detail': 'Not found.'}`.
- **Serializers:** `ModelSerializer`. A separate write serializer when the input differs from the output, as `ContractCreateSerializer` does.
- **Models:** `STATUS_*` constants plus a `STATUS_CHOICES` list; a `related_name` on every foreign key; a `__str__`. Register models in the app's `admin.py`.
- **Service layer** (agreed 2026-12-16; the existing apps have none):
  - Domain logic lives in the app's `services.py` (in webhooks, a `services/` package, below): plain functions that take model instances and values, do the work inside `transaction.atomic()` where they write more than one row, and return model instances. Views and the worker call services; they don't change model state themselves.
  - Views stay thin: authenticate, scope to the admin's company, validate with a serializer, call a service, serialise the result.
  - In webhooks the service layer is a package, `services/`, split by the lifecycle each module owns *(amended in change 02; was one `services.py`)*:
    - `services/endpoints.py`: create, update, enable, disable and delete endpoints.
    - `services/deliveries.py`: `emit_event`, `send_test_event`, and every delivery transition (cancel, success, retry, give up). The only code that touches the queue table (D2).
    - `services/__init__.py` re-exports the public functions, so callers write `services.<function>` whichever module holds it.
    - Not one module per model: each delivery transition writes the delivery and its queue entry together, so splitting them would scatter the D2 invariant.
  - Webhooks has two more modules with one job each (D4): `sender.py` (HTTP only) and `worker.py` (`process_due`). `events.py` holds the event registry.
  - Other apps get a module only where Task C needs one: `contracts/events.py` (D5). The existing contracts code is not restructured.
- **Test layout** (agreed 2026-12-16), for `backend/webhooks/tests/`:

  ```
  webhooks/tests/
    __init__.py
    conftest.py              webhook fixtures (endpoint, delivery, a mock transport)
    models/                  one file per model:        test_webhook_endpoint.py, test_webhook_delivery.py, …
    services/                one subfolder per services module, one file per service function:
      endpoints/             test_create_endpoint.py, test_disable_endpoint.py, …
      deliveries/            test_emit_event.py, test_send_test_event.py, …
    sender/                  test_signature.py, test_request.py
    worker/                  test_process_due.py, test_retries.py, test_auto_disable.py, …
    views/                   one file per API resource: test_webhook_endpoints.py, test_webhook_endpoint_test.py, test_webhook_deliveries.py
  ```

  - Every subfolder has an `__init__.py`, so test files in different folders can share a basename.
  - "One file per service function" applies to functions with real behaviour; trivial helpers are tested in the file of the function that uses them.
  - The trigger tests live with the code they exercise, in the existing flat layout: `contracts/tests/test_timesheet_submitted_event.py`.
- **Time:** `USE_TZ = True`, UTC. Use `django.utils.timezone.now`, or the `now` passed in (D4).
- **Style:** no linter is configured, so match the existing code: single-quoted strings, 4-space indents.
- **Dependencies:** added with `uv add`, which updates `pyproject.toml` and `uv.lock`. The only new one is `httpx` (D4).
- **Migrations:** generated by `makemigrations`, committed in the same change-set as the model change.

### Frontend

- **Pages:** one default-exported component per route in `src/pages/`, registered in `App.tsx` inside `RequireAuth` and `Layout`. Admin-only pages redirect others with `<Navigate>`, as `NewContract` does.
- **API calls:** in `src/api/webhooks.ts`, through the `api` helper in `src/api/client.ts`. Shared types live in `client.ts`.
- **Data:** TanStack Query. `useQuery` with array keys (`['webhook-endpoints']`); `useMutation`, then `invalidateQueries` on success.
- **Errors and messages:** `ApiError`, shown in the same red and green boxes as the existing pages.
- **Styling:** Tailwind utility classes in the existing slate and indigo palette, reusing the card, form and table markup from `DeveloperSettings.tsx` and `NewContract.tsx`.
- **Tooling:** pnpm only (there is no npm in the Nix shell). TypeScript is strict and must type-check.

### Git

- One commit per change-set: a thin slice that leaves the suite passing, migrations applying and the app starting.

## Test approach

- **Frontend: no automated tests** (agreed 2026-12-16). The frontend has no test framework, and adding one (Vitest, Testing Library, a DOM environment) costs setup time for little return: its logic is thin (forms, a list, a log table), and the system's behaviour is fully tested through the backend. In its place:
  - Type checking (`tsc`, which `pnpm run build` runs) must pass after every change-set that touches the frontend.
  - Each spec that touches the frontend lists manual verification steps (D7's pages and actions, against the local receiver).
- **Backend: pytest with pytest-django**, as already set up. Tests are written first, per the spec template.
  - **Style:** plain test functions marked `@pytest.mark.django_db`, as in `contracts/tests/`. Shared fixtures (`admin_client`, `freelancer_client`, the `northstar` and `meridian` companies) come from `backend/conftest.py`. Webhook-specific fixtures (an endpoint, a delivery) go in `backend/webhooks/tests/conftest.py`. Tests run against Postgres, so `SKIP LOCKED` and `jsonb` behave as in production.
  - **Layers:**

    | Layer | Covers |
    |---|---|
    | Services | Every status transition in `services/`, with the D2 invariant (a queue entry exists exactly when the delivery is pending) asserted after each. |
    | Sender | Signature against a fixed vector (known secret, id, timestamp, body), headers, deterministic body bytes. |
    | Worker | `process_due(now=…)` with a mock HTTP transport: success, each retry step, 410, timeout and connection error, giving up after 8, the auto-disable rule (and the case where it must not fire), cancellation mid-send, test events making one attempt. |
    | Trigger | Submitting a timesheet (POST, and PATCH into `submitted`) creates a delivery and queue entry only for the company's active `timesheet.submitted` endpoints (not disabled, deleted, another company's, or another event type's); no event when the status doesn't change; nothing written when the company has no endpoints. |
    | API | Endpoint CRUD, soft delete, the secret only in the detail response, send test returning `202`, the delivery log with nested attempts, and scoping: another company's admin and freelancers get `404`. |

  - **Time:** never read from the clock in logic under test. `process_due` takes `now`; retry jitter takes an injectable random source (or tests assert the ±20% window).
  - **HTTP:** never real in tests. `httpx.MockTransport` stands in for the receiver. The real receiver on `:8027` is used only for manual verification.
  - **Not tested automatically:** two workers running at once (relies on Postgres `SKIP LOCKED`); covered by reasoning and a manual check.
  - **Running:** `task test`. The 41 existing tests must keep passing.

## Observations on the existing code

Problems noticed in the provided code that are outside Task C, left unfixed unless they affected it.

- **Timesheet status transitions are unchecked.** `TimesheetDetailView.patch` (`backend/contracts/views.py`) accepts any `status` from either party: a freelancer can PATCH their own entry to `approved`, and an admin can set any status. There is no state machine. (Found during D5.)
- **A timesheet entry's contract can be changed by PATCH to any contract.** `TimesheetEntrySerializer` leaves `contract` writable, and `TimesheetDetailView.patch` doesn't check that a new `contract` belongs to the caller's company (admin) or to the freelancer. Since change 05, doing that together with `status: submitted` would also send a `timesheet.submitted` event to the other company's endpoints. (Found in change 05's review.) **Fixed in change 05**: the PATCH view returns `400` for any change of `contract`.

## Decisions

### D1: Webhook endpoint data model

- **Decision:** a `WebhookEndpoint` model in `backend/webhooks/models.py`, owned by the company rather than by the user who created it:

  | Field | Type | Notes |
  |---|---|---|
  | `id` | UUID, primary key | Generated by the app (`uuid4`). |
  | `company` | FK → `accounts.Company`, `on_delete=CASCADE` | The owner. Every admin of the company sees and manages the company's endpoints. |
  | `event_type` | short text, choices from the event registry (excluding `webhook.test`) | *(Added by D8.)* The one event type this endpoint receives. Fixed after creation. Indexed with `company`: `(company, event_type)`. |
  | `created_by` | FK → `User`, nullable, `on_delete=SET_NULL` | Recorded for information only. The endpoint survives if the user is deleted. |
  | `url` | `URLField` | Only `http` and `https` are accepted. Not unique per company: two endpoints with the same URL and different secrets is legitimate. |
  | `description` | short text, may be blank | A label so admins can tell endpoints apart. |
  | `secret` | text | Generated by the server as `whsec_` + base64 of 32 random bytes (`secrets.token_bytes(32)`), the Standard Webhooks format *(changed by D6; was `token_urlsafe`)*. Never entered by the user and never changed by an edit. |
  | `status` | choices: `active`, `disabled` | Follows the `STATUS_CHOICES` pattern in `contracts/models.py`. |
  | `status_changed_at` | datetime | Set whenever `status` changes. |
  | `disabled_reason` | choices: `manual`, `failing`; null while active | Tells admins whether a person disabled the endpoint or the system did after repeated failures. |
  | `disabled_detail` | short text, may be blank | *(Added by D3, extended by D7.)* When the system disables the endpoint, written once, e.g. "Gave up after 8 attempts over 22h; last response: 503 Service Unavailable". When an admin disables it manually, an optional note from the admin. Cleared, with `disabled_reason`, on re-enable. |
  | `deleted_at` | datetime, nullable | Soft delete. A deleted endpoint is hidden from the UI and API and receives no deliveries, but its delivery history is kept. |
  | `created_at`, `updated_at` | datetime | `auto_now_add` and `auto_now`. |

  The default manager excludes soft-deleted rows. A second manager includes them, for the admin and for any future purge.
- **Alternatives rejected:**
  - Integer primary key, as in the rest of the codebase, plus a public UUID field: more machinery for no gain in a new, self-contained app.
  - `enabled_at` and `disabled_at` timestamps alongside a status: they say the same thing three ways, can disagree, and still only remember the latest toggle.
  - Deriving the status from the timestamps (active when `disabled_at` is null): no redundancy, but it reads less clearly than an explicit status.
  - Hard delete: either the delivery history cascades away with the endpoint, or the delivery rows are left pointing at nothing.
  - A `last_delivered_at` field on the endpoint: it belongs in the delivery log, and the list view can compute it with a query annotation.
- **Why:** webhooks are an integration owned by the company, not by an individual. UUIDs keep IDs in URLs and the API unguessable and uncountable. An explicit status, plus when and why it last changed, is what an admin needs to understand an endpoint's state. Soft delete keeps the delivery log truthful after an endpoint is removed.
- **Consequences / what we'd revisit:**
  - `disabled_reason = failing` is used by the auto-disable rule in D3.
  - The rest of the codebase uses integer keys; webhooks is the exception.
  - Deferred: audit log, encrypting secrets at rest, secret rotation, SSRF protection, purging soft-deleted endpoints (see **Deliberately deferred**).

### D2: Delivery data model (delivery, queue, attempt)

- **Decision:** three models in `backend/webhooks/models.py`, each with one job:

  **`WebhookDelivery`**: the permanent record of one event sent to one endpoint. It's created when the event fires, in the same database transaction as the change that triggered it. It holds the outcome and the history, never the scheduling.

  | Field | Type | Notes |
  |---|---|---|
  | `id` | UUID, primary key | Also sent as a request header, for debugging. |
  | `endpoint` | FK → `WebhookEndpoint`, `on_delete=CASCADE` | Endpoints are soft-deleted (D1), so cascade happens only in the deferred purge. |
  | `event_id` | UUID | The dedupe key for receivers. It's the same on every retry and across every endpoint that receives the event. Sent in the payload and in a header. |
  | `event_type` | short text | For example `timesheet.submitted`, `webhook.test`. |
  | `payload` | JSON | The body, fixed when the delivery is created. Postgres `jsonb` doesn't preserve key order, so the sender serialises it deterministically (D6) and every retry sends identical bytes. |
  | `status` | choices: `pending`, `succeeded`, `failed`, `cancelled` | `failed` means we gave up after the retry schedule (or on 410). `cancelled` *(added by D3)* means the endpoint was disabled or deleted while the delivery was pending. |
  | `attempt_count` | integer | Running count; matches the number of attempt rows. |
  | `created_at` | datetime | When the event fired. |
  | `completed_at` | datetime, nullable | When it succeeded, was given up on, or was cancelled *(cancelled added in change 04)*. |

  Unique on `(endpoint, event_id)`: one delivery per event per endpoint. Indexed on `(endpoint, created_at)` for the log view.

  **`WebhookDeliveryQueue`**: the worker's queue. Short-lived: a row exists only while its delivery is still pending, and if the table has rows, the worker has work.

  | Field | Type | Notes |
  |---|---|---|
  | `delivery` | one-to-one → `WebhookDelivery`, primary key, `on_delete=CASCADE` | One queue row per delivery at most. |
  | `next_attempt_at` | datetime, indexed | When the delivery is next due. Only the worker queries it. It also serves as the worker's lease (D4). |

  **`WebhookDeliveryAttempt`**: one row per HTTP request, written once and never changed.

  | Field | Type | Notes |
  |---|---|---|
  | `id` | UUID, primary key | |
  | `delivery` | FK → `WebhookDelivery`, `on_delete=CASCADE` | |
  | `attempt_number` | integer | Unique together with `delivery`. |
  | `url` | text | The endpoint's URL at the time of this attempt. Retries go to the endpoint's current URL, so fixing a typo rescues deliveries that are still pending. |
  | `sent_at` | datetime | |
  | `duration_ms` | integer, nullable | |
  | `response_status` | integer, nullable | Null when there was no HTTP response (timeout, refused connection, DNS failure). |
  | `error` | text, may be blank | What went wrong when there was no response, or a summary when the response was a failure. |
  | `response_body` | text, may be blank | The first ~1 KB only; receivers often explain a 4xx here. |

  **Invariant:** a `WebhookDeliveryQueue` row exists exactly when its delivery's `status` is `pending`. Every transition (create, success, retry, give up, endpoint disabled or deleted) updates both tables in one transaction, through one small service module (`services/deliveries.py`, as amended in change 02). No other code touches the queue table. Tests assert the invariant after every transition.

  **Retention:** finished deliveries, with their attempts, are kept for 30 days. This must stay longer than the longest retry window. The job that prunes them is deferred.

- **Alternatives rejected:**
  - One table that is both the queue and the log, one row per delivery: each retry would overwrite the previous attempt's response code and the history would be lost.
  - One table with a row per attempt: the worker would have to schedule work across rows that are meant to be immutable.
  - Two tables (delivery and attempt) with a partial index on `next_attempt_at WHERE status = 'pending'`: one source of truth and nearly the same performance. We chose the explicit queue because it makes "is there work?" obvious, stays tiny however much history accumulates, and marks exactly where a real broker (SQS, Redis) would replace it without changing `WebhookDelivery`.
  - A separate event table: the event id, type and payload sit on the delivery instead. A company usually has one or two endpoints, so copying the payload costs little. An event table only pays off for event-level features such as replay, which are deferred.
  - A company FK on the delivery tables: the company can't change, and with soft delete the endpoint row always exists, so the join always works. A copy would only add a way for the data to disagree.
  - `next_attempt_at` on the delivery: scheduling is transient and would then live in two places that could disagree.
- **Why:** the brief wants a log of what fired, when, with what response code and on which attempt. The outbox wants a queue written in the same transaction as the domain change. Separating the permanent record, the transient work and the immutable attempts gives each table a single job. Copying the URL and the payload onto the log means it shows what actually happened, even after the endpoint has been edited.
- **Consequences / what we'd revisit:**
  - Two tables hold the pending state, so the invariant has to be guarded by keeping all transitions in one module.
  - The worker doesn't hold a database transaction open across an HTTP call. It claims and leases a row, commits, sends, then records the result in a second transaction (D4). If a worker crashes mid-request, the lease expires and the delivery is retried, so a receiver can occasionally get an event twice. That is what event-id dedupe is for.
  - Deferred: the pruning job for the 30-day retention (see **Deliberately deferred**).

### D3: Failure, retries and auto-disable

- **Decision:**
  - **Timeouts:** about 3 seconds to connect, 10 seconds in total per attempt. httpx times each phase, not the whole request, so this is `httpx.Timeout(10.0, connect=3.0)`: 3 seconds to connect, then 10 for each read or write, and the sender reads at most 1 KB of the response. A receiver that trickles its response headers could hold an attempt longer; a hard total deadline is not built *(amended in change 06)*.
  - **Outcome of an attempt:**
    - Any 2xx is success.
    - Redirects are not followed; a 3xx is a failure.
    - 410 Gone is final: no retry, the delivery is `failed` at once, and the auto-disable rule below is applied.
    - Every other non-2xx, timeouts and connection errors are retried.
  - **Retry schedule:** 8 attempts at most, on a fixed table, each delay with ±20% jitter:

    | Attempt | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
    |---|---|---|---|---|---|---|---|---|
    | Delay before it | 0 | 30s | 2m | 10m | 1h | 3h | 6h | 12h |

    About 22 hours in total, well inside the 30-day retention (D2). After the 8th failure the delivery is `failed`.
  - **Auto-disable rule:** when a delivery becomes `failed`, the endpoint is disabled only if no delivery to it has succeeded since that delivery was created. Test deliveries count on neither side *(clarified in change 07)*. It is then set to `status = disabled`, `disabled_reason = failing`, and a `disabled_detail` sentence built from the last attempt (response code and reason, or the error) (D1).
  - **Disabling or deleting an endpoint** (manual or automatic) cancels its pending deliveries: their status becomes `cancelled` and their queue rows are deleted, in the same transaction (D2 invariant).
  - **While an endpoint is disabled** (or deleted), new events create no deliveries for it.
  - **Test events** (`webhook.test`) make a single attempt, never retry, never count towards auto-disable, and are allowed on a disabled endpoint so an admin can check a fix before re-enabling.
- **Alternatives rejected:**
  - A 30-second timeout: ties a worker up waiting on slow receivers. Receivers are expected to acknowledge fast and process later; GitHub allows 10s, Shopify 5s, Svix 15s.
  - A retry window of a few hours: a routine afternoon outage would exhaust it and disable the endpoint. The brief asks specifically about a destination down for hours.
  - An exponential formula: a fixed table is easier to read, test and argue about, and still grows roughly exponentially.
  - Disabling the endpoint whenever any single delivery exhausts its retries: one payload the receiver always rejects would switch off a working integration.
  - Encoding the response code into `disabled_reason`: would turn a two-value field into an open-ended one; a written-once sentence says more.
  - Following redirects: would send the signed payload somewhere the admin didn't configure.
  - Retrying 410 Gone: the receiver has said the endpoint no longer exists (the convention Shopify and Slack follow).
- **Why:** the endpoint should survive a long but ordinary outage, recover automatically within about a day, and be switched off only when it has genuinely stopped working, with a clear explanation for the admin.
- **Consequences / what we'd revisit:**
  - Delivery is at-least-once. A timed-out attempt may already have been processed, so the retry is a duplicate; receivers dedupe on the event id.
  - Events that occur while an endpoint is disabled never reach it. Recovery would need manual replay or pause-and-resume, both deferred.
  - Deferred: honouring `Retry-After`, pause-and-resume on re-enable, notifying admins when an endpoint is auto-disabled (see **Deliberately deferred**).

### D4: The delivery worker

- **Decision:** a long-running Django management command that schedules itself, with no new infrastructure.
  - **Code layout** in `backend/webhooks/`:

    | Module | Job |
    |---|---|
    | `services/` | `endpoints.py`: endpoint changes. `deliveries.py`: `emit_event()` and every delivery transition; the only module that touches the queue table (D2 invariant). *(Amended in change 02; was one `services.py`.)* |
    | `sender.py` | Builds, signs and sends the request. The only place that does HTTP. |
    | `worker.py` | `process_due(now=None, limit=50)`: one pass over due deliveries; returns how many it processed. With `now` left out (the command), the clock is read for each delivery, so its lease, retry time and signed timestamp are current however long the pass takes; tests pass a fixed `now` *(amended in change 07)*. |
    | `management/commands/webhook_worker.py` | Runs `process_due` in a loop, or once with `--once`. |

  - **Running it:** `task worker` runs `manage.py webhook_worker` in its own terminal, alongside `task backend`, on the host like the backend.
  - **One pass, for each due delivery:**
    1. **Claim, then commit.** In a short transaction, select one queue row where `next_attempt_at <= now`, ordered by `next_attempt_at`, `FOR UPDATE SKIP LOCKED`. Push its `next_attempt_at` forward by a 60-second lease (comfortably more than the 10-second timeout) and commit. If the worker crashes mid-send, the row becomes due again when the lease runs out; no extra column is needed.
    2. **Send, outside any transaction.** Sign and send through `sender.py`, with the D3 timeouts. No database locks are held while waiting on the network.
    3. **Record, in a second short transaction.** Write the attempt row (it happened, whatever the outcome). Re-check that the delivery is still `pending`; if it was cancelled mid-send (endpoint disabled or deleted, D3), stop. Otherwise apply D3: success, a retry at the next scheduled time with jitter, or final failure with the auto-disable check.
  - **Loop:** process up to 50 per pass. If the batch was full, go again at once; otherwise sleep 2 seconds. On SIGTERM or Ctrl-C, finish the delivery in hand and exit.
  - **Testability:** `process_due` takes `now` as an argument, so tests control the clock. Tests replace the HTTP transport with `httpx.MockTransport`: no real network. Tests call `process_due` directly and never start the loop.
  - **New dependency: `httpx`.** The backend has no HTTP client. `httpx` has separate connect and read timeouts (per phase, not a total deadline; see D3) *(amended in change 06)*, doesn't follow redirects by default (as D3 requires), and has a mock transport for tests.
- **Alternatives rejected:**
  - Celery with Redis, or RQ or Huey: new infrastructure and a broker to run, to schedule rows that already live in Postgres.
  - Sending from the web request (a thread, or `transaction.on_commit`): ties delivery to the web process's lifetime, and retries hours later have nowhere to live.
  - OS cron calling `--once`: at most once a minute, set up outside the repo, and runs can overlap. `--once` keeps it possible.
  - SQS with Lambda: the production shape, out of scope. The queue table is where it would plug in (D2).
  - Django's built-in tasks API: arrives in Django 6 and, as far as we know, ships no production worker; the project is on Django 5.x.
  - The standard library's `urllib`: workable, but clumsier for split timeouts, redirect control and test mocking.
  - A separate `claimed_until` column for the lease: `next_attempt_at` already does the job.
- **Why:** this is the smallest thing that gives asynchronous delivery with retries, survives crashes, scales by adding processes, and is easy for a reviewer to run and for tests to drive.
- **Consequences / what we'd revisit:**
  - One worker sends one request at a time, so a receiver that hangs for 10 seconds holds up the others behind it. Running more worker processes is already safe because of `SKIP LOCKED`.
  - The first attempt waits for the next tick, up to about 2 seconds.
  - A claimed row isn't distinguishable from a scheduled one in the data; only the worker knows. Acceptable, because the UI shows deliveries and attempts, not the queue.
  - Deferred: concurrency inside one worker, instant wake-up with Postgres `LISTEN/NOTIFY`, a Docker Compose service for the worker (see **Deliberately deferred**).

### D5: The event (`timesheet.submitted`) and the payload

- **Decision:**
  - **The event is `timesheet.submitted`.** It is the one event of the three initiated by the other party, the freelancer, so the company only learns of it by looking. That is the strongest case for a push notification: route it to an approver, post it to Slack, open a ticket in the company's own system.
  - **Trigger rule:** emit when a timesheet entry moves *into* `submitted` from any other status. Creating an entry as `submitted` counts. Saving an entry that is already `submitted` (editing hours, or patching `status: submitted` again) does not.
  - **Two call sites** in `backend/contracts/views.py`, both wrapped in `transaction.atomic()` together with the save (the project does not set `ATOMIC_REQUESTS`):
    1. `TimesheetListCreateView.post`: a freelancer creates an entry, saved directly as `submitted`. This is the only path the UI uses (`SubmitHours.tsx`).
    2. `TimesheetDetailView.patch`: the status is changed to `submitted` through the API (draft → submitted, or resubmission after rejection). The view captures the old status before saving.
  - **Mechanism:** an explicit call, not a signal.
    - `contracts/events.py` has `emit_timesheet_submitted(entry)`, which builds the event's `data` from the entry and calls `webhooks.services.emit_event(company, "timesheet.submitted", data)`. Contracts knows how to describe its own objects; webhooks knows nothing about timesheets. The dependency runs one way: contracts → webhooks.
    - `emit_event` (D4) generates one event id, finds the company's active, non-deleted endpoints for this event type (D8), and creates a `WebhookDelivery` and its queue row (due now) for each, all sharing the event id. With no endpoints it writes nothing. It rejects event types not in the registry in `webhooks/events.py` (`timesheet.submitted`, `webhook.test`), and also `webhook.test`, which only `send_test_event` sends *(amended in change 04)*. It locks the matching endpoint rows, so a concurrent disable or delete can't leave a pending delivery behind *(amended in change 04)*.
  - **Payload:** a common envelope around event-specific data.

    ```json
    {
      "id": "3f2c9a4e-8b1d-4c7a-9e55-1f0d2b6a7c11",
      "type": "timesheet.submitted",
      "version": 1,
      "created_at": "2026-12-15T10:42:07Z",
      "company_id": 1,
      "data": {
        "timesheet_entry": {
          "id": 412,
          "contract_id": 7,
          "freelancer": { "id": 3, "name": "Sam Rivera" },
          "date": "2026-12-14",
          "hours": "7.50",
          "status": "submitted"
        }
      }
    }
    ```

    | Field | Meaning |
    |---|---|
    | `id` | The event id (UUID). Same on every retry and for every endpoint; receivers dedupe on it (D2). |
    | `type` | The event type. |
    | `version` | The schema version of this event type. Adding a field keeps it; renaming, removing or changing the meaning of a field bumps it. |
    | `created_at` | When the event happened, UTC, ISO 8601. The model has no `submitted_at`, so the event carries it. |
    | `company_id` | For receivers that serve several companies. |
    | `data` | A snapshot of the entry at the moment of the event. Receivers have no API key to fetch details with, so bare ids would be useless. |

    `hours` is a decimal string, as DRF already returns it, to avoid floating-point rounding. Left out deliberately: the contract's `daily_rate` and any email addresses (send outside only what a "new submission" consumer needs).
  - **Test event:** the same envelope, with `"type": "webhook.test"` and `"data": { "message": "Test event from YunoJuno" }`, so receivers exercise the same parsing path.
- **Alternatives rejected:**
  - `timesheet.approved` (the first pick, before D5): the admin who approves already knows. It would have linked to Task A's bulk approve and Task B's billing, but a freelancer submitting a week's entries also produces a burst of events, so the dedupe story still holds.
  - `contract.created`: initiated by the company itself, and the least interesting of the three.
  - A `post_save` signal: implicit, fires on every save (including the seed command and the Django admin), can't see the previous status without extra tracking, and hides an integration side effect from anyone reading the view.
  - Emitting only on create: would miss draft → submitted and resubmission after rejection through the API.
  - A thin payload of ids only: receivers have no API access to fetch the details.
  - Webhooks building the payload from the timesheet model: would make webhooks depend on contracts.
- **Why:** the event a company most needs pushed to it is one it didn't cause. An explicit call inside the save's transaction keeps the outbox promise (the event is recorded if and only if the change is) and is visible where the change happens.
- **Consequences / what we'd revisit:**
  - Delivery order is not guaranteed, since retries can overtake newer events. Receivers should go by `created_at` and `status`, not arrival order.
  - Adding another event later is a few lines: a builder in the owning app, a call at the transition, an entry in the registry.
  - Existing bug, not ours to fix under Task C (see **Observations on the existing code**): `TimesheetDetailView.patch` doesn't control status transitions. That's why the trigger rule says "moves into" rather than trusting that only freelancers submit.
  - Deferred: other event types, several event types per endpoint (D8), per-endpoint version pinning (see **Deliberately deferred**).

### D6: Request headers and signing

- **Decision:** every request is signed, and carries a small set of headers, following the [Standard Webhooks](https://www.standardwebhooks.com/) convention.
  - **Headers:**

    | Header | Value | Why |
    |---|---|---|
    | `Content-Type` | `application/json` | Standard. |
    | `User-Agent` | `YunoJuno-Webhooks/1` | Receivers can recognise our traffic in logs and firewall rules. |
    | `Webhook-Id` | the event id | Receivers can dedupe before parsing the body (D2, D5). Standard Webhooks name. |
    | `Webhook-Timestamp` | Unix seconds, taken at send time | Part of the signed content; lets receivers reject old requests. Standard Webhooks name. |
    | `Webhook-Signature` | `v1,<base64 HMAC-SHA256>` | The signature. Standard Webhooks name and format. |
    | `Webhook-Event` | e.g. `timesheet.submitted` | Receivers can route by type without parsing the body. Our extension. |
    | `Webhook-Delivery` | the delivery id | Lets us find a receiver's request in our log (D2). Our extension. |
    | `Webhook-Attempt` | `1`–`8` | Shows receivers that a request is a retry. Our extension. |

  - **Signing:**
    - Signed content: `"{webhook_id}.{webhook_timestamp}.{body}"`, where `body` is the exact bytes sent.
    - Key: the endpoint's secret with the `whsec_` prefix removed, base64-decoded (D1, as amended).
    - Algorithm: HMAC-SHA256; the result is base64-encoded and sent as `v1,<signature>`.
    - The timestamp and signature are computed fresh on every attempt; the body and `Webhook-Id` never change.
    - The body is serialised deterministically (`json.dumps` with sorted keys and compact separators), because `jsonb` doesn't preserve key order.
    - Test events are signed the same way, so "send test event" also checks the receiver's verification.
  - **Receiver guidance:** recompute the HMAC over the raw body and compare in constant time; reject a timestamp more than 5 minutes from now; dedupe on `Webhook-Id`. Any Standard Webhooks library does all three.
  - **Where:** all in `sender.py` (D4). The secret and signature are never written to the attempt log.
- **Alternatives rejected:**
  - Not signing: the brief allows it ("if at all"), but it would leave the D1 secret with no purpose, and receivers with no way to tell our requests from forged ones. It costs about 10 lines and a test.
  - Our own header names and signature format: a published convention costs nothing extra and lets receivers use existing verification libraries.
  - Signing the body alone: without the timestamp, a captured request could be replayed for ever; without the id, the signature isn't tied to the event.
  - Storing the serialised body as text to fix the bytes: deterministic serialisation achieves the same with the JSON field D2 already has.
- **Why:** signing is what lets a receiver trust that a request came from us and hasn't been altered or replayed. Following Standard Webhooks makes that trust cheap for the receiver to check. The extra headers make routing, dedupe and support possible without parsing the body.
- **Consequences / what we'd revisit:**
  - Rejecting replays is the receiver's job; we only supply the timestamp.
  - Deferred: secret rotation (already deferred under D1; the signature header can carry several space-separated signatures, which is how an overlap window would work), asymmetric signatures (Standard Webhooks `v1a`, Ed25519) (see **Deliberately deferred**).

### D7: UI and API

- **Decision:**
  - **Pages and routes** (all admin-only, inside the existing `RequireAuth` / `Layout`):

    | Route | Page | Content |
    |---|---|---|
    | `/developers` | Developer settings (the existing stub, reworked) | The endpoint list, an "Add endpoint" button and a link to the delivery log. The stub's inline add form moves to the shared form page. |
    | `/developers/endpoints/new` | Endpoint form (add) | One component, `WebhookEndpointForm` *(renamed in change 03; was `EndpointForm`, which was ambiguous outside a webhooks folder)*, shared by add and edit, following the `ContractList` → `NewContract` pattern. After creating, it goes to the edit page so the admin sees the secret straight away. |
    | `/developers/endpoints/:id` | Endpoint form (edit) | The same component, plus the secret. |
    | `/developers/deliveries` | Delivery log | Accepts `?endpoint=<id>`. |

  - **The endpoint form:**
    - URL. The hint for the local receiver becomes `http://localhost:8027/hook`, because the worker runs on the host (D4). The stub's `http://webhook-receiver:8027/hook` would be wrong.
    - Description, a text input.
    - Status, a select of Active and Disabled, defaulting to Active.
    - A "Reason for disabling" text input, optional, shown only when Disabled is selected. It's saved to `disabled_detail` (D1, as amended).
    - Event type, a select listing the registry's event types except `webhook.test` (today only `timesheet.submitted`). *(Changed by D8; was a read-only "Sends:" line.)* Editable on add only; read-only on edit.
    - On the edit page only: the secret, masked, with Reveal and Copy buttons.
  - **The endpoint list** shows the description, event type (D8), URL and status badge, with `disabled_detail` under the badge. Each row has three actions:
    - **Edit**: a link to the form. Re-enabling is done there.
    - **Send test**: queues a test, then shows "Test event queued — view in delivery log", linking to the log filtered to that endpoint.
    - **Delete**: confirmed with `window.confirm`, then a soft delete (D1), which cancels pending deliveries (D3).
  - **Test event: a fixed `webhook.test` event (D5), sent through the worker.** One path to delivery, and the test also exercises the worker. A test checks reachability, the receiver's signature check and a 2xx; it isn't a way of choosing what to send.
    - `services.send_test_event(endpoint)` queues the delivery directly, because `emit_event` only sends to active endpoints and D3 allows a test on a disabled one. It refuses a deleted endpoint *(amended in change 04)*.
    - The worker gives `webhook.test` a single attempt and never counts it towards auto-disable (D3).
    - The result appears in the delivery log a couple of seconds later, not in the button's response.
  - **The delivery log:**
    - The 50 most recent deliveries, newest first, optionally filtered by endpoint.
    - Columns: when, endpoint (description or URL), event type, status, attempt count, last response code or error.
    - Clicking a row expands its attempts: number, time sent, URL, response code or error, duration.
    - It refreshes itself every 5 seconds (`refetchInterval`), so queued tests and retries appear without a reload.
  - **API** (in `backend/webhooks/`, replacing the stubs):

    | Method and path | Does |
    |---|---|
    | `GET` / `POST /api/webhook-endpoints/` | List / create. The list omits the secret. |
    | `GET` / `PATCH` / `DELETE /api/webhook-endpoints/:id/` | Detail, including the secret / update / soft delete. |
    | `POST /api/webhook-endpoints/:id/test/` | Queue a test delivery; returns `202` with the delivery, in the log's shape (so its `id`) *(amended in change 08)*. |
    | `GET /api/webhook-deliveries/?endpoint=` | The 50 most recent deliveries for the admin's company, each with its attempts nested. Includes deliveries to deleted endpoints, marked `endpoint.deleted`. An `endpoint` id that isn't one of the company's gives an empty list, not a `404` (it filters the company's own log and reveals nothing); a non-UUID gives `400`; an empty value means no filter *(amended in change 08)*. |

    - Permissions: company admins only, scoped to their own company, following the existing `hasattr(user, 'company_admin')` pattern. Anyone else gets a 404.
    - The secret is read-only. Status changes in `PATCH` go through `services/endpoints.py`, which sets `status_changed_at`, sets or clears the reason and detail, and cancels pending deliveries on disable.
    - The frontend `WebhookEndpoint` type changes from `active: boolean` to the D1 fields.
- **Alternatives rejected:**
  - *(Was: an event-type select with one option. Reversed by D8, which adds the field.)*
  - Keeping the add form inline on the settings page: two forms for the same object; the shared page keeps add and edit identical.
  - A page for composing the test event: a hand-written payload matches no real event type, so it wouldn't exercise the receiver's real parsing.
  - Sending the test synchronously in the API request: two delivery paths instead of one.
  - Attempts in a separate API call per delivery: 50 rows with their attempts nested is one prefetched query.
- **Why:** the brief asks for create, edit, delete, send test and a delivery log showing what fired, when, response code and attempt number. This is the smallest UI that covers it, follows the app's existing page patterns, and surfaces what an admin needs: the secret, and why an endpoint is disabled.
- **Consequences / what we'd revisit:**
  - The secret is shown in full to any admin of the company; there's no "shown once" behaviour.
  - Deferred: a styled confirmation dialog, sending a realistic sample of a real event type, a full search form and pagination for the delivery log (see **Deliberately deferred**).

### D8: One event type per endpoint

- **Decision:** `WebhookEndpoint` gets an `event_type` field: the one event type the endpoint receives. Amends D1, D5 and D7.
  - **Model (D1):** `event_type`, a short text field whose choices are the event registry's types except `webhook.test` (today only `timesheet.submitted`). Index on `(company, event_type)`, which serves the emit query exactly. Fixed after creation: the API rejects a change, and the form shows it read-only on edit.
  - **Emit (D5):** `emit_event(company, event_type, data)` selects the company's active, non-deleted endpoints for that event type.
  - **UI (D7):** the form has an event-type select (one option today), and the endpoint list shows the event type.
  - **Test events** are unaffected: `webhook.test` can be sent to any endpoint, whatever its event type.
- **Alternatives rejected:**
  - No event type on the endpoint (the earlier D5/D7 position): every endpoint would receive every type, and adding a second type would mean adding the field, a migration, a backfill and a UI change later. The event type is core to what an endpoint *is*, so it belongs in the model from the start.
  - Several event types per endpoint, as an array field with a GIN index or as a subscription table (how Stripe and Svix model it): more machinery now (multi-select, array or join queries, list validation), and one receiver failing on one type could disable its delivery of all of them.
- **Why:** this lays the cheap part of the foundations now. Adding a second event type needs no change to the database schema: register it, add its call site, and admins create endpoints for it. Because `event_type` takes its choices from the registry, Django still generates a migration that changes only the choices and makes no database change *(amended in change 01)*. The index for the hot query is known up front. And failures and auto-disable are isolated per event type, so a receiver that breaks on one type doesn't switch off the others.
- **Consequences / what we'd revisit:**
  - A receiver that wants several event types at one URL needs one endpoint per type, each with its own secret.
  - Changing an endpoint's event type is not allowed, because it would change the meaning of its delivery history; create a new endpoint instead.
  - Deferred: several event types per endpoint; moving there from this model is a contained migration (see **Deliberately deferred**).


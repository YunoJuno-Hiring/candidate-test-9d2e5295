# Candidate Notes

## What I built and why

**Task C, outbound webhooks:** the one fullstack task. Mostly kept simple, with some additional depth in the delivery and failure handling. The chosen event is `timesheet.submitted` which offers the most value as it is not initiated by the company.

## Key implementation notes

Each decision, with the alternatives I rejected, is in [`docs/webhooks/design.md`](docs/webhooks/design.md).

- **Async, through a transactional outbox.** Submitting a timesheet writes a delivery and a queue row in the same transaction as the save, so the event is recorded if and only if the change is. A worker (`task worker`) polls Postgres, claims rows with `FOR UPDATE SKIP LOCKED` and sends outside any transaction. No new infrastructure, and several workers can run safely.
- **Model:** the endpoint, the delivery (the permanent record), the queue (a row only while a delivery is pending) and the attempt (one per HTTP request: the log).
- **Retries and outages:** 8 attempts with jitter over about 22 hours, enough to ride out a long outage. An endpoint is auto-disabled only when a delivery gives up *and* nothing has reached it since, so one bad payload can't switch off a working integration.
- **Signing and dedupe:** [Standard Webhooks](https://www.standardwebhooks.com/) HMAC signatures, so receivers can verify with an off-the-shelf library. Delivery is at-least-once; receivers dedupe on the event id (`Webhook-Id`), which is the same on every retry. The payload is a versioned envelope around a snapshot of the entry.
- **Outside the task:** added the `webhook-receiver` service missing from `docker-compose.yml`, and stopped a timesheet PATCH from moving an entry to another company's contract. Not fixed: timesheet status transitions are unchecked.
- **Tests:** 214 backend tests (41 before), with the clock and HTTP controlled. The frontend was type-checked and checked by hand.

## Workflow and AI tooling

The approach was intentionally AI-first, run from a workspace of markdown files holding the whole operating framework. AI helped set up the environment; I chose the task myself and had AI critique the choice.

Most of the time went into the design: stepping through the models and the delivery log, weighing options and recording each decision with its rationale, along with what to defer. AI evaluated each step and looked for flaws before it went into a design document.

The design became a roadmap of small change-sets, one commit each, and a spec-to-commit cycle handed to AI: a fresh Claude Code session took each feature change through spec, tests first, implementation, verification and an AI code review, then stopped for my review of the diff in Fork before committing. Tools: Claude Code (desktop app), Nix under WSL, and Fork.

## Next four hours

1. Email the company's admins when an endpoint is auto-disabled.
2. Resend a failed delivery from the log (same event id), and pause and resume: hold events while an endpoint is disabled and deliver them on re-enable, instead of cancelling.
3. Harden the boundary: block private and loopback endpoint URLs (SSRF), and rotate secrets with an overlap window.
4. `timesheet.approved` and `timesheet.rejected`, alongside Task A.
5. Frontend component tests for the form and the log.

The full deferred list, with a reason for each, is in the PR description.

# Feature specification: Nightly capture pull request

**Created**: 2026-12-18
**Status**: Implemented in source; host migration pending operator action
**Supersedes**: the timer migration note in [reviewed capture](../001-reviewed-capture/spec.md)

The installed `config-backup.service` still ran the pre-September `sync.fish`
from its checkout. That copy committed to `main` and pushed directly. Since
2026-08-08 every push was rejected because `main` had moved on through reviewed
pull requests, and the script reported success anyway. The checkout held 97
unpublished commits by 2026-12-18. The reviewed capture helper deliberately
never publishes, so nothing reached the repository for four months.

This feature publishes host drift without bypassing review: one rolling pull
request, refreshed nightly.

## User scenarios and testing

### Review nightly drift as one pull request (P1)

1. Given host state that differs from `main`, a run commits the capture on
   `capture/nightly` with `main` as its only parent, pushes the branch, and
   opens one pull request against `main`.
2. Given an open capture pull request and unchanged host state, a run does not
   push or edit the pull request.
3. Given new drift, a run force-pushes a fresh capture and updates the title
   and description of the existing pull request.
4. Given host state that matches `main`, a run closes the open pull request
   with a comment and deletes the branch.
5. Given leftovers from an interrupted run, the next run discards them.

### Fail visibly (P1)

1. A checkout on any branch other than `capture/nightly` is refused before
   anything changes.
2. A failed capture, missing token, rejected push or API error exits nonzero,
   so the systemd unit records a failure. Capture failure publishes nothing.

### Capture what the account may read (P2)

1. Entries the capturing account cannot read inside a captured directory are
   skipped with a notice; readable siblings are captured.
2. A required source that cannot be read still fails the capture.

## Requirements

- **FR-001**: The publisher MUST NOT push to the base branch. The capture
  branch MUST differ from the base.
- **FR-002**: Each run MUST rebuild the capture branch from the fetched base,
  run the base's `sync.fish`, and publish only with `--publish`.
- **FR-003**: Pushes MUST use a lease on the last fetched branch value.
- **FR-004**: The token MUST come from the systemd credential `github-token`,
  falling back to `GITHUB_TOKEN`, and MUST NOT be written to output or Git.
- **FR-005**: The pull request description MUST list changed paths only, never
  file contents, because the repository is public.
- **FR-006**: The service MUST see only the captured user folders, read-only,
  independent of home-directory permissions.

## Success criteria

- **SC-001**: Disposable tests cover every scenario above against local bare
  repositories and a fake API, without network or live configuration.
- **SC-002**: After host migration, a manual run of `config-backup.service`
  opens the first capture pull request, and CI passes on it.

## Boundaries

Merging remains a reviewed operator decision. Applying the tracked unit to the
host is a separate, explicitly authorized operation with the rollback in the
plan.

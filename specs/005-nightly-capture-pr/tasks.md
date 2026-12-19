# Tasks

- [x] Diagnose the stalled backup: installed unit ran the old direct-push
  script; pushes rejected since 2026-08-08; 97 unpublished commits.
- [x] Implement the publisher and its disposable tests (9 cases). Deliberate
  faults (no clean, ignored capture failure, PR left open, re-push of an
  unchanged capture, edit of an unchanged PR) each fail a test.
- [x] Skip unreadable private entries in `sync.fish`; tests cover skipped
  entries, readable siblings and an unreadable required source.
- [x] Update the tracked unit; `systemd-analyze verify` reports no unit errors.
- [x] Remove the three invalid host Fish completions that CI already rejects
  (backed up outside the repository).
- [ ] Operator: host migration steps 1–3 from the plan.
- [ ] Operator: confirm the first capture pull request and its CI (SC-002).

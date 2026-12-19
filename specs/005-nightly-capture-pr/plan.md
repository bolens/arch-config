# Plan

## Source changes

- `scripts/publish-capture.py`: standard-library publisher. It fetches, resets
  `capture/nightly` to `origin/main`, cleans untracked files, runs
  `sync.fish --apply`, commits, then pushes with a lease and drives the pull
  request through the REST API.
- `sync.fish`: skip unreadable entries inside captured directories with a
  notice. Two root-only drop-in directories and one private `environment.d`
  file on this host would otherwise fail every run.
- `etc/systemd/system/config-backup.service`: run the publisher, load the token
  credential, and bind the Fish and `environment.d` folders read-only under
  `/run/config-capture/user-config`. The existing hardening drop-ins stay.
- Tests: `tests/test_publish_capture.py` and new cases in `tests/test_sync.py`.

## Constitution check

- I. Capture output still goes through a reviewable diff; nothing reaches
  `main` without a merged pull request.
- IV. The token stays in root's credential store; unreadable files are never
  copied; the description carries paths only.
- III/V. Systemd changes are source-only here. Host application follows the
  migration below and needs explicit operator action.

## Host migration (operator)

1. Archive the 97 unpublished commits in the checkout under
   `refs/archive/branches/auto-sync-20260809-20261218`, fetch, and switch the
   checkout to `capture/nightly` at `origin/main`.
2. Store a fine-grained token (this repository; Pull requests: read and write)
   at `/etc/credstore/arch-config-capture.github-token`, mode 0600, root.
3. Install the merged unit, `daemon-reload`, and start the service once.
4. Confirm the run opened a pull request and CI passes on it.

Rollback: restore the previous unit from the backup taken in step 3,
`daemon-reload`, and switch the checkout back to `main`. The archived ref keeps
the old commits. Revoke the token if the feature is abandoned.

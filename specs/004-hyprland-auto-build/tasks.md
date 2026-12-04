# Tasks

- [x] Implement snapshot selection, recipe carry-forward, rootless build and regression gate.
- [x] Implement immutable package admission, local repository and transaction checks.
- [x] Add focused admission/failure tests and updater integration.
- [x] Run a real complete candidate build and test cycle.
- [x] Deploy the expanded path, seed known-good artifacts and remove permanent holds.
- [x] Verify normal update selection, rejection of unvalidated replacements and rollback retention.
- [x] Record evidence and clean task-owned disposable build containers.

Focused evidence: 21 arch-config tests passed in `/tmp/hyprland-auto-arch-tests.log`; full pre-push checks passed in `/tmp/hyprland-auto-full-validation.log`. Native updater validation passed in `/tmp/hyprland-auto-overlay-validation.log`; integration is committed locally as `d55bb53f8`.

Operational evidence (2026-12-04):

- Built `hyprland 0.57.2-12.2` and `omarchy-hyprland-titlebars 0.7.4-1.2` from Omarchy recipe commit `72feec08f0e52a5d6c1c4dce8e6d57c2bab52ee9`. The clipboard patch applied cleanly. Build environment preparation exposed a mirror signature endpoint failure and nested pacman hook namespace restriction; the final builder uses database-carried packager signatures and container-only `DisableSandboxNetwork` while retaining required signature verification.
- Initial nested launch identified missing render-node access. The final test function exposes render nodes, excludes primary DRM devices, and passed all eight exact-content cases, plugin loading and compositor liveness with zero net anonymous KiB growth. The parent desktop and clipboard remained separate.
- Full build log: `/home/panda/dev/checkouts/hyprland-clipboard-fix-20261204/evidence/automatic-builder-trial-3.log`. Final passing regression: `automatic-candidate-regression.log` in the same evidence directory. Machine-readable proof and results: `/home/panda/.cache/hyprland-clipboard/jobs/build-2-jaztiylf/proof.json` and `regression/evidence/candidate-results.json`.
- Published both archives and their proof to root-owned `/var/lib/hyprland-clipboard-guard/repo` and `approved.json`. Seeded the catalogue with the original validated installed pair. Guard and policy deployment receipt: `automatic-update-install.log`; root receipt: `/var/lib/hyprland-clipboard-guard/automatic-installation.json`.
- Removed clipboard IgnorePkg holds; local repository is first. Normal full update resolves the new pair, validated against the same repository snapshot in `automatic-full-update-plan.tsv`. Deployed `--prepare --no-refresh` reuses the admitted unchanged snapshot without rebuilding.
- Real host ALPM negative fixtures block unvalidated compositor/plugin upgrades and removal while allowing unrelated packages, using an isolated database and metadata-only fixtures. Actual positive admission was proven by reinstalling the approved pair with the deployed hook in a disposable container: `automatic-container-admission.log`. No unrelated host package upgrade was run.
- Original package archives remain in root-owned `packages/`, installed and newest approved pairs remain in the repository/catalogue, and the previous guarded hold configuration is backed up in `automatic-update-rollback/`. Source helper/policy bytes match deployed files.
- Final native updater check passed in `/tmp/hyprland-auto-overlay-final.log`. Host Hyprland PID 925714 remained running at about 226 MiB RSS, both original monitors remained active, and configuration errors were empty. The host still runs `0.57.2-12.1`; the next normal full update selects the new admitted pair.
- Removed only task-owned Podman images; unrelated containers/storage were preserved. Cleanup receipt: `automatic-build-cleanup.log`. Keep three recent job workspaces for diagnostics; subsequent successful runs prune older task workspaces.

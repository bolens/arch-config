# Hyprland clipboard updates

Bamboo's normal Omarchy full update carries the clipboard fix forward automatically. It builds a new Hyprland and matching titlebars pair before the system package transaction, then admits only the exact archives that pass regression. There are no permanent `IgnorePkg` holds and no automatic desktop restarts.

## Build and admission

`hyprland-clipboard-update --prepare` refreshes the effective repository snapshot, selects the published Omarchy recipes, preserves their existing checksummed patches, and adds the local clipboard patch with zero fuzz. A recipe or dependency snapshot change triggers a rebuild. If the patch no longer applies, the unpatched upstream candidate must pass the same complete suite before it can replace the local fix.

Builds run unprivileged in a rootless Podman container against the pending package databases, using a digest-pinned Arch build image and public packager keyrings. Package signatures remain required. The build has bounded CPU/RAM; only a separate regression container receives the parent Wayland socket and GPU render nodes. Primary DRM devices are excluded. Its nested compositor has a separate clipboard, runtime directory and session management. The running desktop stays open.

The gate requires eight exact clipboard transfers (direct, large, delayed reader, concurrent, aborted reader, primary and reverse direction), less than 16 MiB retained anonymous growth, a live compositor and a loaded titlebars plugin. Successful compilation alone cannot admit a package.

Publication uses normal sudo authentication. The publisher checks package identities and hashes, copies immutable archives to the root-owned local repository, and records the test proof in `/var/lib/hyprland-clipboard-guard/approved.json`. The pacman pretransaction hook binds the actual transaction to those exact local archive bytes, including root-owned pacman cache copies whose hashes match the canonical approved archive, rejecting stock or manual unvalidated replacements and protected removals. The local repository precedes other providers; the updater preserves its existing CachyOS/NVIDIA policy and performs the normal dependency-checked full upgrade against the tested snapshot.

Any download, patch, build, plugin, content or memory failure stops the update before replacing the working pair. No dependency checks or signature checks are disabled. Repair the reported cause and retry the normal update. Do not force dependencies or bypass the hook.

## Status and evidence

```sh
hyprland-clipboard-update --status
/usr/local/libexec/hyprland-clipboard-guard --check
```

The last attempt is in `~/.cache/hyprland-clipboard/status.json`; its job directory contains build outputs, `proof.json`, regression results and the nested compositor log. The root approval catalogue records source commit, dependency snapshot, build-image digest, patch mode, package hashes and test results. An unchanged snapshot reuses the admitted pair. Native updater integration lives in the local Omarchy overlay so its existing update wrapper carries it through upstream updates.

## Recovery and ownership

The initial known-good pair stays outside cache cleanup in `/var/lib/hyprland-clipboard-guard/packages/`. The local repository retains the installed pair and the two newest approved pairs. The migration backup is under `/var/lib/hyprland-clipboard-guard/automatic-update-rollback/`; restore its reviewed files to return to the earlier guarded hold policy. Do not overwrite unrelated later pacman changes.

For an emergency package rollback, use a complete known-good pair and temporarily disable only this hook in a root shell with a trap restoring it. Run a dependency-checked `pacman -U` transaction, then restore/check policy and restart the desktop at an agreed time. A package rollback may require matching library rollback; never force dependencies. Existing compositor processes continue until the session is restarted.

Tracked helpers are in `usr/local/` in arch-config. The root-owned maintenance inputs are installed at `/usr/local/share/hyprland-clipboard`; their reviewed source is `maintenance/hyprland-clipboard/`. Runtime databases, image layers, archives and test outputs stay out of Git. The package recipe and tests remain the retirement gate when upstream fixes the clipboard bridge.

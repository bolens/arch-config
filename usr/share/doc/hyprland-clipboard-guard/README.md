# Hyprland clipboard update protection

Bamboo runs a locally patched Hyprland 0.57.2-12.1 with the matching Omarchy titlebars plugin. The original clipboard bridge leaked X11 property replies and truncated large copies when a Wayland receiver read slowly. The patched package passed eight synthetic clipboard cases, including backpressure, concurrent transfers, primary selection, cancellation and reverse transfers. The exact installed binary has SHA-256 `126432722638cb82e11c63983d2433cceef52870003ad29431ccabfe35806be8`.

## Automatic update behavior

`/etc/pacman.d/hyprland-clipboard.conf`, included from pacman's options section, holds `hyprland` and `omarchy-hyprland-titlebars`. The local Omarchy updater reads the effective `IgnorePkg` patterns before adding explicit compatibility targets. Other packages continue through the normal dependency-checked update transaction.

`/etc/pacman.d/hooks/00-hyprland-clipboard-guard.hook` aborts before a transaction can install, upgrade, downgrade, reinstall or remove either protected package. It also matches the compositor executables and the titlebars library by path, protecting against replacement packages with different names. Explicit repository targets, local `pacman -U` archives and dependency-driven replacements cannot silently bypass this check. A transaction requiring an incompatible library or compositor upgrade must remain blocked until a matching tested pair is ready; do not force dependencies.

Run `/usr/local/libexec/hyprland-clipboard-guard --check` to check the package holds and tested binary. There is no environment-variable bypass and no automatic unpin based on a version number. The hold is temporary, pending a validated replacement. It does not claim that the patch applies unchanged to unseen releases.

## Updating to a replacement

1. Obtain the current Omarchy package recipe and retain its required patches. Rebase the clipboard patch onto the new source, or confirm that upstream contains the complete backpressure and transfer-routing fix before dropping it. Keep source checksums and package metadata current.
2. Build the candidate unprivileged with bounded CPU/RAM. If its ABI changes, build a matching titlebars plugin too. The recovery source includes the original recipe, patch and regression programs under `maintenance/hyprland-clipboard/` in the arch-config repository; the original investigation is `/home/panda/dev/checkouts/hyprland-clipboard-fix-20261204`.
3. Extract the candidate into a staging directory and run the eight clipboard cases with the matching plugin. Require complete, byte-identical payloads, low retained anonymous RAM, a live compositor, and successful plugin loading. Inspect package files and dependencies. A newer version number or a successful compile is insufficient.
4. Preserve the working package pair under `/var/lib/hyprland-clipboard-guard/packages/` before replacing it. Disable only this hook for the explicitly approved, validated transaction, then restore it even if installation fails. For example, use a root shell with a trap:

   ```sh
   hook=/etc/pacman.d/hooks/00-hyprland-clipboard-guard.hook
   mv "$hook" "$hook.disabled"
   trap 'mv "$hook.disabled" "$hook"' EXIT HUP INT TERM
   pacman -U /absolute/path/to/validated-hyprland.pkg.tar.zst /absolute/path/to/matching-titlebars.pkg.tar.zst
   ```

5. Keep the holds while carrying a local patch. Update the helper's expected binary digest, saved package pair and source metadata to the newly validated artifacts. Restart the desktop only at an agreed time, then verify the active executable, displays, plugin, configuration and RAM.
6. Retire the holds and hook only after an upstream-provided pair passes the same regression. Remove only the clipboard-specific Include, policy file, hook and helper; preserve unrelated pacman configuration. Keep a verified rollback package.

## Recovery

The root-owned package copies under `/var/lib/hyprland-clipboard-guard/packages/` are outside package-cache cleanup. Restore that known-good pair using the controlled hook-disable procedure above, then restart the session at an agreed time. Existing compositor processes keep running until restarted.

To undo just this protection, remove the clipboard-specific Include from `/etc/pacman.conf`, the policy file, hook and helper. The installation's original pacman configuration is retained under `/var/lib/hyprland-clipboard-guard/rollback/`; do not blindly restore it over later unrelated configuration changes. No running session restart is needed to enable or remove the update protection.

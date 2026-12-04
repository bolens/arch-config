# Automatic Hyprland clipboard maintenance

Bamboo must keep receiving Hyprland updates while preserving the clipboard fix. A permanent `IgnorePkg` hold does not satisfy this requirement.

## Acceptance

- Each normal full Omarchy update checks the published Omarchy compositor/plugin recipes and the pending dependency snapshot.
- A changed candidate is built unprivileged in a rootless container against that snapshot. The local patch is applied without fuzz when applicable. If it cannot apply, an unpatched candidate is admissible only when the full regression demonstrates that upstream already fixes the behavior.
- The matching titlebars plugin is rebuilt against the candidate's headers. All eight byte-integrity cases, bounded retained anonymous memory and plugin loading must pass before publication.
- A passing, hash-bound pair enters a root-owned local repository and the normal dependency-checked system transaction. No permanent package hold remains.
- Replacements from other repositories or unvalidated local archives remain blocked. Failure keeps the working pair and surfaces the cause, never silently dropping the patch or forcing dependencies.
- The workflow never restarts the desktop automatically. Keep a known-good package pair for rollback.
- Prove one complete build/test/publication cycle and both rejection and admission behavior. Avoid running an unrelated full host upgrade during setup.

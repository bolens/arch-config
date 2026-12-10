# Clipboard patch maintenance inputs

These are the source inputs for Bamboo's validated local `hyprland 0.57.2-12.1` package: the exact Omarchy recipe, its eight existing patches, the clipboard backpressure patch and the regression programs. Package archives and build output are excluded from Git.

The installed policy is documented in `usr/share/doc/hyprland-clipboard-guard/README.md` at the repository root. The currently working package pair is preserved separately under `/var/lib/hyprland-clipboard-guard/packages/` on the host.

The automatic updater installs these inputs under `/usr/local/share/hyprland-clipboard` and performs the recipe carry and isolated test cycle for normal full updates. See `hyprland-clipboard-update --status` for the last attempt.

For a manual investigation, update the recipe from the corresponding Omarchy release, rebase the patch without fuzzy matches, rebuild against the intended libraries and inspect the package. Compile the synthetic X11 source, then test the extracted candidate in an isolated nested compositor:

```sh
mkdir -p evidence
g++ -std=c++20 -O2 tests/clipboard-owner.cpp -lxcb -o tests/clipboard-owner
python3 tests/clipboard-regression.py \
  --binary /absolute/staging/path/usr/bin/Hyprland \
  --plugin /absolute/staging/path/to/matching-titlebars.so \
  --label candidate
```

Run this from this directory in a Wayland session. It creates a temporary nested compositor, uses synthetic clipboard contents and closes its own test processes. It disables session-environment export and desktop target management in that instance. It does not install the candidate or restart the real desktop. The result and compositor log are written to `evidence/`.

Require all eight content checks, the plugin check and the memory check to pass. The original package failed six cases and retained about 174 MiB; the fixed package passed all eight with zero net anonymous-memory growth in that run. Repeat the same tests when adopting an upstream fix, before retiring the local protection.

Upstream Hyprland code remains under the BSD 3-Clause license in `UPSTREAM-LICENSE`. Omarchy packaging inputs retain the license in `OMARCHY-PACKAGING-LICENSE`.

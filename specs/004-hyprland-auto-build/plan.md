# Plan

Expand the current root-owned guard with an approval catalogue and a local repository seeded from the already validated installed pair. Add a non-root container builder and a sudo-authenticated publisher, then integrate preparation before full Omarchy package transactions. Only after admission tests pass, replace the hold configuration with the local repository and remove the old IgnorePkg entries.

Build and test rootless; only the publisher changes root-owned repository state. Do not grant passwordless host privileges or mount host package-manager state writable. Copy public keyrings and a read-only repository database snapshot into the build context. Run package installation inside the container, then test the candidate in a nested compositor with its own clipboard. Bind the parent Wayland socket and GPU render nodes for that test; Aquamarine's allocator requires the render node even for nested rendering. Never expose primary DRM devices or modesetting control. This requirement was established by the first real container test.

Commit source and deployment changes separately from runtime receipts. Retain the old protection configuration and package pair as rollback inputs. Source ownership: arch-config maintenance module and usr/local helpers; local Omarchy overlay handles update ordering and provider selection. No public upstream publication is part of this task.

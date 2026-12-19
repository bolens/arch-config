# Desktop Java runtime guard

[Documentation](README.md)

`usr/local/libexec/desktop-java4shell` keeps bundled Java runtimes in desktop
applications protected against CVE-2026-114938 until each package ships a fixed
runtime. Two pacman hooks call it:

- `06-desktop-java4shell-lock.hook` runs before a transaction that installs or
  upgrades a guarded package. It blocks launching the application while pacman
  replaces its files, and aborts the transaction if it cannot do so.
- `95-desktop-java4shell.hook` runs afterwards. It checks the new runtime and
  either retires the local protection or reapplies it.

## Protection per application

`APPS` names each guarded application, its packages, its runtime directory and,
for some, a launcher options file. The guard first confirms that the runtime
files match the package's own metadata, then:

- **Applications with a launcher options file** (Writerside, Cryptomator) keep
  the vendor runtime. If the runtime is at least the minimum fixed release in
  `FIXED`, or the vendor options already disable the affected intrinsic, the
  guard removes its own changes; otherwise it adds `-XX:-UseBASE64Intrinsics`.
- **Other applications** (Bitwig, Shutter Encoder) use the vendor runtime when
  it is at least the fixed release, or, for Shutter Encoder, when every vendor
  launcher disables the intrinsic. Otherwise the guard swaps in a fixed runtime
  built from its local template.

Whenever protection cannot be verified, the application stays unlaunchable
instead of running unprotected.

## State and recovery

Runtime state lives in `/var/lib/desktop-java4shell` and is never captured:
saved permissions, original launcher options, replacement runtimes and the
lock. Original vendor files are retained in `/var/lib/desktop-java4shell-20261119`.

A replacement runtime can leave files that the next package version does not
own. If pacman reports conflicting files under a guarded runtime directory,
move those unowned files aside and rerun the upgrade; the post-transaction
hook then retires or reapplies the protection.

To stop guarding an application, remove it from `APPS`, `APP_ROOTS` and both
hooks' `Target` lists, then delete its files in the state directory. Retire
the guard entirely once every application reports vendor protection.

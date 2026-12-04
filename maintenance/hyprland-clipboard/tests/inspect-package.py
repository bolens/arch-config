#!/usr/bin/env python3
"""Inspect the locally built archive without installing it."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile


def metadata(package):
    text = subprocess.check_output(["bsdtar", "-xOf", str(package), ".PKGINFO"], text=True)
    result = {}
    for line in text.splitlines():
        if " = " in line:
            key, value = line.split(" = ", 1)
            result.setdefault(key, []).append(value)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("original", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    info = metadata(args.package)
    original = metadata(args.original)
    problems = []
    if info["pkgname"] != ["hyprland"] or info["pkgver"] != ["0.57.2-12.1"] or info["arch"] != ["x86_64"]:
        problems.append("unexpected package identity")
    if sorted(info.get("depend", [])) != sorted(original.get("depend", [])):
        problems.append("runtime dependency contract changed")
    if info.get("provides", []) != original.get("provides", []):
        problems.append("provided package contract changed")
    source = subprocess.Popen(["zstd", "-dc", str(args.package)], stdout=subprocess.PIPE)
    members = []
    with tarfile.open(fileobj=source.stdout, mode="r|") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts:
                problems.append("unsafe archive path: " + member.name)
            if member.uid != 0 or member.gid != 0:
                problems.append("non-root archive ownership: " + member.name)
            if not member.issym() and member.mode & 0o6022:
                problems.append("unexpected writable or privileged mode: " + member.name)
            if (member.issym() and PurePosixPath(member.linkname).is_absolute()
                    and (str(path), member.linkname) != ("usr/bin/hyprland", "/usr/bin/Hyprland")):
                problems.append("absolute symlink: " + member.name)
            members.append(str(path))
    source.stdout.close()
    if source.wait():
        problems.append("decompression failed")
    old_members = [str(PurePosixPath(name)) for name in
                   subprocess.check_output(["bsdtar", "-tf", str(args.original)], text=True).splitlines()]
    if set(members) != set(old_members):
        problems.append("installed file layout changed")
    report = {"package": str(args.package.resolve()), "sha256": hashlib.file_digest(args.package.open("rb"), "sha256").hexdigest(),
              "identity": {k: info[k] for k in ("pkgname", "pkgver", "arch")}, "members": len(members),
              "same_runtime_dependencies": sorted(info.get("depend", [])) == sorted(original.get("depend", [])),
              "same_file_layout": set(members) == set(old_members), "problems": problems, "passed": not problems}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return bool(problems)


if __name__ == "__main__":
    raise SystemExit(main())

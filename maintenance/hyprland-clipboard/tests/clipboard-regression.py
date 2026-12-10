#!/usr/bin/env python3
"""Exercise a real X11 INCR source and Wayland readers in an isolated compositor."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent


def wait_for(probe, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = probe()
        if result:
            return result
        time.sleep(0.05)
    raise TimeoutError("condition not reached")


def anonymous_kib(pid):
    return int(re.search(r"^RssAnon:\s+(\d+)", Path(f"/proc/{pid}/status").read_text(), re.M)[1])


def expected(size):
    # The source's deterministic pattern repeats after 26 pages.
    period = bytes(97 + (i // 4096 + i % 4096) % 26 for i in range(26 * 4096))
    return (period * (size // len(period) + 1))[:size]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--expect-failure", action="store_true")
    parser.add_argument("--plugin")
    args = parser.parse_args()
    runtime = Path(tempfile.mkdtemp(prefix="hc-"))
    env = os.environ.copy()
    parent_socket = str(Path(env["XDG_RUNTIME_DIR"]) / env["WAYLAND_DISPLAY"])
    for key in ("DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "NOTIFY_SOCKET", "XAUTHORITY"):
        env.pop(key, None)
    env.update(XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY=parent_socket,
               AQ_DRM_DEVICES="/dev/null", HYPRLAND_NO_SD_VARS="1",
               HYPRLAND_NO_SD_TARGET="1", HYPRLAND_NO_SD_NOTIFY="1",
               HYPRLAND_NO_CRASHREPORTER="1", LIBGL_ALWAYS_SOFTWARE="1")
    log_path = ROOT / "evidence" / f"{args.label}-compositor.log"
    log = log_path.open("w")
    compositor = subprocess.Popen([args.binary, "--config", str(ROOT / "tests/headless.lua")],
                                  env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    owners = []
    readers = []
    report = {"label": args.label, "binary": args.binary, "compositor_pid": compositor.pid, "cases": []}
    try:
        def compositor_socket():
            if compositor.poll() is not None:
                raise RuntimeError(f"test compositor exited {compositor.returncode}")
            return next(runtime.glob("hypr/*/.socket.sock"), None)
        ipc = wait_for(compositor_socket)

        def request(command):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(5)
                sock.connect(str(ipc))
                sock.sendall(command.encode())
                out = bytearray()
                while chunk := sock.recv(65536):
                    out.extend(chunk)
                return out.decode()

        display = wait_for(lambda: re.search(r"suitable display socket at DISPLAY: (:\d+)", log_path.read_text()))[1]
        env["DISPLAY"] = display
        wayland = wait_for(lambda: next((p for p in runtime.glob("wayland-*") if not p.name.endswith(".lock")), None))
        env["WAYLAND_DISPLAY"] = wayland.name
        if args.plugin:
            report["plugin_load"] = request("/plugin load " + args.plugin).strip()
            if report["plugin_load"] != "ok":
                raise RuntimeError("plugin compatibility check failed: " + report["plugin_load"])

        def owner(chunks=32, chunk_size=1024 * 1024, primary=False):
            proc = subprocess.Popen([str(ROOT / "tests/clipboard-owner"), str(chunks), str(chunk_size),
                                     "primary" if primary else "clipboard"],
                                    env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True)
            owners.append(proc)
            if not proc.stdout.readline().startswith("WINDOW "):
                raise RuntimeError("X11 owner failed: " + proc.stderr.read())
            client = wait_for(lambda: next((c for c in json.loads(request("j/clients")) if c["pid"] == proc.pid), None))
            focused = request('/dispatch hl.dsp.focus({window="address:' + client["address"] + '"})')
            if focused.strip() != "ok":
                raise RuntimeError("focus failed: " + focused)
            proc.stdin.write("own\n")
            proc.stdin.flush()
            if proc.stdout.readline().strip() != "OWNER":
                raise RuntimeError("owner did not acquire clipboard")
            if not primary:
                wait_for(lambda: "text/html" in subprocess.run(["wl-paste", "--list-types"], env=env,
                         capture_output=True, text=True, timeout=3).stdout)
            return proc

        def receive(delay=0.0, abort=False, primary=False):
            proc = subprocess.Popen(["wl-paste", "--no-newline", "--type", "text/html"] + (["--primary"] if primary else []), env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            readers.append(proc)
            time.sleep(delay)
            if abort:
                proc.stdout.read(4096)
                proc.stdout.close()
                proc.terminate()
                proc.wait(timeout=3)
                return {"aborted": True}
            data, error = proc.communicate(timeout=20)
            return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                    "exit": proc.returncode, "error": error.decode(errors="replace")[:300]}

        small = owner(1, 1024)
        result = receive()
        result.update(name="small-direct", expected_bytes=1024,
                      exact=result["bytes"] == 1024 and result["sha256"] == hashlib.sha256(expected(1024)).hexdigest())
        report["cases"].append(result)
        small.terminate()
        small.wait(timeout=3)
        big = owner()
        size = 32 * 1024 * 1024
        digest = hashlib.sha256(expected(size)).hexdigest()
        before = anonymous_kib(compositor.pid)
        for name, delay in (("large-fast", 0), ("large-backpressure", 0.4)):
            result = receive(delay)
            result.update(name=name, expected_bytes=size, exact=result["bytes"] == size and result["sha256"] == digest)
            report["cases"].append(result)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(receive, delay) for delay in (0.2, 0.4)]
            for index, future in enumerate(futures):
                result = future.result()
                result.update(name=f"concurrent-{index}", expected_bytes=size,
                              exact=result["bytes"] == size and result["sha256"] == digest)
                report["cases"].append(result)
        receive(0.05, abort=True)
        result = receive(0.1)
        result.update(name="after-aborted-reader", expected_bytes=size,
                      exact=result["bytes"] == size and result["sha256"] == digest)
        report["cases"].append(result)
        # Subscribe before the change: this release does not send an existing
        # primary offer when a fresh data-control client binds.
        primary_reader = subprocess.Popen(["wl-paste", "--primary", "--type", "text/html", "--watch", "/usr/bin/cat"],
                                          env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        readers.append(primary_reader)
        time.sleep(0.2)
        owner(chunks=8, primary=True)
        primary_size = 8 * 1024 * 1024
        time.sleep(0.2)
        primary_data = bytearray()
        primary_deadline = time.monotonic() + 10
        while len(primary_data) < primary_size and time.monotonic() < primary_deadline:
            if select.select([primary_reader.stdout], [], [], 0.2)[0]:
                chunk = os.read(primary_reader.stdout.fileno(), 65536)
                if not chunk:
                    break
                primary_data.extend(chunk)
        os.killpg(primary_reader.pid, signal.SIGTERM)
        primary_reader.wait(timeout=3)
        result = {"name": "primary-backpressure", "bytes": len(primary_data), "expected_bytes": primary_size,
                  "exact": primary_data == expected(primary_size)}
        report["cases"].append(result)

        reverse_data = expected(8 * 1024 * 1024)
        native_owner = subprocess.Popen(["wl-copy", "--foreground", "--type", "text/html"], env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        owners.append(native_owner)
        native_owner.stdin.write(reverse_data)
        native_owner.stdin.close()
        time.sleep(0.2)
        reverse = subprocess.run(["xclip", "-selection", "clipboard", "-o", "-target", "text/html"],
                                 env=env, capture_output=True, timeout=20)
        report["cases"].append({"name": "wayland-to-x11", "bytes": len(reverse.stdout),
                                "expected_bytes": len(reverse_data), "exit": reverse.returncode,
                                "exact": reverse.returncode == 0 and reverse.stdout == reverse_data})
        time.sleep(0.3)
        report["anonymous_growth_kib"] = anonymous_kib(compositor.pid) - before
        report["compositor_alive"] = compositor.poll() is None
        report["passed"] = (all(c["exact"] for c in report["cases"])
                            and report["anonymous_growth_kib"] < 16 * 1024 and report["compositor_alive"])
    except Exception as error:
        report["error"] = str(error)
        report["passed"] = False
    finally:
        for proc in readers + owners:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if compositor.poll() is None:
            os.killpg(compositor.pid, signal.SIGTERM)
            try:
                compositor.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(compositor.pid, signal.SIGKILL)
                compositor.wait()
        log.close()
        shutil.rmtree(runtime)
        (ROOT / "evidence" / f"{args.label}-results.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    if args.expect_failure:
        reproduced = bool(report["cases"]) and not report.get("error") and not report["passed"]
        return 0 if reproduced else 1
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

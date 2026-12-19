"""Exercise nightly capture publication against disposable repositories and a fake API."""

import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "publish-capture.py"
BRANCH = "capture/nightly"
# Stand-in for the reviewed sync.fish on the base branch: copies one host file.
STUB_SYNC = """argparse apply 'user-config-root=' 'destination=' -- $argv
or exit 2
if test -e "$_flag_user_config_root/fail"
    exit 3
end
cp -- "$_flag_user_config_root/state.txt" "$_flag_destination/state.txt"
"""


class FakeGitHub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        server = self.server
        server.requests.append((self.command, self.path, body,
                                self.headers.get("Authorization")))
        if server.fail_method == self.command:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"message":"fixture failure"}')
            return
        if self.command == "GET":
            payload = server.pulls
        elif self.command == "POST" and self.path.endswith("/pulls"):
            payload = {"number": 7, "html_url": "https://example.invalid/pull/7"}
            server.pulls = [payload]
        else:
            payload = {}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PATCH = respond


class PublishCaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.origin, self.seed, self.clone, self.user = (
            root / "origin.git", root / "seed", root / "clone", root / "user config")
        self.user.mkdir()
        self.env = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                        GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")
        self.env.pop("CREDENTIALS_DIRECTORY", None)
        self.env.pop("GITHUB_TOKEN", None)
        # Hooks export repository-local variables; fixtures must own their Git state.
        for name in subprocess.check_output(["git", "rev-parse", "--local-env-vars"], text=True).split():
            self.env.pop(name, None)
        self.git("init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git("init", "-q", "-b", "main", str(self.seed))
        (self.seed / "sync.fish").write_text(STUB_SYNC)
        (self.seed / "state.txt").write_text("reviewed\n")
        self.git("-C", str(self.seed), "add", "-A")
        self.git("-C", str(self.seed), "commit", "-qm", "base")
        self.git("-C", str(self.seed), "push", "-q", str(self.origin), "main")
        self.git("clone", "-q", str(self.origin), str(self.clone))
        self.git("-C", str(self.clone), "switch", "-qc", BRANCH)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        self.server.requests, self.server.pulls, self.server.fail_method = [], [], None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.env["GITHUB_API_URL"] = f"http://127.0.0.1:{self.server.server_port}"
        self.host("changed\n")

    def git(self, *args):
        return subprocess.run(["git", *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def host(self, content):
        (self.user / "state.txt").write_text(content)

    def run_publish(self, *args, token="fixture-token"):
        env = dict(self.env)
        # Distinct commit times make an unnecessary re-push visible as a new SHA.
        self.runs = getattr(self, "runs", 0) + 1
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"2026-12-{self.runs:02d}T00:00:00Z"
        if token:
            env["GITHUB_TOKEN"] = token
        return subprocess.run(["python3", "-I", str(SCRIPT), "--repository", str(self.clone),
                               "--user-config-root", str(self.user),
                               "--github-repository", "owner/arch-config", *args],
                              env=env, capture_output=True, text=True, timeout=60, check=False)

    def origin_branch(self):
        result = subprocess.run(["git", "-C", str(self.origin), "rev-parse", "-q", "--verify",
                                 f"refs/heads/{BRANCH}"], env=self.env, capture_output=True, text=True,
                                check=False)
        return result.stdout.strip()

    def methods(self):
        return [(method, path.split("?")[0]) for method, path, _, _ in self.server.requests]

    def test_refuses_a_checkout_on_another_branch(self):
        self.git("-C", str(self.clone), "switch", "-q", "main")
        before = self.git("-C", str(self.clone), "rev-parse", "HEAD")
        result = self.run_publish("--publish")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"not {BRANCH}", result.stderr)
        self.assertEqual(self.git("-C", str(self.clone), "rev-parse", "HEAD"), before)
        self.assertEqual(self.server.requests, [])

    def test_preview_commits_locally_without_publishing(self):
        result = self.run_publish(token=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("-C", str(self.clone), "show", "HEAD:state.txt"), "changed")
        self.assertEqual(self.git("-C", str(self.clone), "rev-parse", "HEAD^"),
                         self.git("-C", str(self.origin), "rev-parse", "main"))
        self.assertEqual(self.origin_branch(), "")
        self.assertEqual(self.server.requests, [])

    def test_publish_opens_one_pr_then_updates_only_on_new_drift(self):
        main = self.git("-C", str(self.origin), "rev-parse", "main")
        result = self.run_publish("--publish")
        self.assertEqual(result.returncode, 0, result.stderr)
        first = self.origin_branch()
        self.assertEqual(self.git("-C", str(self.origin), "show", f"{first}:state.txt"), "changed")
        self.assertEqual(self.git("-C", str(self.origin), "rev-parse", "main"), main)
        self.assertEqual(self.methods(), [("GET", "/repos/owner/arch-config/pulls"),
                                          ("POST", "/repos/owner/arch-config/pulls")])
        _, _, body, auth = self.server.requests[-1]
        self.assertEqual((body["head"], body["base"]), (BRANCH, "main"))
        self.assertIn("state.txt", body["body"])
        self.assertEqual(auth, "Bearer fixture-token")
        self.assertIn(f"head=owner:{BRANCH}", self.server.requests[0][1])

        self.server.requests.clear()
        self.assertEqual(self.run_publish("--publish").returncode, 0)
        self.assertEqual(self.origin_branch(), first, "unchanged capture must not be re-pushed")
        self.assertEqual(self.methods(), [("GET", "/repos/owner/arch-config/pulls")])

        self.server.requests.clear()
        self.host("changed again\n")
        self.assertEqual(self.run_publish("--publish").returncode, 0)
        self.assertNotEqual(self.origin_branch(), first)
        self.assertEqual(self.methods(), [("GET", "/repos/owner/arch-config/pulls"),
                                          ("PATCH", "/repos/owner/arch-config/pulls/7")])

    def test_no_drift_closes_the_pr_and_deletes_the_branch(self):
        self.assertEqual(self.run_publish("--publish").returncode, 0)
        self.server.requests.clear()
        self.host("reviewed\n")
        result = self.run_publish("--publish")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.methods(), [("GET", "/repos/owner/arch-config/pulls"),
                                          ("POST", "/repos/owner/arch-config/issues/7/comments"),
                                          ("PATCH", "/repos/owner/arch-config/pulls/7")])
        self.assertEqual(self.server.requests[-1][2], {"state": "closed"})
        self.assertEqual(self.origin_branch(), "")

    def test_leftovers_from_an_interrupted_run_are_discarded(self):
        (self.clone / "sync.fish").write_text("# tampered\n")
        (self.clone / "leftover.txt").write_text("partial capture\n")
        result = self.run_publish(token=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.clone / "leftover.txt").exists())
        self.assertEqual(self.git("-C", str(self.clone), "show", "HEAD:sync.fish"), STUB_SYNC.strip())

    def test_capture_failure_publishes_nothing(self):
        (self.user / "fail").write_text("")
        result = self.run_publish("--publish")
        self.assertEqual(result.returncode, 1)
        self.assertIn("nothing was published", result.stderr)
        self.assertEqual(self.origin_branch(), "")
        self.assertEqual(self.server.requests, [])

    def test_missing_token_fails_before_any_change(self):
        before = self.git("-C", str(self.clone), "rev-parse", "HEAD")
        result = self.run_publish("--publish", token=None)
        self.assertEqual(result.returncode, 1)
        self.assertIn("No GitHub token", result.stderr)
        self.assertEqual(self.git("-C", str(self.clone), "rev-parse", "HEAD"), before)

    def test_credential_file_is_preferred(self):
        credentials = Path(self.temp.name) / "credentials"
        credentials.mkdir()
        (credentials / "github-token").write_text("systemd-token\n")
        self.env["CREDENTIALS_DIRECTORY"] = str(credentials)
        self.assertEqual(self.run_publish("--publish", token="environment-token").returncode, 0)
        self.assertEqual({auth for *_, auth in self.server.requests}, {"Bearer systemd-token"})

    def test_api_failure_is_reported(self):
        self.server.fail_method = "POST"
        result = self.run_publish("--publish")
        self.assertEqual(result.returncode, 1)
        self.assertIn("returned 500", result.stderr)


if __name__ == "__main__":
    unittest.main()

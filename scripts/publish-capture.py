#!/usr/bin/env python3
"""Capture this host into a dedicated checkout and publish drift as one rolling PR.

The checkout must already be on the capture branch. Each run discards that
branch's local state, rebuilds it from the current base branch, runs the
reviewed sync.fish from that base, and commits the result. With --publish it
force-pushes the branch and opens, updates or closes a single pull request.
It never pushes to the base branch.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

TITLE = "chore(capture): host configuration drift"
MAX_LISTED_FILES = 200


class Failure(Exception):
    pass


def git(repo, *args, env=None, check=True):
    result = subprocess.run(["git", "-C", str(repo), *args], env=env,
                            capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise Failure(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def remote_sha(repo, remote, branch):
    result = git(repo, "rev-parse", "-q", "--verify", f"refs/remotes/{remote}/{branch}", check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def github_repository(repo, remote):
    url = git(repo, "remote", "get-url", remote).stdout.strip()
    match = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not match:
        raise Failure(f"Cannot derive a GitHub repository from {remote} URL; pass --github-repository")
    return f"{match[1]}/{match[2]}"


def read_token():
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")
    if credentials:
        path = Path(credentials) / "github-token"
        if path.is_file():
            return path.read_text().strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise Failure("No GitHub token: provide credential github-token or GITHUB_TOKEN")
    return token


class GitHub:
    def __init__(self, repository, token):
        self.base = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
        self.repository = repository
        self.token = token

    def call(self, method, path, body=None):
        request = urllib.request.Request(
            f"{self.base}/repos/{self.repository}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Accept": "application/vnd.github+json",
                     "Authorization": f"Bearer {self.token}",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "arch-config-capture"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:500]
            raise Failure(f"GitHub {method} {path} returned {error.code}: {detail}") from None
        except urllib.error.URLError as error:
            raise Failure(f"GitHub {method} {path} failed: {error.reason}") from None
        return json.loads(payload) if payload else None

    def open_pull(self, owner, branch, base):
        pulls = self.call("GET", f"/pulls?state=open&head={owner}:{branch}&base={base}")
        return pulls[0] if pulls else None


def describe(repo, base_ref):
    changes = git(repo, "diff", "--cached", "--name-status", base_ref).stdout.splitlines()
    listed = "\n".join(f"- `{line.split(chr(9), 1)[0]}` {line.split(chr(9), 1)[-1]}"
                       for line in changes[:MAX_LISTED_FILES])
    if len(changes) > MAX_LISTED_FILES:
        listed += f"\n- … and {len(changes) - MAX_LISTED_FILES} more"
    return changes, listed


def body_for(date, base, changes, listed):
    return (f"Automated capture of this workstation on {date}, compared with `{base}`.\n\n"
            f"{len(changes)} changed paths:\n\n{listed}\n\n"
            "Review the full diff before merging; filename exclusions cannot detect "
            "secrets inside eligible files. To drop a change, fix it on the host or in "
            "`sync.fish` exclusions: the next capture replaces this branch.\n")


def run(args):
    repo = Path(args.repository).resolve()
    top = git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    if Path(top) != repo:
        raise Failure("--repository must be the checkout root")
    current = git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    if current != args.branch:
        raise Failure(f"Checkout is on {current or 'a detached HEAD'}, not {args.branch}; "
                      "switch it deliberately before automated capture discards local state")
    token = github = owner = None
    if args.publish:
        token = read_token()
        repository = args.github_repository or github_repository(repo, args.remote)
        owner = repository.split("/", 1)[0]
        github = GitHub(repository, token)

    env = dict(os.environ)
    if args.ssh_key:
        env["GIT_SSH_COMMAND"] = f"ssh -i '{args.ssh_key}' -o IdentitiesOnly=yes -o BatchMode=yes"
    git(repo, "fetch", "--prune", args.remote, env=env)
    base_ref = f"refs/remotes/{args.remote}/{args.base}"
    git(repo, "rev-parse", "--verify", base_ref)
    previous = remote_sha(repo, args.remote, args.branch)

    # The capture branch is disposable: rebuild it from the reviewed base.
    git(repo, "reset", "-q", "--hard", base_ref)
    git(repo, "clean", "-q", "-fd")
    capture = subprocess.run(["fish", "--no-config", str(repo / "sync.fish"), "--apply",
                              "--user-config-root", args.user_config_root,
                              "--destination", str(repo)], check=False)
    if capture.returncode != 0:
        raise Failure(f"sync.fish exited {capture.returncode}; nothing was published")
    git(repo, "add", "-A")
    date = datetime.datetime.now().astimezone().date().isoformat()
    changes, listed = describe(repo, base_ref)

    if not changes:
        print(f"Host matches {args.base}; no capture changes.")
        if args.publish:
            pull = github.open_pull(owner, args.branch, args.base)
            if pull:
                github.call("POST", f"/issues/{pull['number']}/comments",
                            {"body": f"The {date} capture matches `{args.base}`; closing."})
                github.call("PATCH", f"/pulls/{pull['number']}", {"state": "closed"})
                print(f"Closed PR #{pull['number']}.")
            if previous:
                git(repo, "push", f"--force-with-lease=refs/heads/{args.branch}:{previous}",
                    args.remote, f":refs/heads/{args.branch}", env=env)
        return 0

    git(repo, "commit", "-q", "-m", f"{TITLE} on {date}", "-m",
        f"Automated capture: {len(changes)} changed paths compared with {args.base}.")
    print(f"Captured {len(changes)} changed paths:\n{listed}")
    if not args.publish:
        print("Preview only: committed locally. Use --publish to push and open a PR.")
        return 0

    unchanged = previous and git(repo, "rev-parse", "HEAD^{tree}").stdout == \
        git(repo, "rev-parse", f"{previous}^{{tree}}").stdout and \
        git(repo, "rev-parse", "HEAD^").stdout == git(repo, "rev-parse", f"{previous}^").stdout
    if unchanged:
        print("Capture matches the published branch; not pushing.")
    else:
        git(repo, "push", "-q", f"--force-with-lease=refs/heads/{args.branch}:{previous}",
            args.remote, f"HEAD:refs/heads/{args.branch}", env=env)
        print(f"Pushed {args.branch}.")

    body = body_for(date, args.base, changes, listed)
    pull = github.open_pull(owner, args.branch, args.base)
    if pull:
        if not unchanged:
            github.call("PATCH", f"/pulls/{pull['number']}", {"title": f"{TITLE} on {date}", "body": body})
        print(f"Updated PR #{pull['number']}: {pull.get('html_url', '')}")
    else:
        pull = github.call("POST", "/pulls", {"title": f"{TITLE} on {date}", "head": args.branch,
                                             "base": args.base, "body": body})
        print(f"Opened PR #{pull['number']}: {pull.get('html_url', '')}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repository", default=str(Path(__file__).resolve().parents[1]),
                        help="dedicated capture checkout (default: this script's repository)")
    parser.add_argument("--user-config-root", required=True,
                        help="the captured user's .config directory")
    parser.add_argument("--branch", default="capture/nightly")
    parser.add_argument("--base", default="main")
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--github-repository", help="OWNER/NAME (default: from the remote URL)")
    parser.add_argument("--ssh-key", help="private key for pushing, without an agent")
    parser.add_argument("--publish", action="store_true",
                        help="push the branch and open, update or close its PR")
    args = parser.parse_args()
    if args.branch == args.base:
        parser.error("--branch must differ from --base")
    try:
        return run(args)
    except Failure as error:
        print(f"publish-capture: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

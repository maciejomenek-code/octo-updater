#!/usr/bin/env python3
"""Loopback-only Git/SSH bridge for the Windows Octo Updater running under Wine.

The launcher starts this process with a one-run token. Git runs natively on the
Linux host, so the user's normal ~/.ssh/config, ssh-agent and known_hosts apply.
"""
import hmac
import json
import os
import re
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ALLOWED_HOSTS = (
    "github.com", "gitlab.com", "gitea.com", "codeberg.org", "octowow.st",
)
TOKEN = os.environ.get("OCTO_GIT_BRIDGE_TOKEN", "")


def git_url_host_path(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme in ("https", "ssh"):
        return parts.scheme, (parts.hostname or "").lower(), parts.path
    match = re.fullmatch(r"(?:[^@/:]+@)?([^/:]+):(.+)", url)
    if match:
        return "ssh", match.group(1).lower(), "/" + match.group(2)
    return None


def validate_git_url(url):
    parsed = git_url_host_path(url)
    if not parsed:
        raise ValueError("Unsupported Git URL")
    scheme, host, path = parsed
    if scheme not in ("https", "ssh"):
        raise ValueError("Only HTTPS and SSH Git URLs are accepted")
    if not any(host == item or host.endswith("." + item)
               for item in ALLOWED_HOSTS):
        raise ValueError("Git host is not allowlisted")
    parts = [part for part in path.split("/") if part]
    if len(parts) < 2 or any(part in (".", "..") for part in parts):
        raise ValueError("Invalid repository path")
    return scheme


def run_git(args, timeout=120, binary=False):
    try:
        result = subprocess.run(
            ["git", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=not binary, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Host Git is not installed or not on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Git operation timed out") from exc
    if result.returncode:
        detail = result.stderr if binary is False else result.stderr.decode(
            "utf-8", errors="replace")
        raise RuntimeError((detail or "Git operation failed").strip()[-1200:])
    return result.stdout


def resolve_sha(url, pin):
    scheme = validate_git_url(url)
    if scheme != "ssh":
        raise ValueError("The Linux bridge only handles SSH repository URLs")
    if pin and re.fullmatch(r"[0-9a-fA-F]{40,64}", pin):
        return pin.lower()
    query = pin or "HEAD"
    output = run_git(["ls-remote", url, query], timeout=60)
    found = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 2 or not re.fullmatch(r"[0-9a-fA-F]{40,64}", fields[0]):
            continue
        ref_name = fields[1]
        if pin:
            accepted = {pin, "refs/heads/" + pin, "refs/tags/" + pin,
                        "refs/tags/" + pin + "^{}"}
            if ref_name not in accepted:
                continue
            priority = 0 if ref_name.endswith("^{}") else 1
        else:
            if ref_name != "HEAD":
                continue
            priority = 0
        found.append((priority, fields[0].lower()))
    if not found:
        raise RuntimeError("Could not resolve remote branch or tag: " + query)
    found.sort()
    return found[0][1]


def create_archive(url, sha):
    validate_git_url(url)
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", sha or ""):
        raise ValueError("Invalid commit SHA")
    with tempfile.TemporaryDirectory(prefix="octo-git-") as work:
        repo_dir = os.path.join(work, "repo")
        os.mkdir(repo_dir)
        run_git(["init", repo_dir])
        run_git(["-C", repo_dir, "remote", "add", "origin", url])
        run_git(["-C", repo_dir, "fetch", "--depth", "1", "origin", sha],
                timeout=180)
        run_git(["-C", repo_dir, "checkout", "--detach", "FETCH_HEAD"])
        return run_git([
            "-C", repo_dir, "archive", "--format=zip",
            "--prefix=addon-" + sha[:12] + "/", "FETCH_HEAD",
        ], timeout=120, binary=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "OctoGitBridge/1"

    def log_message(self, _format, *_args):
        return

    def send_json(self, status, value):
        data = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        supplied = self.headers.get("X-Octo-Git-Bridge-Token", "")
        if not hmac.compare_digest(supplied, TOKEN):
            self.send_json(403, {"error": "Git bridge authentication failed"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 65536:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            url = payload.get("git_url", "")
            if self.path == "/resolve":
                result = resolve_sha(url, payload.get("pin"))
                data = result.encode("ascii")
                content_type = "text/plain"
            elif self.path == "/archive":
                data = create_archive(url, payload.get("sha", ""))
                content_type = "application/zip"
            else:
                self.send_json(404, {"error": "Unknown Git bridge operation"})
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as exc:
            self.send_json(400, {"error": str(exc)[:1200]})


def main():
    if len(TOKEN) < 32:
        raise SystemExit("OCTO_GIT_BRIDGE_TOKEN must contain at least 32 characters")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    print("READY " + str(server.server_address[1]), flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

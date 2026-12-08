import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import octo_updater as updater


class GitUrlTests(unittest.TestCase):
    def test_allowed_https_repository_urls(self):
        self.assertTrue(updater.is_allowed_git_url("https://github.com/owner/repo"))
        self.assertTrue(updater.is_allowed_git_url("https://gitlab.com/group/repo.git"))

    def test_ssh_urls_are_not_supported_by_token_flow(self):
        self.assertFalse(updater.is_allowed_git_url("git@github.com:owner/repo.git"))
        self.assertFalse(updater.is_allowed_git_url("ssh://git@github.com/owner/repo.git"))

    def test_untrusted_or_insecure_urls_are_rejected(self):
        urls = (
            "https://example.com/owner/repo",
            "http://github.com/owner/repo",
            "https://user@github.com/owner/repo",
            "https://github.com:8443/owner/repo",
        )
        for url in urls:
            with self.subTest(url=url):
                self.assertFalse(updater.is_allowed_git_url(url))


class RedirectSecurityTests(unittest.TestCase):
    def test_authorization_is_removed_on_cross_host_redirect(self):
        handler = updater._HttpsOnlyRedirectHandler()
        request = updater.urllib.request.Request(
            "https://api.github.com/repos/owner/repo/zipball/main",
            headers={"Authorization": "Bearer do-not-forward"})
        redirected = handler.redirect_request(
            request, None, 302, "Found", {},
            "https://codeload.github.com/owner/repo/legacy.zip")
        self.assertNotIn("Authorization", redirected.headers)


class GitHubTokenTests(unittest.TestCase):
    def test_missing_token_means_anonymous_access(self):
        with patch.object(updater, "GITHUB_TOKEN_FILE", "/no/such/token/file"):
            self.assertIsNone(updater._github_token())
            self.assertNotIn("Authorization", updater._github_api_headers())

    def test_token_is_read_from_separate_file(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("github_pat_example-token\n")
            path = f.name
        try:
            with patch.object(updater, "GITHUB_TOKEN_FILE", path):
                self.assertEqual(updater._github_token(), "github_pat_example-token")
                self.assertEqual(updater._github_api_headers()["Authorization"],
                                 "Bearer github_pat_example-token")
        finally:
            os.unlink(path)

    def test_github_sha_lookup_uses_token_header(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("github_pat_example-token")
            path = f.name
        try:
            with patch.object(updater, "GITHUB_TOKEN_FILE", path), \
                 patch.object(updater, "update_config"), \
                 patch.object(updater, "_api_json", return_value={"sha": "a" * 40}) as api:
                self.assertEqual(updater.addon_remote_sha(
                    "https://github.com/owner/private-addon", branch="main",
                    force=True, raise_errors=True), "a" * 40)
                self.assertEqual(api.call_args.kwargs["headers"]["Authorization"],
                                 "Bearer github_pat_example-token")
        finally:
            os.unlink(path)

    def test_github_archive_uses_authenticated_api_endpoint(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("github_pat_example-token")
            path = f.name
        try:
            response = MagicMock()
            response.__enter__.return_value.read.return_value = b"zip-data"
            with patch.object(updater, "GITHUB_TOKEN_FILE", path), \
                 patch.object(updater, "secure_urlopen", return_value=response) as open_url:
                self.assertEqual(updater._github_archive("owner", "private-addon", "a" * 40),
                                 b"zip-data")
                request = open_url.call_args.args[0]
                self.assertEqual(request.get_header("Authorization"),
                                 "Bearer github_pat_example-token")
                self.assertIn("/repos/owner/private-addon/zipball/", request.full_url)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()

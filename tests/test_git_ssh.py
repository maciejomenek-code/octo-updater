import unittest
from unittest.mock import patch

import octo_git_bridge as bridge
import octo_updater as updater


class GitUrlTests(unittest.TestCase):
    def test_scp_style_ssh_url(self):
        self.assertTrue(updater.is_allowed_git_url(
            "git@github.com:owner/private-addon.git"))
        self.assertEqual(
            updater._git_url_parts("git@github.com:owner/private-addon.git"),
            ("ssh", "github.com", "/owner/private-addon.git"))

    def test_ssh_scheme_url(self):
        self.assertTrue(updater.is_allowed_git_url(
            "ssh://git@gitlab.com/group/private-addon.git"))

    def test_https_public_url_stays_allowed(self):
        self.assertTrue(updater.is_allowed_git_url(
            "https://github.com/owner/public-addon"))

    def test_untrusted_or_insecure_urls_are_rejected(self):
        self.assertFalse(updater.is_allowed_git_url(
            "https://example.com/owner/repo"))
        self.assertFalse(updater.is_allowed_git_url(
            "http://github.com/owner/repo"))
        self.assertFalse(updater.is_allowed_git_url(
            "git@example.com:owner/repo"))

    def test_bridge_rejects_non_allowlisted_hosts(self):
        with self.assertRaises(ValueError):
            bridge.validate_git_url("git@example.com:owner/repo")


class SshRevisionTests(unittest.TestCase):
    def test_default_head_resolution(self):
        sha = "a" * 40
        with patch.object(updater, "_run_git", return_value=sha + "\\tHEAD\\n"):
            self.assertEqual(updater._git_remote_sha(
                "git@github.com:owner/repo.git", None), sha)

    def test_branch_resolution(self):
        sha = "b" * 40
        output = sha + "\\trefs/heads/main\\n"
        with patch.object(updater, "_run_git", return_value=output):
            self.assertEqual(updater._git_remote_sha(
                "git@github.com:owner/repo.git", "main"), sha)

    def test_annotated_tag_prefers_peeled_commit(self):
        tag_object = "c" * 40
        commit = "d" * 40
        output = (tag_object + "\\trefs/tags/v1\\n"
                  + commit + "\\trefs/tags/v1^{}\\n")
        with patch.object(updater, "_run_git", return_value=output):
            self.assertEqual(updater._git_remote_sha(
                "git@github.com:owner/repo.git", "v1"), commit)

    def test_bridge_revision_resolution(self):
        sha = "e" * 40
        with patch.object(bridge, "run_git",
                          return_value=sha + "\\trefs/heads/main\\n"):
            self.assertEqual(bridge.resolve_sha(
                "git@github.com:owner/repo.git", "main"), sha)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# Offline regression tests for gh-issues-import-ng.py (no network access).
# Run: python3 -m unittest discover -s tests

import importlib.util
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def load_module():
    """Load a fresh copy of the script (its config object is module-global)."""
    spec = importlib.util.spec_from_file_location(
        "gh_issues_import_ng", os.path.join(ROOT, "gh-issues-import-ng.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_issue(number, state, pull_request=False):
    issue = {
        "id": 1000 + number,
        "number": number,
        "title": "issue %d" % number,
        "state": state,
        "comments": 0,
        "milestone": None,
        "labels": [],
        "user": {"login": "someone", "html_url": "https://example.invalid/someone",
                 "avatar_url": "https://example.invalid/avatar.png"},
        "created_at": "2020-01-02T03:04:05Z",
        "html_url": "https://example.invalid/issues/%d" % number,
        "body": "body",
    }
    if pull_request:
        issue["pull_request"] = {"html_url": "https://example.invalid/pull/%d" % number}
    return issue


class InitConfigTest(unittest.TestCase):

    def test_no_config_with_arguments_does_not_crash(self):
        gh = load_module()
        argv = ["gh-issues-import-ng.py", "--no-config", "-u", "user", "-p", "secret",
                "-s", "owner/src", "-t", "owner/dst", "--open"]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            gh.init_config()
        self.assertEqual(gh.config.get("source", "url"), "https://api.github.com/repos/owner/src")
        self.assertEqual(gh.config.get("target", "url"), "https://api.github.com/repos/owner/dst")
        self.assertEqual(gh.config.get("target", "username"), "user")

    def test_enterprise_server_without_system_option(self):
        gh = load_module()
        with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
            f.write("[source]\nserver = ghe.example.invalid\nrepository = a/b\n"
                    "username = u\npassword = p\n\n"
                    "[target]\nserver = ghe2.example.invalid\nrepository = c/d\n"
                    "username = u\npassword = p\n")
            path = f.name
        self.addCleanup(os.remove, path)
        argv = ["gh-issues-import-ng.py", "--config", path, "-i", "1"]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            self.assertEqual(gh.init_config(), [1])
        self.assertEqual(gh.config.get("source", "url"), "https://ghe.example.invalid/api/v3/repos/a/b")
        self.assertEqual(gh.config.get("target", "url"), "https://ghe2.example.invalid/api/v3/repos/c/d")
        # format_date() must also work without a `system` option
        self.assertTrue(gh.format_date("2020-01-02T03:04:05Z").startswith("Thursday Jan 02, 2020"))


class ImportIssuesSummaryTest(unittest.TestCase):

    def test_skipped_pull_request_does_not_collect_related_data(self):
        gh = load_module()
        for section in ("source", "target", "format", "settings"):
            gh.config.add_section(section)
        gh.config.set("target", "repository", "owner/dst")
        for name in ("import-comments", "import-milestone", "import-labels"):
            gh.config.set("settings", name, "True")
        gh.config.set("settings", "import-pulls", "False")
        pr = make_issue(3, "open", pull_request=True)
        pr.update(comments=2, milestone={"title": "PR milestone"},
                  labels=[{"name": "PR label"}])
        out = io.StringIO()
        with mock.patch.object(gh, "get_milestones", return_value=[]), \
                mock.patch.object(gh, "get_labels", return_value=[]), \
                mock.patch.object(gh, "get_comments_on_issue") as comments, \
                mock.patch.object(gh.query, "yes_no", return_value=False), \
                redirect_stdout(out):
            with self.assertRaises(SystemExit):
                gh.import_issues([pr])
        comments.assert_not_called()
        for field in ("new comments", "new milestones", "new labels"):
            self.assertIn(" * 0 " + field, out.getvalue())

    def test_imports_pr_with_missing_pull_request_html_url(self):
        gh = load_module()
        for section in ("source", "target", "format", "settings"):
            gh.config.add_section(section)
        gh.config.set("target", "repository", "owner/dst")
        for name in ("import-comments", "import-milestone", "import-labels"):
            gh.config.set("settings", name, "False")
        gh.config.set("settings", "import-pulls", "True")
        pr = make_issue(3, "open", pull_request=True)
        pr["pull_request"]["html_url"] = None
        with mock.patch.object(gh, "get_milestones", return_value=[]), \
                mock.patch.object(gh, "get_labels", return_value=[]), \
                mock.patch.object(gh, "send_request", return_value={"title": "created"}) as request, \
                mock.patch.object(gh.query, "yes_no", return_value=True), \
                redirect_stdout(io.StringIO()):
            gh.import_issues([pr])
        self.assertIn("Originally opened", request.call_args.args[2]["body"])

    def test_issue_counts_are_not_doubled_and_skipped_prs_not_counted(self):
        gh = load_module()
        for section in ("source", "target", "format", "settings"):
            gh.config.add_section(section)
        gh.config.set("target", "repository", "owner/dst")
        gh.config.set("settings", "import-comments", "True")
        gh.config.set("settings", "import-milestone", "True")
        gh.config.set("settings", "import-labels", "True")
        gh.config.set("settings", "import-pulls", "False")

        issues = [make_issue(1, "open"), make_issue(2, "closed"), make_issue(3, "open", pull_request=True)]
        out = io.StringIO()
        with mock.patch.object(gh, "get_milestones", return_value=[]), \
                mock.patch.object(gh, "get_labels", return_value=[]), \
                mock.patch.object(gh.query, "yes_no", return_value=False), \
                redirect_stdout(out):
            with self.assertRaises(SystemExit):
                gh.import_issues(issues)
        text = out.getvalue()
        self.assertIn(" * 1 open issues", text)
        self.assertIn(" * 1 closed issues", text)
        self.assertIn(" * 0 pull requests", text)


class PaginationTest(unittest.TestCase):
    def test_list_endpoints_fetch_every_page(self):
        gh = load_module()
        for fn, endpoint, separator, args in (
            (gh.get_milestones, "milestones?state=open", "&", ("target",)),
            (gh.get_labels, "labels", "?", ("target",)),
            (gh.get_comments_on_issue, "issues/7/comments", "?", ("source", {"number": 7, "comments": 2})),
        ):
            with self.subTest(endpoint=endpoint), mock.patch.object(
                gh, "send_request", side_effect=[[{"id": 1}], [{"id": 2}], []]
            ) as request:
                self.assertEqual(fn(*args), [{"id": 1}, {"id": 2}])
                self.assertEqual(request.call_args_list, [
                    mock.call(args[0], endpoint + separator + "page=" + str(page))
                    for page in range(1, 4)
                ])

    def test_zero_comments_does_not_make_request(self):
        gh = load_module()
        with mock.patch.object(gh, "send_request") as request:
            self.assertEqual(gh.get_comments_on_issue("source", {"number": 7, "comments": 0}), [])
        request.assert_not_called()

    def test_repeated_page_fails_instead_of_looping(self):
        gh = load_module()
        with mock.patch.object(gh, "send_request", return_value=[{"id": 1}]):
            with self.assertRaisesRegex(SystemExit, "repeated a page"):
                gh.get_labels("target")


if __name__ == "__main__":
    unittest.main()

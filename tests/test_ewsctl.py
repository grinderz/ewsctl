"""Exercise command parsing and EWS objects with a local mailbox double."""

import io
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

import ewsctl


class AccountTest(unittest.TestCase):
    def setUp(self):
        config = self.enterContext(patch.object(ewsctl, "CONFIG"))
        config.read_text.return_value = """
            [accounts.first]
            email = "one@example.org"
            server = "mail.example.org"
            password_cmd = "lookup first"
            [accounts.second]
            email = "two@example.org"
            username = "other"
            server = "mail.example.org"
            password_cmd = "lookup second"
        """
        self.command = self.enterContext(patch.object(ewsctl.subprocess, "run"))
        self.command.return_value.stdout = "first line\nmetadata\n"
        self.credentials = self.enterContext(patch.object(ewsctl, "Credentials"))
        self.enterContext(patch.object(ewsctl, "Configuration"))
        self.account = self.enterContext(patch.object(ewsctl, "Account"))

    def test_account_selection_and_first_line_only(self):
        for name, email, login, command in [
            (None, "one@example.org", "one@example.org", "lookup first"),
            ("second", "two@example.org", "other", "lookup second"),
        ]:
            with self.subTest(name=name):
                ewsctl.load_account(name)
                self.assertEqual(self.command.call_args.args[0], command)
                self.credentials.assert_called_with(login, "first line")
                options = self.account.call_args.kwargs
                self.assertEqual(options["primary_smtp_address"], email)
                self.assertFalse(options["autodiscover"])

    def test_password_lookup_requires_a_nonempty_first_line(self):
        for output in ("", "\nmetadata\n"):
            with self.subTest(output=output), redirect_stderr(io.StringIO()) as stderr:
                self.command.return_value.stdout = output
                with self.assertRaises(SystemExit) as error:
                    ewsctl.load_account(None)
                self.assertEqual(error.exception.code, 1)
                self.assertIn("password_cmd", stderr.getvalue())
                self.assertNotIn("metadata", stderr.getvalue())
        self.credentials.assert_not_called()
        self.account.assert_not_called()

    def test_password_lookup_failure_does_not_expose_command_or_output(self):
        for failure in (
            subprocess.CalledProcessError(
                2, "lookup secret", output="secret", stderr="secret"
            ),
            OSError("secret"),
            UnicodeDecodeError("utf-8", b"secret", 0, 1, "secret"),
        ):
            with self.subTest(error=failure), redirect_stderr(io.StringIO()) as stderr:
                self.command.side_effect = failure
                with self.assertRaises(SystemExit) as error:
                    ewsctl.load_account(None)
                self.assertEqual(error.exception.code, 1)
                self.assertIn("password_cmd", stderr.getvalue())
                self.assertNotIn("secret", stderr.getvalue())
        self.credentials.assert_not_called()
        self.account.assert_not_called()

    def test_unknown_account_stops_before_password_lookup(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            ewsctl.load_account("unknown")
        self.assertEqual(error.exception.code, 1)
        self.command.assert_not_called()
        self.account.assert_not_called()


class MailboxTest(unittest.TestCase):
    def setUp(self):
        self.load = self.enterContext(patch.object(ewsctl, "load_account"))
        self.account = self.load.return_value
        self.account.rules = []
        self.account.msg_folder_root.walk.return_value = []

    def cli(self, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["ewsctl", *args]), redirect_stdout(output):
            ewsctl.main()
        return output.getvalue()

    def test_add_rule_preserves_repeated_conditions_and_actions(self):
        self.cli(
            "-a",
            "second",
            "rules",
            "add",
            "alerts",
            "--from-contains",
            "build",
            "--from-contains",
            "test",
            "--subject-contains",
            "failed",
            "--priority",
            "7",
            "--mark-read",
            "--stop",
        )
        self.load.assert_called_once_with("second")
        self.account.create_rule.assert_called_once()
        rule = self.account.create_rule.call_args.args[0]
        self.assertEqual(rule.display_name, "alerts")
        self.assertEqual(rule.priority, 7)
        self.assertEqual(rule.conditions.contains_sender_strings, ["build", "test"])
        self.assertEqual(rule.conditions.contains_subject_strings, ["failed"])
        self.assertTrue(rule.actions.mark_as_read)
        self.assertTrue(rule.actions.stop_processing_rules)

    def test_invalid_rule_never_reaches_create(self):
        for args, reason in [
            (["--delete"], "condition"),
            (["--from-contains", "alerts"], "action"),
            (["--from-contains", "alerts", "--move-to", "missing"], "no folder"),
        ]:
            with self.subTest(args=args), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as error:
                    self.cli("rules", "add", "alerts", *args)
                self.assertEqual(error.exception.code, 1)
                self.assertIn(reason, stderr.getvalue())
        self.account.create_rule.assert_not_called()

    def test_folder_removal_requires_a_unique_empty_leaf(self):
        for counts, reason in [
            ([], "no folder"),
            ([(0, 0), (0, 0)], "multiple folders"),
            ([(2, 0)], "2 items"),
            ([(None, 0)], "unknown"),
            ([(0, 1)], "subfolders"),
            ([(0, None)], "unknown"),
        ]:
            with self.subTest(counts=counts), redirect_stderr(io.StringIO()) as stderr:
                folders = [
                    SimpleNamespace(
                        name="Reports",
                        total_count=items,
                        child_folder_count=children,
                        delete=Mock(),
                    )
                    for items, children in counts
                ]
                self.account.msg_folder_root.walk.return_value = folders
                with self.assertRaises(SystemExit) as error:
                    self.cli("folders", "rm", "Reports")
                self.assertEqual(error.exception.code, 1)
                self.assertIn(reason, stderr.getvalue())
                for folder in folders:
                    folder.delete.assert_not_called()

    def test_delete_only_the_requested_empty_folder(self):
        folder = Mock(total_count=0, child_folder_count=0)
        folder.name = "Reports"
        other = Mock(total_count=0, child_folder_count=0)
        other.name = "Archive"
        self.account.msg_folder_root.walk.return_value = [other, folder]
        self.cli("folders", "rm", "Reports")
        folder.delete.assert_called_once_with()
        other.delete.assert_not_called()

    def test_contacts_skip_entries_without_addresses(self):
        lookup = self.account.protocol.resolve_names
        lookup.return_value = [
            SimpleNamespace(email_address="user@example.org", name="Example"),
            SimpleNamespace(name="Missing address"),
            SimpleNamespace(email_address="other@example.org", name=None),
        ]
        result = self.cli("contacts", "example")
        lookup.assert_called_once_with(["example"])
        self.assertEqual(result, "user@example.org\tExample\nother@example.org\t\n")

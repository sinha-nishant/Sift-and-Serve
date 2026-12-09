"""Tests for ops/write_env.py, the .env builder the deploy runs on the server.

Standard library only (the server's python3 has no pytest): `python3 -m unittest discover -s ops/tests`.
"""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import write_env  # noqa: E402

ALL = {name: f"value-of-{name}" for name in write_env.REQUIRED}


class FakePaginator:
    def __init__(self, pages):
        self.pages = pages
        self.kwargs = None

    def paginate(self, **kwargs):
        self.kwargs = kwargs
        return iter(self.pages)


class FakeSsm:
    def __init__(self, pages):
        self.paginator = FakePaginator(pages)

    def get_paginator(self, name):
        assert name == "get_parameters_by_path"
        return self.paginator


class FetchTest(unittest.TestCase):
    def test_reads_every_page_decrypted_and_strips_the_path(self):
        ssm = FakeSsm(
            [
                {"Parameters": [{"Name": "/recipes/dev/SUPABASE_URL", "Value": "u"}]},
                {"Parameters": [{"Name": "/recipes/dev/OPENROUTER_KEY", "Value": "a"}]},
            ]
        )
        self.assertEqual(
            write_env.fetch(ssm, "/recipes/dev"), {"SUPABASE_URL": "u", "OPENROUTER_KEY": "a"}
        )
        self.assertEqual(
            ssm.paginator.kwargs,
            {"Path": "/recipes/dev", "WithDecryption": True, "Recursive": False},
        )


class RenderTest(unittest.TestCase):
    def test_one_sorted_line_per_parameter(self):
        text = write_env.render({**ALL, "EXTRA": "x=y"})
        lines = text.splitlines()
        self.assertEqual(lines, sorted(lines))
        self.assertIn("EXTRA=x=y", lines)
        self.assertIn("SUPABASE_URL=value-of-SUPABASE_URL", lines)
        self.assertTrue(text.endswith("\n"))

    def test_the_ai_key_required_is_openrouters(self):
        self.assertIn("OPENROUTER_KEY", write_env.REQUIRED)
        self.assertNotIn("AI_GATEWAY_API_KEY", write_env.REQUIRED)

    def test_the_turnstile_site_key_is_optional_and_passed_through(self):
        # Without it the sign-in form shows no CAPTCHA (recipes-dev); with it, it reaches .env.
        self.assertNotIn("TURNSTILE_SITE_KEY", write_env.REQUIRED)
        write_env.render(ALL)
        text = write_env.render({**ALL, "TURNSTILE_SITE_KEY": "0x4AAA"})
        self.assertIn("TURNSTILE_SITE_KEY=0x4AAA", text.splitlines())

    def test_missing_or_empty_required_names_fail_by_name_only(self):
        params = {**ALL, "OPENROUTER_KEY": ""}
        del params["SUPABASE_SECRET_KEY"]
        with self.assertRaises(ValueError) as caught:
            write_env.render(params)
        message = str(caught.exception)
        self.assertIn("OPENROUTER_KEY", message)
        self.assertIn("SUPABASE_SECRET_KEY", message)
        self.assertNotIn("value-of", message)

    def test_a_line_break_in_a_value_fails_without_the_value(self):
        with self.assertRaises(ValueError) as caught:
            write_env.render({**ALL, "SUPABASE_URL": "secret\nINJECTED=1"})
        self.assertIn("SUPABASE_URL", str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))

    def test_names_must_be_env_names(self):
        with self.assertRaises(ValueError):
            write_env.render({**ALL, "lower-case": "x"})


class WriteTest(unittest.TestCase):
    def test_replaces_the_file_with_mode_0600(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / ".env"
            dest.write_text("OLD=1\n")
            os.chmod(dest, 0o644)
            write_env.write("NEW=2\n", dest, os.getuid(), os.getgid())
            self.assertEqual(dest.read_text(), "NEW=2\n")
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
            self.assertEqual(os.listdir(folder), [".env"])  # no temporary file left


if __name__ == "__main__":
    unittest.main()

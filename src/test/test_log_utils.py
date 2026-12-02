"""New log output must be valid JSON and omit common secret-bearing values."""

import json
import logging
import unittest
from io import StringIO

from src.agent.log_utils import JSONFormatter


class JsonLogTest(unittest.TestCase):
    def test_formatter_emits_json_and_redacts_secrets_paths_and_exception_text(self):
        record = logging.LogRecord("audit", logging.ERROR, "x", 1,
            "request token=super-secret Authorization: Bearer opaque https://host/path?key=private C:/Users/user_a/secret.txt", (), None)
        line = JSONFormatter().format(record)
        parsed = json.loads(line)
        self.assertNotIn("super-secret", line)
        self.assertNotIn("opaque", line)
        self.assertNotIn("private", line)
        self.assertNotIn("C:/Users/user_a", line)

    def test_exception_message_is_not_serialized(self):
        try:
            raise RuntimeError("mongodb://user:password@host/db")
        except RuntimeError:
            import sys
            record = logging.LogRecord("web", logging.ERROR, "x", 1, "failed", (), sys.exc_info())
        parsed = json.loads(JSONFormatter().format(record))
        self.assertNotIn("exception", parsed)
        self.assertNotIn("password", str(parsed))


if __name__ == "__main__":
    unittest.main()

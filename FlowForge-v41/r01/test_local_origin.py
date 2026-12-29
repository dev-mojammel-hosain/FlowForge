"""Isolated policy tests. Cline must also test the actual settings and client."""
import unittest
from unittest.mock import Mock

from local_origin import require_local_origin


class LocalOriginTests(unittest.TestCase):
    def test_canonical(self):
        for port in (11434, 32123):
            base = f"http://127.0.0.1:{port}"
            self.assertEqual(require_local_origin(base, allowed_port=port), base)

    def test_port_policy(self):
        for port in (0, -1, 65536, True, None, "11434", 11434.0):
            with self.subTest(port=port), self.assertRaises(ValueError):
                require_local_origin("http://127.0.0.1:11434", allowed_port=port)

    def test_invalid_before_use(self):
        valid = "http://127.0.0.1:11434"
        downstream = Mock()
        for value in (
            None, b"", "", "http://localhost:11434", "http://[::1]:11434",
            "http://127.0.0.1.evil.test:11434", "http://localhost.evil.test",
            "http://127.0.0.1:11434@evil.test", "http://u:p@127.0.0.1:11434",
            "http://127.0.0.1:1234", "https://127.0.0.1:11434",
            "http://127.1:11434", "http://2130706433:11434",
            "http://127.0.0.1:011434", "http://127.0.0.1", "http://127.0.0.1:",
            " " + valid, valid + "\t", valid + "\n", valid + "#", valid + "?",
            valid + "/", valid + "/api/chat", valid + "?token=x", valid + "#secret",
            valid + "\\@evil.test", valid + "\x00", valid.replace("http", "ht\ttp")
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                downstream(require_local_origin(value, allowed_port=11434))
        downstream.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Client IP and Host/Origin checks."""

from __future__ import annotations

import unittest

from walmartlist.security import client_allowed, host_allowed, mutation_origin_ok, origin_allowed


class ClientAllowedTests(unittest.TestCase):
    def test_loopback_ok(self) -> None:
        self.assertTrue(client_allowed("127.0.0.1"))
        self.assertTrue(client_allowed("::1"))
        self.assertTrue(client_allowed("::ffff:127.0.0.1"))

    def test_lan_ok(self) -> None:
        self.assertTrue(client_allowed("198.51.100.1"))
        self.assertTrue(client_allowed("198.51.100.212"))
        self.assertTrue(client_allowed("198.51.100.255"))
        self.assertTrue(client_allowed("::ffff:198.51.100.50"))

    def test_non_lan_rejected(self) -> None:
        for addr in (
            "8.8.8.8",
            "203.0.113.36",
            "192.0.2.1",
            "198.18.0.1",
            "198.19.0.1",
            "169.254.8.219",
            "240.0.0.1",
            "0.0.0.0",
            "",
            None,
            "not-an-ip",
            "198.51.100.1/24",
        ):
            self.assertFalse(client_allowed(addr), addr)


class HostAllowedTests(unittest.TestCase):
    def test_localhost_ok(self) -> None:
        self.assertTrue(host_allowed("127.0.0.1:8770", 8770))
        self.assertTrue(host_allowed("localhost:8770", 8770))
        self.assertTrue(host_allowed("LOCALHOST:8770", 8770))

    def test_wrong_port_rejected(self) -> None:
        self.assertFalse(host_allowed("127.0.0.1:80", 8770))
        self.assertFalse(host_allowed("localhost:80", 8770))

    def test_missing_or_evil_rejected(self) -> None:
        self.assertFalse(host_allowed(None, 8770))
        self.assertFalse(host_allowed("", 8770))
        self.assertFalse(host_allowed("evil.example:8770", 8770))
        self.assertFalse(host_allowed("127.0.0.1:8770\r\nX-Inject: 1", 8770))
        self.assertFalse(host_allowed("203.0.113.36:8770", 8770))

    def test_missing_port_allowed_for_name_only(self) -> None:
        # Browsers usually send the port when it is not 80. A Host without a
        # port is still the right machine if the name itself is allowed.
        self.assertTrue(host_allowed("127.0.0.1", 8770))
        self.assertTrue(host_allowed("localhost", 8770))


class OriginTests(unittest.TestCase):
    def test_origin_ok(self) -> None:
        self.assertTrue(origin_allowed("http://127.0.0.1:8770", 8770))
        self.assertTrue(origin_allowed("http://localhost:8770", 8770))

    def test_origin_rejected(self) -> None:
        self.assertFalse(origin_allowed("https://127.0.0.1:8770", 8770))
        self.assertFalse(origin_allowed("http://evil.example:8770", 8770))
        self.assertFalse(origin_allowed("http://127.0.0.1:80", 8770))

    def test_mutation_missing_headers_ok_for_curl(self) -> None:
        self.assertTrue(mutation_origin_ok(None, None, 8770))

    def test_mutation_bad_origin_rejected(self) -> None:
        self.assertFalse(mutation_origin_ok("http://evil.example", None, 8770))


if __name__ == "__main__":
    unittest.main()

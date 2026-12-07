"""Tests for ops/cert_days_left.py, the daily certificate check on the server.

Standard library only: `python3 -m unittest discover -s ops/tests`. Needs the openssl command.
"""

import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cert_days_left  # noqa: E402


def make_certificate(folder: Path, days: int) -> tuple[Path, Path]:
    cert, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(days),
         "-subj", "/CN=test.example", "-keyout", str(key), "-out", str(cert)],
        check=True, capture_output=True,
    )
    return cert, key


class FakeCloudWatch:
    def __init__(self):
        self.calls = []

    def put_metric_data(self, **kwargs):
        self.calls.append(kwargs)


class DaysLeftTest(unittest.TestCase):
    def test_counts_fractional_days(self):
        self.assertEqual(cert_days_left.days_left(10 * 86400 + 43200, 0), 10.5)

    def test_expired_is_negative(self):
        self.assertEqual(cert_days_left.days_left(0, 86400), -1.0)


class ServedCertificateTest(unittest.TestCase):
    def test_reads_not_after_of_the_served_certificate(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert, key = make_certificate(Path(tmp), days=40)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server = socket.create_server(("127.0.0.1", 0))
            port = server.getsockname()[1]

            def serve_once():
                conn, _ = server.accept()
                try:
                    with context.wrap_socket(conn, server_side=True):
                        pass
                except (ssl.SSLError, OSError):
                    pass

            thread = threading.Thread(target=serve_once)
            thread.start()
            try:
                der = cert_days_left.served_certificate("test.example", "127.0.0.1", port)
            finally:
                thread.join(5)
                server.close()
            days = cert_days_left.days_left(cert_days_left.not_after(der), time.time())
            self.assertTrue(39 < days <= 40, days)


class PublishTest(unittest.TestCase):
    def test_publishes_one_value_to_the_recipes_namespace(self):
        cloudwatch = FakeCloudWatch()
        cert_days_left.publish(cloudwatch, 42.5)
        self.assertEqual(cloudwatch.calls, [{
            "Namespace": "Recipes",
            "MetricData": [{"MetricName": "CertificateDaysLeft", "Value": 42.5, "Unit": "None"}],
        }])


if __name__ == "__main__":
    unittest.main()

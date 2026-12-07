#!/usr/bin/env python3
"""Publishes the days left on the certificate the app serves, as a CloudWatch metric.

Run as root once a day by the systemd timer recipes-cert-metric (ops/setup-server.sh):

    python3 cert_days_left.py next.sinhanishant.com

It reads the certificate the running container actually serves on 127.0.0.1:443 for that
hostname (SNI), not certbot's files, so a renewal that was never installed or restarted into the
container still counts down. It publishes Recipes/CertificateDaysLeft, which the alarm
recipes-certificate-expiring (infra/monitoring.yaml) watches. If it can't reach the container
or AWS it fails without publishing; two days without a value also alarms.

Uses Ubuntu's python3-boto3 and the Systems Manager role's credentials in /root/.aws/credentials.
"""

import argparse
import socket
import ssl
import subprocess
import sys
import time
from typing import Any

NAMESPACE = "Recipes"  # infra/ssm.yaml allows only this namespace
METRIC = "CertificateDaysLeft"


def served_certificate(hostname: str, address: str = "127.0.0.1", port: int = 443) -> bytes:
    """The DER leaf certificate served at address:port for hostname. Not verified on purpose:
    an expired or wrong certificate must still be measured."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((address, port), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=hostname) as tls:
            der = tls.getpeercert(binary_form=True)
    if not der:
        raise RuntimeError(f"no certificate served for {hostname} on {address}:{port}")
    return der


def not_after(der: bytes) -> float:
    """The certificate's notAfter as a Unix time (openssl, which Ubuntu always has)."""
    out = subprocess.run(
        ["openssl", "x509", "-inform", "DER", "-noout", "-enddate"],
        input=der, capture_output=True, check=True,
    ).stdout.decode()
    prefix = "notAfter="
    if not out.startswith(prefix):
        raise RuntimeError(f"unexpected openssl output: {out!r}")
    return ssl.cert_time_to_seconds(out[len(prefix):].strip())


def days_left(expires: float, now: float) -> float:
    return round((expires - now) / 86400, 2)


def publish(cloudwatch: Any, days: float) -> None:
    cloudwatch.put_metric_data(
        Namespace=NAMESPACE,
        MetricData=[{"MetricName": METRIC, "Value": days, "Unit": "None"}],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("hostname")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--dry-run", action="store_true", help="print, don't publish")
    args = parser.parse_args()

    days = days_left(not_after(served_certificate(args.hostname)), time.time())
    if args.dry_run:
        print(f"{args.hostname}: {days} days left (dry run, not published)")
        return 0
    import boto3  # only on the server

    publish(boto3.client("cloudwatch", region_name=args.region), days)
    print(f"{args.hostname}: {days} days left, published {NAMESPACE}/{METRIC}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

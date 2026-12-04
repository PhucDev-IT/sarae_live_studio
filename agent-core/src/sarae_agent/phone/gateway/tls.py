"""Self-signed TLS certificate for the LAN listener and its SHA-256 pin (``tls_pin_sha256`` in the pairing QR).

The pin is the lowercase hex SHA-256 of the DER certificate (what ``openssl x509 -fingerprint -sha256`` shows,
without colons). The phone trusts exactly that certificate and skips the hostname check, so the certificate is made
once and kept: a new one would break every paired phone's pin. The LAN address goes into the SAN anyway.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import logging
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

log = logging.getLogger("sarae.phone.tls")

CERT_DAYS = 3650


def make_self_signed(hosts: list[str], cert_path: Path, key_path: Path, days: int = CERT_DAYS) -> str:
    """Write a P-256 key and a certificate valid for ``hosts`` (names or IPs); returns the pin."""
    key = ec.generate_private_key(ec.SECP256R1())
    names: list[x509.GeneralName] = []
    seen: set[str] = set()
    for host in hosts:
        if not host or host in seen:
            continue
        seen.add(host)
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            names.append(x509.DNSName(host))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Sarae Live Studio"),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Sarae")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(subject).issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_bytes = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption())
    tmp_key, tmp_cert = key_path.with_suffix(".tmp"), cert_path.with_suffix(".tmp")
    tmp_key.write_bytes(key_bytes)
    tmp_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    os.replace(tmp_key, key_path)
    os.replace(tmp_cert, cert_path)
    return cert_pin(cert_path)


def _load(cert_path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(Path(cert_path).read_bytes())


def der_pin(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def cert_pin(cert_path: Path) -> str:
    """Lowercase hex SHA-256 of the DER certificate."""
    return der_pin(_load(cert_path).public_bytes(serialization.Encoding.DER))


def ensure_certificate(cert_path: Path, key_path: Path, hosts: list[str]) -> str:
    """The pin of the kept certificate, made on first use (or when the files are missing or unreadable)."""
    if cert_path.is_file() and key_path.is_file():
        try:
            serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            return cert_pin(cert_path)
        except (ValueError, TypeError, OSError):
            log.warning("phone TLS certificate unreadable; making a new one (phones must pair again)")
    pin = make_self_signed(hosts, cert_path, key_path)
    log.info("phone TLS certificate created for %s", ", ".join(h for h in hosts if h))
    return pin

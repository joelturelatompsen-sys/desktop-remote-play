"""Persistent self-signed TLS identity and small local credential store."""
import datetime
import hashlib
import json
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def write_private(path, contents):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with open(temp, "wb") as file:
        file.write(contents)
    os.chmod(temp, 0o600)
    os.replace(temp, path)


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, data):
    write_private(path, json.dumps(data, indent=2).encode("utf-8"))


def ensure_identity(directory):
    directory = Path(directory)
    key_path, cert_path = directory / "host.key", directory / "host.crt"
    if key_path.exists() != cert_path.exists():
        raise RuntimeError("Incomplete TLS identity; restore both host.key and host.crt")
    if not key_path.exists():
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Desktop Remote Play")]))
                .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Desktop Remote Play")]))
                .public_key(private_key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(minutes=5))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(private_key, hashes.SHA256()))
        write_private(key_path, private_key.private_bytes(serialization.Encoding.PEM,
                      serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        write_private(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    return str(cert_path), str(key_path), fingerprint


def token_digest(token):
    return hashlib.sha256(bytes.fromhex(token)).hexdigest()

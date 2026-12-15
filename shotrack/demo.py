"""Provision disposable host credentials and a synthetic ShotRack project, never user data."""
import json
import secrets
import shutil
from contextlib import closing
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from PIL import Image

from .db import Database
from .media import import_take


def certificates(folder):
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ShotRack test CA")])
    base = (x509.CertificateBuilder().issuer_name(ca_name)
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=90)))
    ca = (base.subject_name(ca_name).serial_number(x509.random_serial_number())
          .public_key(ca_key.public_key())
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                         critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    server = (base.subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ShotRack")]))
              .serial_number(x509.random_serial_number()).public_key(key.public_key())
              .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                             critical=False)
              .add_extension(x509.SubjectAlternativeName([
                  x509.IPAddress(ip_address("192.168.250.1")),
                  x509.IPAddress(ip_address("127.0.0.1")),
              ]), critical=False)
              .sign(ca_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    (folder / "server.key").write_bytes(key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (folder / "server.pem").write_bytes(server.public_bytes(pem))
    (folder / "guest" / "ca.pem").write_bytes(ca.public_bytes(pem))
    (folder / "token.txt").write_text(secrets.token_urlsafe(48), encoding="ascii")


def prepare(folder: Path):
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "guest").mkdir()
    (folder / "demo").mkdir()
    (folder / "inbox").mkdir()
    certificates(folder)
    shutil.copyfile(Path(__file__).resolve().parents[1] / "vm_client.py",
                    folder / "guest" / "vm_client.py")
    source = folder / "inbox" / "sample.png"
    Image.new("RGB", (128, 72), "#265373").save(source)
    root = folder / "demo"
    with closing(Database(root / "project.db")) as db:
        scene = db.create_scene()
        shot = db.create_shot(scene.id, 10, "Demo")
        take = import_take(db, root, shot, scene.number, [source], "fixture", "Blue frame")
        db.update_take_review(take.id, 4, "Approved")
    config = {"projects": {"demo": {"root": "demo", "inbox": "inbox", "write": True}}}
    (folder / "projects.json").write_text(json.dumps(config, indent=2), encoding="utf-8")


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / ".local" / "vm"
    if target.exists():
        raise SystemExit("Local VM kit already exists. Existing credentials left unchanged.")
    prepare(target)
    print("Demo ready. Share only guest/ and transfer token.txt separately and securely.")

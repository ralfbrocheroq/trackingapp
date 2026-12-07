"""
Watchtower release tool.

Run from the `client` folder with the client venv active:

  python ..\\tools\\publish_update.py keys
  python ..\\tools\\publish_update.py release --bump patch --host root@YOUR_SERVER_IP
  python ..\\tools\\publish_update.py release --version 1.2.0 --host root@YOUR_SERVER_IP
  python ..\\tools\\publish_update.py release --bump patch --no-upload     (build only)

`keys` creates the signing key pair. The PRIVATE key goes to tools/keys/ (gitignored).
BACK IT UP. If it is lost, no client can verify future updates and every PC
needs a manual reinstall.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS_DIR)
CLIENT_DIR = os.path.join(ROOT, "client")
INSTALLER_DIR = os.path.join(ROOT, "installer")
ISS_PATH = os.path.join(INSTALLER_DIR, "watchtower.iss")
ICO_PATH = os.path.join(INSTALLER_DIR, "watchtower.ico")
OUTPUT_DIR = os.path.join(INSTALLER_DIR, "output")
KEYS_DIR = os.path.join(TOOLS_DIR, "keys")
PRIVATE_KEY_PATH = os.path.join(KEYS_DIR, "update_private.key")
VERSION_PATH = os.path.join(CLIENT_DIR, "app", "version.py")
UPDATE_KEY_PATH = os.path.join(CLIENT_DIR, "app", "update_key.py")

REMOTE_DIR_DEFAULT = "/opt/watchtower/server/data/updates"
REMOTE_USER_DEFAULT = "watchtower"

UPDATE_KEY_TEMPLATE = '''# Public half of the update-signing key (Ed25519), base64-encoded raw 32 bytes.
#
# This file is rewritten by `tools/publish_update.py` when you generate your
# signing keys. Until then it is empty, and the updater will refuse to install
# anything (it fails closed rather than trusting an unverified download).
#
# The matching PRIVATE key lives in tools/keys/ on the developer PC only.
# Never commit it, and back it up: if it is lost, no client can verify future
# updates and every PC needs a manual reinstall.

PUBLIC_KEY_B64 = "{key}"
'''


def fail(message: str):
    print(f"\nERROR: {message}")
    sys.exit(1)


def run(cmd, cwd=None):
    print("\n> " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    result = subprocess.run(cmd, cwd=cwd)
    if result.returncode != 0:
        fail(f"Command failed with exit code {result.returncode}.")


# ---------------------------------------------------------------- versions

def parse_version(text: str) -> tuple:
    try:
        parts = tuple(int(p) for p in text.strip().split("."))
    except ValueError:
        fail(f"Bad version: {text!r}")
    if not 1 <= len(parts) <= 4:
        fail(f"Bad version: {text!r}")
    return parts


def read_version() -> str:
    with open(VERSION_PATH, "r", encoding="utf-8") as f:
        match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', f.read())
    if not match:
        fail(f"Could not find __version__ in {VERSION_PATH}")
    return match.group(1)


def write_version(version: str):
    with open(VERSION_PATH, "w", encoding="utf-8") as f:
        f.write(f'__version__ = "{version}"\n')


def bump(current: str, kind: str) -> str:
    major, minor, patch = (list(parse_version(current)) + [0, 0, 0])[:3]
    if kind == "major":
        return f"{major + 1}.0.0"
    if kind == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


# -------------------------------------------------------------------- keys

def load_crypto():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
        )
        return serialization, Ed25519PrivateKey
    except Exception as e:
        fail(
            "The 'cryptography' package is not available. Activate the client venv and run:\n"
            f"  python -m pip install -r requirements.txt\n(details: {e})"
        )


def public_b64_from_private(private_key, serialization) -> str:
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


def load_private_key():
    serialization, Ed25519PrivateKey = load_crypto()
    if not os.path.exists(PRIVATE_KEY_PATH):
        fail(f"No private key at {PRIVATE_KEY_PATH}. Run the 'keys' command first.")
    with open(PRIVATE_KEY_PATH, "r", encoding="ascii") as f:
        raw = base64.b64decode(f.read().strip())
    return Ed25519PrivateKey.from_private_bytes(raw), serialization


def read_embedded_public_key() -> str:
    with open(UPDATE_KEY_PATH, "r", encoding="utf-8") as f:
        match = re.search(r'PUBLIC_KEY_B64\s*=\s*"([^"]*)"', f.read())
    return match.group(1) if match else ""


def cmd_keys(args):
    serialization, Ed25519PrivateKey = load_crypto()

    if os.path.exists(PRIVATE_KEY_PATH) and not args.force:
        fail(
            f"A private key already exists at {PRIVATE_KEY_PATH}.\n"
            "Generating a new one would stop every installed client from accepting updates.\n"
            "Use --force only if you really mean it."
        )

    private_key = Ed25519PrivateKey.generate()
    raw_private = private_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    os.makedirs(KEYS_DIR, exist_ok=True)
    with open(PRIVATE_KEY_PATH, "w", encoding="ascii") as f:
        f.write(base64.b64encode(raw_private).decode("ascii"))

    public_b64 = public_b64_from_private(private_key, serialization)
    with open(UPDATE_KEY_PATH, "w", encoding="utf-8") as f:
        f.write(UPDATE_KEY_TEMPLATE.format(key=public_b64))

    print("Keys generated.")
    print(f"  Private key: {PRIVATE_KEY_PATH}")
    print(f"  Public key written to: {UPDATE_KEY_PATH}")
    print("\nNEXT STEPS:")
    print("  1. BACK UP the tools\\keys folder somewhere safe (USB drive, password manager).")
    print("  2. Build the first installer you hand out ONLY AFTER this step,")
    print("     so those clients ship with the real public key.")


# ----------------------------------------------------------------- release

def find_iscc() -> str:
    found = shutil.which("ISCC.exe") or shutil.which("ISCC")
    if found:
        return found
    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Inno Setup 6", "ISCC.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Inno Setup 6", "ISCC.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    fail("Inno Setup (ISCC.exe) not found. Install it with: winget install JRSoftware.InnoSetup")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_installer(version: str) -> str:
    # 1. icon
    run([sys.executable, os.path.join(TOOLS_DIR, "make_icon.py")], cwd=CLIENT_DIR)
    if not os.path.exists(ICO_PATH):
        fail(f"Icon was not created at {ICO_PATH}")

    # 2. PyInstaller
    run([
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--noconsole",
        "--name", "Watchtower",
        "--icon", ICO_PATH,
        "--paths", ".",
        "--collect-submodules", "pynput",
        "--collect-submodules", "cryptography",
        os.path.join("app", "main.py"),
    ], cwd=CLIENT_DIR)

    # 3. Inno Setup
    run([find_iscc(), f"/DAppVersion={version}", ISS_PATH])

    installer = os.path.join(OUTPUT_DIR, f"Watchtower-Setup-{version}.exe")
    if not os.path.exists(installer):
        fail(
            f"Expected installer not found: {installer}\n"
            "Check that installer\\watchtower.iss (file 10) uses "
            "OutputBaseFilename=Watchtower-Setup-{#AppVersion} and OutputDir=output."
        )
    return installer


def upload(host: str, remote_dir: str, remote_user: str, installer: str, manifest_path: str):
    ssh = shutil.which("ssh")
    scp = shutil.which("scp")
    if not ssh or not scp:
        fail("ssh/scp not found. Install the Windows 'OpenSSH Client' optional feature.")

    installer_name = os.path.basename(installer)

    run([ssh, host, f"mkdir -p {remote_dir}"])
    # Installer first...
    run([scp, installer, f"{host}:{remote_dir}/{installer_name}"])
    run([scp, manifest_path, f"{host}:{remote_dir}/manifest.json.tmp"])
    # ...manifest last, swapped in atomically after ownership is fixed.
    run([ssh, host,
         f"chown -R {remote_user}:{remote_user} {remote_dir} && "
         f"mv -f {remote_dir}/manifest.json.tmp {remote_dir}/manifest.json"])


def cmd_release(args):
    private_key, serialization = load_private_key()

    # The embedded public key must match the private key, or clients will reject the update.
    embedded = read_embedded_public_key()
    expected = public_b64_from_private(private_key, serialization)
    if not embedded:
        fail("client\\app\\update_key.py has an empty public key. Run the 'keys' command first.")
    if embedded != expected:
        fail("client\\app\\update_key.py does not match tools\\keys\\update_private.key.")

    current = read_version()
    if args.version:
        new_version = args.version.strip()
    else:
        new_version = bump(current, args.bump)

    if parse_version(new_version) <= parse_version(current):
        fail(f"New version {new_version} must be greater than the current version {current}.")

    if not args.no_upload and not args.host:
        fail("Pass --host user@server-ip, or use --no-upload to only build.")

    print(f"Releasing {current} -> {new_version}")
    write_version(new_version)
    try:
        installer = build_installer(new_version)
    except SystemExit:
        write_version(current)
        print(f"Build failed; version.py restored to {current}.")
        raise

    digest = sha256_file(installer)
    signature = base64.b64encode(
        private_key.sign(f"{new_version}:{digest}".encode("utf-8"))
    ).decode("ascii")

    manifest = {
        "version": new_version,
        "file": os.path.basename(installer),
        "sha256": digest,
        "signature": signature,
    }
    manifest_path = os.path.join(OUTPUT_DIR, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"\nInstaller: {installer}")
    print(f"SHA-256:   {digest}")
    print(f"Manifest:  {manifest_path}")

    if args.no_upload:
        print("\n--no-upload given: nothing was sent to the server.")
        return

    upload(args.host, args.remote_dir, args.remote_user, installer, manifest_path)
    print(f"\nPublished {new_version}. Clients will pick it up within about 30 minutes.")
    print("Tip: commit client/app/version.py to git so the repo matches what you shipped.")


def main():
    parser = argparse.ArgumentParser(description="Watchtower release tool")
    sub = parser.add_subparsers(dest="command", required=True)

    p_keys = sub.add_parser("keys", help="generate the update-signing key pair")
    p_keys.add_argument("--force", action="store_true", help="overwrite an existing private key (dangerous)")
    p_keys.set_defaults(func=cmd_keys)

    p_rel = sub.add_parser("release", help="build, sign and publish a new version")
    group = p_rel.add_mutually_exclusive_group()
    group.add_argument("--bump", choices=["patch", "minor", "major"], default="patch")
    group.add_argument("--version", help="explicit version, e.g. 1.2.0")
    p_rel.add_argument("--host", help="SSH target, e.g. root@123.45.67.89")
    p_rel.add_argument("--remote-dir", default=REMOTE_DIR_DEFAULT)
    p_rel.add_argument("--remote-user", default=REMOTE_USER_DEFAULT)
    p_rel.add_argument("--no-upload", action="store_true", help="build and sign, but do not upload")
    p_rel.set_defaults(func=cmd_release)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
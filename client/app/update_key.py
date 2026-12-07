# Public half of the update-signing key (Ed25519), base64-encoded raw 32 bytes.
#
# This file is rewritten by `tools/publish_update.py` when you generate your
# signing keys. Until then it is empty, and the updater will refuse to install
# anything (it fails closed rather than trusting an unverified download).
#
# The matching PRIVATE key lives in tools/keys/ on the developer PC only.
# Never commit it, and back it up: if it is lost, no client can verify future
# updates and every PC needs a manual reinstall.

PUBLIC_KEY_B64 = ""
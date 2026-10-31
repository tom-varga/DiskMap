#!/bin/bash
# Create a self-signed code-signing identity, "DiskMap Local Signing", in the login keychain.
#
# Why: macOS ties Full Disk Access to an app's code signature. PyInstaller signs every build ad hoc,
# which gives each rebuild a new identity and silently drops the permission. Signing every build
# with this one certificate keeps the identity, and the permission, the same.
#
# Run once per Mac with `make cert`. macOS asks for your login password to trust the certificate
# for code signing. Safe to run again: it does nothing if the identity already exists.
set -euo pipefail

NAME="DiskMap Local Signing"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

if security find-identity -v -p codesigning | grep -q "\"$NAME\""; then
    echo "\"$NAME\" already exists and is trusted for code signing."
    exit 0
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/cert.cnf" <<EOF
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = $NAME
[ext]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
EOF

# /usr/bin/openssl is LibreSSL, whose PKCS#12 encryption `security import` understands
# (a Homebrew OpenSSL 3 export uses algorithms it rejects).
/usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
    -config "$WORK/cert.cnf" -keyout "$WORK/key.pem" -out "$WORK/cert.pem" 2>/dev/null
PASS="$(/usr/bin/openssl rand -hex 16)"
/usr/bin/openssl pkcs12 -export -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
    -name "$NAME" -passout "pass:$PASS" -out "$WORK/identity.p12"

# -T lets codesign use the private key without asking each time.
security import "$WORK/identity.p12" -k "$KEYCHAIN" -P "$PASS" -T /usr/bin/codesign
echo "Trusting the certificate for code signing (macOS asks for your password)…"
security add-trusted-cert -r trustRoot -p codeSign -k "$KEYCHAIN" "$WORK/cert.pem"

security find-identity -v -p codesigning | grep "\"$NAME\""
echo "Done. Builds are signed with \"$NAME\"."

#!/bin/bash
# Create a self-signed code-signing identity, "DiskMap Local Signing", in a keychain of its own.
#
# Why: macOS ties Full Disk Access to an app's code signature. PyInstaller signs every build ad hoc,
# which gives each rebuild a new identity and silently drops the permission. Signing every build
# with this one certificate keeps the identity, and the permission, the same.
#
# Why its own keychain: in the login keychain, codesign asks for the login keychain's password once
# for every library in the app, and that password isn't always the Mac's login password. This
# keychain's password is generated here and kept next to it, so `make app` can unlock it and sign
# without asking. It holds nothing but this key, which can sign only for this Mac.
#
# The certificate doesn't need to be trusted: codesign signs with it anyway, and the signature
# names this exact certificate ("certificate leaf = H\"…\""), which is all Full Disk Access checks.
# So nothing here asks for a password or changes trust settings, and the keychain is kept out of
# the keychain search list, where it would only clutter Keychain Access.
#
# Run once per Mac with `make cert`. Safe to run again: it does nothing if the identity exists.
set -euo pipefail

NAME="DiskMap Local Signing"
DIR="$HOME/Library/Application Support/DiskMap/Signing"
KEYCHAIN="$DIR/signing.keychain-db"
PASSWORD_FILE="$DIR/keychain-password"

if [ -f "$KEYCHAIN" ] && security find-identity -p codesigning "$KEYCHAIN" | grep -q "\"$NAME\""; then
    echo "\"$NAME\" already exists in $KEYCHAIN."
    exit 0
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$DIR"
chmod 700 "$DIR"
rm -f "$KEYCHAIN"  # left over from an attempt that didn't finish
(umask 077 && /usr/bin/openssl rand -hex 24 > "$PASSWORD_FILE")
KEYCHAIN_PASSWORD="$(cat "$PASSWORD_FILE")"
SEARCH_LIST=()
while IFS= read -r k; do
    k="${k#"${k%%[![:space:]]*}"}"
    SEARCH_LIST+=("${k//\"/}")
done < <(security list-keychains -d user)
security create-keychain -p "$KEYCHAIN_PASSWORD" "$KEYCHAIN"
security list-keychains -d user -s "${SEARCH_LIST[@]}"  # create-keychain added it; take it out
security set-keychain-settings "$KEYCHAIN"  # no automatic locking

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
P12_PASSWORD="$(/usr/bin/openssl rand -hex 16)"
/usr/bin/openssl pkcs12 -export -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
    -name "$NAME" -passout "pass:$P12_PASSWORD" -out "$WORK/identity.p12"

security import "$WORK/identity.p12" -k "$KEYCHAIN" -P "$P12_PASSWORD" -T /usr/bin/codesign
# -T alone isn't enough since macOS 10.12: the key's partition list must name Apple's tools too,
# or codesign asks for the keychain's password anyway.
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KEYCHAIN_PASSWORD" \
    "$KEYCHAIN" >/dev/null

security find-identity -p codesigning "$KEYCHAIN" | grep "\"$NAME\""
echo "Done. Builds are signed with \"$NAME\" from $KEYCHAIN."

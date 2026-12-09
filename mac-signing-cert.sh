#!/bin/bash
# Tạo một chứng chỉ ký code tự ký (chỉ dùng trên máy build này) và đưa vào login keychain.
#
# Vì sao: app không ký thì mỗi lần build macOS coi là một app khác, nên quyền Accessibility /
# Input Monitoring đã cấp bị mất. Ký bằng một chứng chỉ cố định thì quyền được giữ qua các
# lần build. build.py tự dùng chứng chỉ này nếu có.
#
# Gỡ: mở Keychain Access, xoá "MagicShare Local Signing" (cả chứng chỉ và khoá riêng).
set -euo pipefail

NAME="MagicShare Local Signing"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

if security find-identity -p codesigning "$KEYCHAIN" | grep -q "\"$NAME\""; then
    echo "Đã có chứng chỉ \"$NAME\"."
    exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cat > "$TMP/cert.cnf" <<EOF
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

# LibreSSL của macOS tạo file .p12 mà lệnh security đọc được (OpenSSL 3+ cần thêm -legacy).
/usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$TMP/cert.cnf" \
    -keyout "$TMP/key.pem" -out "$TMP/cert.pem" 2>/dev/null
PASS="$(/usr/bin/openssl rand -hex 16)"
/usr/bin/openssl pkcs12 -export -inkey "$TMP/key.pem" -in "$TMP/cert.pem" -name "$NAME" \
    -out "$TMP/id.p12" -passout "pass:$PASS"
security import "$TMP/id.p12" -k "$KEYCHAIN" -P "$PASS" -T /usr/bin/codesign >/dev/null

echo "Đã tạo chứng chỉ \"$NAME\" trong login keychain."

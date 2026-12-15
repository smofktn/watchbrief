#!/bin/bash
set -euo pipefail
umask 077

# The fixed binary rejects credentials with group permission bits.
# systemd can supply a group-readable file to DynamicUser services.
export API_PASSWORD_FILE="${RUNTIME_DIRECTORY:?}/api-password"
/usr/bin/install -m 0600 -- "${CREDENTIALS_DIRECTORY:?}/api-password" "$API_PASSWORD_FILE"
exec /opt/watchbrief/current/bin/api

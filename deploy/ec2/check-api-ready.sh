#!/bin/bash
# Check that the local API rejects a request without credentials.
set -eu
for ((attempt = 0; attempt < 15; attempt++)); do
    if code="$(/usr/bin/curl --max-time 1 --noproxy '*' --silent --output /dev/null \
        --write-out '%{http_code}' http://127.0.0.1:8080/api/me)" && [[ "$code" == 401 ]]; then
        exit 0
    fi
    sleep 1
done
printf '%s\n' 'WatchBrief API did not return the expected unauthenticated response' >&2
exit 1

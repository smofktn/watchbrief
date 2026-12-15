#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
commit=9e90644ea38f155c77f009b1185cc75642381727
output=".local/ec2-release/$commit.tar.gz"
if [[ -e "$output" || -L "$output" ]]; then
    printf 'Release archive already exists: %s\n' "$output" >&2
    exit 1
fi
mkdir -p .local/ec2-release
scratch="$(mktemp -d)"
archive="$(mktemp .local/ec2-release/.archive.XXXXXXXXXX)"
trap 'rm -rf -- "$scratch"; rm -f -- "$archive"' EXIT
mkdir -p "$scratch/source" "$scratch/release/bin"
git archive "$commit" | tar -x -C "$scratch/source"
(
    cd "$scratch/source/frontend"
    npm ci --ignore-scripts
    npm run build
)
mv -- "$scratch/source/frontend/dist" "$scratch/release/web"
(
    cd "$scratch/source/backend"
    for name in api user-create password-reset; do
        CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath \
            -o "$scratch/release/bin/$name" "./cmd/$name"
    done
)
printf '%s\n' "$commit" > "$scratch/release/COMMIT"
(
    cd "$scratch/release"
    find COMMIT bin web -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
    sha256sum --check --quiet SHA256SUMS
)
tar -czf "$archive" -C "$scratch/release" COMMIT SHA256SUMS bin web
ln -T -- "$archive" "$output"
sha256sum -- "$output"

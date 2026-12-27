#!/usr/bin/env bash
set -euo pipefail

platform="${1:?platform is required}"
extension="${2:-tar.gz}"
version="$(awk -F'"' '$1 ~ /^version[[:space:]]*=/ {print $2; exit}' Cargo.toml)"
name="localsend-easytier-${version}-${platform}"
work="$(mktemp -d)"
trap 'python3 - "$work" <<'PY'
import shutil, sys
shutil.rmtree(sys.argv[1], ignore_errors=True)
PY' EXIT
mkdir -p dist "$work/$name"
git archive HEAD | tar -x -C "$work/$name"
case "$extension" in
  tar.gz)
    tar -czf "dist/$name.tar.gz" -C "$work" "$name"
    ;;
  zip)
    python3 - "$work/$name" "dist/$name.zip" <<'PY'
import pathlib, sys, zipfile
root = pathlib.Path(sys.argv[1])
output = pathlib.Path(sys.argv[2])
with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for path in root.rglob("*"):
        if path.is_file():
            archive.write(path, path.relative_to(root.parent))
PY
    ;;
  *)
    echo "unsupported archive extension" >&2
    exit 2
    ;;
esac
printf '%s\n' "dist/$name.$extension"

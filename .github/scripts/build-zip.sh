#!/bin/sh
# Build the release ZIP: the integration folder with the version stamped into manifest.json.
# The Marketplace downloads this asset (hacs.json: zip_release) and extracts it into
# custom_components/extended_window_status/, so the files sit in the ZIP root.
# Usage: build-zip.sh <version>
set -eu
python3 - "$1" <<'EOF'
import json, pathlib, sys, zipfile

version = sys.argv[1]
src = pathlib.Path("custom_components/extended_window_status")
out = pathlib.Path("extended_window_status.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
    for path in sorted(src.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        name = path.relative_to(src).as_posix()
        if name == "manifest.json":
            manifest = json.loads(path.read_text())
            manifest["version"] = version
            zf.writestr(name, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        else:
            zf.write(path, name)
print(f"built {out} with version {version}")
EOF

#!/usr/bin/env bash
# Build the extract Lambda's deployment zip: build/extract.zip
#
# Contents: lambda_extract (the handler), spendguard_loader (shared extract
# logic), and psycopg with its binary built for Lambda's Linux (manylinux
# x86_64), whatever OS this script runs on. boto3 is already in the runtime.
# typing-extensions is listed by hand: pip checks psycopg's
# "python_version < 3.13" marker against the Python running pip, not 3.12.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"
OUT=build/lambda
rm -rf "$OUT" build/extract.zip
mkdir -p "$OUT"

"$PYTHON" -m pip install --quiet --target "$OUT" \
  --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 \
  --only-binary=:all: "psycopg[binary]==3.2.3" "typing-extensions==4.12.2"
cp -r pipelines/aws/lambda_extract pipelines/loader/spendguard_loader "$OUT/"
find "$OUT" -name __pycache__ -prune -exec rm -rf {} +

# Python's zipfile, so the script needs no zip program.
"$PYTHON" -c "import shutil; shutil.make_archive('build/extract', 'zip', '$OUT')"
echo "Built build/extract.zip ($(du -h build/extract.zip | cut -f1))"

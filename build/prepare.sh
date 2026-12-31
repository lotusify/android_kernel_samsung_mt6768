#!/usr/bin/env bash
# Stage the driver outside the kernel checkout until the whole patch applies.
set -euo pipefail
: "${RUNNER_TEMP:?Provide a fresh temporary directory}"
cd "$(dirname "$0")/.."

for path in drivers/kernelsu BakaSU; do
    if [[ -e "$path" || -L "$path" ]]; then
        echo "Use a clean checkout ($path already exists)" >&2
        exit 1
    fi
done

stage=$(mktemp -d "$RUNNER_TEMP/a32-driver.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
variant=$(python3 build/fetch.py "$stage")
case "$variant" in
    BakaSU)        patch=bakasu ;;
    KernelSU-Next) patch=ksunext ;;
    *) echo "Unsupported driver: $variant" >&2; exit 1 ;;
esac

echo "Applying $patch.patch for $variant"
GIT_CEILING_DIRECTORIES="$(dirname "$stage")" git -C "$stage" apply --whitespace=error "$PWD/build/patches/$patch.patch"

if [[ "$variant" == BakaSU ]]; then
    ln -s ../../uapi "$stage/kernel/include/uapi"
    mkdir BakaSU
    mv "$stage"/{kernel,uapi} BakaSU/
    if [[ -d "$stage/docs" ]]; then mv "$stage/docs" BakaSU/; fi
    ln -s ../BakaSU/kernel drivers/kernelsu
else
    mv "$stage/uapi" "$stage/kernel/include/uapi"
    mv "$stage/kernel" drivers/kernelsu
fi
mv "$stage/a32-source.json" "$RUNNER_TEMP/"

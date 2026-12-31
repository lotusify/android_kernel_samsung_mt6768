#!/usr/bin/env bash
# Stage the driver, SUSFS core, and NoMount outside the checkout until patches apply.
set -euo pipefail
: "${RUNNER_TEMP:?Provide a fresh temporary directory}"
cd "$(dirname "$0")/.."

for path in drivers/kernelsu BakaSU fs/susfs.c fs/nomount; do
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
    xxKSU)         patch=xxksu ;;
    KernelSU-Next) patch=ksunext ;;
    *) echo "Unsupported driver: $variant" >&2; exit 1 ;;
esac

echo "Applying $patch.patch for $variant"
GIT_CEILING_DIRECTORIES="$(dirname "$stage")" git -C "$stage" apply --whitespace=error "$PWD/build/patches/$patch.patch"

echo "Applying SUSFS v2.4.0 core"
git apply --whitespace=nowarn "$stage/susfs-core.patch"
sed -i 's/[ \t]*$//' fs/susfs.c include/linux/susfs.h include/linux/susfs_def.h
git apply --whitespace=error "$PWD/build/patches/susfs-core.patch"

echo "Applying SUSFS v2.4.0 kernel hooks"
git apply --whitespace=error "$PWD/build/patches/susfs-kernel.patch"
case "$variant" in
    BakaSU)
        git apply --whitespace=error "$PWD/build/patches/susfs-bakasu.patch"
        ;;
    xxKSU)
        git apply --whitespace=error "$PWD/build/patches/susfs-bridge.patch"
        git apply --whitespace=error "$PWD/build/patches/susfs-xxksu.patch"
        ;;
    KernelSU-Next)
        git apply --whitespace=error "$PWD/build/patches/susfs-bridge.patch"
        git apply --whitespace=error "$PWD/build/patches/susfs-ksunext.patch"
        ;;
esac

mv "$stage/nomount" fs/nomount

if [[ "$variant" == BakaSU ]]; then
    ln -s ../../uapi "$stage/kernel/include/uapi"
    mkdir BakaSU
    mv "$stage"/{kernel,uapi} BakaSU/
    if [[ -d "$stage/docs" ]]; then mv "$stage/docs" BakaSU/; fi
    ln -s ../BakaSU/kernel drivers/kernelsu
elif [[ "$variant" == xxKSU ]]; then
    mv "$stage/kernel" drivers/kernelsu
else
    mv "$stage/uapi" "$stage/kernel/include/uapi"
    mv "$stage/kernel" drivers/kernelsu
fi
mv "$stage/a32-source.json" "$RUNNER_TEMP/"

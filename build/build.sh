#!/usr/bin/env bash
# Run prepare.sh first, in a clean checkout of the kernelsu branch.
set -euo pipefail
: "${RUNNER_TEMP:?Provide a fresh temporary directory}"
src=$(cd "$(dirname "$0")"/.. && pwd -P)
cd "$src"
out="$RUNNER_TEMP/a32-out"
meta="$RUNNER_TEMP/a32-source.json"
flavor=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["variant"])' "$meta")
mkdir "$out"
if [[ -z "${TC:-}" ]]; then
    TC="$RUNNER_TEMP/zyc"
    mkdir "$TC"
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 \
      https://github.com/ZyCromerZ/Clang/releases/download/14.0.6-20250704-release/Clang-14.0.6-20250704.tar.gz -o "$TC.tar.gz"
    echo "99140f9e107f95f58b63e4256893a8b82017123c3f3758576d53720038ace80d  $TC.tar.gz" | sha256sum -c -
    tar --no-same-owner -xzf "$TC.tar.gz" -C "$TC"
fi
export ARCH=arm64 PATH="$TC/bin:$PATH" CROSS_COMPILE="$TC/bin/aarch64-linux-gnu-"
export CC="$TC/bin/clang" LD="$TC/bin/ld.lld" AS="${CROSS_COMPILE}as" AR="$TC/bin/llvm-ar"
export OBJCOPY="$TC/bin/llvm-objcopy" OBJDUMP="$TC/bin/llvm-objdump" NM="$TC/bin/llvm-nm"
export READELF="$TC/bin/llvm-readelf" STRIP="$TC/bin/llvm-strip"
export LC_ALL=C LOCALVERSION='' TZ=UTC SOURCE_DATE_EPOCH=1795870907
KBUILD_BUILD_TIMESTAMP="$(date -u -d "@$SOURCE_DATE_EPOCH" '+%a %b %d %T UTC %Y')"
export KBUILD_BUILD_TIMESTAMP KBUILD_BUILD_HOST=local KBUILD_BUILD_USER=lumi-build KBUILD_BUILD_VERSION=1
export KCFLAGS="-w -pipe -O3 -g0 -ffile-prefix-map=$src=. -ffile-prefix-map=$out=."
export KCPPFLAGS=' -O3' CONFIG_SECTION_MISMATCH_WARN_ONLY=y
cfg=arch/arm64/configs
cat "$cfg/"{mt6768_slm_defconfig,a32.config,battery.config} build/a32.config > "$out/.config"
extra=()
case "$flavor" in
    BakaSU)
        export CROSS_COMPILE_ARM32="$TC/bin/arm-linux-gnueabi-"
        cat >> "$out/.config" <<'CONF'
# CONFIG_KSU_MANUAL_HOOK is not set
# CONFIG_KSU_TRACEPOINT_HOOK is not set
# CONFIG_KSU_MULTI_MANAGER_SUPPORT is not set
CONF
        ;;
    xxKSU)
        cat >> "$out/.config" <<'CONF'
CONFIG_XXKSU_MANUAL_HOOKS=y
# CONFIG_KSU_LSM_SECURITY_HOOKS is not set
# CONFIG_KSU_TAMPER_SYSCALL_TABLE is not set
# CONFIG_KSU_HACK_ARM64_BRANCH_LINK is not set
CONF
        ;;
    KernelSU-Next)
        extra=(KSU_VERSION_OVERRIDE=33337 KSU_VERSION_TAG_OVERRIDE=legacy-aff55cb-lumi-susfs)
        cat >> "$out/.config" <<'CONF'
CONFIG_KSU_MANUAL_HOOK=y
# CONFIG_KSU_ALLOWLIST_WORKAROUND is not set
CONF
        ;;
    *) echo "Unsupported driver" >&2; exit 2 ;;
esac
kmake() { make -C "$src" O="$out" -j"${JOBS:-4}" READELF="$READELF" "${extra[@]}" "$@"; }
kmake olddefconfig
for key in MACH_MT6768 SMCDSD_PANEL_A32 KSU SECCOMP SECCOMP_FILTER ALWAYS_ENFORCE SECURITY_SELINUX EROFS_FS KALLSYMS KALLSYMS_ALL KSU_SUSFS KSU_SUSFS_SUS_PATH KSU_SUSFS_SUS_MOUNT KSU_SUSFS_SUS_KSTAT KSU_SUSFS_SPOOF_UNAME KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG KSU_SUSFS_OPEN_REDIRECT KSU_SUSFS_SUS_MAP KSU_SUSFS_PRIORITY_UID_FILTER NOMOUNT; do
    grep -Fxq "CONFIG_$key=y" "$out/.config" || { echo "Missing CONFIG_$key" >&2; exit 1; }
done
kmake prepare scripts
kmake headers_install INSTALL_HDR_PATH="$out/usr"
kmake init/version.o security/selinux/ fs/susfs.o fs/nomount/nomount.o
kmake drivers/kernelsu/ fs/open.o fs/exec.o fs/stat.o kernel/reboot.o kernel/sys.o
kmake Image.gz
python3 build/verify.py "$out" "$RUNNER_TEMP/a32-result" "$meta"

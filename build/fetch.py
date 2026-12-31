"""Download verified driver, SUSFS core, and NoMount snapshots into staging."""

import hashlib
import io
import json
import os
import re
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

PINS = {
    "BakaSU": ("Baka-SU/BakaSU", "5a0e8dd6cbfe62690d8060a3c3e98d35fe686eac",
               "cdae079701ecab06306393bbde49adfb2694b7dd20430559ceb7f6f4c2215a23"),
    "xxKSU": ("Najip/xxKSU", "42423a37555c68ccc1bc05195be073e578d0740b",
              "e28b7ee3514d7ca31c654372e96ae49bc3c5b3a956255cb7e192f67c0bbeabfa"),
    "KernelSU Next": ("KernelSU-Next/KernelSU-Next", "aff55cb161b41be6668079b32db9b8609c7640fa",
                      "fa3b9335eadb552f5ab37a2f920db0da6b808eeccecd8f512a79c5d8331d9f1f"),
}
SUSFS = (
    "JackA1ltman/NonGKI_Kernel_Build_2nd",
    "9cf4a5cf8598f4ed0cb4ecf3513702eaf0d32a4b",
    "Patches/Patch/susfs_patch_to_4.14.patch",
    "f14378de7e4f1b16b24b9900bf0d638615a7af621d0b2828b3b69cd15d0405ef",
)
SUSFS_CORE_FILES = {"fs/susfs.c", "include/linux/susfs.h", "include/linux/susfs_def.h"}
NOMOUNT = (
    "maxsteeel/nomount",
    "76dd549067e6b17eab588fd16cb88984cbe1f517",
    "v2.4.1",
    900,
    "c79e28d00ccf454e7ee72c4bf610da008593807f1dbc6051803b9e4dde691633",
)
LIMIT = 32 * 1024 * 1024


def fail(message):
    raise SystemExit(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def resolve(choice, url, ref):
    ref = ref.strip()
    if choice in PINS:
        slug, pinned, digest = PINS[choice]
        if not ref or ref == pinned:
            return slug, pinned, digest
    elif choice == "Custom":
        slug = url.strip().removeprefix("https://github.com/").rstrip("/").removesuffix(".git")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}", slug):
            fail("Custom: enter a public GitHub repo URL, not a release or APK")
        ref = ref or "HEAD"
    else:
        fail("Unknown SU option")
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._/-]{0,199}", ref)
            or ".." in ref or "//" in ref or ref.endswith("/")):
        fail("Invalid branch, tag or commit")
    return slug, ref, None


def files(archive):
    payload = {}
    total = 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        rev = tar.pax_headers.get("comment", "")
        if not re.fullmatch("[0-9a-f]{40}", rev):
            fail("Archive has no Git commit")
        for row in tar:
            path = PurePosixPath(row.name)
            if path.is_absolute() or ".." in path.parts:
                fail("Unsafe archive path")
            if len(path.parts) < 3 or path.parts[1] not in ("kernel", "uapi", "docs") or row.isdir():
                continue
            key = "/".join(path.parts[1:])
            if key == "kernel/include/uapi" and row.issym() and row.linkname == "../../uapi":
                continue
            total += row.size
            if not row.isfile() or key in payload or total > LIMIT or len(payload) > 2500:
                fail("Unexpected SU archive layout")
            payload[key] = (tar.extractfile(row).read(), row.mode & 0o111)
    return rev, payload


def extract(archive, choice, selection, stage):
    slug, ref, expected = selection
    if expected and sha(archive) != expected:
        fail("Source checksum mismatch")
    rev, payload = files(archive)
    if ref in ("v3.4.2", "4c706b5938665866ebe16944a481a7b91e3396af") and slug == "KernelSU-Next/KernelSU-Next":
        fail("Next v3.4.2 stable is a Manager choice for this device. Its driver requires KPROBES. Clear the ref to use the pinned non-GKI driver.")
    if re.fullmatch("[0-9a-fA-F]{7,40}", ref) and not rev.startswith(ref.lower()):
        fail("Wrong source revision")
    families = {
        "5d2cd2c02d7de4b57f16eb08c998f790b03a7ee321a1ab5e31b46f0649ac8e4d": "BakaSU",
        "6d566f41bb329477d285da935e73709b5948947126a58ea349545e3cc1422563": "xxKSU",
        "1712198b939aa9cdec0907ddf3e18647034b5361dd31f070f6c18acd3edd7b99": "KernelSU Next",
    }
    flavor = families.get(sha(payload.get("kernel/Kconfig", (b"",))[0]))
    if not flavor or choice not in ("Custom", flavor):
        fail("Unsupported Kconfig: expected a compatible BakaSU, xxKSU or KernelSU Next legacy fork")
    if not expected:
        repo, commit, digest = PINS[flavor]
        pin = download(repo, commit)
        if sha(pin) != digest:
            fail("Reference checksum mismatch")
        _, base = files(pin)
        for name in sorted(set(base) | set(payload)):
            if name.startswith("docs/") or payload.get(name) == base.get(name):
                continue
            if not (name.startswith("kernel/compat/") and name.endswith((".h", ".c"))
                    and name in base and name in payload):
                fail("Driver changed outside supported compatibility files: " + name)
    for name, (content, mode) in payload.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o644 | mode)

    managers = {
        "BakaSU": "BakaSU v1.0.0",
        "xxKSU": "xxKSU v3.3.1-xx-20261207-42423a37",
        "KernelSU Next": "KernelSU Next v3.4.2 (legacy driver)",
    }
    return {
        "variant": flavor.replace(" ", "-"),
        "repository": slug,
        "driver_source": rev,
        "source_sha256": sha(archive),
        "preset": choice,
        "adapter": PINS[flavor][1],
        "manager": managers[flavor],
    }


def fetch_url(url, label):
    try:
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read(LIMIT + 1)
    except urllib.error.HTTPError as e:
        fail(f"Cannot fetch {label}: HTTP {e.code}")
    if len(data) > LIMIT:
        fail(f"{label} exceeds size limit")
    return data


def download(slug, ref):
    return fetch_url(f"https://codeload.github.com/{slug}/tar.gz/{ref}", f"{slug} at {ref}")


def fetch_susfs_core(stage):
    slug, commit, patch_path, expected = SUSFS
    raw = fetch_url(f"https://raw.githubusercontent.com/{slug}/{commit}/{patch_path}", "SUSFS 4.14 patch")
    if sha(raw) != expected:
        fail("SUSFS patch checksum mismatch")
    kept = []
    on = False
    for line in raw.decode("utf-8").splitlines(True):
        if line.startswith("diff --git "):
            parts = line.split()
            on = len(parts) >= 3 and parts[2][2:] in SUSFS_CORE_FILES
        if on:
            kept.append(line)
    if not kept:
        fail("No SUSFS core files found in upstream patch")
    (stage / "susfs-core.patch").write_text("".join(kept), encoding="utf-8", newline="\n")
    return {
        "repository": slug,
        "commit": commit,
        "path": patch_path,
        "version": "v2.4.0",
        "sha256": expected,
    }


def fetch_nomount(stage):
    slug, commit, release, count, expected = NOMOUNT
    archive = download(slug, commit)
    if sha(archive) != expected:
        fail("NoMount checksum mismatch")
    nm_dir = stage / "nomount"
    nm_dir.mkdir(parents=True, exist_ok=True)
    needed = {"Kconfig", "Makefile", "nomount.c", "nomount.h"}
    found = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        rev = tar.pax_headers.get("comment", "")
        if rev != commit:
            fail("NoMount archive revision mismatch")
        for row in tar:
            path = PurePosixPath(row.name)
            if path.is_absolute() or ".." in path.parts:
                fail("Unsafe NoMount archive path")
            if len(path.parts) == 4 and path.parts[1:3] == ("kernel", "src") and path.parts[3] in needed and row.isfile():
                found[path.parts[3]] = tar.extractfile(row).read()
    if set(found) != needed:
        fail(f"NoMount archive missing files: {sorted(needed - set(found))}")
    for name in ("Kconfig", "nomount.c", "nomount.h"):
        (nm_dir / name).write_bytes(found[name])
    mk_lines = found["Makefile"].decode("utf-8").splitlines(True)
    start = next((i for i, ln in enumerate(mk_lines) if ln.startswith("obj-$(CONFIG_NOMOUNT)")), None)
    if start is None:
        fail("Unexpected NoMount Makefile layout")
    makefile = (
        f"# NoMount {release}, {commit} ({count} commits).\n"
        f'ccflags-y += -DNOMOUNT_COMMIT_COUNT=\\"{count}\\"\n\n'
        + "".join(mk_lines[start:])
    )
    (nm_dir / "Makefile").write_text(makefile, encoding="utf-8", newline="\n")
    return {
        "repository": slug,
        "release": release,
        "commit": commit,
        "commits": count,
        "mode": "integrate",
        "sha256": expected,
    }


if __name__ == "__main__":
    stage = Path(sys.argv[1])
    choice = os.getenv("SU", "BakaSU")
    selected = resolve(choice, os.getenv("CUSTOM_REPO", ""), os.getenv("CUSTOM_REF", ""))
    meta = extract(download(*selected[:2]), choice, selected, stage)
    meta["susfs"] = fetch_susfs_core(stage)
    meta["nomount"] = fetch_nomount(stage)
    (stage / "a32-source.json").write_text(json.dumps(meta), encoding="utf-8")
    print("Selected", meta["repository"], meta["driver_source"], file=sys.stderr)
    print(meta["variant"])

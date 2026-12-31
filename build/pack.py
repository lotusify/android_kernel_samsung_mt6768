"""Replace only Image.gz in the pinned SM-A325F LumiROM 9.0.4 boot v2.
Usage: python3 pack.py ORIGINAL_BOOT_IMG VERIFIED_BUILD_DIR NEW_BOOT_IMG
No device access, installer, signing, or changes to verification settings.
"""
from hashlib import sha1, sha256
from pathlib import Path
from struct import pack, unpack_from
from tempfile import NamedTemporaryFile
import json
import os
import sys
import zlib

# LumiROM/LumiROM@6cbbbe42bf82af868add80bbc22549c6e1245fd1/LumiROM/Devices/SM-A325F/boot.img
BASE_SHA256 = 'a1f0c02c656e3756e30be9ac4c582848f247c6d2e264e6c68818556c6ae36ec7'
SIZE, PAGE = 32 << 20, 2048


def need(ok, message):
    if not ok:
        raise ValueError(message)


def read(path, limit):
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
         f'expected bounded regular file: {path}')
    with path.open('rb') as f:
        data = f.read(limit + 1)
    need(0 < len(data) <= limit, f'invalid size: {path}')
    return data


def kernel_from(folder):
    # Consume verify.py's exact output, not a ZIP or installer.
    files = {name: read(folder / name, limit) for name, limit in
             [('Image.gz', SIZE), ('build.json', 65536), ('kernel.config', 4 << 20)]}
    sums = ''.join(f'{sha256(data).hexdigest()}  {name}\n' for name, data in files.items())
    need(read(folder / 'SHA256SUMS', 4096) == sums.encode(), 'wrong build checksums')
    meta = json.loads(files['build.json'])
    need(isinstance(meta, dict) and meta.get('device') == 'Galaxy A32 4G SM-A325F'
         and meta.get('target') == 'LumiROM 9.0.4' and meta.get('arm64_image') is True
         and meta.get('config_matches') is True and meta.get('boot_tested') is False,
         'not the expected verified A325F test build')
    gz = files['Image.gz']
    z = zlib.decompressobj(31)
    image = z.decompress(gz, 64 << 20)
    need(z.eof and not z.unused_data and image[56:60] == b'ARMd'
         and 4_000_000 < len(image) <= unpack_from('<Q', image, 16)[0] <= (64 << 20)
         and meta.get('kernel_bytes') == len(image)
         and meta.get('image_sha256') == sha256(image).hexdigest(), 'invalid ARM64 Image.gz')
    release = meta.get('kernel')
    need(isinstance(release, str) and release.startswith('4.14.357-openela-lumi418-a32')
         and f'Linux version {release} '.encode() in image, 'wrong kernel release')
    pos = image.find(b'IKCFG_ST\x1f\x8b')
    need(pos >= 0, 'missing embedded config')
    z = zlib.decompressobj(31)
    cfg = z.decompress(image[pos + 8:], 4 << 20)
    need(z.eof and z.unused_data.startswith(b'IKCFG_ED') and cfg == files['kernel.config'],
         'embedded config mismatch')
    required = {b'CONFIG_MACH_MT6768=y', b'CONFIG_SMCDSD_PANEL_A32=y',
                b'CONFIG_MTK_GPU_VERSION="mali valhall r32p1"', b'CONFIG_ALWAYS_ENFORCE=y'}
    need(required.issubset(cfg.splitlines()), 'wrong board / GPU / policy configuration')
    return gz


def boot_id(kernel, ramdisk, dtb):
    # AOSP mkbootimg v2 legacy ID: include even the absent second and recovery DTBO.
    digest = sha1(usedforsecurity=False)
    for data in (kernel, ramdisk, b'', b'', dtb):
        digest.update(data)
        digest.update(pack('<I', len(data)))
    return digest.digest().ljust(32, b'\0')


def parse(blob):
    need(len(blob) == SIZE and blob[:8] == b'ANDROID!', 'bad boot image size or magic')
    k, _, r, _, second, _, _, page, version = unpack_from('<9I', blob, 8)
    dtbo, offset, header_size, dtb = unpack_from('<IQII', blob, 1632)
    need((page, version, header_size, second, dtbo, offset) == (PAGE, 2, 1660, 0, 0, 0)
         and not any(blob[header_size:PAGE]), 'unsupported boot layout')
    parts = []
    start = PAGE
    for length in (k, r, dtb):
        end = start + length
        need(length and end <= SIZE, 'section out of bounds')
        parts.append(blob[start:end])
        start = end + (-end % PAGE)
        need(not any(blob[end:start]), 'unexpected section padding')
    need(blob.count(b'\0', start) == SIZE - start,
         'nonzero trailer (signed/AVB/unknown data not supported)')
    need(blob[576:608] == boot_id(*parts), 'bad boot v2 ID')
    return tuple(parts)


def repack(base, kernel, ramdisk, dtb):
    header = base[:8] + pack('<I', len(kernel)) + base[12:576]
    header += boot_id(kernel, ramdisk, dtb) + base[608:PAGE]
    body = b''.join(p + bytes(-len(p) % PAGE) for p in (kernel, ramdisk, dtb))
    need(len(header) + len(body) <= SIZE, 'image exceeds original capacity')
    return (header + body).ljust(SIZE, b'\0')


def main(source, folder, output):
    base = read(source, SIZE)
    need(sha256(base).hexdigest() == BASE_SHA256, 'not the pinned original SM-A325F boot.img')
    parts = parse(base)
    need(repack(base, *parts) == base, 'original round-trip failed')
    kernel = kernel_from(folder)
    result = repack(base, kernel, *parts[1:])
    need(parse(result) == (kernel, *parts[1:]) and result[:8] == base[:8]
         and result[12:576] == base[12:576] and result[608:PAGE] == base[608:PAGE],
         'repacked image mismatch')
    # Publish only a fully verified regular file; never overwrite an existing path.
    with NamedTemporaryFile(dir=output.parent) as tmp:
        tmp.write(result)
        tmp.flush()
        need(Path(tmp.name).read_bytes() == result, 'write verification failed')
        os.link(tmp.name, output)
    print('EXPERIMENTAL SM-A325F LumiROM 9.0.4 boot image; NOT device-tested.', file=sys.stderr)
    print(f'{sha256(result).hexdigest()}  {output.name}')


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    try:
        main(*map(Path, sys.argv[1:]))
    except (OSError, ValueError, zlib.error) as exc:
        sys.exit(f'FAIL: {exc}')

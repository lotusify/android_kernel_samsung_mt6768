"""Fail closed if a build is missing, unlinked, misconfigured, or mislabelled."""
from pathlib import Path
import gzip, hashlib, json, os, shutil, struct, sys, zlib

def need(check, msg):
    if not check:
        raise SystemExit('FAIL: '+msg)

def extract(image):
    at = image.find(b'IKCFG_ST' + b'\x1f\x8b')
    need(at >= 0, 'no gzip IKCONFIG')
    z = zlib.decompressobj(31)
    cfg = z.decompress(image[at+8:], 4*1024*1024)
    need(z.eof and z.unused_data.startswith(b'IKCFG_ED'), 'invalid IKCONFIG bounds')
    return cfg

def verify(out, dest, meta):
    kind = meta["variant"]
    versions = {
        'BakaSU': '5a0e8dd6cbfe62690d8060a3c3e98d35fe686eac',
        'xxKSU': '42423a37555c68ccc1bc05195be073e578d0740b',
        'KernelSU-Next': 'aff55cb161b41be6668079b32db9b8609c7640fa',
    }
    need(kind in versions and versions[kind]==meta["adapter"], 'unknown revision')
    raw=out/'arch/arm64/boot/Image'
    gz=raw.with_suffix('.gz')
    image=raw.read_bytes()
    need(len(image)>4000000 and image[56:60]==b'ARM\x64', 'not an AArch64 Linux Image')
    need(struct.unpack_from('<Q',image,16)[0]>=len(image), 'truncated image header')
    need(gzip.decompress(gz.read_bytes())==image, 'Image.gz differs from Image')
    cfg=extract(image)
    need(cfg==(out/'.config').read_bytes(), 'embedded .config is not the build configuration')
    lines=set(cfg.decode('utf8').splitlines())
    for key in [
        'ARM64','ARM64_4K_PAGES','MACH_MT6768','SMCDSD_PANEL_A32','SECURITY_SELINUX',
        'ALWAYS_ENFORCE','SECCOMP','SECCOMP_FILTER','EROFS_FS','KALLSYMS','KALLSYMS_ALL',
        'KSU','KSU_SUSFS','KSU_SUSFS_SUS_PATH','KSU_SUSFS_SUS_MOUNT','KSU_SUSFS_SUS_KSTAT',
        'KSU_SUSFS_SPOOF_UNAME','KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS',
        'KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG','KSU_SUSFS_OPEN_REDIRECT',
        'KSU_SUSFS_SUS_MAP','KSU_SUSFS_PRIORITY_UID_FILTER','NOMOUNT',
        'DMABUF_HEAPS_MTK_MM','CPU_FREQ_DEFAULT_GOV_SCHEDUTIL','IKCONFIG',
    ]:
        need('CONFIG_'+key+'=y' in lines, key)
    need('CONFIG_MTK_GPU_VERSION="mali valhall r32p1"' in lines, 'GPU mismatch')
    for key in ['ALWAYS_PERMISSIVE','KSU_DEBUG','KSU_DISABLE_MANAGER','KSU_DISABLE_POLICY']:
        need(('CONFIG_'+key+'=y') not in lines, key)
    release=(out/'include/config/kernel.release').read_text().strip()
    need(release.startswith('4.14.357-openela-lumi418-a32'), 'wrong release: '+release)
    need(('Linux version '+release+' ').encode() in image, 'unexpected banner')
    syms={ln.split()[-1] for ln in (out/'System.map').read_text().splitlines() if ln.strip()}
    nr=sum(s.startswith('ksu_') for s in syms)
    nsus=sum(s.startswith('susfs_') for s in syms)
    nnm=sum(s.startswith('nm_') for s in syms)
    need(nr>10, 'no linked ksu symbols')
    need('ksu_handle_sys_reboot' in syms, 'missing ksu_handle_sys_reboot')
    for req in ('susfs_init','susfs_set_priority_uid_filter','susfs_is_priority_uid_filtered'):
        need(req in syms, 'missing '+req)
    need('nomount_init' in syms and nnm>0, 'missing nomount symbols')
    dest.mkdir(parents=True,exist_ok=False)
    shutil.copyfile(gz,dest/'Image.gz')
    (dest/'kernel.config').write_bytes(cfg)
    report={'device':'Galaxy A32 4G SM-A325F','target':'LumiROM 9.0.4','kernel':release,
            'base':'56b4b370de319dc2d5fee45803eb10219ac8c4dc','revision':os.getenv('GITHUB_SHA','local'),**meta,
            'kernel_bytes':len(image),'image_sha256':hashlib.sha256(image).hexdigest(),
            'ksu_symbols':nr,'susfs_symbols':nsus,'nomount_symbols':nnm,
            'config_matches':True,'arm64_image':True,'boot_tested':False,
            'notice':'Experimental. No device or Manager tests. GitHub ZIPs are not recovery installers.'}
    (dest/'build.json').write_text(json.dumps(report,indent=2)+'\n')
    hashes=[hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name for p in sorted(dest.iterdir())]
    (dest/'SHA256SUMS').write_text('\n'.join(hashes)+'\n')
    print(json.dumps(report,indent=2))
if __name__=='__main__':
    verify(Path(sys.argv[1]),Path(sys.argv[2]),json.loads(Path(sys.argv[3]).read_text()))

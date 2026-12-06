#!/usr/bin/env python3
"""Build native ZIPs, check their contents, and bind their hashes to plugin staging."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import struct
import tempfile
import zipfile

import lib_assets
import lib_licenses
import lib_wardrobe

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = ('linux', 'windows')
BOOTSTRAP = 'iskra_companion_manager'
ABI = '1.0.0'


def version(staging=ROOT / 'plugin/iskra'):
    v = json.loads((staging / 'zeron-plugin.json').read_bytes())['version']
    if not re.fullmatch(r'(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}', v, re.ASCII):
        raise ValueError('invalid plugin version')
    return v


def asset_name(os_name, v=None):
    return f'iskra-companion-{v or version()}-{os_name}-x86_64.zip'


def binary_name(os_name):
    return 'bin/zeron-pet' + ('.exe' if os_name == 'windows' else '')


def check_binary(blob, os_name):
    if os_name == 'linux':
        ok = blob[:6] == b'\x7fELF\x02\x01' and blob[18:20] == b'\x3e\x00'
    else:
        offset = int.from_bytes(blob[60:64], 'little')
        ok = (blob[:2] == b'MZ' and 64 <= offset < len(blob) - 26
              and blob[offset:offset + 6] == b'PE\0\0\x64\x86'
              and blob[offset + 24:offset + 26] == struct.pack('<H', 0x20b))
    if not ok:
        raise ValueError(f'not a native {os_name} x86_64 binary')


def data_files(os_name, scratch):
    files = {n: ROOT / n for n in ('LICENSE', 'LICENSE-ARTWORK', 'ARTWORK.md', 'TRADEMARKS.md')}
    files['README.md'] = ROOT / 'docs/INSTALLATION.md'
    for sub in ('v6', *(f'wardrobe/{look}' for look in lib_wardrobe.LOOKS)):
        root = ROOT / 'assets' / sub
        manifest = root / 'manifest.json'
        if sub == 'v6':
            rels = lib_assets.validate_frames(lib_assets.load_manifest(manifest), root)
        else:
            rels = lib_wardrobe.validate_frames(lib_wardrobe.load(root, root.name), root)
        for rel in ['manifest.json', *rels]:
            files[f'assets/{sub}/{rel}'] = root / rel
    for snapshot in ('rust-licenses',) + (('windows-extra',) if os_name == 'windows' else ()):
        root = scratch / snapshot
        lib_licenses.stage_licenses(ROOT / 'third_party' / snapshot, root, ROOT / 'Cargo.lock')
        for p in root.rglob('*'):
            if p.is_file():
                files[f'licenses/{snapshot}/{p.relative_to(root).as_posix()}'] = p
    return files


def write_entry(archive, name, data, executable=False, compress=True):
    info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    archive.writestr(info, data, compress_type=method, compresslevel=6 if compress else None)


def build(os_name, binary, output):
    output.mkdir(parents=True, exist_ok=True)
    blob = binary.read_bytes()
    check_binary(blob, os_name)
    with tempfile.TemporaryDirectory() as tmp:
        files = data_files(os_name, Path(tmp))
        with zipfile.ZipFile(output / asset_name(os_name), 'x') as z:
            write_entry(z, binary_name(os_name), blob, executable=True)
            for name, path in sorted(files.items()):
                write_entry(z, name, path.read_bytes())


def verify_zip(path, os_name):
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as z:
        files = data_files(os_name, Path(tmp))
        names = set(files) | {binary_name(os_name)}
        if len(z.infolist()) != len(names) or set(z.namelist()) != names:
            raise ValueError(f'{path}: unexpected native members')
        for info in z.infolist():
            if not stat.S_ISREG(info.external_attr >> 16) or info.file_size > 32 * 1024**2:
                raise ValueError(f'{path}: unexpected native member type or size')
            blob = z.read(info)
            if info.filename == binary_name(os_name):
                check_binary(blob, os_name)
            elif blob != files[info.filename].read_bytes():
                raise ValueError(f'{path}: differs from checkout: {info.filename}')


def unique(root, name):
    paths = list(root.rglob(name))
    if len(paths) != 1 or not paths[0].is_file() or paths[0].is_symlink():
        raise ValueError(f'expected exactly one regular {name} in {root}')
    return paths[0]


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def pin(root, staging, verify=False, check_only=False):
    v = version(staging)
    pins = []
    for platform in PLATFORMS:
        archive = unique(root, asset_name(platform, v))
        if verify:
            verify_zip(archive, platform)
        pins.append(f'    {platform} = "{sha(archive)}",\n')
    lock = f'return {{\n    version = "{v}",\n' + ''.join(pins) + '}\n'
    dest = staging / 'assets/desktop-lock.luau'
    if dest.is_symlink() or ((check_only or dest.exists()) and dest.read_bytes() != lock.encode()):
        raise ValueError('existing native lock does not match exact build')
    if not check_only:
        dest.write_bytes(lock.encode())


def wheel(output):
    # A single standard-library module; pip supplies the native console launcher.
    dist = f'{BOOTSTRAP}-{ABI}.dist-info'
    files = {
        'iskra_companion.py': (ROOT / 'companion-manager/iskra_companion.py').read_bytes(),
        f'{dist}/LICENSE': (ROOT / 'LICENSE').read_bytes(),
        f'{dist}/METADATA': (f'Metadata-Version: 2.1\nName: iskra-companion-manager\nVersion: {ABI}\n'
                             'Summary: Verified Iskra desktop package manager\nRequires-Python: >=3.11\n\n').encode(),
        f'{dist}/entry_points.txt': b'[console_scripts]\niskra-companion = iskra_companion:main\n',
        f'{dist}/WHEEL': b'Wheel-Version: 1.0\nGenerator: Iskra\nRoot-Is-Purelib: true\nTag: py3-none-any\n',
    }
    record = io.StringIO()
    writer = csv.writer(record, lineterminator='\n')
    for name, blob in sorted(files.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')
        writer.writerow([name, 'sha256=' + digest, len(blob)])
    name = dist + '/RECORD'
    writer.writerow([name, '', ''])
    files[name] = record.getvalue().encode()
    output.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output / f'{BOOTSTRAP}-{ABI}-py3-none-any.whl', 'x') as z:
        for name, blob in sorted(files.items()):
            write_entry(z, name, blob, compress=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    b = sub.add_parser('build')
    b.add_argument('platform', choices=PLATFORMS)
    b.add_argument('binary', type=Path)
    b.add_argument('output', type=Path)
    p = sub.add_parser('pin')
    p.add_argument('artifacts', type=Path)
    p.add_argument('staging', type=Path)
    p.add_argument('--verify', action='store_true')
    sub.add_parser('wheel').add_argument('output', type=Path)
    args = parser.parse_args()
    if args.action == 'build':
        build(args.platform, args.binary, args.output)
    elif args.action == 'wheel':
        wheel(args.output)
    else:
        pin(args.artifacts, args.staging, args.verify)


if __name__ == '__main__':
    main()

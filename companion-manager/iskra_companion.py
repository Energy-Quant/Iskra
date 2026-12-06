#!/usr/bin/env python3
"""Verified Iskra desktop companion package manager.

Standard-library-only bootstrap installed once through pip/pipx. It
downloads the exact pinned unsigned-release companion ZIP over HTTPS,
verifies its SHA-256 against the digest supplied by the signed plugin
(never against a downloaded checksum), extracts it with strict member
validation into an immutable versioned directory, and dispatches the
whitelisted pet controls without a shell. It never starts the pet by
itself: `sync` only installs, `exec`/`run` invoke the pet binary with
the caller's arguments and return its exit status.
"""
import hashlib
import os
from pathlib import Path
import platform as host
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

VERSION_RE = re.compile(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}', re.ASCII)
HASH_RE = re.compile(r'[a-f0-9]{64}', re.ASCII)
OUTFITS = ('Workshop', 'Classic', 'Studio')

DOWNLOAD_LIMIT = 100 * 1024 ** 2
DOWNLOAD_DEADLINE_S = 210
CHUNK = 64 * 1024
MAX_FILES = 2200
MAX_TOTAL_INFLATED = 180 * 1024 ** 2
MAX_MEMBER = 32 * 1024 ** 2
ALLOWED_REDIRECT_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}

RESERVED_NAMES = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
}


class CompanionError(Exception):
    pass


def validate_version(version):
    if not VERSION_RE.fullmatch(version):
        raise CompanionError(f'invalid version: {version!r}')
    return tuple(map(int, version.split('.')))


def validate_hash(value, label):
    if not HASH_RE.fullmatch(value):
        raise CompanionError(f'invalid {label} SHA-256: {value!r}')


def host_platform():
    machine = host.machine().lower()
    if machine == 'amd64':
        machine = 'x86_64'
    if machine != 'x86_64':
        raise CompanionError(f'unsupported architecture: {host.machine()}')
    system = host.system()
    if system == 'Linux':
        return 'linux'
    if system == 'Windows':
        return 'windows'
    raise CompanionError(f'unsupported host: {system}')


def default_root(platform):
    if platform == 'linux':
        base = os.environ.get('XDG_DATA_HOME')
        return (Path(base) if base else Path.home() / '.local' / 'share') / 'iskra' / 'companions'
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise CompanionError('LOCALAPPDATA is not set')
    return Path(base) / 'Iskra' / 'companions'


def release_url(version, platform):
    return ('https://github.com/Energy-Quant/Iskra/releases/download/'
            f'v{version}/iskra-companion-{version}-{platform}-x86_64.zip')


def binary_member(platform):
    return 'bin/zeron-pet.exe' if platform == 'windows' else 'bin/zeron-pet'


def version_of_dir(name):
    stem, sep, digest = name.rpartition('-')
    if not sep or not HASH_RE.fullmatch(digest) or not VERSION_RE.fullmatch(stem):
        return None
    return stem, digest


def is_complete_install(path):
    return (path.is_dir() and not path.is_symlink()
            and (path / '.ready').is_file() and not (path / '.ready').is_symlink())


def validate_install(path, platform):
    """A completed install: marker matching its own version/digest,
    native binary, three wardrobe manifests."""
    if not is_complete_install(path):
        return False
    parsed = version_of_dir(path.name)
    if parsed is None:
        return False
    expected = f'{parsed[0]}\n{parsed[1]}\n'.encode('ascii')
    try:
        with (path / '.ready').open('rb') as f:
            if f.read(len(expected) + 1) != expected:
                return False
    except OSError:
        return False
    for member in (binary_member(platform),
                   *(f'assets/wardrobe/{look}/manifest.json' for look in OUTFITS)):
        target = path / member
        if not target.is_file() or target.is_symlink():
            return False
    return True


def find_install(root, version, digest, platform):
    target = root / f'{version}-{digest}'
    if target.exists() or target.is_symlink():
        if validate_install(target, platform):
            return target
        raise CompanionError(f'refusing incomplete or unsafe existing install: {target}')
    return None


def highest_install(root, platform):
    best = None
    if not root.is_dir():
        return None
    for entry in root.iterdir():
        parsed = version_of_dir(entry.name)
        if parsed is None or not validate_install(entry, platform):
            continue
        key = tuple(map(int, parsed[0].split('.')))
        if best is None or key > best[0]:
            best = (key, entry)
    return best[1] if best else None


def check_conflicting_version(root, version, digest):
    if not root.is_dir():
        return
    for entry in root.iterdir():
        parsed = version_of_dir(entry.name)
        if parsed is not None and parsed[0] == version and parsed[1] != digest:
            raise CompanionError(
                f'conflicting digest for version {version} already installed: {entry.name}')


class _StrictRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme != 'https' or parts.hostname not in ALLOWED_REDIRECT_HOSTS:
            raise CompanionError(f'redirect refused: {newurl}')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def production_fetch(url, dest):
    """Stream `url` into `dest` (opened 'xb' by the caller) with a hard
    size limit and total deadline; HTTPS-only redirects to the fixed
    release hosts."""
    opener = urllib.request.build_opener(_StrictRedirects())
    deadline = time.monotonic() + DOWNLOAD_DEADLINE_S
    total = 0
    with opener.open(url, timeout=30) as response, open(dest, 'xb') as out:
        while True:
            if time.monotonic() > deadline:
                raise CompanionError('download deadline exceeded')
            chunk = response.read(CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > DOWNLOAD_LIMIT:
                raise CompanionError('download exceeds 100 MiB limit')
            out.write(chunk)
    return total


def _valid_component(part):
    if not part or part in ('.', '..'):
        return False
    if not part.isascii():
        return False
    if ':' in part or '\\' in part or part.endswith((' ', '.')):
        return False
    stem = part.split('.', 1)[0].upper()
    return stem not in RESERVED_NAMES


def member_allowed(name, platform):
    if name == binary_member(platform):
        return True
    if name.startswith('bin/'):
        return False
    if name.startswith('assets/') and name.endswith(('.png', '.json')):
        return True
    if name.startswith('licenses/') and not name.endswith('/'):
        return True
    return name in ('README.md', 'LICENSE', 'LICENSE-ARTWORK', 'ARTWORK.md', 'TRADEMARKS.md')


def validate_member_name(name):
    if name.endswith('/') or not name:
        return None
    if '/' not in name and name not in ('README.md', 'LICENSE', 'LICENSE-ARTWORK', 'ARTWORK.md', 'TRADEMARKS.md'):
        raise CompanionError(f'unsafe member path: {name!r}')
    parts = name.split('/')
    if any(not _valid_component(part) for part in parts):
        raise CompanionError(f'unsafe member path: {name!r}')
    return parts


def extract_zip(archive, stage, platform):
    """Strict allowlist extraction: no extractall, regular files only,
    canonical ASCII path components, no duplicates or casefold
    collisions, capped counts and sizes."""
    seen = set()
    casefold_seen = set()
    total = 0
    count = 0
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.filename.endswith('/'):
                validate_member_name(info.filename.rstrip('/'))
                continue
            parts = validate_member_name(info.filename)
            if parts is None:
                raise CompanionError(f'unsafe member path: {info.filename!r}')
            if not member_allowed(info.filename, platform):
                raise CompanionError(f'member not allowed: {info.filename!r}')
            mode = info.external_attr >> 16
            if mode and not stat.S_ISREG(mode):
                raise CompanionError(f'not a regular file: {info.filename!r}')
            if info.filename in seen or info.filename.casefold() in casefold_seen:
                raise CompanionError(f'duplicate member: {info.filename!r}')
            seen.add(info.filename)
            casefold_seen.add(info.filename.casefold())
            count += 1
            if count >= MAX_FILES:
                raise CompanionError('archive exceeds file count limit')
            if info.file_size > MAX_MEMBER:
                raise CompanionError(f'member exceeds 32 MiB: {info.filename!r}')
            total += info.file_size
            if total >= MAX_TOTAL_INFLATED:
                raise CompanionError('archive exceeds total size limit')
            dest = stage.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(dest, 'xb') as out:
                remaining = MAX_MEMBER + 1
                while remaining > 0:
                    chunk = src.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    out.write(chunk)
    return count


def check_native_binary(blob, platform):
    if platform == 'linux':
        ok = blob[:6] == b'\x7fELF\x02\x01' and blob[18:20] == b'\x3e\x00'
    else:
        if len(blob) < 64 or blob[:2] != b'MZ':
            ok = False
        else:
            offset = int.from_bytes(blob[60:64], 'little')
            ok = (64 <= offset < len(blob) - 26
                  and blob[offset:offset + 6] == b'PE\0\0\x64\x86'
                  and blob[offset + 24:offset + 26] == (0x20b).to_bytes(2, 'little'))
    if not ok:
        raise CompanionError(f'not a native {platform} x86_64 binary')


def verify_tree(stage, platform):
    binary = stage / binary_member(platform)
    if not binary.is_file():
        raise CompanionError('archive lacks the companion binary')
    for look in OUTFITS:
        if not (stage / 'assets' / 'wardrobe' / look / 'manifest.json').is_file():
            raise CompanionError(f'archive lacks the {look} wardrobe manifest')
    check_native_binary(binary.read_bytes(), platform)
    if platform != 'windows':
        binary.chmod(0o755)


def sync(root, version, digest, platform, fetch):
    """Ensure the exact pinned package is installed; return its path.
    `fetch(url, dest_path)` is injectable; production streams the fixed
    release URL. An offline exact hit never touches the network, and a
    failed fetch or verification keeps any previous install untouched."""
    validate_version(version)
    validate_hash(digest, 'package')
    root = Path(root)
    existing = find_install(root, version, digest, platform)
    if existing is not None:
        return existing
    check_conflicting_version(root, version, digest)
    root.mkdir(parents=True, exist_ok=True)
    url = release_url(version, platform)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        tmp = Path(tmp)
        archive = tmp / 'download.zip'
        try:
            fetch(url, archive)
            with archive.open('rb') as f:
                digest_actual = hashlib.file_digest(f, 'sha256').hexdigest()
            if digest_actual != digest:
                raise CompanionError('downloaded archive does not match the pinned SHA-256')
            stage = tmp / 'stage'
            stage.mkdir()
            extract_zip(archive, stage, platform)
            verify_tree(stage, platform)
            (stage / '.ready').write_text(f'{version}\n{digest}\n', encoding='ascii')
        except CompanionError:
            raise
        except Exception as e:
            raise CompanionError(f'install failed: {e}') from e
        target = root / f'{version}-{digest}'
        try:
            os.rename(stage, target)
        except OSError as e:
            winner = find_install(root, version, digest, platform)
            if winner is not None:
                return winner
            raise CompanionError(f'activation failed and no valid concurrent install: {e}') from e
        return target


def parse_pet_args(args):
    """Whitelist of forwardable pet controls."""
    if not args:
        raise CompanionError('no pet arguments given')
    singles = {'--quit', '--status', '--pause', '--resume', '--live'}
    if len(args) == 1 and args[0] in singles:
        return list(args)
    if args == ['--click-through', 'off']:
        return list(args)
    if len(args) == 2 and args[0] == '--set-outfit' and args[1] in OUTFITS:
        return list(args)
    if args[0] == '--launch':
        rest = args[1:]
        if not rest:
            return list(args)
        if len(rest) == 2 and rest[0] == '--outfit' and rest[1] in OUTFITS:
            return list(args)
    raise CompanionError(f'pet arguments not allowed: {args!r}')


def dispatch(binary, args):
    proc = subprocess.run([str(binary), *args])
    return proc.returncode


def cmd_sync(root, version, linux_sha, windows_sha, platform, fetch):
    digest = linux_sha if platform == 'linux' else windows_sha
    sync(root, version, digest, platform, fetch)
    return 0


def cmd_exec(root, version, linux_sha, windows_sha, platform, fetch, args):
    validate_version(version)
    digest = linux_sha if platform == 'linux' else windows_sha
    parse_pet_args(args)
    if args[0] == '--launch':
        target = sync(root, version, digest, platform, fetch)
    else:
        # Stopping or probing a running pet must never hit the network:
        # use the exact install when present, else the best local one.
        target = find_install(root, version, digest, platform) or highest_install(root, platform)
        if target is None:
            raise CompanionError('no local companion install for control dispatch')
    return dispatch(target / binary_member(platform), args)


def cmd_run(root, platform, args):
    parse_pet_args(args)
    target = highest_install(root, platform)
    if target is None:
        raise CompanionError('no completed local companion install')
    return dispatch(target / binary_member(platform), args)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        platform = host_platform()
        root = default_root(platform)
        if argv[:1] == ['sync'] and len(argv) == 4:
            _, version, linux_sha, windows_sha = argv
            validate_hash(linux_sha, 'linux')
            validate_hash(windows_sha, 'windows')
            return cmd_sync(root, version, linux_sha, windows_sha, platform, production_fetch)
        if argv[:1] == ['exec'] and len(argv) >= 6 and argv[4] == '--':
            _, version, linux_sha, windows_sha = argv[:4]
            validate_hash(linux_sha, 'linux')
            validate_hash(windows_sha, 'windows')
            return cmd_exec(root, version, linux_sha, windows_sha, platform, production_fetch, argv[5:])
        if argv[:1] == ['run'] and len(argv) >= 2:
            return cmd_run(root, platform, argv[1:])
        print(__doc__, file=sys.stderr)
        return 2
    except CompanionError as e:
        print(f'iskra-companion: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

# encoding: utf-8
"""The input archive: ``<storage_path>/evidence_archive/<package_id>/<load_id>/``.

CKAN's filestore overwrites a re-uploaded file in place, so without a copy
neither a rebuild nor the lineage (``lineage.resource_version.sha256``)
would be reproducible (architecture.md 5.3, step 2). Each load copies its
inputs here first and records their sha256; rebuilds hard-link the archived
files of the load they replay instead of copying them again.

Retention (``ckan rewi-warehouse prune-archive``, nightly): the current and
the immediately previous load of each package, which caps the archive at
about twice the active data.
"""
import hashlib
import os
import shutil
import tempfile
import urllib.request
from typing import Dict, Iterable, List, Optional, Set

CHUNK = 1 << 20


class ArchiveError(RuntimeError):
    """An input could not be archived."""


def load_dir(root: str, package_id: str, load_id: int) -> str:
    return os.path.join(root, str(package_id), str(int(load_id)))


def extension_for(path: str, fmt: Optional[str]) -> str:
    if fmt:
        return fmt.lower().lstrip('.')
    ext = os.path.splitext(path.split('?', 1)[0])[1].lstrip('.').lower()
    return ext or 'bin'


def _copy_stream(source, target_path: str, max_bytes: Optional[int]) -> str:
    digest = hashlib.sha256()
    total = 0
    with open(target_path, 'wb') as out:
        for chunk in iter(lambda: source.read(CHUNK), b''):
            total += len(chunk)
            if max_bytes and total > max_bytes:
                raise ArchiveError('input is larger than {} bytes'.format(
                    max_bytes))
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b''):
            digest.update(chunk)
    return digest.hexdigest()


def archive_input(source: str, target_dir: str, resource_id: str,
                  fmt: Optional[str] = None, link: bool = False,
                  max_bytes: Optional[int] = None, timeout: int = 120
                  ) -> Dict[str, object]:
    """Copy (or hard-link) one input into ``target_dir``.

    ``source`` is a local path or an http(s) URL (linked resources).
    Returns ``{'path', 'sha256', 'size'}``. The file appears atomically:
    it is written under a temporary name and renamed.
    """
    os.makedirs(target_dir, exist_ok=True)
    target = os.path.join(target_dir, '{}.{}'.format(
        resource_id, extension_for(source, fmt)))
    if link and os.path.isfile(source):
        if os.path.exists(target):
            os.unlink(target)
        try:
            os.link(source, target)
        except OSError:
            shutil.copyfile(source, target)
        return {'path': target, 'sha256': sha256_of(target),
                'size': os.path.getsize(target)}
    handle, tmp = tempfile.mkstemp(prefix='.part-', dir=target_dir)
    os.close(handle)
    try:
        if source.startswith(('http://', 'https://')):
            request = urllib.request.Request(
                source, headers={'User-Agent': 'rewi-data-portal'})
            with urllib.request.urlopen(request, timeout=timeout) as stream:
                digest = _copy_stream(stream, tmp, max_bytes)
        else:
            if not os.path.isfile(source):
                raise ArchiveError('input file {} does not exist'.format(
                    source))
            with open(source, 'rb') as stream:
                digest = _copy_stream(stream, tmp, max_bytes)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {'path': target, 'sha256': digest,
            'size': os.path.getsize(target)}


def remove_load(root: str, package_id: str, load_id: int) -> bool:
    path = load_dir(root, package_id, load_id)
    if os.path.isdir(path):
        shutil.rmtree(path)
        return True
    return False


def archived_loads(root: str) -> Dict[str, Set[int]]:
    """package_id -> load ids present on disk."""
    result: Dict[str, Set[int]] = {}
    if not os.path.isdir(root):
        return result
    for package_id in os.listdir(root):
        package_dir = os.path.join(root, package_id)
        if not os.path.isdir(package_dir):
            continue
        for name in os.listdir(package_dir):
            if name.isdigit() and os.path.isdir(os.path.join(package_dir,
                                                             name)):
                result.setdefault(package_id, set()).add(int(name))
    return result


def prune(root: str, keep: Dict[str, Iterable[int]],
          dry_run: bool = False) -> List[str]:
    """Delete every archived load not in ``keep[package_id]``; return the
    removed directories. Packages absent from ``keep`` lose everything
    (they have no load the Warehouse still knows about)."""
    removed = []
    for package_id, load_ids in sorted(archived_loads(root).items()):
        wanted = set(keep.get(package_id) or ())
        for load_id in sorted(load_ids):
            if load_id in wanted:
                continue
            path = load_dir(root, package_id, load_id)
            removed.append(path)
            if not dry_run:
                shutil.rmtree(path, ignore_errors=True)
        package_dir = os.path.join(root, package_id)
        if not dry_run and os.path.isdir(package_dir) \
                and not os.listdir(package_dir):
            os.rmdir(package_dir)
    return removed

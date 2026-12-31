import hashlib
import io
import json
import tarfile

from control import cap_files


def setup_workspace(tmp_path, monkeypatch):
    root = tmp_path / 'workspace'
    root.mkdir(mode=0o700)
    monkeypatch.setenv('JARVIS_WORKSPACE', str(root))
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'data'))
    return root


def call(capability, target, **params):
    result = cap_files.execute(None, capability, target, params)
    assert result.ok, result.output
    return json.loads(result.output)


def test_copy_compress_extract_readback(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    (root / 'source.txt').write_text('workspace data')

    call('file.copy', 'source.txt', to='copy.txt')
    assert (root / 'copy.txt').read_text() == 'workspace data'
    call('file.compress', 'source.txt', to='bundle.tar.gz')
    call('file.extract', 'bundle.tar.gz', to='unpacked')
    assert (root / 'unpacked' / 'source.txt').read_text() == 'workspace data'


def test_no_clobber_race_preserves_existing_destination(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    (root / 'source.txt').write_text('source')
    original = cap_files._rename_noreplace

    def race(source, destination):
        destination.write_text('racer')
        return original(source, destination)

    monkeypatch.setattr(cap_files, '_rename_noreplace', race)
    result = cap_files.execute(None, 'file.copy', 'source.txt', {'to': 'copy.txt'})
    assert not result.ok
    assert (root / 'copy.txt').read_text() == 'racer'
    assert (root / 'source.txt').read_text() == 'source'


def test_extract_rejects_traversal_without_writing_outside_workspace(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    archive_path = root / 'bad.tar'
    with tarfile.open(archive_path, 'w') as archive:
        info = tarfile.TarInfo('../escaped.txt')
        payload = b'no'
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))

    result = cap_files.execute(None, 'file.extract', 'bad.tar', {'to': 'out'})
    assert not result.ok
    assert not (tmp_path / 'escaped.txt').exists()
    assert not (root / 'out').exists()


def test_cut_move_and_snapshot_undo_use_exact_digests(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    source = root / 'draft.txt'
    source.write_text('before')
    before = hashlib.sha256(b'before').hexdigest()
    call('file.cut', 'draft.txt')
    source.write_text('changed')
    result = cap_files.execute(None, 'file.move', 'draft.txt', {'to': 'moved.txt'})
    assert not result.ok
    assert source.exists() and not (root / 'moved.txt').exists()

    source.write_text('before')
    call('file.snapshot', 'draft.txt')
    source.write_text('after')
    current = hashlib.sha256(b'after').hexdigest()
    assert not cap_files.execute(None, 'file.undo', 'draft.txt', {'sha256':current, 'previous':'0'*64}).ok
    assert source.read_text() == 'after'
    result = call('file.undo', 'draft.txt', sha256=current, previous=before)
    assert result['sha256'] == before
    assert source.read_text() == 'before'


def test_trash_empty_only_removes_workspace_entries(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    from control import safe_trash

    local = root / 'local.txt'
    external = tmp_path / 'external.txt'
    local.write_text('local')
    external.write_text('outside')
    safe_trash.safe_trash(local)
    safe_trash.safe_trash(external)

    result = call('file.trash_empty', 'local')
    assert result['removed'] == 1
    entries = safe_trash.trash_list()
    assert len(entries) == 1
    assert entries[0]['original_path'] == str(external)
    assert (safe_trash.trash_root() / 'items' / f"{entries[0]['id']}__external.txt").read_text() == 'outside'


def test_restore_uses_atomic_no_clobber_and_digest(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    from control import safe_trash

    source = root / 'restore.txt'
    source.write_text('payload')
    digest = hashlib.sha256(b'payload').hexdigest()
    safe_trash.safe_trash(source, expected_sha256=digest)
    original = cap_files._rename_noreplace

    def race(payload, destination):
        destination.write_text('racer')
        return original(payload, destination)

    monkeypatch.setattr(cap_files, '_rename_noreplace', race)
    result = cap_files.execute(None, 'file.restore', 'restore.txt', {})
    assert not result.ok
    assert source.read_text() == 'racer'
    entry = safe_trash.trash_list()[0]
    payload = safe_trash.trash_root() / 'items' / f"{entry['id']}__{entry['name']}"
    assert payload.read_text() == 'payload'


def test_directory_copy_rejects_nested_symlinks(tmp_path, monkeypatch):
    root = setup_workspace(tmp_path, monkeypatch)
    outside = tmp_path / 'outside.txt'
    outside.write_text('private')
    folder = root / 'folder'
    folder.mkdir()
    (folder / 'link').symlink_to(outside)

    result = cap_files.execute(None, 'file.copy', 'folder', {'to': 'copy'})
    assert not result.ok
    assert not (root / 'copy').exists()

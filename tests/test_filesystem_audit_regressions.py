import errno
import os
import socket
import zipfile
from pathlib import Path

import pytest

import filesystem.filesystem as files


@pytest.mark.parametrize('operation', ['delete', 'trash'])
def test_critical_path_aliases_are_rejected(tmp_path, monkeypatch, operation):
    protected = tmp_path / 'protected'
    protected.mkdir()
    (protected / 'child').mkdir()
    (protected / 'keep.txt').write_text('keep')
    monkeypatch.setattr(files, 'CRITICAL_PATHS', files.CRITICAL_PATHS | {protected})
    alias = tmp_path / 'parent-alias'
    alias.symlink_to(tmp_path, target_is_directory=True)
    escaped = str(alias / 'protected' / 'child' / '..')

    with pytest.raises(files.FileOperationError):
        getattr(files, f'{operation}_path')(escaped)
    assert (protected / 'keep.txt').read_text() == 'keep'


@pytest.mark.parametrize('operation', ['copy', 'move'])
def test_critical_destination_alias_is_rejected(tmp_path, monkeypatch, operation):
    protected = tmp_path / 'protected'
    protected.mkdir()
    (protected / 'child').mkdir()
    source = tmp_path / 'source.txt'
    source.write_text('keep')
    monkeypatch.setattr(files, 'CRITICAL_PATHS', files.CRITICAL_PATHS | {protected})
    destination = str(protected / 'child' / '..')

    with pytest.raises(files.FileOperationError, match='cannot overwrite'):
        getattr(files, f'{operation}_path')(str(source), destination, overwrite=True)
    assert source.read_text() == 'keep'


@pytest.mark.parametrize('operation', ['copy', 'move'])
def test_ancestor_destination_cannot_remove_source(tmp_path, operation):
    parent = tmp_path / 'parent'
    parent.mkdir()
    source = parent / 'source.txt'
    source.write_text('keep')

    with pytest.raises(files.FileOperationError, match='inside itself'):
        getattr(files, f'{operation}_path')(str(source), str(parent), overwrite=True)
    assert source.read_text() == 'keep'


@pytest.mark.parametrize('operation', ['copy', 'move'])
def test_ancestor_alias_destination_cannot_remove_source(tmp_path, operation):
    real = tmp_path / 'real'
    parent = real / 'parent'
    parent.mkdir(parents=True)
    source = parent / 'child.txt'
    source.write_text('keep')
    alias = tmp_path / 'alias'
    alias.symlink_to(real, target_is_directory=True)

    with pytest.raises(files.FileOperationError, match='inside itself'):
        getattr(files, f'{operation}_path')(str(source), str(alias / 'parent'), overwrite=True)
    assert source.read_text() == 'keep'


def test_move_rejects_protected_source_alias(tmp_path, monkeypatch):
    protected = tmp_path / 'protected'
    (protected / 'child').mkdir(parents=True)
    alias = tmp_path / 'alias'
    alias.symlink_to(tmp_path, target_is_directory=True)
    monkeypatch.setattr(files, 'CRITICAL_PATHS', files.CRITICAL_PATHS | {protected})

    with pytest.raises(files.FileOperationError, match='cannot move system root or home'):
        files.move_path(str(alias / 'protected' / 'child' / '..'), str(tmp_path / 'destination'))
    assert protected.is_dir()


def test_delete_symlink_keeps_its_target(tmp_path):
    target = tmp_path / 'target.txt'
    target.write_text('keep')
    link = tmp_path / 'link.txt'
    link.symlink_to(target)

    assert files.delete_path(str(link))['status'] == 'deleted'
    assert not link.is_symlink()
    assert target.read_text() == 'keep'


@pytest.mark.parametrize('existing', [True, False])
def test_copy_overwrite_failure_keeps_destination(tmp_path, monkeypatch, existing):
    source = tmp_path / 'source.txt'
    destination = tmp_path / 'destination.txt'
    source.write_text('new')
    if existing:
        destination.write_text('old')

    def fail_copy(src, dst):
        Path(dst).write_text('partial')
        raise OSError('simulated copy failure')

    monkeypatch.setattr(files, '_copy_entry', fail_copy)
    with pytest.raises(files.FileOperationError, match='cannot copy path'):
        files.copy_path(str(source), str(destination), overwrite=True)
    if existing:
        assert destination.read_text() == 'old'
    else:
        assert not destination.exists()
    assert not list(tmp_path.glob('*.stage'))


def test_move_overwrite_failure_restores_destination_and_source(tmp_path, monkeypatch):
    source = tmp_path / 'source.txt'
    destination = tmp_path / 'destination.txt'
    source.write_text('new')
    destination.write_text('old')

    def fail_replace(stage, target):
        raise OSError('simulated install failure')

    monkeypatch.setattr(files, '_replace_path', fail_replace)
    with pytest.raises(files.FileOperationError, match='cannot move path'):
        files.move_path(str(source), str(destination), overwrite=True)
    assert source.read_text() == 'new'
    assert destination.read_text() == 'old'


def test_failed_install_restores_destination(tmp_path, monkeypatch):
    staged = tmp_path / '.destination.stage'
    destination = tmp_path / 'destination'
    staged.write_text('new')
    destination.write_text('old')
    original_rename = files._rename_noreplace

    def fail_staged_rename(path, target):
        if path == staged:
            raise OSError('simulated install failure')
        return original_rename(path, target)

    monkeypatch.setattr(files, '_rename_noreplace', fail_staged_rename)
    with pytest.raises(OSError, match='simulated install failure'):
        files._replace_path(staged, destination)
    assert destination.read_text() == 'old'
    assert staged.read_text() == 'new'


def test_failed_install_does_not_delete_concurrent_destination(tmp_path, monkeypatch):
    staged = tmp_path / '.destination.stage'
    destination = tmp_path / 'destination'
    staged.write_text('new')
    destination.write_text('old')
    original_rename = files._rename_noreplace

    def race_staged_rename(path, target):
        if path == staged:
            destination.write_text('concurrent')
            raise OSError('simulated install failure')
        return original_rename(path, target)

    monkeypatch.setattr(files, '_rename_noreplace', race_staged_rename)
    with pytest.raises(OSError, match='previous destination remains at'):
        files._replace_path(staged, destination)
    backups = list(tmp_path.glob('.*.bak'))
    assert destination.read_text() == 'concurrent'
    assert len(backups) == 1 and backups[0].read_text() == 'old'


def test_copy_reports_backup_when_cleanup_fails(tmp_path, monkeypatch):
    source = tmp_path / 'source.txt'
    destination = tmp_path / 'destination.txt'
    source.write_text('new')
    destination.write_text('old')
    original_remove = files._remove_at

    def fail_backup_cleanup(parent_fd, name):
        if name.endswith('.bak'):
            raise OSError('simulated cleanup failure')
        original_remove(parent_fd, name)

    monkeypatch.setattr(files, '_remove_at', fail_backup_cleanup)
    result = files.copy_path(str(source), str(destination), overwrite=True)
    assert result['status'] == 'copied'
    backup = Path(result['replacement_backup']['backup_path'])
    assert result['replacement_backup']['cleanup_error'] == 'simulated cleanup failure'
    assert destination.read_text() == 'new'
    assert backup.read_text() == 'old'



@pytest.mark.parametrize('operation', ['copy_path', 'move_path'])
@pytest.mark.parametrize('winner', ['file', 'directory', 'dangling_symlink'])
def test_no_overwrite_race_preserves_competing_destination(tmp_path, monkeypatch, operation, winner):
    source = tmp_path / 'source'
    source.write_text('source data')
    destination = tmp_path / 'destination'
    original_rename = files._rename_noreplace

    def race_create(staged_source, staged_destination):
        if staged_destination == destination:
            if winner == 'file':
                destination.write_text('winner')
            elif winner == 'directory':
                (destination / 'child').parent.mkdir(parents=True)
                (destination / 'child').write_text('winner')
            else:
                destination.symlink_to(tmp_path / 'missing-target')
        return original_rename(staged_source, staged_destination)

    monkeypatch.setattr(files, '_rename_noreplace', race_create)
    with pytest.raises(files.FileOperationError, match='cannot (copy|move) path'):
        getattr(files, operation)(str(source), str(destination))

    if winner == 'file':
        assert destination.read_text() == 'winner'
    elif winner == 'directory':
        assert (destination / 'child').read_text() == 'winner'
    else:
        assert destination.is_symlink()
        assert not destination.exists()
    assert source.read_text() == 'source data'
    assert not list(tmp_path.glob('.destination.*.stage'))


@pytest.mark.parametrize('kind', ['file', 'directory', 'dangling_symlink'])
def test_cross_filesystem_move_stages_before_removing_source(tmp_path, monkeypatch, kind):
    source = tmp_path / 'source'
    if kind == 'directory':
        source.mkdir()
        (source / 'child').write_text('source data')
    elif kind == 'dangling_symlink':
        source.symlink_to(tmp_path / 'missing-target')
    else:
        source.write_text('source data')
    destination = tmp_path / 'destination'
    original_rename = files._rename_noreplace
    calls = []

    def cross_device_once(staged_source, staged_destination):
        calls.append((staged_source, staged_destination))
        if staged_source == source:
            raise OSError(errno.EXDEV, 'cross-device link')
        return original_rename(staged_source, staged_destination)

    monkeypatch.setattr(files, '_rename_noreplace', cross_device_once)
    result = files.move_path(str(source), str(destination))
    assert result['status'] in {'moved', 'unverified'}
    assert result['destination'] == str(destination)
    assert not source.exists() and not source.is_symlink()
    if kind == 'directory':
        assert (destination / 'child').read_text() == 'source data'
    elif kind == 'dangling_symlink':
        assert destination.is_symlink()
    else:
        assert destination.read_text() == 'source data'
    assert len(calls) == 2
    assert not list(tmp_path.glob('.destination.*.stage'))

def test_non_regular_files_are_classified_and_rejected_without_hanging(tmp_path):
    fifo = tmp_path / 'pipe.fifo'
    os.mkfifo(fifo)
    fifo_link = tmp_path / 'pipe-link'
    fifo_link.symlink_to(fifo)
    regular = tmp_path / 'note.txt'
    regular.write_text('needle in regular file\n', encoding='utf-8')

    sock_path = tmp_path / 'test.sock'
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        srv.bind(str(sock_path))

        assert files.details(fifo)['type'] == 'fifo'
        assert files.details(sock_path)['type'] == 'socket'
        assert files.inspect_path(str(fifo))['type'] == 'fifo'
        assert files._content_snapshot(fifo) is None

        with pytest.raises(files.FileOperationError, match='non-regular file'):
            files.read_text(str(fifo))
        with pytest.raises(files.FileOperationError, match='non-regular file'):
            files.read_text(str(fifo_link))
        with pytest.raises(files.FileOperationError, match='non-regular file'):
            files.read_text(str(sock_path))

        with pytest.raises(files.FileOperationError, match='not searchable'):
            files.search_file_content(str(fifo), 'needle')

        search_res = files.search_file_content(str(tmp_path), 'needle')
        assert len(search_res['matches']) == 1
        assert search_res['matches'][0]['path'] == str(regular)
    finally:
        srv.close()


@pytest.mark.parametrize('critical', ['/home', '/var', '/opt'])
def test_system_parent_directories_are_critical(critical):
    assert Path(critical) in files.CRITICAL_PATHS
    with pytest.raises(files.FileOperationError, match='cannot delete system root or home'):
        files.delete_path(critical, recursive=True)
    with pytest.raises(files.FileOperationError, match='cannot trash this path'):
        files.trash_path(critical)
    with pytest.raises(files.FileOperationError, match='cannot move system root or home'):
        files.move_path(critical, '/tmp/should-never-happen')


def test_office_zip_member_size_guard_blocks_oversized_member(tmp_path):
    bomb_docx = tmp_path / 'bomb.docx'
    oversized_bytes = b'0' * (files.OFFICE_MAX_MEMBER_BYTES + 1024)
    with zipfile.ZipFile(bomb_docx, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('word/document.xml', oversized_bytes)

    res = files.read_text(str(bomb_docx))
    assert res['type'] == 'document'
    assert 'Error parsing DOCX' in res['content']
    assert 'exceeds' in res['content']


def test_xlsx_extracts_numeric_and_inline_string_cells_without_shared_strings(tmp_path):
    xlsx_path = tmp_path / 'inline_and_nums.xlsx'
    sheet_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
      <sheetData>
        <row r="1">
          <c r="A1" t="inlineStr"><is><t>Revenue</t></is></c>
          <c r="B1"><v>42500</v></c>
          <c r="C1" t="b"><v>1</v></c>
        </row>
      </sheetData>
    </worksheet>"""
    with zipfile.ZipFile(xlsx_path, 'w') as zf:
        zf.writestr('xl/worksheets/sheet1.xml', sheet_xml)

    res = files.read_text(str(xlsx_path))
    assert res['type'] == 'document'
    assert 'Revenue' in res['content']
    assert '42500' in res['content']
    assert 'TRUE' in res['content']

    # Also verify when xl/sharedStrings.xml exists but is empty.
    xlsx_empty_ss = tmp_path / 'empty_ss.xlsx'
    empty_ss = '<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>'
    with zipfile.ZipFile(xlsx_empty_ss, 'w') as zf:
        zf.writestr('xl/sharedStrings.xml', empty_ss)
        zf.writestr('xl/worksheets/sheet1.xml', sheet_xml)

    res2 = files.read_text(str(xlsx_empty_ss))
    assert 'Revenue' in res2['content']
    assert '42500' in res2['content']


def test_path_for_rejects_another_users_home(monkeypatch):
    nested_home = Path('/home/testuser/nested_home')
    monkeypatch.setenv('HOME', str(nested_home))
    assert files.path_for(str(nested_home / 'docs' / 'note.txt')) == nested_home / 'docs' / 'note.txt'
    for requested in (
        '/home/otheruser/docs/note.txt',
        str(nested_home / '..' / 'otheruser' / 'docs' / 'note.txt'),
    ):
        with pytest.raises(files.FileOperationError, match='other users'):
            files.path_for(requested)


def test_critical_paths_include_system_and_sensitive_home_descendants(tmp_path, monkeypatch):
    system_root = tmp_path / 'etc'
    monkeypatch.setattr(files, 'CRITICAL_PATHS', {system_root})
    assert files._is_critical(system_root / 'services' / 'config')

    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    assert files._is_critical(home / '.ssh' / 'authorized_keys')
    assert files._is_critical(home / '.config' / 'jarvis' / 'config.toml')


def test_latin1_fallback_respects_read_limit(tmp_path):
    text = tmp_path / 'latin1.txt'
    text.write_bytes(b'\xff' + b'a' * 100_000)
    result = files.read_text(str(text), offset=10, max_chars=20)
    assert result['content'] == 'a' * 20
    assert result['truncated'] is True


def test_large_pdf_is_not_loaded_for_extraction(tmp_path):
    document = tmp_path / 'large.pdf'
    with document.open('wb') as stream:
        stream.truncate(files.OFFICE_MAX_MEMBER_BYTES + 1)
    result = files.read_text(str(document))
    assert result['type'] == 'pdf'
    assert 'exceeds extraction size limit' in result['content']


def test_replace_text_rejects_oversized_file_before_replacement(tmp_path):
    document = tmp_path / 'large.txt'
    with document.open('wb') as stream:
        stream.truncate(5 * 1024 * 1024 + 1)
    with pytest.raises(files.FileOperationError, match='too large'):
        files.replace_text(str(document), 'old', 'new')


def test_file_mutations_block_protected_paths_and_append_symlinks(tmp_path, monkeypatch):
    with pytest.raises(files.FileOperationError, match='protected path'):
        files.write_text('/etc/jarvis-synthetic-config', 'unsafe')
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    with pytest.raises(files.FileOperationError, match='protected path'):
        files.write_text(str(home / '.ssh' / 'authorized_keys'), 'unsafe')

    target = tmp_path / 'target.txt'
    target.write_text('keep')
    link = tmp_path / 'link.txt'
    link.symlink_to(target)
    with pytest.raises(files.FileOperationError):
        files.append_text(str(link), 'unsafe')
    assert target.read_text() == 'keep'
@pytest.mark.parametrize('operation', ['write', 'append', 'delete'])
def test_mutation_stays_bound_to_open_parent_after_symlink_swap(tmp_path, monkeypatch, operation):
    parent = tmp_path / 'parent'
    parent.mkdir()
    item = parent / 'item'
    item.write_text('original')
    outside = tmp_path / 'outside'
    outside.mkdir()
    outside_item = outside / 'item'
    outside_item.write_text('outside')
    moved_parent = tmp_path / 'moved-parent'
    original_open_parent = files._open_parent
    swapped = False

    def swap_after_open(path):
        nonlocal swapped
        fd, name = original_open_parent(path)
        if path.parent == parent and not swapped:
            swapped = True
            parent.rename(moved_parent)
            parent.symlink_to(outside, target_is_directory=True)
        return fd, name

    monkeypatch.setattr(files, '_open_parent', swap_after_open)
    if operation == 'write':
        files.write_text(str(item), 'replacement', overwrite=True)
        assert (moved_parent / 'item').read_text() == 'replacement'
    elif operation == 'append':
        files.append_text(str(item), ' addition')
        assert (moved_parent / 'item').read_text() == 'original addition'
    else:
        files.delete_path(str(item))
        assert not (moved_parent / 'item').exists()
    assert outside_item.read_text() == 'outside'
    assert swapped


@pytest.mark.parametrize('operation', ['copy', 'move', 'replace'])
def test_path_parent_swap_fails_closed_without_touching_symlink_target(tmp_path, monkeypatch, operation):
    parent = tmp_path / 'parent'
    parent.mkdir()
    item = parent / 'item'
    item.write_text('original')
    outside = tmp_path / 'outside'
    outside.mkdir()
    outside_item = outside / 'item'
    outside_item.write_text('outside')
    moved_parent = tmp_path / 'moved-parent'
    original_open_parent = files._open_parent
    swapped = False

    def swap_after_open(path):
        nonlocal swapped
        fd, name = original_open_parent(path)
        if path.parent == parent and not swapped:
            swapped = True
            parent.rename(moved_parent)
            parent.symlink_to(outside, target_is_directory=True)
        return fd, name

    monkeypatch.setattr(files, '_open_parent', swap_after_open)
    with pytest.raises(files.FileOperationError):
        if operation == 'copy':
            files.copy_path(str(item), str(tmp_path / 'copy'))
        elif operation == 'move':
            files.move_path(str(item), str(tmp_path / 'moved'))
        else:
            files.replace_text(str(item), 'original', 'changed')
    assert (moved_parent / 'item').read_text() == 'original'
    assert outside_item.read_text() == 'outside'
    assert swapped


@pytest.mark.parametrize('reader', ['read_text', 'search_file_content', 'inspect_path', 'list_directory'])
def test_readers_reject_symlinks_into_protected_paths_but_allow_user_files(tmp_path, monkeypatch, reader):
    protected = tmp_path / 'system-config'
    protected.mkdir()
    (protected / 'secret.txt').write_text('secret needle')
    monkeypatch.setattr(files, 'CRITICAL_PATHS', files.CRITICAL_PATHS | {protected})
    link = tmp_path / 'protected-link'
    link.symlink_to(protected, target_is_directory=True)
    target = link / 'secret.txt'
    with pytest.raises(files.FileOperationError, match='protected'):
        if reader == 'read_text':
            files.read_text(str(target))
        elif reader == 'search_file_content':
            files.search_file_content(str(target), 'secret')
        elif reader == 'inspect_path':
            files.inspect_path(str(link))
        else:
            files.list_directory(str(link))

    ordinary = tmp_path / 'ordinary.txt'
    ordinary.write_text('ordinary user content')
    assert 'ordinary user content' in files.read_text(str(ordinary))['content']


def test_replace_text_race_preserves_changed_destination(tmp_path, monkeypatch):
    document = tmp_path / 'document.txt'
    document.write_text('old')
    original_rename = os.rename

    def race_backup(src, dst, *args, **kwargs):
        original_rename(src, dst, *args, **kwargs)
        if src == document.name and str(dst).endswith('.bak'):
            fd = os.open(dst, os.O_WRONLY | os.O_TRUNC, dir_fd=kwargs['dst_dir_fd'])
            with os.fdopen(fd, 'w') as stream:
                stream.write('changed concurrently')

    monkeypatch.setattr(files.os, 'rename', race_backup)
    with pytest.raises(files.FileOperationError, match='changed since it was read'):
        files._write_text(document, 'replacement', overwrite=True, expected=b'old')
    assert document.read_text() == 'changed concurrently'
    assert not list(tmp_path.glob('*.tmp'))


def test_read_text_rechecks_opened_symlink_target_after_guard_race(tmp_path, monkeypatch):
    ordinary = tmp_path / 'ordinary.txt'
    ordinary.write_text('ordinary')
    protected = tmp_path / 'system-file.txt'
    protected.write_text('protected')
    monkeypatch.setattr(files, 'CRITICAL_PATHS', files.CRITICAL_PATHS | {protected})
    link = tmp_path / 'read-link.txt'
    link.symlink_to(ordinary)
    original_guard = files._is_protected_read

    def swap_link(path):
        result = original_guard(path)
        link.unlink()
        link.symlink_to(protected)
        return result

    monkeypatch.setattr(files, '_is_protected_read', swap_link)
    with pytest.raises(files.FileOperationError, match='protected'):
        files.read_text(str(link))

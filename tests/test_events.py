"""events: mistakes found by reading the code before v0.3.0b2, each with a test that failed before its fix."""

import pytest
from playbook import events as ev
from playbook import teach


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "pb"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))


def test_bare_worktrees_do_not_become_parent_project(tmp_path):
    keys = []
    for n in ('a', 'b'):
        gd = tmp_path / f'{n}.git' / 'worktrees' / 'wt'
        gd.mkdir(parents=True)
        wt = tmp_path / n
        wt.mkdir()
        (wt / '.git').write_text(f'gitdir: {gd}\n')
        keys.append(ev.project_of(str(wt)))
    assert keys[0] != keys[1] and keys[0] != ev.project_of(str(tmp_path))


def test_home_gitfile_does_not_join_projects(tmp_path, monkeypatch):
    home = tmp_path / 'person'
    (home / 'a').mkdir(parents=True)
    (home / 'b').mkdir()
    gd = tmp_path / 'main' / '.git' / 'worktrees' / 'person'
    gd.mkdir(parents=True)
    (home / '.git').write_text(f'gitdir: {gd}\n')
    monkeypatch.setattr(ev.Path, 'home', classmethod(lambda cls: home))
    assert ev.project_of(str(home / 'a')) != ev.project_of(str(home / 'b'))


def test_guidance_number_not_reused_after_drop(tmp_path, monkeypatch):
    monkeypatch.setenv('PLAYBOOK_HOME', str(tmp_path / 'pb'))
    ev.add_events([ev.Event(id='e1', t=1, session='s', project='keep', kind='said', text='keep'),
                   ev.Event(id='e2', t=2, session='s', project='drop', kind='said', text='secret')])
    ev.update_guidance(lambda xs: xs.extend([ev.Guidance(id='g1', text='keep', evidence=['e1']), ev.Guidance(id='g2', text='secret', evidence=['e2'])]))
    ev.drop_projects({'drop'})
    ev.update_guidance(lambda xs: xs.append(ev.Guidance(id='g3', text='new')))
    assert ev.read_guidance()[-1].n == 3


def test_teach_dot_project_matches_repo(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv('PLAYBOOK_HOME', str(tmp_path / 'pb'))
    shop = tmp_path / 'shop'
    (shop / '.git').mkdir(parents=True)
    monkeypatch.chdir(shop)
    teach.teach('never push to main', True, Path('.'), None, lambda *_: None)
    g = ev.read_guidance()[0]
    assert (g.scope, g.scope_name) == (ev.project_of(str(shop)), 'shop')


def test_dropped_number_not_reused(tmp_path, monkeypatch):
    monkeypatch.setenv('PLAYBOOK_HOME', str(tmp_path/'pb'))
    ev.add_events([ev.Event(id='e2', t=1.0, session='s', project='secret', kind='said', text='never push to main')])
    ev.update_guidance(lambda items: items.extend([ev.Guidance(id='g1', text='keep'), ev.Guidance(id='g2', text='drop', scope='secret', evidence=['e2'])]))
    ev.drop_projects({'secret'})
    ev.update_guidance(lambda items: items.append(ev.Guidance(id='g3', text='new')))
    assert ev.read_guidance()[-1].n == 3


def test_excluded_deletion_retried_after_failure(tmp_path, monkeypatch):
    monkeypatch.setenv('PLAYBOOK_HOME', str(tmp_path / 's'))
    from playbook import events as ev, transcripts as tr
    k = ev.project_key('/work/secret')
    ev.add_events([ev.Event(id='e1', t=1.0, session='s', project=k, project_name='secret', kind='said', text='secret words')])
    tr.agree([])
    monkeypatch.setattr(tr, 'drop_projects', lambda keys: (_ for _ in ()).throw(ev.StoreError('boom')))
    with pytest.raises(ev.StoreError):
        tr.agree([k])
    monkeypatch.setattr(tr, 'drop_projects', ev.drop_projects)
    tr.agree([k])
    assert ev.read_events() == []


def test_home_git_file_does_not_join_subfolders(tmp_path, monkeypatch):
    from playbook import events as ev
    home = tmp_path / 'person'
    a, b = (home / 'a', home / 'b')
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    wt = tmp_path / 'main' / '.git' / 'worktrees' / 'wt'
    wt.mkdir(parents=True)
    (home / '.git').write_text(f'gitdir: {wt}\n', encoding='utf-8')
    monkeypatch.setattr(ev.Path, 'home', classmethod(lambda cls: home))
    assert ev.project_of(str(a)) != ev.project_of(str(b))


def test_a_network_folder_keeps_the_key_v0_3_0b1_gave_it():
    assert ev.project_key("//Server/Share/Proj") == "69360d7967c0"  # another key would let a left-out project back in


def test_a_last_line_cut_off_half_way_is_left_out_and_repaired():
    ev.add_events([ev.Event(id=f"e{i}", t=1.0, session="s", project="p", project_name="p", kind="said", text="use pnpm") for i in range(3)])
    ev.events_path().write_bytes(ev.events_path().read_bytes()[:-20])
    assert [e.id for e in ev.read_events()] == ["e0", "e1"]
    ev.add_events([ev.Event(id="e9", t=1.0, session="s", project="p", project_name="p", kind="said", text="use uv")])
    assert [e.id for e in ev.read_events()] == ["e0", "e1", "e9"]

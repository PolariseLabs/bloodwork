"""Daily Git workflows in disposable fixtures. Never run against the caller's repository."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import time
from pressure_test import Fixture


def status(f):
    return {x['name']:x for x in json.loads(f.bw('status','--json').stdout)}


def agent_claims(f):
    import subprocess
    from threading import Barrier
    from pressure_test import CLI
    # All agents observe the same empty status before racing for one name.
    gate = Barrier(8, timeout=20)
    name = 'feature/search'
    def claim(i):
        assert json.loads(f.bw('pulse', '--json').stdout) == []
        gate.wait()
        p = subprocess.run([CLI, 'add', name, '--create-only'], cwd=f.repo,
                           env=f.env, capture_output=True, timeout=40, text=True)
        if p.returncode:
            assert p.returncode == 1 and not p.stdout and ('busy' in p.stderr or 'already in use' in p.stderr)
            return None
        path = Path(p.stdout.strip())
        assert path.is_dir() and path.is_relative_to(f.store)
        (path / 'node_modules/dep0/index.js').write_text(str(i))
        return (path, i)
    with ThreadPoolExecutor(8) as pool:
        winners = [v for v in pool.map(claim, range(8)) if v is not None]
    assert len(winners) == 1
    root, writer = winners[0]
    (root / 'note').write_text('private')
    f.call('git', 'add', 'note', cwd=root)
    for verb in ['add', 'new']:
        for flags in [[], ['--from','HEAD'], ['--branch',name]]:
            denied = f.bw(verb,name,'--create-only',*flags,ok=False)
            assert not denied.stdout and 'already in use' in denied.stderr
    assert Path(f.bw('add',name).stdout.strip()) == root
    assert f.call('git','show',':note',cwd=root).stdout == 'private'
    assert (root/'node_modules/dep0/index.js').read_text() == str(writer)
    assert (f.repo/'node_modules/dep0/index.js').read_text() == 'export default 1'
    # A missing checkout with preserved state also belongs to somebody.
    partial = f.store/'pending'
    partial.mkdir()
    (partial/'starting').write_text('private')
    assert 'already in use' in f.bw('add','pending','--create-only',ok=False).stderr
    assert (partial/'starting').read_text() == 'private'
    for invalid in [['--from'], ['--branch'], ['--create-only'], ['--bad','HEAD']]:
        assert not f.bw('add','invalid','--create-only',*invalid,ok=False).stdout
    assert not (f.store/'invalid').exists()
    f.call('git','branch','other')
    plain = Path(f.bw('new','from-tip','--create-only','--from','HEAD').stdout.strip())
    assert plain.is_dir() and not (plain/'node_modules').exists()
    assert Path(f.bw('add','from-tip').stdout.strip()) == plain
    selected = Path(f.bw('add','existing','--create-only','--branch','other').stdout.strip())
    assert f.call('git','branch','--show-current',cwd=selected).stdout.strip() == 'other'


def scoped_names(f):
    name='feature/ABC-123'
    child='release/V1.2'
    root=Path(f.bw('ready',name).stdout.strip())
    assert root.parent.parent==f.store and root.name=='project'
    assert f.call('git','branch','--show-current',cwd=root).stdout.strip()==name
    assert f.new(name)==root
    assert status(f)[name]==dict(name=name,branch=name,state='clean',packages='private',path=str(root))
    nested=root/'node_modules/dep0'
    (nested/'index.js').write_text('export default 99')
    assert Path(f.bw('ready',name,cwd=nested).stdout.strip())==root
    assert (nested/'index.js').read_text()=='export default 99'
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
    (root/'changed').write_text('test')
    f.call('git','add','changed',cwd=root)
    assert status(f)[name]['state']=='dirty' and not f.call('git','status','--porcelain').stdout
    f.bw('remove',name,'--discard-packages','--confirm',ok=False)
    f.call('git','commit','-qm','scoped',cwd=root)
    assert 'changed' in f.bw('review',name,cwd=root).stdout
    tip=f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()
    other=Path(f.bw('stack',name,child).stdout.strip())
    assert (other/'changed').read_text()=='test' and other.parent.parent==f.store
    assert Path(f.bw('path',child,cwd=nested).stdout.strip())==other
    assert f.call('git','branch','--show-current',cwd=other).stdout.strip()==child
    assert list(status(f))==[name,child]
    f.bw('remove',child,'--confirm')
    assert 'bw remove '+name in f.bw('remove',name,'--discard-packages').stdout
    f.bw('remove',name,'--discard-packages','--confirm')
    assert status(f)=={} and not root.parent.exists() and not other.parent.exists()
    assert f.call('git','rev-parse',name).stdout.strip()==tip
    alias='review/PR.12'
    path=Path(f.bw('new',alias,'--branch',name).stdout.strip())
    assert status(f)[alias]['branch']==name and (path/'changed').read_text()=='test'
    f.bw('remove',alias,'--confirm')
    root=Path(f.bw('new','Team/fix.1','--from',name).stdout.strip())
    assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='Team/fix.1'
    assert (root/'changed').read_text()=='test'
    f.bw('view','Team/fix.1','--','test','-f','node_modules/dep0/index.js')
    f.bw('run','Team/fix.1','--','test','-f','node_modules/dep0/index.js')
    f.bw('remove','Team/fix.1','--confirm','--discard-packages')


def discard_ignored(f):
    (f.repo/'.gitignore').write_text('node_modules/\n.env\ndist/\n*.log\n')
    f.call('git','commit','-qam','ignore output')
    root=Path(f.bw('ready','built').stdout.strip())
    slot=root.parent
    def refused(*flags,why):
        error=f.bw('remove','built',*flags,ok=False).stderr
        assert why in error,error
        assert root.exists() and (root/'node_modules/dep0/index.js').exists()
    (root/'dist/app').mkdir(parents=True)
    (root/'dist/app/index.js').write_text('built')
    (root/'.env').write_text('SECRET=1')
    (root/'src').mkdir()
    (root/'src/run.log').write_text('log')
    packages,ignored,confirm='--discard-packages','--discard-ignored','--confirm'
    refused(packages,confirm,why=ignored)
    refused(ignored,confirm,why=packages)
    refused(ignored,ignored,why='duplicate')
    # Untracked work beside ignored files is never covered by the option.
    (root/'src/new.js').write_text('work')
    refused(packages,ignored,confirm,why='pending changes')
    (root/'src/new.js').unlink()
    (root/'build.js').write_text('edited')
    refused(packages,ignored,confirm,why='pending changes')
    f.call('git','checkout','-q','build.js',cwd=root)
    # Nor is a separate repository, which may hold the only copy of its commits.
    nested=root/'dist/vendor/tool'
    nested.mkdir(parents=True)
    f.call('git','init','-q',nested)
    (nested/'code').write_text('work')
    f.call('git','add','.',cwd=nested)
    f.call('git','commit','-qm','only copy',cwd=nested)
    f.env['LC_ALL']='de_DE.UTF-8'
    refused(packages,ignored,confirm,why='another repository')
    del f.env['LC_ALL']
    nested.rename(f.lab/'tool')
    preview=f.bw('remove','built',packages,ignored).stdout
    listed=[x.split('ignored ',1)[1] for x in preview.splitlines() if x.startswith('Would delete ignored ')]
    assert sorted(listed)==['.env','dist/','src/'],preview
    assert f'bw remove built {packages} {ignored} {confirm}' in preview
    assert (root/'.env').read_text()=='SECRET=1' and (root/'dist/app/index.js').exists()
    done=f.bw('remove','built',confirm,ignored,packages).stdout
    assert 'Deleted ignored dist/' in done and not slot.exists()
    f.call('git','rev-parse','--verify','refs/heads/built')
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
    # Without private packages, only the ignored option is needed.
    plain=f.new('plain')
    (plain/'debug.log').write_text('log')
    f.bw('remove','plain',confirm,ok=False)
    f.bw('remove','plain',ignored,confirm)
    assert not plain.exists()


def nothing_to_recover(f):
    root=Path(f.bw('ready','fine').stdout.strip())
    (root/'draft').write_text('keep')
    result=f.bw('recover','fine','--idle')
    assert 'Nothing to recover' in result.stderr and Path(result.stdout.strip())==root
    assert (root/'draft').read_text()=='keep' and status(f)['fine']['packages']=='private'


def slot_aliases(f):
    names=['job/a','job-a','job.a','Job-A']
    # Distinguish even case-only workspace aliases on case-insensitive disks.
    for i in range(len(names)):f.call('git','branch',f'branch-{i}')
    def launch(i):
        return Path(f.bw('new',names[i],'--branch',f'branch-{i}').stdout.strip())
    with ThreadPoolExecutor(len(names)) as pool:roots=list(pool.map(launch,range(len(names))))
    assert len({p.parent.stat().st_ino for p in roots})==len(names)
    for path in roots:assert path.parent.parent==f.store
    for bad in ['../escape','/absolute','job/../a','job//a','.git','a/.hidden','-opt','refs.lock/x','HEAD',roots[0].parent.name]:
        f.bw('new',bad,ok=False)
        f.bw('remove',bad,'--confirm',ok=False)
        f.bw('stack',bad,'unused',ok=False)
        f.bw('stack',names[0],bad,ok=False)
    assert not (f.lab/'escape').exists() and not (f.store/'job').exists()
    assert sorted(names)==list(status(f))
    for i,name in enumerate(names):
        assert Path(f.bw('path',name).stdout.strip())==roots[i]
        f.bw('remove',name,'--confirm')
    assert status(f)=={}


def branch_case(f):
    main=f.call('git','rev-parse','HEAD').stdout.strip()
    root=f.new('team/ABC')
    (root/'new').write_text('branch only')
    f.call('git','add','new',cwd=root)
    f.call('git','commit','-qm','branch tip',cwd=root)
    other=f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()
    assert main!=other
    f.call('git','symbolic-ref','refs/heads/indirect','refs/heads/main')
    f.bw('new','alias','--branch','indirect',ok=False)
    for packed in [False,True]:
        if packed:f.call('git','pack-refs','--all')
        for alias in ['MAIN','Team/ABC','team/abc']:
            f.bw('new','other','--branch',alias,ok=False)
            f.bw('new',alias,ok=False)
        f.bw('new','Main','--from',other,ok=False)
        f.bw('stack','team/ABC','Team/sibling',ok=False)
        f.bw('ready','Team/next',ok=False)
        assert f.call('git','rev-parse','HEAD').stdout.strip()==main
        assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==other
        assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==2
        assert list(status(f))==['team/ABC']
    second=f.new('team/other')
    f.call('git','pack-refs','--all')
    assert f.call('git','rev-parse','HEAD',cwd=second).stdout.strip()==main
    assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==other


def branch_prefix_race(f):
    import subprocess
    import threading
    from pressure_test import CLI
    gate=threading.Barrier(2,timeout=10)
    def launch(name):
        gate.wait()
        return subprocess.run([CLI,'new',name],cwd=f.repo,env=f.env,capture_output=True,text=True,timeout=25)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(launch,['Feature/A','feature/B']))
    assert sorted(r.returncode for r in results)==[0,1],results
    f.call('git','pack-refs','--all')
    assert len(status(f))==1
    row=next(iter(status(f).values()))
    assert row['state']=='clean' and row['branch']==row['name']
    assert f.call('git','rev-parse','HEAD',cwd=row['path']).stdout==f.call('git','rev-parse','HEAD').stdout
    f.bw('remove',row['name'],'--confirm')


def lock_advice(f):
    name='ticket/ABC'
    root=f.new(name)
    f.call('npm','install','--offline','--ignore-scripts',cwd=root)
    assert 'bw run ticket/ABC --' in f.bw('ready',name,ok=False).stderr
    assert Path(f.bw('path',name).stdout.strip())==root
    f.bw('run',name,'--','npm','install','--offline','--ignore-scripts')
    assert Path(f.bw('ready',name).stdout.strip())==root
    assert status(f)[name]['packages']=='private'
    assert not (f.repo/'package-lock.json').exists()


def unborn_refs(f):
    f.call('git','switch','--orphan','Feature')
    for verb in ('new','ready'):
        f.bw(verb,'feature','--from','main',ok=False)
    assert f.call('git','symbolic-ref','HEAD').stdout.strip()=='refs/heads/Feature'
    f.call('git','rev-parse','--verify','HEAD',ok=False)
    f.call('git','switch','--orphan','Team/x')
    f.bw('new','team/y','--from','main',ok=False)
    assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==1
    assert status(f)=={}
    root=Path(f.bw('new','Team/y','--from','main').stdout.strip())
    f.call('git','pack-refs','--all')
    assert f.call('git','rev-parse','HEAD',cwd=root).stdout==f.call('git','rev-parse','main').stdout
    f.call('git','rev-parse','--verify','HEAD',ok=False)
    f.bw('remove','Team/y','--confirm')


def reftable_names(f):
    f.call('git','refs','migrate','--ref-format=reftable')
    root=Path(f.bw('ready','team/ABC-7').stdout.strip())
    assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='team/ABC-7'
    assert status(f)['team/ABC-7']['state']=='clean'
    f.call('git','switch','--detach','-q',cwd=root)
    f.bw('remove','team/ABC-7','--confirm','--discard-packages',ok=False)
    assert (root/'node_modules/dep0').is_dir()
    f.call('git','switch','-q','team/ABC-7',cwd=root)
    f.bw('remove','team/ABC-7','--confirm','--discard-packages')
    f.bw('new','review/ABC','--branch','team/abc-7',ok=False)
    f.bw('new','review/ABC','--branch','team/ABC-7')
    assert status(f)['review/ABC']['branch']=='team/ABC-7'
    f.bw('remove','review/ABC','--confirm')


def snapshot_advice(f):
    store=f.lab/'another store'
    root=Path(f.bw('open',f.repo,store,'demo').stdout.strip())
    f.call('npm','install','--offline','--ignore-scripts',cwd=root)
    error=f.bw('ready',f.repo,store,'demo',ok=False).stderr
    assert 'bw run SOURCE STORE demo --' in error and 'bw run demo --' not in error
    f.bw('run',f.repo,store,'demo','--','npm','install','--offline','--ignore-scripts')
    f.bw('ready',f.repo,store,'demo')
    assert not f.store.exists()


def selection(f):
    assert status(f)=={} and not f.store.exists()
    f.bw('path','missing',ok=False)
    assert not f.store.exists()
    first=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','branch','feature/case-A')
    (f.repo/'recent').write_text('recent')
    f.call('git','add','recent')
    f.call('git','commit','-qm','newer')
    root=Path(f.bw('new','bug','--branch','feature/case-A').stdout.strip())
    assert not (root/'recent').exists()
    assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='feature/case-A'
    assert f.bw('path','bug').stdout.strip()==str(root)
    assert f.new('bug')==root
    assert f.bw('new','bug','--branch','feature/case-A').stdout.strip()==str(root)
    assert status(f)['bug']==dict(name='bug',branch='feature/case-A',state='clean',packages='on-demand',path=str(root))
    f.bw('new','bug','--branch','main',ok=False)
    f.bw('new','another','--branch','feature/case-A',ok=False)
    f.bw('new','missing','--branch','not-found',ok=False)
    f.bw('new','missing','--from','--help',ok=False)
    f.bw('new','bad','--from','missing',ok=False)
    assert sorted(status(f))==['bug']
    f.bw('batch','bug','--','true',':::','test','-f','node_modules/dep0/index.js')
    child=Path(f.bw('stack','bug','child').stdout.strip())
    assert f.call('git','rev-parse','HEAD',cwd=child).stdout.strip()==first
    f.bw('remove','child','--confirm')
    (root/'local').write_text('preserve')
    assert status(f)['bug']['state']=='dirty'
    f.bw('remove','bug','--confirm',ok=False)
    assert (root/'local').read_text()=='preserve'
    f.call('git','add','local',cwd=root)
    f.bw('remove','bug','--confirm',ok=False)
    f.call('git','commit','-qm','saved',cwd=root)
    tip=f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()
    assert 'local' in f.bw('review','bug').stdout
    assert 'feature/case-A' in f.bw('remove','bug').stdout and root.is_dir()
    f.bw('remove','bug','--confirm')
    assert not root.parent.exists() and status(f)=={}
    assert f.call('git','rev-parse','feature/case-A').stdout.strip()==tip
    assert 'local' in os.listdir(f.bw('new','bug','--branch','feature/case-A').stdout.strip())
    other=Path(f.bw('new','other','--from','HEAD~1').stdout.strip())
    assert f.call('git','rev-parse','HEAD',cwd=other).stdout.strip()==first
    assert f.call('git','branch','--show-current',cwd=other).stdout.strip()=='other'
    f.bw('new','other','--from','HEAD',ok=False)
    f.bw('new','other','--from',first)
    f.call('git','switch','--detach','-q',cwd=other)
    assert status(f)['other']['state']=='inspect'
    f.bw('remove','other','--confirm',ok=False)
    assert other.is_dir() and 'local' not in os.listdir(f.repo)


def preservation(f):
    (f.repo/'.gitignore').write_text('node_modules/\n.env\nignored/\n')
    f.call('git','commit','-qam','ignore local')
    root=f.new('keep')
    for rel in ['.env','ignored/.local','private']:
        path=root/rel
        path.parent.mkdir(exist_ok=True)
        path.write_text('private')
        f.bw('remove','keep','--discard-packages','--confirm',ok=False)
        assert path.read_text()=='private'
        path.unlink()
        if path.parent!=root:path.parent.rmdir()
    f.call('git','update-index','--assume-unchanged','build.js',cwd=root)
    f.bw('remove','keep','--confirm',ok=False)
    f.call('git','update-index','--no-assume-unchanged','build.js',cwd=root)
    f.call('git','worktree','lock',root)
    f.bw('remove','keep','--confirm',ok=False)
    f.call('git','worktree','unlock',root)
    f.bw('ready','keep')
    assert status(f)['keep']['packages']=='private'
    dep=root/'node_modules/dep0/index.js'
    dep.write_text('private edit')
    f.bw('remove','keep','--confirm',ok=False)
    assert dep.read_text()=='private edit'
    f.bw('remove','keep','--discard-packages')
    assert dep.read_text()=='private edit'
    (root.parent/'notes').write_text('preserve')
    f.bw('remove','keep','--confirm','--discard-packages')
    assert not root.exists() and not root.parent.exists()
    assert next(f.store.glob('.interrupted-*/notes')).read_text()=='preserve'
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'


def active(f):
    root=f.new('busy')
    with ThreadPoolExecutor(1) as pool:
        job=pool.submit(f.bw,'view','busy','--','sh','-c','touch running; until test -f release; do sleep .02; done')
        try:
            end=time.monotonic()+10
            while not (root/'running').exists():
                assert not job.done() and time.monotonic()<end
                time.sleep(.01)
            assert status(f)['busy']['state']=='busy'
            assert 'busy' in f.bw('remove','busy','--confirm','--discard-packages',ok=False).stderr
        finally:
            (root/'release').touch()
        job.result(timeout=15)
    (root.parent/'.borrow').mkdir()
    assert status(f)['busy']['state']=='interrupted'
    f.bw('remove','busy','--confirm',ok=False)


def existing_feature(f):
    f.call('git','switch','-qc','feature/pre-existing')
    (f.repo/'feature.txt').write_text('existing change')
    f.call('git','add','feature.txt')
    f.call('git','commit','-qm','existing')
    f.call('git','switch','-q','main')
    root=Path(f.bw('new','audit','--branch','feature/pre-existing').stdout.strip())
    assert 'feature.txt' in f.bw('review','audit').stdout
    f.bw('merge','audit')
    assert (f.repo/'feature.txt').read_text()=='existing change'
    f.bw('remove','audit','--confirm')
    assert not root.parent.exists()
    f.call('git','switch','-qc','feature/unsafe')
    (f.repo/'outside').symlink_to('../outside')
    f.call('git','add','outside')
    f.call('git','commit','-qm','unusable link')
    f.call('git','switch','-q','main')
    for mode in ['--from','--branch']:
        f.bw('new','reject',mode,'feature/unsafe',ok=False)
        assert not (f.store/'reject').exists()
    f.call('git','rev-parse','--verify','refs/heads/reject',ok=False)


def native_ready(f):
    (f.repo/'package-lock.json').write_text('{}')
    f.call('git','add','package-lock.json')
    f.call('git','commit','-qm','install')
    original=f.env['PATH']
    shim=f.lab/'shim'
    shim.mkdir()
    (shim/'bun').write_text('#!/bin/sh\nexit 77\n')
    (shim/'bun').chmod(0o755)
    f.env['PATH']=str(shim)+':'+original
    a=Path(f.bw('ready','first').stdout.strip())
    rel='node_modules/dep0/index.js'
    (a/rel).write_text('private')
    (f.repo/rel).write_text('export default 3')
    b=Path(f.bw('ready','second').stdout.strip())
    assert (b/rel).read_text()=='export default 3' and (a/rel).read_text()=='private'
    assert not (b/'node_modules').is_symlink()
    f.bw('remove','second','--discard-packages','--confirm')
    assert not b.parent.exists()
    hidden=f.repo/'node_modules/dep0/.env'
    hidden.write_text('local')
    third=Path(f.bw('ready','third').stdout.strip())
    assert not (third/'node_modules/dep0/.env').exists()
    assert hidden.read_text()=='local' and (third/rel).read_text()=='export default 3'
    assert status(f)['third']['packages']=='private'
    f.env['PATH']=original
    hidden.unlink()
    (f.repo/'node_modules/dep0/escape').symlink_to('../../..')
    f.bw('ready','fourth',ok=False)
    assert not os.path.lexists(f.store/'fourth/project/node_modules')


def interrupted_checkout(f):
    f.call('git','switch','-qc','feature/interrupted')
    (f.repo/'feature.txt').write_text('feature')
    f.call('git','add','feature.txt')
    f.call('git','commit','-qm','feature')
    f.call('git','switch','-q','main')
    hooks=f.lab/'hooks'
    hooks.mkdir()
    f.call('git','config','core.hooksPath',hooks)
    hook=hooks/'post-checkout'
    hook_start='#!/bin/sh\necho ran >> "$HOME/hooks.log"\n'
    hook.write_text(hook_start+'mkdir node_modules && echo partial > node_modules/partial\nexit 7\n')
    hook.chmod(0o755)
    f.bw('ready','partial','--branch','feature/interrupted',ok=False)
    hook.write_text(hook_start+'exit 7\n')
    slot=f.store/'partial'
    root=slot/'project'
    assert status(f)['partial']['state']=='interrupted'
    assert (root/'feature.txt').read_text()=='feature'
    f.bw('ready','partial',ok=False)
    f.bw('recover','partial',ok=False)
    error=f.bw('recover','partial','--idle',ok=False).stderr
    assert 'move node_modules/' in error and '--discard-packages' not in error
    assert (root/'node_modules/partial').read_text()=='partial\n'
    (root/'node_modules').rename(f.lab/'saved-deps')
    f.call('git','worktree','lock',root)
    f.bw('recover','partial','--idle',ok=False)
    f.call('git','worktree','unlock',root)
    (root/'private').write_text('preserve')
    f.bw('recover','partial','--idle',ok=False)
    f.call('git','add','private',cwd=root)
    f.bw('recover','partial','--idle',ok=False)
    assert (root/'private').read_text()=='preserve'
    f.call('git','rm','--cached','private',cwd=root)
    (root/'private').unlink()
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
    (admin/'index').rename(admin/'saved')
    f.bw('recover','partial','--idle',ok=False)
    assert not (admin/'index').exists()
    (admin/'saved').rename(admin/'index')
    marker=slot/'git-checkout'
    saved=marker.read_bytes()
    assert f.bw('recover','partial','--idle').stdout.strip()==str(root)
    assert status(f)['partial']['state']=='clean'
    assert 'feature.txt' in f.bw('review','partial').stdout
    assert not marker.exists()
    marker.write_bytes(saved+b'bad')
    f.bw('recover','partial','--idle',ok=False)
    assert marker.read_bytes()==saved+b'bad'
    marker.write_bytes(saved)
    assert f.bw('recover','partial','--idle').stdout.strip()==str(root)
    assert not marker.exists()
    f.bw('ready','partial')
    assert (root/'node_modules/dep0/index.js').read_text()=='export default 1'
    f.bw('remove','partial','--confirm','--discard-packages')
    assert not slot.exists()
    f.bw('new','pinned','--from','HEAD',ok=False)
    f.bw('recover','pinned','--idle')
    (f.repo/'build.js').write_text('local')
    f.bw('new','dirty',ok=False)
    f.bw('recover','dirty','--idle')
    assert (f.new('dirty')/'build.js').read_text()!='local'
    assert (f.repo/'build.js').read_text()=='local'
    assert (f.lab/'hooks.log').read_text().splitlines()==['ran']*3


def writable_packages(f):
    modules=f.repo/'node_modules'
    for i in range(80):
        path=modules/f'p{i}/src'
        path.mkdir(parents=True)
        (path/'data').write_text(str(i))
    # A later sibling must invalidate a cached layout even when a different
    # worker collected the preceding subtrees.
    a=Path(f.bw('ready','one').stdout.strip())
    for i in [0,21,43,79]:
        item=modules/f'p{i}/src/escape'
        item.symlink_to('../../../..')
        name=f'invalid{i}'
        f.bw('ready',name,ok=False)
        assert not os.path.lexists(f.store/name/'project/node_modules')
        assert not (f.store/name/'.hydrating').exists()
        item.unlink()
        p=Path(f.bw('ready',name).stdout.strip())
        assert not (p/'node_modules'/item.relative_to(modules)).exists()
        (p/f'node_modules/p{i}/src/data').write_text('private')
        assert (a/f'node_modules/p{i}/src/data').read_text()==str(i)
        assert (item.parent/'data').read_text()==str(i)


def relative_include(f):
    config=f.lab/'extra'
    config.write_text('[extensions]\n\trelativeWorktrees = true\n')
    f.call('git','config','include.path',config)
    relative_start(f,included=True)


def identical_history(f):
    common=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-qc','feature')
    f.call('git','commit','--allow-empty','-qm','topic')
    selected=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-q','main')
    f.call('git','commit','--allow-empty','-qm','main')
    f.call('git','pack-refs','--all')
    root=Path(f.bw('new','feature','--branch','feature').stdout.strip())
    assert (root.parent/'base').read_text()==common!=selected
    assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==selected
    assert not f.call('git','status','--porcelain',cwd=root).stdout
    (root/'later').write_text('feature work')
    f.call('git','add','later',cwd=root)
    assert 'later' in f.bw('review','feature').stdout


def replacement_tree(f):
    f.call('git','switch','-qc','feature')
    f.call('git','commit','--allow-empty','-qm','same files')
    f.call('git','switch','-qc','replacement','main')
    (f.repo/'added').write_text('replacement')
    f.call('git','add','added')
    f.call('git','commit','-qm','different files')
    f.call('git','switch','-q','main')
    f.call('git','replace','feature','replacement')
    f.call('git','pack-refs','--all')
    root=Path(f.bw('new','feature','--branch','feature').stdout.strip())
    assert (root/'added').read_text()=='replacement' and not (f.repo/'added').exists()
    assert f.call('git','write-tree',cwd=root).stdout==f.call('git','rev-parse','feature^{tree}').stdout
    assert not f.call('git','status','--porcelain',cwd=root).stdout


def ancestry_failure(f):
    import shutil
    common=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-qc','feature')
    (f.repo/'review-me').write_text('committed')
    f.call('git','add','review-me')
    f.call('git','commit','-qm','review')
    f.call('git','switch','-q','main')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'],PINNED=common)
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
if test "$3" = merge-base && test -n "$FAULT"; then
    test "$4" = "$PINNED" && touch "$HOME/pinned"
    echo 'failed to read commit' >&2
    exit "$FAULT"
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for code in ('128','1'):
        f.env['FAULT']=code
        result=f.bw('new','feature','--branch','feature',ok=False)
        assert 'failed to read commit' in result.stderr
        assert (f.lab/'pinned').is_file()
        (f.lab/'pinned').unlink()
        assert not (f.store/'feature/project').exists() and not (f.store/'feature/base').exists()
        assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==1
    f.env.pop('FAULT')
    root=Path(f.bw('new','feature','--branch','feature').stdout.strip())
    assert (root.parent/'base').read_text()==common
    assert 'review-me' in f.bw('review','feature').stdout
    # A genuinely unrelated history has no review ancestor.
    orphan=f.call('git','commit-tree','HEAD^{tree}','-m','orphan').stdout.strip()
    f.call('git','branch','orphan',orphan)
    root=Path(f.bw('new','orphan','--branch','orphan').stdout.strip())
    assert (root.parent/'base').read_text()==orphan


def checkout_guard(f):
    import shutil
    for i in range(18):(f.repo/str(i)).write_text('source')
    (f.repo/'.gitignore').write_text('node_modules/\n.env\n')
    f.call('git','add','.')
    f.call('git','commit','-qm','base')
    f.call('git','switch','-qc','chosen')
    (f.repo/'1').write_text('selected')
    f.call('git','commit','-qam','edit')
    f.call('git','switch','-q','main')
    f.call('git','config','core.filemode','false')
    source=(f.repo/'.git/index').read_bytes()
    tools=f.lab/'bin'
    tools.mkdir()
    f.env.update(PATH=str(tools)+':'+f.env['PATH'],REAL_GIT=shutil.which('git',path=f.env['PATH']))
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test -z "${POINT:-}"; then exec "$REAL_GIT" "$@"; fi
case "$*" in
  *"read-tree -m -u "*)
    "$REAL_GIT" "$@"
    admin=$("$REAL_GIT" -C "$2" rev-parse --absolute-git-dir)
    case "$POINT" in
      ordinary|ignorestat)
        # Make the index newer than the checkout even on a coarse clock.
        sleep .02
        touch "$admin/index" ;;
      assume|skip)
        if test "$POINT" = assume; then flag=--assume-unchanged; else flag=--skip-worktree; fi
        "$REAL_GIT" -C "$2" update-index "$flag" 1
        echo private > "$2/1" ;;
      executable) chmod +x "$2/1" ;;
      lock) echo retain > "$admin/index.lock" ;;
      extra) echo private > "$2/.env" ;;
      staged) echo private > "$2/1"; "$REAL_GIT" -C "$2" add 1 ;;
      edited) echo private > "$2/1" ;;
      undo) "$REAL_GIT" -C "$2" read-tree -m -u chosen main ;;
      v4|rewrite) "$REAL_GIT" -C "$2" update-index --index-version 4 ;;
    esac
    touch "$HOME/$POINT-switched"
    exit 0 ;;
  *" diff-index "*|*" diff-files "*)
    if test -f "$HOME/$POINT-switched"; then touch "$HOME/$POINT-compared"; fi
    if test "${POINT:-}" = rewrite && test "${7:-}" = diff-files; then
        "$REAL_GIT" "$@"
        admin=$("$REAL_GIT" -C "$2" rev-parse --absolute-git-dir)
        cp "$admin/index" "$admin/replacement"
        mv "$admin/replacement" "$admin/index"
        touch "$HOME/replaced"
        exit 0
    fi ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for point in ['assume','skip','executable','lock','extra','staged','edited','undo','rewrite','v4','ordinary','ignorestat']:
        if point=='ignorestat':f.call('git','config','core.ignoreStat','true')
        f.call('git','branch',point,'chosen')
        f.env['POINT']=point
        slot=f.store/point
        root=slot/'project'
        f.bw('new',point,'--branch',point,ok=point in ('ordinary','ignorestat','v4'))
        f.env.pop('POINT')
        assert (f.lab/(point+'-switched')).exists()
        admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
        if point in ('ordinary','ignorestat','v4'):
            assert (admin/'index').read_bytes()[7]==(4 if point=='v4' else 2)
            assert (root/'1').read_text()=='selected'
            assert (f.lab/(point+'-compared')).exists()==(point=='v4')
            if point=='ignorestat':
                assert f.call('git','config','core.ignoreStat').stdout.strip()=='true'
                assert f.call('git','ls-files','-v','1',cwd=root).stdout=='H 1\n'
            assert status(f)[point]['state']=='clean'
            continue
        assert not (slot/'base').exists() and (slot/'git-source').is_file()
        assert status(f)[point]['state']=='interrupted'
        if point=='rewrite':
            assert (f.lab/'replaced').exists()
            f.bw('recover',point,'--idle')
            assert (root/'1').read_text()=='selected'
        elif point=='undo':
            assert (root/'1').read_text()=='source'
            f.bw('recover',point,'--idle')
            assert (root/'1').read_text()=='selected'
        else:
            f.bw('recover',point,'--idle',ok=False)
            assert not (slot/'base').exists()
            if point=='lock':assert (admin/'index.lock').read_text().strip()=='retain'
            elif point=='executable':assert (root/'1').stat().st_mode & 0o111
            elif point=='extra':assert (root/'.env').read_text().strip()=='private'
            else:assert (root/'1').read_text().strip()=='private'
    assert (f.repo/'1').read_text()=='source' and (f.repo/'.git/index').read_bytes()==source


def transfer_checks(f):
    import shutil
    for i in range(12):(f.repo/str(i)).write_text('base')
    f.call('git','add','.')
    f.call('git','commit','-qm','source')
    f.call('git','switch','-qc','feature')
    (f.repo/'1').write_text('feature')
    f.call('git','commit','-qam','edit')
    f.call('git','switch','-q','main')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
case "$3:$4:$5:$6:$7" in
  -c:core.fsmonitor=false:diff-index:*) check=diff-index; other=diff-files ;;
  -c:core.fsmonitor=false:-c:core.filemode=true:diff-files) check=diff-files; other=diff-index ;;
  *) exec "$REAL_GIT" "$@" ;;
esac
if test -n "$FAULT"; then
    touch "$HOME/$FAULT-$check"
    for i in $(seq 1 200); do
        if test -f "$HOME/$FAULT-$other"; then
            touch "$HOME/$FAULT-$check-ok"
            if test "$check" = "$FAULT"; then exit 53; fi
            exec "$REAL_GIT" "$@"
        fi
        sleep .02
    done
    exit 88
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for check in ('diff-index','diff-files'):
        f.env['FAULT']=check
        f.bw('new',check,'--from','feature',ok=False)
        f.env.pop('FAULT')
        slot=f.store/check
        assert all((f.lab/(check+'-'+x+'-ok')).exists() for x in ('diff-index','diff-files'))
        assert not (slot/'base').exists() and (slot/'git-source').exists()
        root=Path(f.bw('recover',check,'--idle').stdout.strip())
        assert (root/'1').read_text()=='feature' and (slot/'base').exists()
        assert not f.call('git','status','--porcelain',cwd=root).stdout


def replaced_objects(f):
    f.call('git','switch','-qc','feature')
    f.call('git','commit','--allow-empty','-qm','topic')
    f.call('git','switch','-qc','alternate','main')
    (f.repo/'added').write_text('replacement')
    f.call('git','add','added')
    f.call('git','commit','-qm','alternate')
    f.call('git','switch','-q','main')
    f.call('git','replace','main^{tree}','alternate^{tree}')
    for name,args in [('loose',[]),('packed',['--branch','feature']),('custom',[])]:
        if name=='packed':
            f.call('git','pack-refs','--all')
        if name=='custom':
            f.call('git','replace','-d','main^{tree}')
            f.env['GIT_REPLACE_REF_BASE']='refs/custom/'
            f.call('git','replace','main^{tree}','alternate^{tree}')
            f.call('git','pack-refs','--all')
        root=Path(f.bw('new',name,*args).stdout.strip())
        assert (root/'added').read_text()=='replacement' and not (f.repo/'added').exists()
        assert not f.call('git','status','--porcelain',cwd=root).stdout


def shallow_review(f):
    f.call('git','switch','-qc','feature')
    (f.repo/'added').write_text('committed')
    f.call('git','add','added')
    f.call('git','commit','-qm','feature')
    f.call('git','switch','-q','main')
    f.call('git','commit','--allow-empty','-qm','base')
    repo=f.lab/'limited'
    f.call('git','clone','--quiet','--depth=1','--no-single-branch',f.repo.as_uri(),repo)
    f.call('git','branch','feature','origin/feature',cwd=repo)
    assert f.call('git','merge-base','HEAD','feature',cwd=repo,ok=False).returncode==1
    args=['new','feature','--branch','feature']
    assert 'No review base in shallow history' in f.bw(*args,cwd=repo,ok=False).stderr
    assert f.call('git','worktree','list','--porcelain',cwd=repo).stdout.count('worktree ')==1
    f.call('git','fetch','--quiet','--unshallow',cwd=repo)
    f.bw(*args,cwd=repo)
    assert 'added' in f.bw('review','feature',cwd=repo).stdout


def identical_recovery(f):
    import shutil
    common=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-qc','feature')
    f.call('git','commit','--allow-empty','-qm','feature')
    selected=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','branch','clean-again')
    f.call('git','switch','-q','main')
    f.call('git','commit','--allow-empty','-qm','base')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'],FAULT='yes')
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -e
case "$FAULT:$*" in
    yes:*"worktree add "*"--no-checkout"*) "$REAL_GIT" "$@"; exit 58 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    f.bw('new','feature','--branch','feature',ok=False)
    f.env.pop('FAULT')
    slot=f.store/'feature'
    assert (slot/'git-source').read_text()==selected and (slot/'starting').read_text()==common
    assert not (slot/'base').exists()
    root=Path(f.bw('recover','feature','--idle').stdout.strip())
    assert (slot/'base').read_text()==common
    assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==selected
    assert not f.call('git','status','--porcelain',cwd=root).stdout
    source=f.repo/'build.js'
    contents=source.read_bytes()
    source.write_text('staged')
    f.call('git','add','build.js')
    source.write_text('private')
    index=(f.repo/'.git/index').read_bytes()
    second=Path(f.bw('new','clean-again','--branch','clean-again').stdout.strip())
    assert (second/'build.js').read_bytes()==contents and (second.parent/'base').read_text()==common
    assert not f.call('git','status','--porcelain',cwd=second).stdout
    assert source.read_text()=='private' and (f.repo/'.git/index').read_bytes()==index


def combined_lookup(f):
    import shutil
    common=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-qc','topic/One')
    (f.repo/'only-here').write_text('topic')
    f.call('git','add','only-here')
    f.call('git','commit','-qm','feature')
    tip=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','branch','topic/Two')
    f.call('git','branch','topic/Three')
    f.call('git','switch','-q','main')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'],PINNED=tip)
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
case "$*" in
  *"rev-parse --show-toplevel --revs-only refs/heads/$BRANCH $PINNED^{commit} $PINNED^{tree} HEAD HEAD^{tree}")
    touch "$HOME/combined"
    case "$FAULT" in
      drift) "$REAL_GIT" -C "$2" update-ref "refs/heads/$BRANCH" HEAD ;;
      alias) "$REAL_GIT" -C "$2" symbolic-ref "refs/heads/$BRANCH" refs/heads/topic/One ;;
      truncated) printf '%s\\n%s\\n%s\\n' "$2" "$PINNED" "$PINNED"; exit 0 ;;
      nohead) "$REAL_GIT" "$@" | head -4; exit 0 ;;
      extra) "$REAL_GIT" "$@"; echo unexpected; exit 0 ;;
      fail) exit 61 ;;
    esac ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for name,mode in [('topic/One','fail'),('topic/One','truncated'),('topic/One','nohead'),('topic/One','extra'),('topic/Two','drift'),('topic/Three','alias')]:
        if mode=='drift':f.call('git','pack-refs','--all')
        f.env.update(BRANCH=name,FAULT=mode)
        f.bw('new',name,'--branch',name,ok=False)
        assert (f.lab/'combined').exists()
        (f.lab/'combined').unlink()
        assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==1
        assert not (f.repo/'only-here').exists() and not status(f)
    f.env.update(BRANCH='topic/One',FAULT='')
    root=Path(f.bw('new','topic/One','--branch','topic/One').stdout.strip())
    assert (f.lab/'combined').exists() and (root/'only-here').read_text()=='topic'
    assert (root.parent/'base').read_text()==common
    assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==tip
    assert not f.call('git','status','--porcelain',cwd=root).stdout
    assert 'only-here' in f.bw('review','topic/One').stdout


def selected_unborn(f):
    common=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','branch','topic/One')
    f.call('git','branch','topic/Two')
    f.call('git','switch','--orphan','waiting')
    for name in ['topic/One','topic/Two']:
        if name.endswith('Two'):f.call('git','pack-refs','--all')
        root=Path(f.bw('new',name,'--branch',name).stdout.strip())
        assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==common
        assert f.call('git','branch','--show-current',cwd=root).stdout.strip()==name
        assert (root.parent/'base').read_text()==common
        assert not f.call('git','status','--porcelain',cwd=root).stdout
        f.call('git','rev-parse','--verify','HEAD',ok=False)
        assert f.call('git','symbolic-ref','HEAD').stdout.strip()=='refs/heads/waiting'


def preserved_times(f):
    # Build tools and archive extractors can restore the original file times.
    target=f.repo/'tracked'
    target.write_bytes(b'source')
    os.utime(target,(940000000,940000000))
    f.call('git','add','tracked')
    f.call('git','commit','-qm','source')
    root=f.new('desk')
    path=root/'tracked'
    def git(*args):return f.call('git',*args,cwd=root).stdout.strip()
    admin=Path(git('rev-parse','--absolute-git-dir'))
    git('config','core.trustctime','false')
    git('config','core.checkStat','minimal')
    git('config','diff.autoRefreshIndex','false')
    for layout in ['2','4','split']:
        if layout=='split':git('update-index','--split-index')
        else:git('update-index','--index-version',layout)
        assert status(f)['desk']['state']=='clean'
        stamp=path.stat()
        index=(admin/'index').read_bytes()
        path.write_bytes(b'edited')
        os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        assert status(f)['desk']['state'] in ('dirty','inspect')
        for flags in [[],['--confirm']]:
            f.bw('remove','desk',*flags,ok=False)
            assert path.read_bytes()==b'edited'
            assert (admin/'index').read_bytes()==index
            assert not list(admin.glob('bloodwork-check-*'))
        path.write_bytes(b'source')
        assert status(f)['desk']['state']=='clean'
    f.bw('remove','desk','--confirm')
    assert not root.exists() and target.read_bytes()==b'source'


def preserved_merge(f):
    target=f.repo/'tracked'
    target.write_bytes(b'source')
    os.utime(target,(940000000,940000000))
    f.call('git','add','tracked')
    f.call('git','commit','-qm','source')
    root=f.new('desk')
    private=root/'tracked'
    private.write_bytes(b'commit')
    os.utime(private,(941000000,941000000))
    f.call('git','commit','-qam','feature',cwd=root)
    f.call('git','config','core.trustctime','false')
    f.call('git','config','core.checkStat','minimal')
    f.call('git','config','diff.autoRefreshIndex','false')
    main=f.call('git','rev-parse','HEAD').stdout
    for path in (target,private):
        original=path.read_bytes()
        stamp=path.stat()
        path.write_bytes(b'edited')
        os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        f.bw('merge','desk',ok=False)
        assert path.read_bytes()==b'edited' and f.call('git','rev-parse','HEAD').stdout==main
        path.write_bytes(original)
    f.bw('merge','desk')
    assert target.read_bytes()==private.read_bytes()==b'commit'


def repeated_merge(f):
    root=f.new('topic')
    f.call('git','config','core.ignoreStat','true')
    for i in range(2):
        text=f'example {i}'
        (root/'build.js').write_text(text)
        f.call('git','-c','core.ignoreStat=false','commit','-qam','update',cwd=root)
        f.bw('merge','topic')
        assert (f.repo/'build.js').read_text()==text
        assert f.call('git','ls-files','-v','build.js').stdout=='H build.js\n'
        assert f.call('git','config','core.ignoreStat').stdout.strip()=='true'


def checkout_settings(f):
    for i in range(18):(f.repo/str(i)).write_text('source')
    f.call('git','add','.')
    f.call('git','commit','-qm','source')
    (f.repo/'2').write_text('private')
    f.call('git','config','core.ignoreStat','true')
    root=f.new('repair')
    assert (root/'2').read_text()=='source' and (f.repo/'2').read_text()=='private'
    assert status(f)['repair']['state']=='clean'
    f.bw('remove','repair','--confirm')
    f.call('git','config','core.ignoreStat','false')
    (f.repo/'link').symlink_to('1')
    f.call('git','add','link')
    f.call('git','commit','-qm','symlink')
    f.call('git','branch','topic')
    f.call('git','config','core.ignoreStat','true')
    root=Path(f.bw('new','topic','--branch','topic').stdout.strip())
    assert (root/'link').is_symlink() and (root/'link').read_text()=='source'
    assert status(f)['topic']['state']=='clean'
    f.bw('remove','topic','--confirm')
    assert f.call('git','config','core.ignoreStat').stdout.strip()=='true'


def tracked_links(f):
    # One committed link must not make a selected revision copy every file.
    src=f.repo/'src'
    (src/'deep').mkdir(parents=True)
    for i in range(300):(src/f'file-{i}').write_text(str(i))
    (src/'deep/only').write_text('kept')
    (f.repo/'top').symlink_to('src/file-1')
    (src/'folder').symlink_to('deep')
    f.call('git','add','.')
    f.call('git','commit','-qm','links')
    f.call('git','branch','topic/same')
    f.call('git','switch','-qc','topic/next')
    (src/'file-2').write_text('next')
    f.call('git','commit','-qam','next')
    f.call('git','switch','-q','main')
    # Timestamps in the same tick as the index need Git's content check.
    time.sleep(1.1)
    f.call('git','update-index','--refresh')
    (f.repo/'.git/index').touch()
    def check(name,args,text='2',cloned=True):
        root=Path(f.bw('new',name,*args).stdout.strip())
        assert (root.parent/'files').is_dir()==cloned,name
        assert os.readlink(root/'top')=='src/file-1' and os.readlink(root/'src/folder')=='deep'
        assert (root/'src/folder/only').read_text()=='kept' and (root/'src/file-2').read_text()==text
        assert f.call('git','status','--porcelain',cwd=root).stdout==''
        f.call('git','diff-index','--quiet','HEAD','--',cwd=root)
        (root/'top').unlink()
        assert f.call('git','status','--porcelain',cwd=root).stdout.strip()=='D top'
    check('plain',[])
    check('tip',['--from','HEAD'])
    check('branch',['--branch','topic/same'])
    check('next',['--from','topic/next'],'next')
    # Local edits and extra files stay behind while links are still shared.
    (src/'file-3').write_text('private')
    (src/'secret').write_text('private')
    check('dirty',['--from','HEAD'])
    assert not (f.store/'dirty/project/src/secret').exists()
    assert (f.store/'dirty/project/src/file-3').read_text()=='3'
    (src/'file-3').write_text('3')
    (src/'secret').unlink()
    f.call('git','update-index','--refresh')
    # A changed or missing link needs Git, and the source edit stays local.
    (f.repo/'top').unlink()
    (f.repo/'top').symlink_to('src/file-4')
    check('changed',['--from','HEAD'],cloned=False)
    (f.repo/'top').unlink()
    root=Path(f.bw('new','missing','--from','HEAD').stdout.strip())
    assert os.readlink(root/'top')=='src/file-1' and not (root.parent/'files').exists()
    f.call('git','checkout','--','top')
    # A tracked directory replaced by a link must never be cloned as one.
    (src/'deep').rename(f.lab/'moved')
    (src/'deep').symlink_to(f.lab/'moved')
    root=Path(f.bw('new','replaced','--from','HEAD').stdout.strip())
    assert not (root/'src/deep').is_symlink() and (root/'src/deep/only').read_text()=='kept'
    assert not (root.parent/'files').exists()


def wide_delta(f):
    # A source that is many commits behind still shares its unchanged files.
    src=f.repo/'src'
    src.mkdir()
    for i in range(2800):(src/f'a-longer-file-name-{i}').write_text(str(i))
    f.call('git','add','.')
    f.call('git','commit','-qm','wide')
    f.call('git','switch','-qc','topic/wide')
    for i in range(650):(src/f'a-longer-file-name-{i}').write_text('changed')
    f.call('git','commit','-qam','many changes')
    raw=f.call('git','diff-tree','-r','--raw','--no-renames','-z','main','topic/wide').stdout
    assert len(raw)>65536
    f.call('git','switch','-q','main')
    time.sleep(1.1)
    (f.repo/'.git/index').touch()
    root=Path(f.bw('new','wide','--from','topic/wide').stdout.strip())
    assert (root.parent/'files').is_dir()
    assert (root/'src/a-longer-file-name-649').read_text()=='changed'
    assert (root/'src/a-longer-file-name-650').read_text()=='650'
    assert f.call('git','status','--porcelain',cwd=root).stdout==''


def outside_links(f):
    # Sharing contained links must not admit one that leaves the repository.
    (f.lab/'target').write_text('outside')
    (f.repo/'out').symlink_to('../target')
    f.call('git','add','out')
    f.call('git','commit','-qm','outside')
    time.sleep(1.1)
    (f.repo/'.git/index').touch()
    for name,args in [('plain',[]),('picked',['--from','HEAD'])]:
        f.bw('new',name,*args,ok=False)
        assert not os.path.lexists(f.store/name/'project/out')


def hidden_status(f):
    root=f.new('desk')
    def git(*args):return f.call('git',*args,cwd=root).stdout.strip()
    file=root/'build.js'
    original=file.read_bytes()
    index=Path(git('rev-parse','--absolute-git-dir'))/'index'
    for layout in ['2','4','split']:
        if layout=='split':git('update-index','--split-index')
        else:git('update-index','--index-version',layout)
        assert status(f)['desk']['state']=='clean'
        for kind in ['assume-unchanged','skip-worktree']:
            git('update-index','--'+kind,'build.js')
            file.write_bytes(b'X'*len(original))
            assert not git('status','--porcelain')
            before=index.read_bytes()
            assert status(f)['desk']['state']=='inspect'
            assert index.read_bytes()==before and file.read_bytes()==b'X'*len(original)
            f.bw('remove','desk','--confirm',ok=False)
            file.write_bytes(original)
            git('update-index','--no-'+kind,'build.js')
            assert status(f)['desk']['state']=='clean'
    git('update-index','--no-split-index')
    git('config','core.filemode','false')
    file.chmod(0o755)
    assert not git('status','--porcelain')
    assert status(f)['desk']['state']=='dirty'
    file.chmod(0o644)
    monitor=f.lab/'monitor'
    monitor.write_text('#!/bin/sh\ntouch "$HOME/monitor-ran"\nexit 1\n')
    monitor.chmod(0o755)
    git('config','core.fsmonitor',monitor)
    assert status(f)['desk']['state']=='clean'
    assert not (f.lab/'monitor-ran').exists()


def operation_status(f):
    root=f.new('desk')
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
    oid=f.call('git','rev-parse','HEAD',cwd=root).stdout
    f.call('git','worktree','lock','--reason','in use',root)
    assert status(f)['desk']['state']=='inspect'
    f.call('git','worktree','unlock',root)
    for marker in ['HEAD.lock','index.lock','MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD','BISECT_START',
                   'rebase-apply','rebase-merge','sequencer']:
        path=admin/marker
        assert not path.exists()
        folder=marker in ('rebase-apply','rebase-merge','sequencer')
        if folder:path.mkdir()
        else:path.write_text(oid)
        row=status(f)['desk']
        assert row['state']=='inspect' and row['branch']=='desk',(marker,row)
        if folder:path.rmdir()
        else:
            assert path.read_text()==oid
            path.unlink()
    assert status(f)['desk']['state']=='clean'
    for record in [root.parent/'base',admin/'gitdir']:
        saved=record.read_bytes()
        record.write_text('wrong')
        assert status(f)['desk']['state']=='inspect'
        for cmd in ['path','ready','new','review']:
            f.bw(cmd,'desk',ok=False)
        assert record.read_text()=='wrong' and not (root/'node_modules').exists()
        record.write_bytes(saved)
    assert f.bw('path','desk').stdout.strip()==str(root)
    assert status(f)['desk']['state']=='clean'


def status_drift(f):
    import shutil
    root=f.new('desk')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
  *" status --porcelain=v2 "*)
    "$REAL_GIT" "$@"
    echo 'private' > "$2/added"
    "$REAL_GIT" -C "$2" add added
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    assert status(f)['desk']['state']=='inspect'
    shim.unlink()
    assert f.call('git','show',':added',cwd=root).stdout=='private\n'
    assert status(f)['desk']['state']=='dirty'
    assert not (f.repo/'added').exists()


def path_readers(f):
    import fcntl
    import shutil
    root=f.new('desk')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
  *"rev-parse --path-format=absolute --git-common-dir --show-toplevel --symbolic-full-name --verify HEAD")
    touch "$HOME/reader-$$"
    for i in $(seq 1 1000); do
        if test -f "$HOME/release"; then exec "$REAL_GIT" "$@"; fi
        sleep .02
    done
    exit 99 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    with ThreadPoolExecutor(6) as pool:
        jobs=[pool.submit(f.bw,'path','desk') for _ in range(6)]
        try:
            end=time.monotonic()+7
            while len(list(f.lab.glob('reader-*')))<len(jobs):
                assert not any(j.done() for j in jobs) and time.monotonic()<end
                time.sleep(.01)
            assert status(f)['desk']['state']=='clean'
            assert 'busy' in f.bw('remove','desk','--confirm',ok=False).stderr
            assert 'busy' in f.bw('ready','desk',ok=False).stderr
        finally:(f.lab/'release').touch()
        for job in jobs:assert job.result().stdout.strip()==str(root)
    # Finishing an interrupted publication must still require exclusivity.
    marker=root.parent/'git-checkout'
    marker.write_text(f.call('git','rev-parse','HEAD',cwd=root).stdout+'desk')
    with (f.store/'.desk.lock').open('r') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        assert 'busy' in f.bw('path','desk',ok=False).stderr
        assert marker.is_file()
    assert f.bw('path','desk').stdout.strip()==str(root) and not marker.exists()
    f.bw('remove','desk','--confirm')


def list_failure(f):
    import shutil
    root=f.new('desk')
    expected=f.call('git','worktree','list').stdout
    assert f.bw('list',cwd=root).stdout==expected
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$FAULT:$3" in
  root:rev-parse) exit 52 ;;
  list:worktree) echo partial; exit 53 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for fault in ('root','list'):
        f.env['FAULT']=fault
        assert not f.bw('list',ok=False).stdout
    f.env['FAULT']='none'
    assert f.bw('list').stdout==expected


def pending_pick(f):
    import shutil
    f.call('git','refs','migrate','--ref-format=reftable')
    # A root ref can appear after porcelain has reported a clean tree,
    # without a sequencer directory or a change to HEAD or the index.
    root=f.new('during')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
  *" status --porcelain=v2 "*)
    "$REAL_GIT" "$@"
    exec "$REAL_GIT" -C "$2" update-ref CHERRY_PICK_HEAD HEAD ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    assert status(f)['during']['state']=='inspect'
    shim.unlink()
    assert 'CHERRY_PICK_HEAD' in f.bw('remove','during','--confirm',ok=False).stderr
    f.call('git','update-ref','-d','CHERRY_PICK_HEAD',cwd=root)
    f.bw('remove','during','--confirm')
    for operation,ref in [('cherry-pick','CHERRY_PICK_HEAD'),('revert','REVERT_HEAD')]:
        root=f.new(operation)
        if operation=='cherry-pick':
            (f.repo/'build.js').write_text('conflicting main')
            f.call('git','commit','-qam','change')
        (root/'build.js').write_text('ours')
        f.call('git','commit','-qam','ours',cwd=root)
        f.call('git',operation,'main',cwd=root,ok=False)
        f.call('git','checkout','--ours','build.js',cwd=root)
        f.call('git','add','build.js',cwd=root)
        assert not f.call('git','status','--porcelain',cwd=root).stdout
        expected=f.call('git','rev-parse','--verify',ref,cwd=root).stdout
        assert status(f)[operation]['state']=='inspect'
        for flags in [[],['--confirm']]:
            assert ref in f.bw('remove',operation,*flags,ok=False).stderr
            assert f.call('git','rev-parse','--verify',ref,cwd=root).stdout==expected
        assert (root/'build.js').read_text()=='ours'
        f.call('git',operation,'--abort',cwd=root)
        assert status(f)[operation]['state']=='clean'
        f.bw('remove',operation,'--confirm')


def hidden_submodule(f):
    root=f.new('desk')
    source=f.lab/'local'
    f.call('git','clone','--quiet',f.repo,source)
    f.call('git','-c','protocol.file.allow=always','submodule','add','--quiet',source,'nested',cwd=root)
    f.call('git','commit','-qm','module',cwd=root)
    f.call('git','update-index','--assume-unchanged','build.js',cwd=root/'nested')
    (root/'nested/build.js').write_text('private module edit')
    assert not f.call('git','status','--porcelain',cwd=root).stdout
    for version in ['2','4']:
        f.call('git','update-index','--index-version',version,cwd=root)
        assert status(f)['desk']['state']=='inspect'
        f.bw('remove','desk','--confirm',ok=False)
    assert (root/'nested/build.js').read_text()=='private module edit'


def status_head(f):
    import shutil
    root=f.new('desk')
    (root/'added').write_text('workspace')
    f.call('git','add','added',cwd=root)
    f.call('git','commit','-qm','move',cwd=root)
    f.call('git','config','core.filemode','false')
    (root/'build.js').chmod(0o755)
    assert ' M build.js' in f.bw('review','desk').stdout
    source=f.call('git','rev-parse','HEAD').stdout.strip()
    f.bw('merge','desk',ok=False)
    assert f.call('git','rev-parse','HEAD').stdout.strip()==source
    (root/'build.js').chmod(0o644)
    (f.repo/'build.js').chmod(0o755)
    f.bw('merge','desk',ok=False)
    assert f.call('git','rev-parse','HEAD').stdout.strip()==source
    assert (f.repo/'build.js').stat().st_mode & 0o111
    (f.repo/'build.js').chmod(0o644)
    f.call('git','pack-refs','--all')
    assert status(f)['desk']['state']=='clean'
    index=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())/'index'
    snapshot=index.read_bytes()
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'],SOURCE=source)
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
  *" status --porcelain=v2 "*)
    "$REAL_GIT" "$@"
    "$REAL_GIT" -C "$2" update-ref HEAD "$SOURCE"
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    row=status(f)['desk']
    assert row['state']=='inspect' and row['branch']=='desk' and row['path']==str(root)
    assert row['packages']!='unknown'
    shim.unlink()
    assert index.read_bytes()==snapshot and (root/'added').read_text()=='workspace'
    assert status(f)['desk']['state']=='dirty'


def matching_tip(f):
    f.call('git','branch','feature/packed')
    f.call('git','pack-refs','--all')
    tip=f.call('git','rev-parse','HEAD').stdout.strip()
    (f.repo/'.env').write_text('do not copy')
    first=Path(f.bw('new','first','--branch','feature/packed').stdout.strip())
    second=Path(f.bw('new','second','--from',tip).stdout.strip())
    for path in [first,second]:
        assert (path.parent/'files').is_dir() and not list((path.parent/'files').iterdir())
        assert not (path/'.env').exists() and not (path/'node_modules').exists()
        assert f.call('git','rev-parse','HEAD',cwd=path).stdout.strip()==tip
        assert f.call('git','status','--porcelain',cwd=path).stdout==''
    f.bw('new','duplicate','--branch','feature/packed',ok=False)
    assert not (f.store/'duplicate').exists()
    f.bw('remove','first','--confirm')
    f.bw('remove','second','--confirm')
    normal=f.new('normal')
    f.bw('remove','normal','--confirm')
    assert not normal.exists() and not list(f.store.glob('.interrupted-*'))
    preserved=f.new('preserve')
    (preserved.parent/'files/note').write_text('saved')
    f.bw('remove','preserve','--confirm')
    assert next(f.store.glob('.interrupted-*/files/note')).read_text()=='saved'
    # Matching HEAD cannot admit unstaged or staged data from the original.
    committed=(f.repo/'build.js').read_bytes()
    (f.repo/'build.js').write_text('local')
    for name in ['unstaged','staged','hidden']:
        if name=='staged':
            f.call('git','add','build.js')
        if name=='hidden':
            f.call('git','restore','--staged','build.js')
            f.call('git','update-index','--assume-unchanged','build.js')
        root=Path(f.bw('new',name,'--branch','feature/packed').stdout.strip())
        assert (root/'build.js').read_bytes()==committed
        assert (f.repo/'build.js').read_text()=='local'
        f.bw('remove',name,'--confirm')
    f.call('git','update-index','--no-assume-unchanged','build.js')
    f.call('git','restore','build.js')
    f.call('git','switch','--orphan','empty')
    root=Path(f.bw('new','existing','--branch','feature/packed').stdout.strip())
    assert (root/'build.js').read_bytes()==committed


def checkout_drift(f):
    f.call('git','branch','feature/expected')
    f.call('git','branch','feature/swapped')
    hook=f.repo/'.git/hooks/post-checkout'
    hook.write_text('#!/bin/sh\ngit symbolic-ref HEAD refs/heads/feature/swapped\n')
    hook.chmod(0o755)
    f.bw('ready','moved','--branch','feature/expected',ok=False)
    slot=f.store/'moved'
    assert not (slot/'base').exists() and not (slot/'project/node_modules').exists()
    f.bw('recover','moved','--idle',ok=False)
    assert f.call('git','branch','--show-current',cwd=slot/'project').stdout.strip()=='feature/swapped'
    assert status(f)['moved']['state']=='interrupted'


def divergent_branch(f):
    src=f.repo/'src'
    src.mkdir()
    for i in range(120):
        (src/f'file-{i}').write_text(str(i))
    f.call('git','add','src')
    f.call('git','commit','-qm','base')
    base=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-qc','topic/change')
    (src/'file-1').write_text('changed')
    (src/'file-2').unlink()
    (src/'file-3').chmod(0o755)
    (src/'file-4').rename(src/'four\nnotes')
    (src/'file-5').unlink()
    (src/'file-5').mkdir()
    (src/'file-5/child').write_text('nested')
    (src/'add').write_text('new')
    f.call('git','add','src')
    f.call('git','commit','-qm','changes')
    tip=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','switch','-qc','topic/link')
    (src/'link').symlink_to('file-1')
    f.call('git','add','src/link')
    f.call('git','commit','-qm','link')
    f.call('git','switch','-q','main')
    (src/'secret').write_text('private')
    for name,selector,rev in [('work','--branch','topic/change'),('copy','--from',tip)]:
        root=Path(f.bw('new',name,selector,rev).stdout.strip())
        assert (root.parent/'files').is_dir()
        assert (root.parent/'base').read_text()==(base if name=='work' else tip)
        assert f.call('git','status','--porcelain',cwd=root).stdout==''
        assert (root/'src/file-1').read_text()=='changed'
        assert (root/'src/four\nnotes').read_text()=='4'
        assert os.access(root/'src/file-3',os.X_OK)
        assert (root/'src/add').read_text()=='new' and not (root/'src/secret').exists()
        assert (src/'file-1').read_text()=='1' and (src/'file-5').is_file()
        f.bw('remove',name,'--confirm')
    assert not list(f.store.glob('.interrupted-*'))
    # A symlink that differs between the commits requires the full Git path.
    other=Path(f.bw('new','link','--branch','topic/link').stdout.strip())
    assert (other/'src/link').is_symlink() and not (other.parent/'files').exists()
    assert (other/'src/link').read_text()=='changed'
    assert (src/'secret').read_text()=='private'


def hook_invalidation(f):
    for n in range(64):
        (f.repo/f'node_modules/pkg{n}').mkdir()
    f.call('git','branch','feature/late')
    # Wait for a preflight cache, then introduce an escaping link in a
    # nested package. Hydration must see the change and withhold the tree.
    hook=f.repo/'.git/hooks/post-checkout'
    hook.write_text("""#!/bin/sh
set -e
i=0
while test ! -f ../../.layout-v2; do
    i=$((i+1))
    test "$i" -lt 400
    sleep .01
done
ln -s ../../.. "$HOME/demo ü/node_modules/pkg62/escape"
""")
    hook.chmod(0o755)
    f.bw('ready','late','--branch','feature/late',ok=False)
    root=f.store/'late/project'
    link=f.repo/'node_modules/pkg62/escape'
    assert link.is_symlink() and (root.parent/'base').is_file()
    assert not os.path.lexists(root/'node_modules')
    link.unlink()
    assert f.bw('ready','late').stdout.strip()==str(root)
    assert (root/'node_modules/pkg62').is_dir()


def hook_environment(f):
    other=f.lab/'other'
    f.call('git','init','-q',other)
    hook=f.repo/'.git/hooks/post-checkout'
    hook.write_text("""#!/bin/sh
set -e
git diff --exit-code
git diff --cached --exit-code
test -f build.js
mkdir inside
(cd inside && git rev-parse --show-toplevel) >> "$HOME/roots"
git -C "$HOME/other" rev-parse --show-toplevel >> "$HOME/roots"
rmdir inside
echo "$@" >> "$HOME/calls"
""")
    hook.chmod(0o755)
    tip=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','branch','feature/native')
    paths=[f.new('plain'),Path(f.bw('new','selected','--branch','feature/native').stdout.strip()),
           Path(f.bw('new','copy','--from',tip).stdout.strip())]
    assert (f.lab/'roots').read_text().splitlines()==[str(r) for p in paths for r in (p,other)]
    assert (f.lab/'calls').read_text().splitlines()==[f"{'0'*len(tip)} {tip} 1"]*3


def transfer_recovery(f):
    import shutil
    # A Git shim returns a failure at precise process boundaries in an
    # isolated repo. Leave the real registration and index on disk.
    (f.repo/'package-lock.json').write_text('{}')
    src=f.repo/'lib'
    src.mkdir()
    for i in range(32):
        (src/str(i)).write_text('source')
    f.call('git','add','lib','package-lock.json')
    f.call('git','commit','-qm','source')
    f.call('git','switch','-qc','topic/update')
    (src/'1').write_text('selected')
    f.call('git','commit','-qam','change')
    f.call('git','switch','-q','main')
    shim=f.lab/'shim'
    shim.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['PATH']=str(shim)+':'+f.env['PATH']
    wrapper=shim/'git'
    wrapper.write_text("""#!/bin/sh
set -e
case "$POINT:$*" in
  register:*"worktree add "*"--no-checkout"*|after:*"read-tree -m -u "*)
    "$REAL_GIT" "$@"
    exit 54 ;;
  before:*"read-tree -m -u "*) exit 55 ;;
  drift:*"read-tree -m -u "*)
    "$REAL_GIT" "$@"
    "$REAL_GIT" update-ref refs/heads/drift refs/heads/main
    exit 0 ;;
  extra:*"worktree add "*"--no-checkout"*)
    "$REAL_GIT" "$@"
    echo local > "$HOME/.demo ü.bloodwork/extra/files/lib/.env"
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    wrapper.chmod(0o755)
    # Advance the registered branch after updating its index. The final
    # tip check must still reject publication even if both diffs pass.
    f.env['POINT']='drift'
    f.bw('new','drift','--from','topic/update',ok=False)
    f.env.pop('POINT')
    drift=f.store/'drift'
    assert not (drift/'base').exists() and (drift/'git-source').is_file()
    assert (drift/'project/lib/1').read_text()=='selected'
    f.bw('recover','drift','--idle',ok=False)
    for point in ('register','extra','before','after'):
        rev='HEAD' if point in ('register','extra') else 'topic/update'
        f.env['POINT']=point
        f.bw('new',point,'--from',rev,ok=False)
        f.env.pop('POINT')
        slot=f.store/point
        root=slot/'project'
        assert (slot/'git-source').exists() and not (slot/'base').exists()
        assert status(f)[point]['state']=='interrupted'
        if point=='register':
            # Simulate one completed rename and a tracked edit before retry.
            (slot/'files/lib').rename(root/'lib')
            (root/'lib/2').write_text('private')
            f.bw('recover',point,'--idle',ok=False)
            assert (root/'lib/2').read_text()=='private'
            (root/'lib/2').write_text('source')
        if point=='extra':
            f.bw('recover',point,'--idle',ok=False)
            assert (root/'lib/.env').read_text()=='local\n'
            (root/'lib/.env').unlink()
        if point=='before':
            file=root/'lib/1'
            stamp=file.stat()
            f.call('git','config','core.trustctime','false')
            file.write_text('edited')
            os.utime(file,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            f.bw('recover',point,'--idle',ok=False)
            assert file.read_text()=='edited' and not (slot/'base').exists()
            file.write_text('source')
            f.call('git','config','--unset','core.trustctime')
            (root/'local').write_text('preserved')
            f.call('git','add','local',cwd=root)
            f.bw('recover',point,'--idle',ok=False)
            assert f.call('git','show',':local',cwd=root).stdout=='preserved'
            f.call('git','rm','--cached','local',cwd=root)
            (root/'local').unlink()
        f.bw('recover',point,'--idle')
        assert not (slot/'git-source').exists() and not (slot/'git-checkout').exists()
        assert (slot/'origin/package-lock.json').read_text()=='{}'
        assert (root/'lib/1').read_text()==('source' if rev=='HEAD' else 'selected')
        assert f.bw('ready',point).stdout.strip()==str(root)
        assert (root/'node_modules/dep0/index.js').is_file()
        f.bw('remove',point,'--discard-packages','--confirm')
    assert not list(f.store.glob('.interrupted-*'))


def converted_checkout(f):
    # Git allows an unnormalised historical blob under a text rule.
    # Compare its actual bytes and status with native worktree add.
    (f.repo/'.gitattributes').write_text('*.txt text eol=lf\n')
    for i in range(16):
        (f.repo/f'f{i}').write_text('base')
    f.call('git','add','.')
    f.call('git','commit','-qm','rules')
    f.call('git','switch','-qc','topic/crlf')
    (f.repo/'raw.txt').write_bytes(b'raw\r\n')
    oid=f.call('git','hash-object','-w','--no-filters','raw.txt').stdout.strip()
    f.call('git','update-index','--add','--cacheinfo','100644,'+oid+',raw.txt')
    f.call('git','commit','-qm','raw')
    f.call('git','switch','-q','--discard-changes','main')
    native=f.lab/'native'
    f.call('git','worktree','add','-q','-b','native',native,'topic/crlf')
    root=Path(f.bw('new','crlf','--branch','topic/crlf').stdout.strip())
    assert (root/'raw.txt').read_bytes()==(native/'raw.txt').read_bytes()
    assert f.call('git','status','--porcelain',cwd=root).stdout==f.call('git','status','--porcelain',cwd=native).stdout


def ordinary_tools(f):
    f.call('git','branch','feature/writable')
    root=Path(f.bw('ready','desk','--branch','feature/writable').stdout.strip())
    assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='feature/writable'
    assert f.bw('path','desk').stdout.strip()==str(root)
    f.call('node','-e','require("fs").writeFileSync("node_modules/dep0/index.js","module.exports=42")',cwd=root)
    assert f.call('node','-p','require("dep0")',cwd=root).stdout.strip()=='42'
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
    f.call('sh','-c','echo private > note',cwd=root)
    f.call('git','add','note',cwd=root)
    assert f.call('git','diff','--cached','--name-only',cwd=root).stdout.strip()=='note'
    assert not (f.repo/'note').exists()
    assert status(f)['desk']['state']=='dirty'
    f.bw('remove','desk','--discard-packages','--confirm',ok=False)
    assert (root/'note').read_text()=='private\n'
    f.bw('exec','ghost','--','true',ok=False)
    f.bw('shell','ghost',ok=False)
    assert not (f.store/'ghost').exists()



def inside_checkout(f):
    sub=f.repo/'source tree'
    sub.mkdir()
    root=Path(f.bw('new','desk',cwd=sub).stdout.strip())
    assert root==f.store/'desk/project'
    other=f.new('other')
    (root/'folder').mkdir()
    for path in (sub,root,root/'folder'):
        assert f.bw('path','other',cwd=path).stdout.strip()==str(other)
        assert '[desk]' in f.bw('list',cwd=path).stdout
        assert [w['name'] for w in json.loads(f.bw('status','--json',cwd=path).stdout)]==['desk','other']
    assert f.bw('ready','desk',cwd=root/'folder').stdout.strip()==str(root)
    f.bw('review','desk',cwd=root)
    f.bw('usage','desk',cwd=root)
    for args in [('new','unexpected'),('merge','desk'),('ready','other'),('remove','other','--confirm'),('ready','desk','--from','HEAD')]:
        assert 'main checkout' in f.bw(*args,cwd=root,ok=False).stderr
    assert not (f.store/'unexpected').exists() and other.is_dir()
    native=f.lab/'outside'
    f.call('git','worktree','add','-qb','outside',native)
    f.bw('path','desk',cwd=native,ok=False)
    f.bw('new','unexpected',cwd=native,ok=False)
    assert not (f.store/'unexpected').exists()
    f.call('git','init','-qb','nested',cwd=sub)
    assert json.loads(f.bw('status','--json',cwd=sub).stdout)==[]


def changed_branch(f):
    root=f.new('desk')
    f.call('git','switch','-qc','topic/actual',cwd=root)
    row=json.loads(f.bw('status','--json',cwd=root).stdout)[0]
    assert (row['state'],row['branch'])==('inspect','topic/actual')
    for args in [('path','desk'),('ready','desk')]:
        f.bw(*args,ok=False)
    f.call('git','switch','--detach','-q',cwd=root)
    assert 'no branch checked out' in f.bw('remove','desk','--confirm',ok=False).stderr
    row=status(f)['desk']
    assert row['state']=='inspect' and row['branch']==''
    f.call('git','switch','-q','desk',cwd=root)
    assert status(f)['desk']['state']=='clean'
    f.call('git','mv','build.js','# branch.head forged',cwd=root)
    f.call('git','commit','-qm','odd name',cwd=root)
    f.call('git','mv','# branch.head forged','new\nname',cwd=root)
    row=status(f)['desk']
    assert row['state']=='dirty' and row['branch']=='desk'


def renamed_removal(f):
    def commit(root):
        (root/'work').write_text('mine')
        f.call('git','add','work',cwd=root)
        f.call('git','commit','-qm','work',cwd=root)
        return f.call('git','rev-parse','HEAD',cwd=root).stdout
    def tip(branch):return f.call('git','rev-parse','--verify','refs/heads/'+branch).stdout
    for refs in ('files','reftable'):
        if refs=='reftable':f.call('git','refs','migrate','--ref-format=reftable')
        # A renamed branch takes the only reference to its commits along.
        root=Path(f.bw('ready',refs).stdout.strip())
        f.call('git','branch','-m','topic/'+refs,cwd=root)
        head=commit(root)
        (root/'work').write_text('edited')
        assert 'pending changes' in f.bw('remove',refs,'--discard-packages','--confirm',ok=False).stderr
        f.call('git','restore','work',cwd=root)
        (root/'notes').write_text('mine')
        assert 'untracked' in f.bw('remove',refs,'--discard-packages','--confirm',ok=False).stderr
        (root/'notes').unlink()
        assert 'Keep branch topic/'+refs in f.bw('remove',refs,'--discard-packages').stdout
        assert (root/'node_modules/dep0').is_dir()
        done=f.bw('remove',refs,'--discard-packages','--confirm').stdout
        assert f'Kept branch topic/{refs}' in done and f'bw add {refs} --branch topic/{refs}' in done
        assert not root.parent.exists() and tip('topic/'+refs)==head
        # Switching leaves both branches in place.
        root=f.new('switched-'+refs)
        first=commit(root)
        f.call('git','switch','-qc','next/'+refs,'main',cwd=root)
        second=commit(root)
        f.bw('remove','switched-'+refs,'--confirm')
        assert not root.parent.exists()
        assert (tip('switched-'+refs),tip('next/'+refs))==(first,second)
        # Commits on a detached HEAD would lose their last reference.
        root=f.new('loose-'+refs)
        f.call('git','switch','-q','--detach',cwd=root)
        head=commit(root)
        assert 'no branch checked out' in f.bw('remove','loose-'+refs,'--confirm',ok=False).stderr
        assert f.call('git','rev-parse','HEAD',cwd=root).stdout==head
        f.call('git','switch','-qc','saved/'+refs,cwd=root)
        f.bw('remove','loose-'+refs,'--confirm')
        assert tip('saved/'+refs)==head


def renamed_marker(f):
    # Setup can stop between publishing the base and dropping its marker.
    root=f.new('desk')
    marker=root.parent/'git-checkout'
    saved=f.call('git','rev-parse','HEAD',cwd=root).stdout+'desk'
    f.call('git','branch','-m','topic/desk',cwd=root)
    f.call('git','commit','-qm','work','--allow-empty',cwd=root)
    marker.write_text(saved+'bad')
    f.bw('remove','desk','--confirm',ok=False)
    marker.write_text(saved)
    f.bw('path','desk',ok=False)
    assert marker.is_file() and root.is_dir()
    f.bw('remove','desk','--confirm')
    assert not root.parent.exists()
    f.call('git','rev-parse','--verify','refs/heads/topic/desk')


def renamed_rollback(f):
    # A failed or interrupted removal restores packages on the new branch.
    root=removal_fixture(f,'desk')
    f.call('git','branch','-m','topic/desk',cwd=root)
    inode=(root/'node_modules').stat().st_ino
    args=['remove','desk','--confirm','--discard-packages']
    f.env['RESPONSE']='reject'
    f.bw(*args,ok=False)
    assert (root/'node_modules').stat().st_ino==inode and not (root.parent/'.retiring').exists()
    f.env['RESPONSE']='occupied'
    f.bw(*args,ok=False)
    assert status(f)['desk']['state']=='interrupted'
    (root/'node_modules').rmdir()
    f.bw('recover','desk','--idle')
    assert (root/'node_modules').stat().st_ino==inode and not (root.parent/'.retiring').exists()
    f.env['RESPONSE']=''
    f.bw(*args)
    assert not root.parent.exists()
    f.call('git','rev-parse','--verify','refs/heads/topic/desk')


def decomposed_registration(f):
    # APFS preserves a decomposed name. Git may compose its worktree
    # argument but still use the original spelling of the common directory.
    for parent, leaf in [('normal', 'Cafe\u0301'), ('Cafe\u0301', 'normal')]:
        lab=f.lab/parent
        lab.mkdir()
        demo=Fixture(lab)
        demo.repo=demo.repo.rename(lab/leaf)
        demo.store=lab/f'.{leaf}.bloodwork'
        demo.call('git','config','core.precomposeUnicode','true')
        for relative in (False,True):
            demo.call('git','config','worktree.useRelativePaths',str(relative).lower())
            name='relative' if relative else 'absolute'
            root=Path(demo.bw('ready',name).stdout.rstrip('\n'))
            assert root==demo.store/name/'project'
            assert demo.bw('path',name,cwd=root).stdout.rstrip('\n')==str(root)
            assert status(demo)[name]['state']=='clean'
            pkg=root/'node_modules/dep0/index.js'
            pkg.write_text('mine')
            assert (demo.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
            admin=Path(demo.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.rstrip('\n'))
            link=admin/'gitdir'
            saved=link.read_bytes()
            # Even an alias of the correct directory is not Git's backlink.
            (root.parent/'alias').symlink_to(root)
            assert b'/project/.git' in saved
            link.write_bytes(saved.replace(b'/project/.git',b'/alias/.git'))
            assert status(demo)[name]['state']=='inspect'
            demo.bw('remove',name,'--discard-packages','--confirm',ok=False)
            assert pkg.read_text()=='mine'
            link.write_bytes(saved)
            (root.parent/'alias').unlink()
            demo.bw('remove',name,'--discard-packages','--confirm')
            assert not root.exists()
            demo.call('git','rev-parse','--verify','refs/heads/'+name)


def relative_registration(f):
    f.call('git','config','worktree.useRelativePaths','true')
    f.call('git','branch','(detached)')
    root=Path(f.bw('new','desk','--branch','(detached)').stdout.strip())
    row=json.loads(f.bw('status','--json',cwd=root).stdout)[0]
    assert row['branch']=='(detached)' and row['state']=='clean'
    f.call('git','switch','--detach','-q',cwd=root)
    assert status(f)['desk']['state']=='inspect'
    f.call('git','switch','-q','(detached)',cwd=root)
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
    backlink=admin/'gitdir'
    original=backlink.read_bytes()
    backlink.write_text('wrong/.git\n')
    assert status(f)['desk']['state']=='inspect'
    f.bw('path','desk',cwd=root,ok=False)
    f.bw('remove','desk','--confirm',ok=False)
    assert root.is_dir()
    backlink.write_bytes(original)
    assert f.bw('path','desk',cwd=root).stdout.strip()==str(root)
    f.bw('remove','desk','--confirm')
    assert not root.exists()
    f.call('git','rev-parse','--verify','refs/heads/(detached)')


def private_root_changes(f):
    root=Path(f.bw('ready','desk').stdout.strip())
    modules=root/'node_modules'
    kept=root.parent/'kept'
    (modules/'dep0/index.js').write_text('my edit')
    modules.rename(kept)
    assert status(f)['desk']['packages']=='missing'
    f.bw('ready','desk',ok=False)
    assert not modules.exists()
    for target in [f.repo/'node_modules',f.lab/'missing']:
        modules.symlink_to(target)
        row=status(f)['desk']
        assert row['packages']=='unsafe' and row['state']=='inspect'
        f.bw('ready','desk',ok=False)
        f.bw('run','desk','--','touch','unexpected',ok=False)
        f.bw('run','desk','--','npm','install','--offline','--ignore-scripts',ok=False)
        assert not (root/'unexpected').exists() and modules.is_symlink()
        modules.unlink()
    kept.rename(modules)
    assert status(f)['desk']['packages']=='private'
    f.bw('ready','desk')
    assert (modules/'dep0/index.js').read_text()=='my edit'
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
    f.call('npm','install','--offline','--ignore-scripts',cwd=root)
    assert status(f)['desk']['packages']=='lock-changed'
    warning=f.bw('ready','desk').stderr
    assert 'lockfile changed' in warning and 'bw run desk --' in warning
    (root.parent/'.hydrating').mkdir()
    f.bw('run','desk','--','npm','install','--offline','--ignore-scripts')
    assert status(f)['desk']['packages']=='private'
    assert status(f)['desk']['state']=='dirty'


def nested_packages(f):
    app=f.repo/'app'
    app.mkdir()
    (app/'client.js').write_text('app')
    f.call('git','add','app/client.js')
    f.call('git','commit','-qm','nested')
    (app/'node_modules').mkdir()
    (app/'node_modules/version').write_text('source')
    root=Path(f.bw('ready','nested').stdout.strip())
    assert (root/'app/node_modules/version').read_text()=='source'
    (root/'app/node_modules').rename(root.parent/'hoisted')
    f.bw('ready','nested')
    assert not (root/'app/node_modules').exists()
    marker=root.parent/'complete'
    marker.write_bytes(marker.read_bytes().split(b'\0')[0])
    f.bw('ready','nested')
    (root/'app').rename(root.parent/'kept')
    f.bw('ready','nested')
    assert not (root/'app').exists()
    (root/'app').symlink_to(app)
    assert status(f)['nested']['packages']=='unsafe'
    f.bw('ready','nested',ok=False)
    f.bw('run','nested','--','true',ok=False)
    (app/'node_modules').rename(f.lab/'app-kept')
    (f.repo/'node_modules').rename(f.lab/'top-kept')
    free=f.new('free')
    assert status(f)['free']['packages']=='none'
    (free/'node_modules').symlink_to(f.lab/'top-kept')
    f.bw('ready','free',ok=False)
    assert status(f)['free']['packages']=='unsafe'


def registration_races(f):
    import shutil
    # Stop after successful registration and change just the loose ref.
    # A matching .git file and symbolic HEAD are insufficient to publish.
    old=f.call('git','rev-parse','HEAD').stdout.strip()
    (f.repo/'note').write_text('new')
    f.call('git','add','note')
    f.call('git','commit','-qm','new tip')
    f.call('git','branch','topic/raced')
    shim=f.lab/'shim'
    shim.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['PREVIOUS']=old
    f.env['PATH']=str(shim)+':'+f.env['PATH']
    wrapper=shim/'git'
    wrapper.write_text("""#!/bin/sh
set -e
case "$*" in
  *"worktree add "*"--no-checkout"*)
    "$REAL_GIT" "$@"
    "$REAL_GIT" update-ref refs/heads/topic/raced "$PREVIOUS"
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    wrapper.chmod(0o755)
    f.bw('ready','raced','--branch','topic/raced',ok=False)
    slot=f.store/'raced'
    assert (slot/'starting').is_file() and not (slot/'base').exists()
    assert not (slot/'project/node_modules').exists() and not (slot/'project/note').exists()
    assert (slot/'files/note').read_text()=='new'
    assert status(f)['raced']['state']=='interrupted'
    f.bw('recover','raced','--idle',ok=False)
    assert (slot/'files/note').read_text()=='new'


def stalled_scan(f):
    import fcntl
    import subprocess
    from pressure_test import CLI
    f.store.mkdir()
    with (f.store/'.layout-v2.prefill.lock').open('x') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        result=subprocess.run([CLI,'ready','desk'],cwd=f.repo,env=f.env,timeout=8,
                              check=True,text=True,capture_output=True)
        root=Path(result.stdout.strip())
        assert (root/'node_modules/dep0/index.js').read_text()=='export default 1'
        assert (f.store/'.layout-v2').is_file()


def delayed_ready(f):
    import fcntl
    from pressure_test import CLI
    import subprocess
    f.store.mkdir()
    f.call('git','branch','topic/wait')
    with (f.store/'.layout-v2.first.lock').open('x') as gate:
        fcntl.flock(gate,fcntl.LOCK_EX)
        # A suspended agent cannot indefinitely delay other checkouts.
        result=subprocess.run([CLI,'ready','later','--branch','topic/wait'],cwd=f.repo,env=f.env,
                              check=True,text=True,capture_output=True,timeout=8)
        root=Path(result.stdout.strip())
        assert (root/'node_modules/dep0/index.js').read_text()=='export default 1'
        # Source-only opens and reopens do not depend on this gate.
        assert f.new('plain').is_dir()
        assert f.bw('ready','later').stdout.strip()==str(root)
    assert not f.call('git','status','--porcelain').stdout


def waiting_changes(f):
    import fcntl
    f.store.mkdir()
    f.call('git','branch','topic/pinned')
    tip=f.call('git','rev-parse','HEAD').stdout.strip()
    with (f.store/'.layout-v2.first.lock').open('x') as gate, ThreadPoolExecutor(1) as pool:
        for name in ('main-moved','requested-moved','implicit-moved','new-hook'):
            fcntl.flock(gate,fcntl.LOCK_EX)
            request=['--from','HEAD'] if name=='requested-moved' else ['--branch','topic/pinned']
            if name=='implicit-moved':request=[]
            expected=name not in ('requested-moved','implicit-moved')
            task=pool.submit(f.bw,'ready',name,*request,ok=expected)
            try:
                # Each name is fresh. Its lock is created after the first
                # revision and config lookups, before the readiness gate.
                until=time.monotonic()+5
                while not (f.store/f'.{name}.lock').exists():
                    assert time.monotonic()<until and not task.done()
                    time.sleep(.002)
                assert not (f.store/name).exists()
                if name=='new-hook':
                    hook=f.repo/'.git/hooks/post-checkout'
                    hook.write_text('#!/bin/sh\necho triggered >> ran\n')
                    hook.chmod(0o755)
                else:
                    f.call('git','commit','-q','--allow-empty','-m',name)
                # Hold until completion so a late process cannot become leader
                # between observing the name lock and changing the fixture.
                result=task.result(timeout=10)
            finally:
                fcntl.flock(gate,fcntl.LOCK_UN)
            if not expected:
                assert 'revision changed while waiting' in result.stderr
                assert not (f.store/name).exists()
                continue
            root=Path(result.stdout.strip())
            assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==tip
            if name=='main-moved':
                f.bw('remove',name,'--discard-packages','--confirm')
            else:
                assert (root/'ran').read_text()=='triggered\n'
    # An existing frozen slot must take its ordinary error path even
    # when the new-launch gate is inaccessible. No volume is attached.
    slot=f.store/'frozen'
    slot.mkdir()
    (slot/'volume.sparseimage').touch()
    gate_path=f.store/'.layout-v2.first.lock'
    gate_path.unlink()
    gate_path.mkdir()
    (f.repo/'.git/hooks/post-checkout').unlink()
    result=f.bw('ready','frozen','--branch','topic/pinned',ok=False)
    assert 'cannot retarget a frozen workspace' in result.stderr


def publication_progress(f):
    import fcntl
    f.store.mkdir()
    with (f.store/'.layout-v2.publish.lock').open('x') as gate, ThreadPoolExecutor(1) as pool:
        fcntl.flock(gate,fcntl.LOCK_EX)
        job=pool.submit(f.bw,'ready','moving')
        try:
            until=time.monotonic()+5
            while not (f.store/'moving/base').exists():
                assert time.monotonic()<until and not job.done()
                time.sleep(.005)
            # Keep changing the scheduling timestamp longer than an idle
            # timeout. The waiting agent must still honor an advancing queue.
            for _ in range(10):
                os.utime(gate.fileno(),None)
                time.sleep(.09)
                assert not job.done()
        finally:
            fcntl.flock(gate,fcntl.LOCK_UN)
        root=Path(job.result(timeout=10).stdout.strip())
        assert (root/'node_modules/dep0/index.js').read_text()=='export default 1'
    # An unrelated hardlinked file is never a progress marker.
    path=f.store/'.layout-v2.publish.lock'
    path.unlink()
    sentinel=f.lab/'untouched'
    sentinel.touch()
    os.link(sentinel,path)
    before=sentinel.stat().st_mtime_ns
    assert Path(f.bw('ready','next').stdout.strip()).is_dir()
    assert sentinel.stat().st_mtime_ns==before


def removal_fixture(f, name):
    import shutil
    root=Path(f.bw('ready',name).stdout.strip())
    packages=root/'node_modules'
    (packages/'dep0/index.js').write_text('agent')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['PATH']=str(tools)+':'+f.env['PATH']
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -ge 7 && test "$5" = worktree && test "$6" = remove; then
    test "$3" = -c && test "$4" = core.fsmonitor=false
    test ! -e "$7/node_modules"
    test -d "$7/../.retiring"
    case "$RESPONSE" in
        reject) echo denied >&2; exit 1 ;;
        occupied) mkdir "$7/node_modules"; exit 1 ;;
        wait|late)
            touch "$HOME/paused"
            i=0
            while test ! -f "$HOME/release"; do
                i=$((i+1))
                test "$i" -lt 800
                sleep .01
            done
            if test "$RESPONSE" = late; then exec "$REAL_GIT" "$@"; fi
            exit 1 ;;
        replace)
            "$REAL_GIT" "$@"
            for dir in "${7%/*}"/.retiring/*; do
                mv "$dir" "$HOME/saved"
                mkdir "$dir"
                echo keep > "$dir/replacement"
            done
            exit 0 ;;
    esac
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    return root


def relative_global(f):
    relative_start(f,override=True)


def relative_start(f,override=False,included=False):
    import shutil
    import sys
    from threading import Barrier
    # A present but disabled extension still needs the config upgrade.
    if override:
        f.env['GIT_CONFIG_GLOBAL']=str(f.lab/'global')
        f.call('git','config','--global','extensions.relativeWorktrees','true')
    elif not included:
        f.call('git','config','core.repositoryFormatVersion','1')
        f.call('git','config','extensions.relativeWorktrees','false')
    f.call('git','config','worktree.useRelativePaths','true')
    names=['feature/Rel-'+str(i) for i in range(6)]
    for name in names[::2]:f.call('git','branch',name)
    f.call('git','pack-refs','--all')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'],
                 CHECK_LOCK=str(f.store/'.git.registration.lock'),PYTHON=sys.executable)
    (tools/'check.py').write_text("""import fcntl,os,sys
with open(os.environ['CHECK_LOCK'],'r') as lock:
    try:fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
    except BlockingIOError:sys.exit(0)
    sys.exit('missing exclusive registration lock during config upgrade')
""")
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -ge 5 && test "$3" = worktree && test "$4" = add; then
    if test "$("$REAL_GIT" -C "$2" config --local --no-includes --default=false --bool --get extensions.relativeworktrees)" = false; then
        "$PYTHON" "$HOME/tools/check.py"
        touch "$HOME/checked"
    fi
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    gate=Barrier(len(names),timeout=12)
    def launch(i):
        gate.wait()
        name=names[i]
        opts=['--branch',name] if i%2==0 else []
        return Path(f.bw('new',name,*opts).stdout.strip())
    with ThreadPoolExecutor(len(names)) as jobs:roots=list(jobs.map(launch,range(len(names))))
    assert (f.lab/'checked').exists()
    assert f.call('git','config','--local','--bool','extensions.relativeworktrees').stdout.strip()=='true'
    for root,name in zip(roots,names):
        assert (root/'.git').read_text().startswith('gitdir: ../')
        assert f.call('git','branch','--show-current',cwd=root).stdout.strip()==name
        assert not f.call('git','status','--porcelain',cwd=root).stdout
    for name in names:f.bw('remove',name,'--confirm')
    assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==1


def parallel_reopen(f):
    import shutil
    import subprocess
    from pressure_test import CLI
    names=['topic/First','topic/Second']
    for name in names:f.call('git','branch',name)
    f.call('git','pack-refs','--all')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -eq 9 && test "$3" = worktree && test "$4" = add && test "$7" = --no-guess-remote; then
    case "$9" in
        topic/First|topic/Second)
            touch "$HOME/seen-${9#topic/}"
            i=0
            while test ! -f "$HOME/release"; do
                i=$((i+1))
                test "$i" -lt 600 || exit 80
                sleep 0.02
            done ;;
    esac
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    def launch(workspace,branch):
        return subprocess.run([CLI,'new',workspace,'--branch',branch],cwd=f.repo,env=f.env,capture_output=True,text=True,timeout=30)
    with ThreadPoolExecutor(4) as jobs:
        active=[jobs.submit(launch,name,name) for name in names]
        try:
            limit=time.monotonic()+8
            while len(list(f.lab.glob('seen-*')))<2:
                assert time.monotonic()<limit and not any(j.done() for j in active)
                time.sleep(.01)
            alias=jobs.submit(launch,'alias',names[0])
            assert launch(names[1],names[1]).returncode==1 and not alias.done()
        finally:
            (f.lab/'release').touch()
        assert alias.result().returncode==1 and 'checked-out branch' in alias.result().stderr,alias.result()
        for name,job in zip(names,active):
            result=job.result()
            assert result.returncode==0,result
            root=Path(result.stdout.strip())
            assert f.call('git','branch','--show-current',cwd=root).stdout.strip()==name
            assert not f.call('git','status','--porcelain',cwd=root).stdout
    assert len(status(f))==2
    for name in names:f.bw('remove',name,'--confirm')
    assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==1


def packed_drift(f):
    import shutil
    old=f.call('git','rev-parse','HEAD').stdout.strip()
    (f.repo/'new').write_text('current')
    f.call('git','add','new')
    f.call('git','commit','-qm','new tip')
    for name in ['loose','packed','override']:f.call('git','branch',name)
    f.call('git','pack-refs','--all')
    # A newer loose ref wins over a stale entry in packed-refs.
    f.call('git','update-ref','refs/heads/override',old)
    root=Path(f.bw('new','override','--branch','override').stdout.strip())
    assert not (root/'new').exists() and f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==old
    f.bw('remove','override','--confirm')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),OLD=old,PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -eq 9 && test "$3" = worktree && test "$4" = add && test "$7" = --no-guess-remote; then
    "$REAL_GIT" "$@"
    "$REAL_GIT" -C "$2" update-ref "refs/heads/$9" "$OLD"
    if test "$9" = packed; then "$REAL_GIT" -C "$2" pack-refs --all; fi
    exit 0
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for name in ['loose','packed']:
        f.bw('ready',name,'--branch',name,ok=False)
        slot=f.store/name
        assert (slot/'files/new').read_text()=='current' and not (slot/'base').exists()
        assert not (slot/'project/new').exists() and not (slot/'project/node_modules').exists()
        assert status(f)[name]['state']=='interrupted'
        f.bw('recover',name,'--idle',ok=False)
    assert not f.call('git','status','--porcelain').stdout


def retry_occupied(f):
    import shutil
    f.call('git','branch','selected')
    f.call('git','pack-refs','--all')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -eq 9 && test "$3" = worktree && test "$4" = add && test "$9" = selected; then
    echo tried >> "$HOME/attempts"
    "$REAL_GIT" -C "$2" worktree add --quiet "$HOME/other" selected
    echo "fatal: Invalid path '$2/.git/worktrees/project42': No such file or directory" >&2
    exit 128
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    f.bw('new','selected','--branch','selected',ok=False)
    assert (f.lab/'attempts').read_text().splitlines()==['tried']
    assert not (f.store/'selected/project').exists()
    assert f.call('git','branch','--show-current',cwd=f.lab/'other').stdout.strip()=='selected'
    assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==2


def registration_retry(f,vanished=False,parent=False):
    import shutil
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    f.env['VANISHED']='yes' if vanished else 'no'
    f.env['LOST_PARENT']='yes' if parent else 'no'
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -ge 7 && test "$3" = worktree && test "$4" = add && test "$5" = --quiet && test "$6" = --no-checkout; then
    echo add >> "$HOME/calls"
    if test ! -f "$HOME/create"; then
        touch "$HOME/create"
        if test "$LOST_PARENT" = yes; then
            echo "fatal: Invalid path '$2/.git/worktrees': No such file or directory" >&2
            exit 128
        fi
        if test "$VANISHED" = yes; then
            echo "fatal: Invalid path '$2/.git/worktrees/project42': No such file or directory" >&2
            exit 128
        fi
        echo "fatal: could not create directory of '$2/.git/worktrees/project': No such file or directory" >&2
        exit 128
    fi
fi
if test "$#" -ge 7 && test "$5" = worktree && test "$6" = remove; then
    echo remove >> "$HOME/calls"
    if test ! -f "$HOME/attempt"; then
        touch "$HOME/attempt"
        case "$MODE" in
            changed) echo mine > "$7/local" ;;
            nested) echo "fatal: Invalid path '$2/.git/worktrees/project42/child': No such file or directory" >&2; exit 128 ;;
            denied) echo "fatal: Invalid path '$2/.git/worktrees/project42': Permission denied" >&2; exit 128 ;;
            unrelated) echo "fatal: permission denied" >&2; exit 128 ;;
        esac
        if test "$VANISHED" = yes; then
            echo "fatal: Invalid path '$2/.git/worktrees/project42': No such file or directory" >&2
            exit 128
        fi
        echo "fatal: failed to read '$2/.git/worktrees/project2/commondir': No such file or directory" >&2
        exit 128
    fi
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    calls=f.lab/'calls'
    root=Path(f.bw('ready','retry').stdout.strip())
    assert calls.read_text().splitlines()==['add','add']
    assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='retry'
    args=['remove','retry','--discard-packages','--confirm']
    mod=root/'node_modules/dep0/index.js'
    mod.write_text('private')
    modes=['changed','nested','denied','clean'] if vanished else ['changed','unrelated','clean']
    for mode in modes:
        calls.write_text('')
        f.env['MODE']=mode
        f.bw(*args,ok=mode=='clean')
        (f.lab/'attempt').unlink()
        if mode=='clean':
            assert calls.read_text().splitlines()==['remove','remove'] and not root.exists()
        else:
            assert calls.read_text().splitlines()==['remove']
            assert mod.read_text()=='private' and not (root.parent/'.retiring').exists()
            if mode=='changed':
                assert (root/'local').read_text().strip()=='mine'
                (root/'local').unlink()
    assert f.call('git','rev-parse','retry').stdout==f.call('git','rev-parse','HEAD').stdout


def last_registration(f):
    # Exercise real add and remove processes as the worktrees directory
    # switches between zero, one and two entries.
    from threading import Barrier
    old='first'
    root=f.new(old)
    tip=f.call('git','rev-parse','HEAD').stdout
    with ThreadPoolExecutor(2) as pool:
        for i in range(6):
            start=Barrier(2,timeout=10)
            new='next'+str(i)
            def change(*args):
                start.wait()
                return f.bw(*args)
            adding=pool.submit(change,'new',new)
            removal=pool.submit(change,'remove',old,'--confirm')
            created=Path(adding.result(timeout=30).stdout.strip())
            removal.result(timeout=30)
            assert not root.exists() and f.call('git','rev-parse',old).stdout==tip
            assert f.call('git','branch','--show-current',cwd=created).stdout.strip()==new
            assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==2
            old,root=new,created


def parallel_removal(f):
    # Hold two different worktrees inside git worktree remove. A failed
    # removal must roll back only its own private packages.
    left=removal_fixture(f,'left')
    right=Path(f.bw('ready','right').stdout.strip())
    (right/'node_modules/dep0/index.js').write_text('right')
    shim=f.lab/'tools/git'
    script=shim.read_text().replace('    case "$RESPONSE" in','''    case "$7" in
        */left/project) RESPONSE=late; touch "$HOME/left" ;;
        */right/project) RESPONSE=wait; touch "$HOME/right" ;;
    esac
    case "$RESPONSE" in''')
    shim.write_text(script)
    with ThreadPoolExecutor(2) as pool:
        jobs=[pool.submit(f.bw,'remove',name,'--discard-packages','--confirm',ok=name=='left') for name in ['left','right']]
        try:
            limit=time.monotonic()+7
            while not all((f.lab/n).is_file() for n in ('left','right')):
                assert time.monotonic()<limit and not any(j.done() for j in jobs)
                time.sleep(.01)
            for name,root in [('left',left),('right',right)]:
                assert (root.parent/'.retiring').is_dir()
                f.bw('remove',name,'--discard-packages','--confirm',ok=False)
                f.bw('recover',name,'--idle',ok=False)
        finally:
            (f.lab/'release').touch()
        for job in jobs:job.result(timeout=15)
    assert not left.parent.exists() and (right/'node_modules/dep0/index.js').read_text()=='right'
    assert not (right.parent/'.retiring').exists()
    assert f.call('git','branch','--show-current',cwd=right).stdout.strip()=='right'
    assert f.call('git','rev-parse','left').stdout==f.call('git','rev-parse','HEAD').stdout
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'


def compile_link(f):
    root=f.new('desk')
    docs=root/'docs'
    docs.mkdir()
    (docs/'note').write_text('original')
    f.call('git','add','docs',cwd=root)
    f.call('git','commit','-qm','before relocation',cwd=root)
    cache=root.parent/'.node-compile'
    cache.mkdir()
    docs.rename(cache/'docs')
    docs.symlink_to('../.node-compile/docs')
    (docs/'note').write_text('personal')
    result=f.bw('cool','desk','--discard-caches',ok=False)
    assert 'tracked path inside cache' in result.stderr and (docs/'note').read_text()=='personal'
    docs.unlink()
    (cache/'docs').rename(docs)
    f.bw('cool','desk','--discard-caches')
    assert not cache.exists() and (docs/'note').read_text()=='personal'


def removal_rollback(f):
    root=removal_fixture(f,'desk')
    mod=root/'node_modules'
    ino=mod.stat().st_ino
    held=root.parent/'.retiring'
    args=['remove','desk','--confirm','--discard-packages']
    f.env['RESPONSE']='reject'
    assert 'denied' in f.bw(*args,ok=False).stderr
    assert not held.exists() and mod.stat().st_ino==ino
    assert (mod/'dep0/index.js').read_text()=='agent'
    f.env['RESPONSE']='occupied'
    assert 'preserved' in f.bw(*args,ok=False).stderr
    assert mod.is_dir() and not list(mod.iterdir())
    assert next(held.iterdir()).stat().st_ino==ino
    assert status(f)['desk']['state']=='interrupted'
    f.bw('ready','desk',ok=False)
    f.bw('recover','desk','--idle',ok=False)
    assert mod.is_dir() and not list(mod.iterdir())
    mod.rmdir()
    f.bw('recover','desk','--idle')
    assert mod.stat().st_ino==ino and not held.exists()
    assert (mod/'dep0/index.js').read_text()=='agent'
    assert status(f)['desk']['packages']=='private'


def reftable_interrupt(f):
    f.call('git','refs','migrate','--ref-format=reftable')
    interrupt_git(f,'wait')


def removal_interrupt(f):
    interrupt_git(f,'wait')


def removal_orphan(f):
    interrupt_git(f,'late')


def interrupt_git(f,response):
    import fcntl
    import subprocess
    from pressure_test import CLI
    root=removal_fixture(f,'desk')
    f.env['RESPONSE']=response
    inode=(root/'node_modules').stat().st_ino
    proc=subprocess.Popen([CLI,'remove','desk','--confirm','--discard-packages'],
        cwd=f.repo,env=f.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        until=time.monotonic()+6
        while not (f.lab/'paused').exists():
            assert proc.poll() is None and time.monotonic()<until
            time.sleep(.01)
        assert 'busy' in f.bw('ready','desk',ok=False).stderr
        proc.kill()
        proc.wait(timeout=5)
        assert 'busy' in f.bw('recover','desk','--idle',ok=False).stderr
        assert not (root/'node_modules').exists()
    finally:
        (f.lab/'release').touch()
        proc.communicate(timeout=12)
    # The orphan no longer shares the parent's output pipes. Wait for
    # its lock to close before inspecting Git's final state.
    until=time.monotonic()+10
    with (f.store/'.desk.lock').open('rb') as guard:
        while True:
            try:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.monotonic()<until
                time.sleep(.01)
    assert not (root/'node_modules').exists()
    if response=='late':
        assert not root.exists()
        assert next(root.parent.glob('.retiring/*/dep0/index.js')).read_text()=='agent'
        f.bw('recover','desk','--idle')
        assert next(f.store.glob('.interrupted-*/.retiring/*/dep0/index.js')).read_text()=='agent'
        assert f.call('git','rev-parse','desk').stdout==f.call('git','rev-parse','HEAD').stdout
        return
    assert status(f)['desk']['state']=='interrupted'
    f.bw('recover','desk','--idle')
    assert (root/'node_modules').stat().st_ino==inode
    assert (root/'node_modules/dep0/index.js').read_text()=='agent'
    assert not (root.parent/'.retiring').exists()


def removal_swap(f):
    root=removal_fixture(f,'desk')
    f.env['RESPONSE']='replace'
    result=f.bw('remove','desk','--confirm','--discard-packages',ok=False)
    assert 'cleanup incomplete' in result.stderr
    assert not root.exists() and (f.lab/'saved/dep0/index.js').read_text()=='agent'
    assert next(root.parent.glob('.retiring/*/replacement')).read_text()=='keep\n'
    assert status(f)['desk']['state']=='interrupted'
    f.bw('recover','desk','--idle')
    assert next(f.store.glob('.interrupted-*/.retiring/*/replacement')).read_text()=='keep\n'
    assert f.call('git','rev-parse','desk').stdout==f.call('git','rev-parse','HEAD').stdout


def removal_monitor(f):
    import fcntl
    root=Path(f.bw('ready','desk').stdout.strip())
    hook=f.lab/'watcher'
    hook.write_text('#!/bin/sh\ntouch "$HOME/monitor-called"\nexit 1\n')
    hook.chmod(0o755)
    f.call('git','config','core.fsmonitor',hook)
    f.bw('remove','desk','--discard-packages','--confirm')
    assert not root.parent.exists() and not (f.lab/'monitor-called').exists()
    with (f.store/'.desk.lock').open('rb') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
    assert f.call('git','config','core.fsmonitor').stdout.strip()==str(hook)


def removal_links(f):
    root=Path(f.bw('ready','desk').stdout.strip())
    modules=root/'node_modules'
    keep=f.lab/'outside'
    keep.mkdir()
    (keep/'original').write_text('mine')
    for i in range(48):
        package=modules/f'new {i}'
        package.mkdir()
        (package/'sub').symlink_to(keep)
        (package/'file').write_text('private')
    (modules/'dangling').symlink_to(keep/'absent')
    (modules/'outside').symlink_to(keep)
    (modules/'origin').symlink_to(f.repo)
    (modules/'other').symlink_to('dep0')
    standby=modules.stat().st_ino
    f.bw('remove','desk','--discard-packages')
    assert modules.stat().st_ino==standby and not (root.parent/'.retiring').exists()
    f.bw('remove','desk','--confirm','--discard-packages')
    assert (keep/'original').read_text()=='mine' and not root.parent.exists()
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
    assert not f.call('git','status','--porcelain').stdout


def remove_queued(f):
    import fcntl
    (f.repo/'.gitignore').write_text('node_modules/\n.private\n')
    f.call('git','commit','-qam','ignore private')
    root=Path(f.bw('ready','queued').stdout.strip())
    mod=root/'node_modules'
    ino=mod.stat().st_ino
    # Polling status during startup can itself take a shared slot lock
    # and veto removal. Observe the branch check after lock acquisition.
    import shutil
    tools=f.lab/'tools'
    tools.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['CHECKOUT']=str(root)
    f.env['PATH']=str(tools)+':'+f.env['PATH']
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
if test "$2" = "$CHECKOUT" && test "$3" = rev-parse; then touch "$HOME/checking"; fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    with (f.store/'.git.registration.lock').open('a') as gate, ThreadPoolExecutor(1) as pool:
        fcntl.flock(gate,fcntl.LOCK_EX)
        job=pool.submit(f.bw,'remove','queued','--confirm','--discard-packages',ok=False)
        try:
            until=time.monotonic()+6
            while not (f.lab/'checking').exists():
                assert not job.done() and time.monotonic()<until
                time.sleep(.005)
            assert status(f)['queued']['state']=='busy' and mod.stat().st_ino==ino
            (root/'.private').write_text('mine')
        finally:
            fcntl.flock(gate,fcntl.LOCK_UN)
        assert 'untracked or ignored' in job.result(timeout=8).stderr
    assert (root/'.private').read_text()=='mine' and mod.stat().st_ino==ino


def publication_handoff(f):
    import fcntl
    # A stale flat cache must release both scheduling locks before the
    # filtered installation is assembled. Each child needs its own clone.
    f.bw('ready','first')
    modules=f.repo/'node_modules'
    (modules/'demo').symlink_to('..')
    (modules/'.npmrc').write_text('private')
    for i in range(768):
        (modules/f'piece-{i}').write_text('data')
    path=f.store/'.layout-v2.publish.lock'
    with path.open('a') as gate, ThreadPoolExecutor(1) as pool:
        fcntl.flock(gate,fcntl.LOCK_EX)
        job=pool.submit(f.bw,'ready','second')
        until=time.monotonic()+8
        stage=f.store/'second/.hydrating/files/node_modules'
        try:
            while not (f.store/'second/base').exists():
                assert time.monotonic()<until and not job.done()
                time.sleep(.005)
            assert not stage.exists()
            fcntl.flock(gate,fcntl.LOCK_UN)
            while not stage.exists():
                assert time.monotonic()<until and not job.done()
                time.sleep(.001)
            with (f.store/'.layout-v2.first.lock').open('r') as first:
                fcntl.flock(first,fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(gate,fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert not job.done()
        finally:
            fcntl.flock(gate,fcntl.LOCK_UN)
        root=Path(job.result(timeout=12).stdout.strip())
        assert (root/'node_modules/demo').resolve()==root
        assert not (root/'node_modules/.npmrc').exists()
    (modules/'demo').unlink()
    (modules/'.npmrc').unlink()
    path.unlink()
    path.mkdir()
    root=Path(f.bw('ready','fallback').stdout.strip())
    assert path.is_dir() and (root/'node_modules/dep0/index.js').read_text()=='export default 1'


def ready_without_bun(f):
    # Both package roots and their links must work from ordinary Node, even
    # with a filtered store and an existing private scoped package.
    lib=f.repo/'packages/lib'
    lib.mkdir(parents=True)
    (lib/'index.js').write_text('module.exports=42')
    f.call('git','add','packages')
    f.call('git','commit','-qm','library')
    modules=f.repo/'node_modules'
    (modules/'@app').mkdir()
    (modules/'@app/lib').symlink_to('../../packages/lib')
    (modules/'@app/peer').mkdir()
    (modules/'@app/peer/index.js').write_text('module.exports=1')
    (modules/'@app/peer/.env.production').write_text('private')
    (modules/'@app/peer/empty').mkdir()
    (modules/'@app/peer/empty/.netrc').write_text('private')
    dep=modules/'.pnpm/leaf@1/node_modules/leaf'
    dep.mkdir(parents=True)
    (dep/'index.js').write_text('module.exports=9')
    (dep/'.npmrc').write_text('private')
    (lib/'node_modules').mkdir()
    (lib/'node_modules/leaf').symlink_to('../../../node_modules/.pnpm/leaf@1/node_modules/leaf')
    tools=f.lab/'tools'
    tools.mkdir()
    bun=tools/'bun'
    bun.write_text('#!/bin/sh\ntouch "$HOME/used-bun"\nexit 79\n')
    bun.chmod(0o755)
    f.env['PATH']=str(tools)+':'+f.env['PATH']
    first=f.new('first')
    custom=first/'node_modules/@app/local'
    custom.mkdir(parents=True)
    (custom/'file').write_text('private edit')
    for name in ['first','second']:
        root=Path(f.bw('ready',name).stdout.strip())
        assert (root/'node_modules/@app/lib').resolve()==root/'packages/lib'
        assert (root/'packages/lib/node_modules/leaf').resolve()==root/dep.relative_to(f.repo)
        assert not (root/'node_modules/@app/peer/.env.production').exists()
        assert not (root/dep.relative_to(f.repo)/'.npmrc').exists()
        assert not list((root/'node_modules/@app/peer/empty').iterdir())
        assert f.call('node','-p','require("@app/lib")',cwd=root).stdout.strip()=='42'
        assert f.call('node','-p','require("leaf")',cwd=root/'packages/lib').stdout.strip()=='9'
        (root/'node_modules/@app/lib/index.js').write_text(name)
        (root/'packages/lib/node_modules/leaf/index.js').write_text(name)
    assert (custom/'file').read_text()=='private edit'
    assert (first/'packages/lib/index.js').read_text()=='first'
    assert (first/dep.relative_to(f.repo)/'index.js').read_text()=='first'
    assert (lib/'index.js').read_text()=='module.exports=42'
    assert (dep/'index.js').read_text()=='module.exports=9'
    assert not (f.lab/'used-bun').exists()


def scoped_layout(f):
    # A small number of top-level scopes can contain a very wide tree.
    # The last package and the last entry in a long directory matter too.
    modules=f.repo/'node_modules'
    team=modules/'@team'
    for i in range(131):
        pkg=team/f'pkg-{i:03d}'
        for j in range(9):
            (pkg/f'lib-{j}').mkdir(parents=True)
        (pkg/'lib-8/data').write_text(str(i))
    end=team/'pkg-130/lib-8'
    for i in range(315):(end/f'long-module-name-{i:04d}.js').write_text('ok')
    link=team/'local'
    link.symlink_to('../..')
    first=Path(f.bw('ready','one').stdout.strip())
    cache=f.store/'.layout-v2'
    original=cache.read_bytes()
    assert original[:4]==bytes.fromhex('28b52ffd')
    cached=cache.stat().st_ino
    assert (first/'node_modules/@team/local').resolve()==first
    (first/'node_modules/@team/pkg-130/lib-8/data').write_text('private')
    (end/'data').write_text('updated')
    second=Path(f.bw('ready','two').stdout.strip())
    assert cache.stat().st_ino==cached and cache.read_bytes()==original
    assert (second/'node_modules/@team/local').resolve()==second
    for i in range(131):
        assert (second/f'node_modules/@team/pkg-{i:03d}/lib-8/data').read_text()==('updated' if i==130 else str(i))
    assert (first/'node_modules/@team/pkg-130/lib-8/data').read_text()=='private'
    # Both the old cache and a fresh scan must reject an escaping link.
    bad=end/'z-escape'
    bad.symlink_to(f.lab)
    for name in ['blocked','again']:
        f.bw('ready',name,ok=False)
        assert not os.path.lexists(f.store/name/'project/node_modules')
    bad.unlink()
    hidden=end/'.env.local'
    hidden.write_text('omit')
    root=Path(f.bw('ready','filtered').stdout.strip())
    assert not (root/'node_modules/@team/pkg-130/lib-8/.env.local').exists()
    assert (root/'node_modules/@team/pkg-130/lib-8/long-module-name-0314.js').read_text()=='ok'
    assert hidden.read_text()=='omit'
    hidden.unlink()
    repaired=Path(f.bw('ready','repaired').stdout.strip())
    assert (repaired/'node_modules/@team/pkg-130/lib-8/data').read_text()=='updated'
    team.rename(f.lab/'saved')
    team.symlink_to(f.lab/'saved')
    f.bw('ready','changed',ok=False)
    assert not os.path.lexists(f.store/'changed/project/node_modules')


def adjacent_scopes(f):
    # Test flat, link-free installs on both sides of the root split.
    modules=f.repo/'node_modules'
    for i in range(4):
        for j in range(65):
            pkg=modules/f'@team-{i}/dep-{j}/src'
            pkg.mkdir(parents=True)
            (pkg/'value').write_text(f'{i}/{j}')
    for label in ['few','many']:
        if label=='many':
            for i in range(60):
                (modules/f'plain-{i}').mkdir()
        first=Path(f.bw('ready',label).stdout.strip())
        cache=f.store/'.layout-v2'
        stamp=cache.stat().st_ino
        leaf=Path('node_modules/@team-3/dep-64/src')
        (first/leaf/'value').write_text('private')
        second=Path(f.bw('ready',label+'-again').stdout.strip())
        assert cache.stat().st_ino==stamp
        for i in range(4):
            for j in range(65):
                assert (second/f'node_modules/@team-{i}/dep-{j}/src/value').read_text()==f'{i}/{j}'
        assert (f.repo/leaf/'value').read_text()=='3/64'
        assert (first/leaf/'value').read_text()=='private'
        bad=f.repo/leaf/'outside'
        bad.symlink_to(f.lab)
        f.bw('ready',label+'-blocked',ok=False)
        assert not os.path.lexists(f.store/(label+'-blocked')/'project/node_modules')
        bad.unlink()


def filtered_checkout(f):
    # A rejected flat layout must still inspect every sibling, even if
    # checkout hooks changed the installation after the first scan.
    modules=f.repo/'node_modules'
    for i in range(91):
        (modules/f'package-{i:02d}').mkdir()
    ignored=modules/'package-00/.npmrc'
    ignored.write_text('omit')
    hook=f.repo/'.git/hooks/post-checkout'
    hook.write_text('#!/bin/sh\nln -s "$HOME" "$HOME/demo ü/node_modules/package-90/outside"\n')
    hook.chmod(0o755)
    f.bw('ready','blocked',ok=False)
    root=f.store/'blocked/project'
    assert not os.path.lexists(root/'node_modules') and (root.parent/'base').is_file()
    assert (modules/'package-90/outside').is_symlink()
    hook.unlink()
    (modules/'package-90/outside').unlink()
    root=Path(f.bw('ready','blocked').stdout.strip())
    assert not (root/'node_modules/package-00/.npmrc').exists()
    assert (root/'node_modules/package-90').is_dir()
    assert ignored.read_text()=='omit'
    clean=Path(f.bw('ready','another').stdout.strip())
    assert not (clean/'node_modules/package-00/.npmrc').exists()
    assert (clean/'node_modules/dep0/index.js').read_text()=='export default 1'


def virtual_layout(f):
    modules=f.repo/'node_modules'
    for name in ('.pnpm','.store','.bun'):
        store=modules/name
        store.mkdir()
        for i in range(160):
            pkg=store/f'leaf-{i}/node_modules/leaf'
            pkg.mkdir(parents=True)
            (pkg/'index.js').write_text(f'module.exports={i}')
            (pkg.parent/'peer').symlink_to('leaf')
    (modules/'local').symlink_to('.pnpm/leaf-87/node_modules/peer')
    (modules/'.bun/leaf-0/node_modules/src').symlink_to('../../../../agent')
    (f.repo/'agent').write_text('main')
    first=Path(f.bw('ready','first').stdout.strip())
    cache=f.store/'.layout-v2'
    original=cache.read_bytes()
    assert original[:4]==bytes.fromhex('28b52ffd')
    # The Zstandard content size is stored immediately after the
    # descriptor for a single-segment frame without a dictionary.
    flag=original[4]
    assert flag & 0x23 == 0x20
    width=1<<(flag>>6)
    decoded=int.from_bytes(original[5:5+width],'little')+(256 if width==2 else 0)
    assert decoded-8>=65536,decoded
    stamp=cache.stat().st_ino
    (first/'node_modules/local/index.js').write_text('module.exports=99')
    assert f.call('node','-p','require("local")',cwd=first).stdout.strip()=='99'
    second=f.new('second')
    (second/'agent').write_text('private')
    f.bw('ready','second')
    assert cache.stat().st_ino==stamp
    assert f.call('node','-p','require("local")',cwd=second).stdout.strip()=='87'
    assert (second/'node_modules/.bun/leaf-0/node_modules/src').read_text()=='private'
    assert (f.repo/'agent').read_text()=='main'
    # The private path stays inside, but a source-only change can also
    # invalidate a chain without touching the cached package directories.
    third=f.new('third')
    (third/'agent').write_text('private')
    (f.repo/'agent').unlink()
    (f.repo/'agent').symlink_to(f.lab)
    f.bw('ready','third',ok=False)
    assert cache.stat().st_ino==stamp and not os.path.lexists(third/'node_modules')
    (f.repo/'agent').unlink()
    (f.repo/'agent').write_text('main')
    (third/'agent').unlink()
    (third/'agent').symlink_to(f.repo/'agent')
    f.bw('ready','third',ok=False)
    assert not os.path.lexists(third/'node_modules')
    (third/'agent').unlink()
    (third/'agent').write_text('third')
    # Neither a symlink to the same entries nor a replacement directory
    # may inherit the previous identity. A real replacement is rescanned.
    import shutil
    saved=f.lab/'saved'
    parent=modules/'.pnpm'
    parent.rename(saved)
    parent.symlink_to(saved)
    f.bw('ready','third',ok=False)
    assert not os.path.lexists(third/'node_modules')
    parent.unlink()
    shutil.copytree(saved,parent,symlinks=True)
    replacement=Path(f.bw('ready','replacement').stdout.strip())
    assert cache.read_bytes()!=original
    assert (replacement/'node_modules/local/index.js').read_text()=='module.exports=87'
    original=cache.read_bytes()
    # Alter only a nested directory in a late partition.
    late=modules/'.store/leaf-99/node_modules/leaf/unexpected'
    late.symlink_to(f.lab)
    f.bw('ready','third',ok=False)
    assert not os.path.lexists(third/'node_modules')
    late.unlink()
    bad=modules/'.store/leaf-81/node_modules/peer'
    bad.unlink()
    bad.symlink_to('../../../../../escape')
    f.bw('ready','third',ok=False)
    assert not os.path.lexists(third/'node_modules')
    bad.unlink()
    bad.symlink_to('leaf')
    cache.write_bytes(original[:-5])
    f.bw('ready','third')
    assert (third/'node_modules/.store/leaf-81/node_modules/peer/index.js').read_text()=='module.exports=81'
    assert cache.read_bytes()!=original[:-5]
    (modules/'.pnpm/leaf-77/node_modules/leaf/.npmrc').write_text('private')
    fourth=Path(f.bw('ready','last').stdout.strip())
    assert not (fourth/'node_modules/.pnpm/leaf-77/node_modules/leaf/.npmrc').exists()
    for i in range(160):
        assert (fourth/f'node_modules/.pnpm/leaf-{i}/node_modules/peer/index.js').read_text()==f'module.exports={i}'


def merge_collisions(f):
    (f.repo/'.gitignore').write_text('node_modules/\nlocal\ncache/\nleaf\nlink\n')
    f.call('git','commit','-qam','ignore local data')
    root=f.new('topic')
    (root/'cache').mkdir()
    for path in ['local','cache/item','leaf','link','other']:
        (root/path).write_text('incoming')
    f.call('git','add','-f','local','cache/item','leaf','link','other',cwd=root)
    f.call('git','commit','-qm','agent',cwd=root)
    old=f.call('git','rev-parse','HEAD').stdout
    (f.repo/'cache').mkdir()
    (f.repo/'cache/unrelated').write_text('preserve')
    (f.repo/'untracked').write_text('preserve')
    f.call('git','config','branch.main.mergeOptions','--overwrite-ignore')
    for i,rel in enumerate(['local','cache/item','leaf','link']):
        path=f.repo/rel
        if rel=='leaf':
            path.mkdir()
            (path/'notes').write_text('keep')
        elif rel=='link':
            path.symlink_to('untracked')
        else:
            path.write_text('keep')
        f.bw('merge','topic',ok=False)
        assert f.call('git','rev-parse','HEAD').stdout==old
        f.call('git','diff','--cached','--quiet')
        assert not (f.repo/'other').exists()
        if rel=='link':assert os.readlink(path)=='untracked'
        else:assert (path/'notes' if rel=='leaf' else path).read_text()=='keep'
        path.rename(f.lab/f'saved-{i}')
    f.bw('merge','topic')
    assert (f.repo/'other').read_text()=='incoming'
    assert (f.repo/'cache/unrelated').read_text()==(f.repo/'untracked').read_text()=='preserve'


def merge_settings(f):
    root=f.new('topic')
    (root/'build.js').write_text('changed')
    f.call('git','commit','-qam','edit',cwd=root)
    old=f.call('git','rev-parse','HEAD').stdout
    f.call('git','config','branch.main.mergeOptions','--squash')
    f.call('git','config','status.showUntrackedFiles','no')
    (root/'note').write_text('work in progress')
    assert 'note' in f.bw('review','topic').stdout
    f.bw('merge','topic',ok=False)
    (root/'note').rename(f.lab/'note')
    for cwd in [root,f.repo]:
        for flag in ['assume-unchanged','skip-worktree']:
            f.call('git','update-index','--'+flag,'build.js',cwd=cwd)
            assert 'special index flags' in f.bw('merge','topic',ok=False).stderr
            assert f.call('git','rev-parse','HEAD').stdout==old
            f.call('git','update-index','--no-'+flag,'build.js',cwd=cwd)
    f.bw('merge','topic')
    assert f.call('git','rev-parse','HEAD').stdout==f.call('git','rev-parse','HEAD',cwd=root).stdout
    assert f.call('git','config','branch.main.mergeOptions').stdout.strip()=='--squash'
    assert not f.call('git','status','--porcelain').stdout


def merge_strategies(f):
    root=f.new('topic')
    (root/'build.js').write_text('incoming')
    f.call('git','commit','-qam','agent',cwd=root)
    old=f.call('git','rev-parse','HEAD').stdout.strip()
    tip=f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()
    for key,value in [('branch.main.mergeOptions','-s ours'),
                      ('branch.main.mergeOptions','--strategy=subtree'),
                      ('pull.twohead','ours')]:
        f.call('git','config',key,value)
        assert key in f.bw('merge','topic',ok=False).stderr
        assert f.call('git','config',key).stdout.strip()==value
        assert f.call('git','rev-parse','HEAD').stdout.strip()==old
        assert (f.repo/'build.js').read_text()!='incoming'
        assert not f.call('git','status','--porcelain').stdout
        f.call('git','config','--unset',key)
    # A signature requirement must survive per-invocation options.
    f.call('git','config','branch.main.mergeOptions','--verify-signatures')
    f.bw('merge','topic',ok=False)
    assert f.call('git','rev-parse','HEAD').stdout.strip()==old
    f.call('git','config','--unset','branch.main.mergeOptions')
    # A hook can advance the destination before merge returns.
    hook=f.repo/'.git/hooks/post-merge'
    hook.write_text('#!/bin/sh\ngit commit -q --allow-empty -m hook\n')
    hook.chmod(0o755)
    assert 'destination changed' in f.bw('merge','topic',ok=False).stderr
    assert f.call('git','rev-parse','HEAD^').stdout.strip()==tip
    assert (f.repo/'build.js').read_text()=='incoming'


def merge_repeat(f):
    for name in ['first','other']:
        root=f.new(name)
        (root/'build.js').write_text(name)
        f.call('git','commit','-qam',name,cwd=root)
    f.call('git','config','branch.main.mergeOptions','--no-edit --stat')
    f.bw('merge','first')
    assert 'Already up to date' in f.bw('merge','first').stdout
    f.call('git','commit','-q','--allow-empty','-m','further work')
    later=f.call('git','rev-parse','HEAD').stdout
    assert 'Already up to date' in f.bw('merge','first').stdout
    assert 'branches diverged' in f.bw('merge','other',ok=False).stderr
    assert f.call('git','rev-parse','HEAD').stdout==later
    assert (f.repo/'build.js').read_text()=='first'
    assert (root/'build.js').read_text()=='other'


def merge_concurrent(f):
    first=f.new('first')
    (first/'build.js').write_text('first')
    f.call('git','commit','-qam','first',cwd=first)
    second=Path(f.bw('stack','first','second').stdout.strip())
    (second/'build.js').write_text('second')
    f.call('git','commit','-qam','second',cwd=second)
    hook=f.repo/'.git/hooks/post-merge'
    hook.write_text("""#!/bin/sh
touch "$HOME/entered"
for i in $(seq 1 500); do
    test -e "$HOME/release" && exit 0
    sleep 0.02
done
exit 1
""")
    hook.chmod(0o755)
    with ThreadPoolExecutor(1) as pool:
        job=pool.submit(f.bw,'merge','first')
        try:
            deadline=time.monotonic()+10
            while not (f.lab/'entered').exists():
                assert time.monotonic()<deadline and not job.done()
                time.sleep(0.01)
            assert 'another Bloodwork merge' in f.bw('merge','second',ok=False).stderr
            assert (f.repo/'build.js').read_text()=='first'
        finally:
            (f.lab/'release').touch()
        job.result()
    f.bw('merge','second')
    assert (f.repo/'build.js').read_text()=='second'


def index_hook(f):
    hook=f.repo/'.git/hooks/post-index-change'
    hook.write_text("""#!/bin/sh
if test -f "$(git rev-parse --git-path index)"; then
    echo "$PWD" >> "$HOME/index-ready"
else
    touch "$HOME/too-early"
fi
""")
    hook.chmod(0o755)
    root=f.new('hooked')
    assert str(root) in (f.lab/'index-ready').read_text().splitlines()
    assert not (f.lab/'too-early').exists()
    assert not (root.parent/'files').exists()


def new_registration(f):
    import shutil
    old=f.call('git','rev-parse','HEAD').stdout.strip()
    (f.repo/'note').write_text('new')
    f.call('git','add','note')
    f.call('git','commit','-qm','new')
    shim=f.lab/'shim'
    shim.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PREV=old,PATH=str(shim)+':'+f.env['PATH'])
    wrapper=shim/'git'
    wrapper.write_text("""#!/bin/sh
set -eu
case "$CASE:$*" in
  late:*"read-tree --index-output="*|staged:*"worktree add "*"--no-checkout"*)
    "$REAL_GIT" "$@"
    echo saved > "$WT/keep"
    "$REAL_GIT" -C "$WT" add keep
    rm "$WT/keep"
    exit 0 ;;
  *"worktree add "*"--no-checkout"*)
    "$REAL_GIT" "$@"
    index=$("$REAL_GIT" -C "$WT" rev-parse --git-path index)
    case "$CASE" in
      moved) "$REAL_GIT" update-ref refs/heads/moved "$PREV";;
      locked) echo held > "$index.lock";;
      broken) ln -s "$WT/missing" "$index";;
      collision) echo local > "$WT/build.js";;
    esac
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    wrapper.chmod(0o755)
    for name in ['moved','staged','locked','broken','collision','late','normal']:
        slot=f.store/name
        root=slot/'project'
        f.env.update(CASE=name,WT=str(root))
        if name=='late':f.call('git','update-index','--index-version=4')
        if name=='normal':
            assert f.new(name)==root and not f.call('git','status','--porcelain',cwd=root).stdout
            continue
        f.bw('ready',name,ok=False)
        assert (slot/'starting').is_file() and not (slot/'base').exists()
        assert not (root/'node_modules').exists()
        if name not in ['late','collision']:assert not (root/'note').exists()
        f.bw('recover',name,'--idle',ok=False)
        admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
        assert not list(admin.glob('bloodwork-index-*'))
        if name in ['staged','late']:assert f.call('git','show',':keep',cwd=root).stdout.strip()=='saved'
        if name=='locked':assert (admin/'index.lock').read_text().strip()=='held'
        if name=='broken':assert os.readlink(admin/'index')==str(root/'missing')
        if name=='collision':assert (root/'build.js').read_text().strip()=='local'
        if name=='moved':assert f.call('git','rev-parse','HEAD',cwd=root).stdout.strip()==old


def cache_tracking(f):
    root=f.new('desk')
    clean=root/'.next/cache/turbopack/output'
    tracked=root/'apps/Ü team/.turbo/cache/line\nbreak'
    rel=str(tracked.relative_to(root))
    for file in (clean,tracked):
        file.parent.mkdir(parents=True)
        file.write_text('initial')
    def blocked():
        f.bw('cool','desk',ok=False)
        f.bw('cool','desk','--discard-caches',ok=False)
        assert clean.read_text()=='initial' and tracked.read_text()=='personal'
    f.call('git','add','-f',rel,cwd=root)
    tracked.write_text('personal')
    blocked()
    f.call('git','commit','-qm','save staged version',cwd=root)
    blocked()
    f.call('git','rm','--cached',rel,cwd=root)
    blocked()
    saved=tracked.with_name('local')
    tracked.rename(saved)
    f.bw('cool','desk','--discard-caches',ok=False)
    assert saved.read_text()=='personal'
    saved.rename(tracked)
    f.call('git','commit','-qm','remove from tree',cwd=root)
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
    lock=admin/'index.lock'
    lock.symlink_to('missing')
    blocked()
    lock.unlink()
    f.bw('cool','desk')
    assert tracked.exists() and clean.exists()
    f.bw('cool','desk','--discard-caches')
    assert not tracked.exists() and not clean.exists()


def cache_case(f):
    root=f.new('desk')
    upper=root/'.TURBO'
    tracked=upper/'cache/data'
    tracked.parent.mkdir(parents=True)
    tracked.write_text('index')
    f.call('git','add','-f','.TURBO',cwd=root)
    f.call('git','commit','-qm','upper',cwd=root)
    upper.rename(root/'intermediate')
    (root/'intermediate').rename(root/'.turbo')
    if upper.exists():
        tracked.write_text('personal')
        f.call('git','config','core.ignorecase','false')
        f.bw('cool','desk','--discard-caches',ok=False)
        assert tracked.read_text()=='personal'


def cache_repositories(f):
    root=f.new('desk')
    nested=root/'child'
    f.call('git','init','-qb','main',nested)
    files=[nested/'.turbo/cache/data',root/'app/.next/cache/turbopack/result']
    for file in files:
        file.parent.mkdir(parents=True)
        file.write_text('keep')
    (root/'app/.next/cache/.git').write_text('gitdir: missing\n')
    clear=root/'.turbo/cache'
    clear.mkdir(parents=True)
    (clear/'build').write_text('remove')
    f.bw('cool','desk','--discard-caches')
    assert not clear.exists() and all(file.read_text()=='keep' for file in files)
    for bare in (False,True):
        dst=clear/('bare' if bare else 'repo')
        f.call('git','init','-qb','main',*(['--bare'] if bare else []),dst)
        f.bw('cool','desk','--discard-caches',ok=False)
        assert (dst/('HEAD' if bare else '.git/HEAD')).is_file()
        dst.rename(f.lab/dst.name)


def automatic_cache(f):
    for verb in ['run','view']:
        root=f.new(verb+'stage')
        file='.turbo/cache/data'
        build=f'mkdir -p .turbo/cache && echo staged > {file} && git add -f {file} && echo edited > {file}'
        if verb=='view':
            # The protected command cannot write the index. Stage before
            # borrowing, then have the build recreate the missing file.
            (root/file).parent.mkdir(parents=True)
            (root/file).write_text('staged\n')
            f.call('git','add','-f',file,cwd=root)
            (root/file).unlink()
            (root/file).parent.rmdir()
            build=f'mkdir -p .turbo/cache && echo edited > {file}'
        (root/'package.json').write_text(json.dumps({'scripts':{'build':build}}))
        result=f.bw(verb,verb+'stage','--','bun','run','build')
        assert 'retained caches' in result.stderr and (root/file).read_text()=='edited\n'
        assert f.call('git','show',':'+file,cwd=root).stdout=='staged\n'


def removal_guards(f):
    root=f.new('desk')
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=root).stdout.strip())
    for key in ('HEAD.lock','index.lock'):
        (admin/key).symlink_to('absent')
        f.bw('remove','desk','--confirm',ok=False)
        (admin/key).unlink()
    f.call('git','config','core.filemode','false')
    script=root/'build.js'
    script.chmod(0o755)
    assert not f.call('git','status','--porcelain',cwd=root).stdout
    f.bw('remove','desk','--confirm',ok=False)
    assert script.stat().st_mode & 0o100
    script.chmod(0o644)
    f.bw('remove','desk','--confirm')
    alias='feature/Again'
    command='bw add '+alias+' --branch desk'
    for _ in range(2):
        opened=Path(f.bw(*command.split()[1:]).stdout.strip())
        assert f.call('git','branch','--show-current',cwd=opened).stdout.strip()=='desk'
        args=['remove',alias,'--discard-packages']
        assert command in f.bw(*args).stdout and opened.is_dir()
        assert command in f.bw(*args,'--confirm').stdout and not opened.exists()


def first_install_cleanup(f):
    deps=f.lab/'initial'
    (f.repo/'node_modules').rename(deps)
    manifest={'name':'offline','dependencies':{'dep0':'file:'+str(deps/'dep0')}}
    (f.repo/'package.json').write_text(json.dumps(manifest))
    f.call('git','add','package.json')
    f.call('git','commit','-qm','offline')
    f.env['npm_config_package_lock']='false'
    root=f.new('desk')
    f.bw('run','desk','--','npm','install','--offline','--ignore-scripts')
    assert (root/'node_modules/dep0').resolve()==deps/'dep0'
    f.bw('remove','desk','--confirm',ok=False)
    f.bw('remove','desk','--confirm','--discard-packages')
    assert (deps/'dep0/index.js').is_file() and not root.exists()
    other=f.new('other')
    (other/'node_modules').mkdir()
    keep=other/'node_modules/personal'
    keep.write_text('mine')
    f.bw('remove','other','--discard-packages','--confirm',ok=False)
    assert keep.read_text()=='mine'


def cache_replacements(f):
    root=f.new('agent')
    docs=root/'docs'
    docs.mkdir()
    (docs/'readme').write_text('tracked')
    f.call('git','add','docs',cwd=root)
    f.call('git','commit','-qm','directory',cwd=root)
    docs.rename(f.lab/'backup')
    path=root/'.turbo/cache/result'
    for link in (False,True):
        if link:
            docs.symlink_to(f.lab/'backup')
        else:
            docs.write_text('replacement')
        f.call('git','add','docs',cwd=root)
        path.parent.mkdir(parents=True)
        path.write_text('build')
        f.bw('cool','agent','--discard-caches')
        assert not path.exists() and (f.lab/'backup/readme').read_text()=='tracked'
        docs.unlink()
    docs.mkdir()
    file=docs/'.turbo/cache/data'
    file.parent.mkdir(parents=True)
    file.write_text('staged')
    f.call('git','add','-f','docs',cwd=root)
    docs.rename(root/'packages')
    docs.symlink_to('packages')
    file.write_text('personal')
    f.bw('cool','agent','--discard-caches',ok=False)
    assert file.read_text()=='personal'


def cache_unborn(f):
    blank=f.lab/'blank'
    f.call('git','init','-qb','main',blank)
    (blank/'staged').write_text('x')
    f.call('git','add','staged',cwd=blank)
    store=f.lab/'copy'
    root=Path(f.bw('open',blank,store,'agent').stdout.strip())
    path=root/'.turbo/cache/result'
    path.parent.mkdir(parents=True)
    path.write_text('build')
    f.bw('cool',store,'agent','--discard-caches')
    assert not path.exists()
    path.parent.mkdir(parents=True)
    path.write_text('staged')
    f.call('git','add','-f','.turbo',cwd=root)
    path.write_text('personal')
    f.bw('cool',store,'agent','--discard-caches',ok=False)
    assert path.read_text()=='personal'


def cache_aliases(f):
    for i,(prefix,dest) in enumerate([('.turbo/cache','packages/docs'),('','.turbo/cache'),('','.turbo/cache/pkg')]):
        name='link'+str(i)
        root=f.new(name)
        docs=root/'docs'
        file=docs/prefix/'note'
        file.parent.mkdir(parents=True)
        file.write_text('original')
        f.call('git','add','-f','docs',cwd=root)
        f.call('git','commit','-qm','before relocation',cwd=root)
        moved=root/dest
        moved.parent.mkdir(parents=True)
        docs.rename(moved)
        docs.symlink_to(dest)
        file.write_text('personal')
        result=f.bw('cool',name,'--discard-caches',ok=False)
        assert 'tracked path inside cache' in result.stderr and file.read_text()=='personal'


def mixed_installations(f):
    app=f.repo/'packages/app'
    app.mkdir(parents=True)
    (app/'index.js').write_text('module.exports=1')
    f.call('git','add','packages')
    f.call('git','commit','-qm','app')
    modules=app/'node_modules'
    lib=modules/'lib'
    lib.mkdir(parents=True)
    (lib/'index.js').symlink_to('../../index.js')
    (modules/'peer').symlink_to('../../../node_modules/dep0')
    (f.repo/'node_modules/local').symlink_to('../packages/app/node_modules/lib')
    for i in range(70):
        pkg=modules/f'pkg{i}'
        pkg.mkdir()
        (pkg/'current').symlink_to('../lib')
        for j in range(12):(pkg/f'dir{j}').mkdir()
    first=Path(f.bw('ready','one').stdout.strip())
    cache,=f.store.glob('.layout-nested-*')
    files=[cache,f.store/'.layout-v2']
    inodes=[p.stat().st_ino for p in files]
    assert cache.read_bytes()[:4]==bytes.fromhex('28b52ffd')
    (first/'node_modules/local/index.js').write_text('module.exports=2')
    (first/'packages/app/node_modules/peer/index.js').write_text('private')
    assert (app/'index.js').read_text()=='module.exports=1'
    assert (f.repo/'node_modules/dep0/index.js').read_text()=='export default 1'
    second=Path(f.bw('ready','two').stdout.strip())
    assert inodes==[p.stat().st_ino for p in files]
    assert (second/'packages/app/node_modules/pkg69/current/index.js').resolve()==second/'packages/app/index.js'
    assert f.call('node','-p','require("local")',cwd=second).stdout.strip()=='1'
    # With only part of the top-level installation missing, a cached
    # nested link must consult the private target before publication.
    partial=f.new('partial')
    dep=partial/'node_modules/dep0'
    dep.parent.mkdir()
    dep.symlink_to(f.repo/'node_modules/dep0')
    f.bw('ready','partial',ok=False)
    assert not (partial/'packages/app/node_modules').exists()
    assert not (partial/'node_modules/local').is_symlink()
    dep.unlink()
    dep.mkdir()
    (dep/'index.js').write_text('existing')
    f.bw('ready','partial')
    assert (partial/'packages/app/node_modules/peer/index.js').read_text()=='existing'
    deep=modules/'pkg69/dir11'
    (deep/'escape').symlink_to(f.repo)
    third=f.new('three')
    f.bw('ready','three',ok=False)
    assert not (third/'node_modules').exists() and not (third/'packages/app/node_modules').exists()
    (deep/'escape').unlink()
    (deep/'.ENV.local').write_text('omit')
    (deep/'data').write_text('keep')
    f.bw('ready','three')
    dest=third/deep.relative_to(f.repo)
    assert (dest/'data').read_text()=='keep' and not (dest/'.ENV.local').exists()


def nested_installation(f):
    for rel in ('services/api','shared'):
        (f.repo/rel).mkdir(parents=True)
        (f.repo/rel/'index.js').write_text('module.exports=42')
    f.call('git','add','services','shared')
    f.call('git','commit','-qm','nested')
    rel=Path('services/api/node_modules')
    modules=f.repo/rel
    (f.repo/'node_modules').rename(modules)
    (modules/'.pnpm/package/node_modules/local').mkdir(parents=True)
    (modules/'local').symlink_to('.pnpm/package/node_modules/local')
    (modules/'shared').symlink_to('../../../shared')
    first=Path(f.bw('ready','one').stdout.strip())
    assert (first/rel/'shared').resolve()==first/'shared'
    cache,=f.store.glob('.layout-nested-*')
    saved=cache.read_bytes()
    second=f.new('two')
    (second/'shared').rename(second/'moved')
    (second/'shared').symlink_to(f.repo/'shared')
    f.bw('ready','two',ok=False)
    assert not (second/rel).exists()
    (second/'shared').unlink()
    (second/'shared').symlink_to('moved')
    cache.write_bytes(saved[:-5])
    (modules/'dep0/index.js').write_text('updated')
    f.bw('ready','two')
    assert cache.read_bytes()==saved and (second/rel/'shared').resolve()==second/'moved'
    assert (second/rel/'dep0/index.js').read_text()=='updated'
    assert (first/rel/'dep0/index.js').read_text()=='export default 1'
    third=f.new('three')
    (third/rel/'dep0').mkdir(parents=True)
    (third/rel/'dep0/index.js').write_text('mine')
    f.bw('ready','three')
    assert (third/rel/'dep0/index.js').read_text()=='mine' and (third/rel/'local').is_dir()


def many_installations(f):
    # More roots than cache slots. Concurrent writers can replace a slot
    # while another process validates it for a different installation.
    for i in range(17):
        app=f.repo/f'app{i}'
        app.mkdir()
        (app/'index.js').write_text(str(i))
        modules=app/'node_modules'
        for j in range(48):(modules/f'dep{j}').mkdir(parents=True)
        (modules/'local').symlink_to('../index.js')
        (modules/'dep47/value').write_text(str(i))
    f.call('git','add','.')
    f.call('git','commit','-qm','many roots')
    def launch(i):
        return Path(f.bw('ready',f'job{i}').stdout.strip())
    with ThreadPoolExecutor(3) as pool:roots=list(pool.map(launch,range(3)))
    caches={p:p.stat().st_ino for p in f.store.glob('.layout-nested-*')}
    assert len(caches)==16
    roots.append(launch(3))
    assert caches=={p:p.stat().st_ino for p in f.store.glob('.layout-nested-*')}
    for root in roots:
        for i in range(17):
            modules=root/f'app{i}/node_modules'
            assert (modules/'local').resolve()==root/f'app{i}/index.js'
            assert (modules/'dep47/value').read_text()==str(i)
            (modules/'dep47/value').write_text('private')
            assert (f.repo/f'app{i}/node_modules/dep47/value').read_text()==str(i)


def service_cleanup(f):
    # A service can have a lock even when no root packages were installed.
    deps=f.lab/'offline'
    (f.repo/'node_modules').rename(deps)
    manifest={'name':'root','dependencies':{'dep0':'file:'+str(deps/'dep0')}}
    (f.repo/'package.json').write_text(json.dumps(manifest))
    app=f.repo/'nested'
    (app/'node_modules').mkdir(parents=True)
    (app/'node_modules/test').write_text('installed')
    def lock(folder,version):
        (folder/'package.json').write_text(json.dumps(dict(name='client',version=version)))
        f.call('npm','install','--offline','--package-lock-only','--ignore-scripts',cwd=folder)
    lock(app,'1.0.0')
    f.call('git','add','.')
    f.call('git','commit','-qm','independent service')
    for name in ['unknown','changed']:
        root=f.new(name)
        if name=='changed':
            f.bw('ready',name)
            lock(root/'nested','2.0.0')
            f.call('git','commit','-qam','updated service',cwd=root)
        f.env['npm_config_package_lock']='false'
        f.bw('run',name,'--','npm','install','--offline','--ignore-scripts')
        f.env.pop('npm_config_package_lock')
        assert status(f)[name]['packages']==('lock-changed' if name=='changed' else 'private-unverified')
        assert (root/'node_modules/dep0').resolve()==deps/'dep0'
        f.bw('remove',name,'--confirm',ok=False)
        f.bw('remove',name,'--confirm','--discard-packages')
        assert not root.parent.exists() and (deps/'dep0/index.js').is_file()
    manual=f.new('manual')
    (manual/'node_modules').mkdir()
    (manual/'node_modules/mine').write_text('keep')
    f.bw('remove','manual','--confirm','--discard-packages',ok=False)
    assert (manual/'node_modules/mine').read_text()=='keep'


def service_locks(f):
    f.call('npm','install','--offline','--ignore-scripts','--package-lock-only')
    f.call('git','add','package-lock.json')
    f.call('git','commit','-qm','root npm lock')
    path=Path('services/team ü/api')
    app=f.repo/path
    app.mkdir(parents=True)
    cmd=('npm','install','--offline','--ignore-scripts','--package-lock-only')
    def generate(folder,version):
        manifest=folder/'package.json'
        manifest.write_text(json.dumps(dict(name='service',version=version)))
        f.call(*cmd,cwd=folder)
    generate(app,'1.0.0')
    f.call('git','add','services')
    f.call('git','commit','-qm','service')
    (app/'node_modules').mkdir()
    (app/'node_modules/version').write_text('installed')
    root=f.new('edit')
    local=root/path
    lock=Path('package-lock.json')
    assert (app/lock).read_bytes()==(local/lock).read_bytes()
    generate(local,'2.0.0')
    assert (app/lock).read_bytes()!=(local/lock).read_bytes()
    for args in [('ready','edit'),('view','edit','--','touch','started'),
                 ('view','edit','--tree','--','touch','started'),('run','edit','--','touch','started')]:
        assert 'lockfile changed' in f.bw(*args,ok=False).stderr
        assert not (root/'started').exists()
        assert not (root/'node_modules').exists() and not (local/'node_modules').exists()
    f.call('git','restore','services',cwd=root)
    f.bw('ready','edit')
    (local/'node_modules/version').write_text('my edit')
    generate(local,'2.0.0')
    assert status(f)['edit']['packages']=='lock-changed'
    assert 'lockfile changed' in f.bw('ready','edit').stderr
    # A root npm install cannot acknowledge a separate service change.
    f.bw('run','edit','--','npm','install','--offline','--ignore-scripts')
    assert status(f)['edit']['packages']=='lock-changed'
    warning=f.bw('ready','edit').stderr
    assert 'nested lockfile changed' in warning and 'bw run' not in warning and str(path/lock) in warning
    assert (local/'node_modules/version').read_text()=='my edit'
    assert (app/'node_modules/version').read_text()=='installed'
    f.call('git','restore','services',cwd=root)
    assert status(f)['edit']['packages']=='private'
    f.bw('remove','edit','--confirm','--discard-packages')
    assert not root.parent.exists() and not list(f.store.glob('.interrupted-*'))
    # Simultaneous matching edits in both trees must not fool the baseline.
    before=f.new('pin')
    generate(before/path,'3.0.0')
    generate(app,'3.0.0')
    assert (app/lock).read_bytes()==(before/path/lock).read_bytes()
    assert str(path/lock) in f.bw('ready','pin',ok=False).stderr
    assert not (before/'node_modules').exists()
    f.call('git','restore','services')
    f.call('git','restore','services',cwd=before)
    f.bw('ready','pin')
    assert (before/path/'node_modules/version').read_text()=='installed'


def ancestor_locks(f):
    top=Path('services')
    app=f.repo/top
    app.mkdir()
    (app/'package.json').write_text('{"name":"services","version":"1.0.0"}')
    f.call('npm','install','--offline','--ignore-scripts','--package-lock-only',cwd=app)
    for name in ['api','ui']:
        directory=app/name
        (directory/'node_modules').mkdir(parents=True)
        (directory/'source').write_text(name)
        (directory/'node_modules/version').write_text(name)
    f.call('git','add','services')
    f.call('git','commit','-qm','shared lock')
    first=f.new('teams')
    marker=first.parent/'origin/.nested-locks'
    assert marker.read_text().count('services/package-lock.json')==1
    older=Path(f.bw('new','predates','--from','HEAD~1').stdout.strip())
    rejected=f.bw('ready','predates',ok=False)
    assert 'services/package-lock.json' in rejected.stderr and not (older/'node_modules').exists()
    f.call('git','branch','stable')
    (app/'package.json').write_text('{"name":"services","version":"2.0.0"}')
    f.call('npm','install','--offline','--ignore-scripts','--package-lock-only',cwd=app)
    f.call('git','commit','-qam','update service')
    f.bw('ready','teams',ok=False)
    other=Path(f.bw('new','branch','--branch','stable').stdout.strip())
    assert (other/top/'package-lock.json').read_bytes()==(first/top/'package-lock.json').read_bytes()
    f.bw('ready','branch',ok=False)
    assert not (other/top/'api/node_modules').exists()
    child=Path(f.bw('stack','teams','child').stdout.strip())
    f.bw('ready','child',ok=False)
    assert not (child/'node_modules').exists()
    current=Path(f.bw('ready','current').stdout.strip())
    assert (current/top/'api/node_modules/version').read_text()=='api'
    assert (current/top/'ui/node_modules/version').read_text()=='ui'


def fresh_directory_links(f):
    app=f.repo/'client'
    app.mkdir()
    (app/'source').write_text('original')
    f.call('git','add','client')
    f.call('git','commit','-qm','client')
    modules=app/'node_modules'
    modules.mkdir()
    (modules/'.DS_Store').write_text('finder')
    (modules/'target').mkdir()
    for i in range(96):
        folder=modules/f'long-named-service-package-for-a-directory-shortcut-{i}'
        folder.mkdir()
        (folder/'peer').symlink_to('../target')
    first=Path(f.bw('ready','one').stdout.strip())
    cache,=f.store.glob('.layout-nested-*')
    assert (first/'client/node_modules/long-named-service-package-for-a-directory-shortcut-0/peer').resolve()==first/'client/node_modules/target'
    # A rejected inventory may have already indexed the original target.
    # Replacing it with a source link must invalidate all those shortcuts.
    (modules/'target').rmdir()
    (modules/'target').symlink_to('../source')
    second=f.new('two')
    (second/'client/source').rename(second/'client/moved')
    (second/'client/source').symlink_to(app/'source')
    f.bw('ready','two',ok=False)
    assert not (second/'node_modules').exists() and not (second/'client/node_modules').exists()
    (second/'client/source').unlink()
    (second/'client/source').symlink_to('moved')
    cache.write_bytes(cache.read_bytes()[:-3])
    f.bw('ready','two')
    assert (second/'client/node_modules/long-named-service-package-for-a-directory-shortcut-90/peer').resolve()==second/'client/moved'


def omitted_registration(f):
    f.call('git','branch','chosen')
    saved=f.repo/'.git/worktrees'
    missing=saved/'interrupted'
    missing.mkdir(parents=True)
    (missing/'locked').write_text('setup in progress')
    for args in [('new','fresh'),('new','chosen','--branch','chosen')]:
        result=f.bw(*args,ok=False)
        assert str(missing) in result.stderr and 'git worktree list' in result.stderr,result
        assert not (f.store/args[1]).exists()
    assert (missing/'locked').read_text()=='setup in progress'
    assert not (f.repo/'.git/refs/heads/fresh').exists()
    (missing/'locked').unlink()
    missing.rmdir()
    assert f.new('fresh').is_dir()


def frozen_guard(f):
    import fcntl
    import shutil
    import sys
    # This name conflicts with main. The image must never be copied or
    # mounted, even when a concurrent registration delays the initial check.
    f.call('git','switch','--detach')
    tip=f.call('git','rev-parse','HEAD').stdout.strip()
    (f.store/('.image-'+tip)/'fs').mkdir(parents=True)
    tools=f.lab/'tools'
    tools.mkdir()
    lock=f.store/'.git.registration.lock'
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'],CHECK_LOCK=str(lock),PYTHON=sys.executable)
    (f.lab/'check.py').write_text("""import fcntl,os,sys
with open(os.environ['CHECK_LOCK'],'r') as gate:
    try:fcntl.flock(gate,fcntl.LOCK_SH|fcntl.LOCK_NB)
    except BlockingIOError:sys.exit(0)
sys.exit('guard ran outside the exclusive registration lock')
""")
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
  *"worktree list --porcelain"*)
    "$PYTHON" "$HOME/check.py"
    touch "$HOME/locked" ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    with lock.open('a') as gate,ThreadPoolExecutor(1) as pool:
        fcntl.flock(gate,fcntl.LOCK_SH)
        job=pool.submit(f.bw,'new','MAIN',ok=False)
        try:
            limit=time.monotonic()+7
            while len(list(f.store.glob('.*.lock')))<2:
                assert not job.done() and time.monotonic()<limit
                time.sleep(.01)
            time.sleep(.04)
            assert not job.done() and not (f.lab/'locked').exists()
        finally:fcntl.flock(gate,fcntl.LOCK_UN)
        assert 'conflict' in job.result(timeout=12).stderr
    assert (f.lab/'locked').exists() and not (f.repo/'.git/worktrees').exists()


def queued_registration(f):
    import fcntl
    # A blocked launch must retain its own slot and check the namespace
    # again after the registration writer establishes a different spelling.
    f.store.mkdir()
    f.call('git','branch','later')
    with (f.store/'.git.registration.lock').open('a') as gate,ThreadPoolExecutor(2) as pool:
        fcntl.flock(gate,fcntl.LOCK_EX)
        jobs=[pool.submit(f.bw,'new','queue',ok=False),
              pool.submit(f.bw,'new','later','--branch','later',ok=False)]
        try:
            limit=time.monotonic()+8
            while not ((f.store/'queue/files').is_dir() and (f.store/'later/branch').is_file()):
                assert not any(job.done() for job in jobs) and time.monotonic()<limit
                time.sleep(.01)
            time.sleep(.04)
            assert not any(job.done() for job in jobs)
            assert not (f.repo/'.git/refs/heads/queue').exists()
            assert not (f.store/'later/project').exists()
            f.call('git','branch','Queue')
            f.call('git','worktree','add','-q',f.lab/'independent','later')
            f.call('git','pack-refs','--all')
        finally:fcntl.flock(gate,fcntl.LOCK_UN)
        for job in jobs:assert 'conflict' in job.result(timeout=12).stderr
    assert not (f.store/'queue').exists() and not (f.store/'later').exists()
    assert f.call('git','branch','--show-current',cwd=f.lab/'independent').stdout.strip()=='later'
    assert f.call('git','worktree','list','--porcelain').stdout.count('worktree ')==2
    assert set(f.call('git','for-each-ref','--format=%(refname:short)','refs/heads/').stdout.splitlines())=={'Queue','later','main'}


def pending_registration(f):
    import fcntl
    # Simulate the point between creation of a worktree's administrative
    # directory and publication of its HEAD by a simultaneous sibling.
    other=f.lab/'unmanaged'
    f.call('git','worktree','add','--orphan','-b','Pending',other)
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=other).stdout.strip())
    (other/'private').write_text('retain')
    slot=f.store/'pending'
    f.store.mkdir()
    with (f.store/'.git.registration.lock').open('a') as gate,ThreadPoolExecutor(1) as pool:
        fcntl.flock(gate,fcntl.LOCK_SH)
        head=admin/'HEAD'
        head.rename(admin/'HEAD.lock')
        job=pool.submit(f.bw,'new','pending',ok=False)
        try:
            limit=time.monotonic()+8
            while not (slot/'files').is_dir():
                assert not job.done() and time.monotonic()<limit
                time.sleep(.01)
            time.sleep(.04)
            assert not job.done() and not (f.repo/'.git/refs/heads/pending').exists()
        finally:
            (admin/'HEAD.lock').rename(head)
            fcntl.flock(gate,fcntl.LOCK_UN)
        assert 'conflict' in job.result(timeout=12).stderr
    assert not slot.exists() and (other/'private').read_text()=='retain'
    assert f.call('git','symbolic-ref','HEAD',cwd=other).stdout.strip()=='refs/heads/Pending'
    f.call('git','rev-parse','--verify','HEAD',cwd=other,ok=False)


def broken_registration(f):
    other=f.lab/'unmanaged'
    f.call('git','worktree','add','--orphan','-b','Other/branch',other)
    admin=Path(f.call('git','rev-parse','--absolute-git-dir',cwd=other).stdout.strip())
    (other/'mine').write_text('private')
    original=f.call('git','branch','--list').stdout
    for file,value in [('HEAD',None),('HEAD',b''),('HEAD',b'unreadable'),('gitdir',None)]:
        marker=admin/file
        saved=marker.read_bytes()
        marker.unlink()
        if value is not None:marker.write_bytes(value)
        try:
            for args in [('new','other/branch'),('ready','other/branch','--from','main')]:
                assert 'incomplete worktree registration' in f.bw(*args,ok=False).stderr
                assert (marker.read_bytes() if marker.exists() else None)==value
                assert not (f.repo/'.git/refs/heads/other').exists()
        finally:marker.write_bytes(saved)
        assert f.call('git','symbolic-ref','HEAD',cwd=other).stdout.strip()=='refs/heads/Other/branch'
        f.call('git','rev-parse','--verify','HEAD',cwd=other,ok=False)
        assert (other/'mine').read_text()=='private'
        assert f.call('git','branch','--list').stdout==original
    # A real detached worktree with a conventional commit remains usable.
    f.call('git','switch','--detach','main',cwd=other)
    root=f.new('other/branch')
    assert status(f)['other/branch']['state']=='clean'
    assert (other/'mine').read_text()=='private' and root.is_dir()


def parallel_branches(f):
    import shutil
    import subprocess
    from pressure_test import CLI
    f.call('git','branch','topic/base')
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
if test "$#" -ge 5 && test "$3" = branch && test "$4" = --quiet; then
    case "$5" in
        topic/One|topic/Two|topic/Three)
            touch "$HOME/seen-${5#topic/}"
            i=0
            while test ! -f "$HOME/release"; do
                i=$((i+1))
                test "$i" -lt 600 || exit 80
                sleep 0.02
            done ;;
    esac
fi
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    def launch(name):
        return subprocess.run([CLI,'new',name],cwd=f.repo,env=f.env,capture_output=True,text=True,timeout=30)
    with ThreadPoolExecutor(3) as pool:
        names=['topic/One','topic/Two','topic/Three']
        jobs=[pool.submit(launch,name) for name in names]
        try:
            limit=time.monotonic()+8
            while len(list(f.lab.glob('seen-*')))<2:
                assert time.monotonic()<limit, 'independent branches blocked each other'
                time.sleep(0.01)
        finally:
            (f.lab/'release').touch()
        for name,job in zip(names,jobs):
            result=job.result()
            assert result.returncode==0,result
            root=Path(result.stdout.strip())
            assert f.call('git','branch','--show-current',cwd=root).stdout.strip()==name
            (root/'staged').write_text(name)
            f.call('git','add','staged',cwd=root)
        for name,job in zip(names,jobs):
            assert f.call('git','show',':staged',cwd=Path(job.result().stdout.strip())).stdout==name
        from threading import Barrier
        def together(name):
            gate.wait()
            return launch(name)
        for pair in [('topic/Task','topic/task'),('topic/ref','topic/ref/sub'),('fresh/one','fresh/two')]:
            gate=Barrier(2,timeout=8)
            results=list(pool.map(together,pair))
            expected=[0,0] if pair[0]=='fresh/one' else [0,1]
            assert sorted(r.returncode for r in results)==expected,results
    assert len(status(f))==7 and not f.call('git','status','--porcelain').stdout


def vanished_parent(f):
    registration_retry(f,parent=True)


def vanished_worktree(f):
    registration_retry(f,vanished=True)


def directory_links(f):
    # Large enough for multiple blocks of link records. No particular
    # package manager, root ordering or package name is required.
    modules=f.repo/'node_modules'
    bucket=modules/'@team'
    bucket.mkdir()
    for i in range(240):
        path=modules/f'pkg-{i}/lib'
        path.mkdir(parents=True)
        (path/'value').write_text(str(i))
        (bucket/f'long-package-name-{i}').symlink_to(f'../pkg-{i}/lib')
    first=Path(f.bw('ready','first').stdout.strip())
    cache=f.store/'.layout-v2'
    inode=cache.stat().st_ino
    member=Path('node_modules/@team/long-package-name-221/value')
    (first/member).write_text('private')
    (f.repo/member).write_text('live')
    second=Path(f.bw('ready','second').stdout.strip())
    assert cache.stat().st_ino==inode
    assert (second/member).read_text()=='live' and (first/member).read_text()=='private'
    assert (second/member).resolve()==second/'node_modules/pkg-221/lib/value'
    # The lexical target would be a known directory. Follow the actual
    # intermediate link to the project root before interpreting "..".
    (modules/'junction').symlink_to('..')
    victim=bucket/'long-package-name-221'
    victim.unlink()
    victim.symlink_to('../junction/../pkg-221/lib')
    f.bw('ready','blocked',ok=False)
    assert not os.path.lexists(f.store/'blocked/project/node_modules')
    assert (second/member).read_text()=='live'
    # The first failure rebuilt the inventory. Repeat with the same
    # inventory to exercise the large cached link group.
    blocked=cache.stat().st_ino
    f.bw('ready','still-blocked',ok=False)
    assert not os.path.lexists(f.store/'still-blocked/project/node_modules')
    assert cache.stat().st_ino==blocked
    victim.unlink()
    victim.symlink_to('../pkg-220/lib')
    repaired=Path(f.bw('ready','repaired').stdout.strip())
    assert (repaired/member).read_text()=='220'
    # Changing a directory into a link invalidates the entire proof.
    (modules/'pkg-220/lib').rename(f.lab/'saved')
    (modules/'pkg-220/lib').symlink_to(f.lab/'saved')
    f.bw('ready','outside',ok=False)
    assert not os.path.lexists(f.store/'outside/project/node_modules')
    assert (f.lab/'saved/value').read_text()=='220'


def deep_packages(f):
    modules=f.repo/'node_modules'
    path=modules.joinpath(*['nested']*32)
    path.mkdir(parents=True)
    (path/'index.js').write_text('private')
    other=modules.joinpath(*['nested']*12,'sibling',*['inner']*15)
    other.mkdir(parents=True)
    (other/'leaf').write_text('also deep')
    f.new('inspect')
    f.bw('view','inspect','--','test','-L','node_modules/dep0')
    cache=f.store/'.layout-v2'
    inode=cache.stat().st_ino
    cached=Path(f.bw('ready','cached').stdout.strip())
    assert cache.stat().st_ino==inode
    assert (cached/path.relative_to(f.repo)/'index.js').read_text()=='private'
    assert (cached/other.relative_to(f.repo)/'leaf').read_text()=='also deep'
    (path/'peer').symlink_to('index.js')
    (path/'.env.local').write_text('filtered')
    root=Path(f.bw('ready','deep').stdout.strip())
    dest=root/path.relative_to(f.repo)
    assert (dest/'peer').read_text()=='private' and not (dest/'.env.local').exists()
    (dest/'peer').write_text('edit')
    assert (path/'index.js').read_text()=='private'
    (path/'escape').symlink_to(f.lab)
    f.bw('ready','unsafe',ok=False)
    assert not os.path.lexists(f.store/'unsafe/project/node_modules')


def wide_packages(f):
    # Multiple cursor buffers with a late filtered file and Unicode names.
    pkg=f.repo/'node_modules/wide'
    pkg.mkdir()
    for i in range(1150):
        (pkg/f'long-filename-in-one-package-{i:04}.js').write_text(str(i))
    sub=pkg/'nested ö'
    sub.mkdir()
    (sub/'target').write_text('utf8')
    (pkg/'latest').symlink_to('nested ö/target')
    root=Path(f.bw('ready','wide').stdout.strip())
    assert (root/'node_modules/wide/latest').read_text()=='utf8'
    (sub/'.NPMRC').write_text('filtered')
    second=Path(f.bw('ready','filtered').stdout.strip())
    assert not (second/'node_modules/wide/nested ö/.NPMRC').exists()
    assert (second/'node_modules/wide/long-filename-in-one-package-1149.js').read_text()=='1149'
    (pkg/'zzzzzzzz').symlink_to(f.lab)
    f.bw('ready','unsafe',ok=False)
    assert not os.path.lexists(f.store/'unsafe/project/node_modules')


def mixed_virtual(f):
    modules=f.repo/'node_modules'
    for i in range(64):
        package=modules/f'.pnpm/lib-{i}/node_modules/lib'
        package.mkdir(parents=True)
        (package/'value').write_text(str(i))
        (package.parent/'peer').symlink_to('lib')
        sibling=modules/f'sibling-{i}'
        sibling.mkdir()
        (sibling/'value').write_text(str(i))
    store_file=modules/'.pnpm/lib-60/node_modules/lib/.npmrc'
    flat_file=modules/'sibling-58/.env.local'
    store_file.write_text('private')
    flat_file.write_text('private')
    bad=modules/'.pnpm/lib-52/node_modules/unsafe'
    bad.symlink_to(f.lab)
    f.bw('ready','blocked',ok=False)
    assert not os.path.lexists(f.store/'blocked/project/node_modules')
    bad.unlink()
    assert not (f.store/'.layout-v2').exists()
    unsafe=modules/'sibling-49/unsafe'
    unsafe.symlink_to(f.lab)
    f.bw('ready','unsafe-sibling',ok=False)
    assert not os.path.lexists(f.store/'unsafe-sibling/project/node_modules')
    unsafe.unlink()
    run=f.new('filtered-run')
    f.bw('run','filtered-run','--','test','-f','node_modules/sibling-58/value')
    assert not (run/store_file.relative_to(f.repo)).exists()
    assert not (run/flat_file.relative_to(f.repo)).exists()
    root=Path(f.bw('ready','filtered').stdout.strip())
    assert not (root/store_file.relative_to(f.repo)).exists()
    assert not (root/flat_file.relative_to(f.repo)).exists()
    for i in range(64):
        for rel in [f'.pnpm/lib-{i}/node_modules/peer/value',f'sibling-{i}/value']:
            value=root/'node_modules'/rel
            assert value.read_text()==str(i)
            value.write_text('agent')
            assert (modules/rel).read_text()==str(i)
    store_file.unlink()
    flat_file.unlink()
    cache=f.store/'.layout-v2'
    assert not cache.exists()
    # Read-only views cannot link a virtual install, so skip inventory
    # creation. A subsequent writable open should populate it.
    second=f.new('deferred')
    f.bw('view','deferred','--','test','-f','node_modules/.pnpm/lib-1/node_modules/peer/value')
    assert not cache.exists()
    f.bw('ready','deferred')
    assert cache.is_file() and (second/'node_modules/sibling-58/value').read_text()=='58'
    cache.unlink()
    third=f.new('later')
    f.bw('run','later','--','test','-f','node_modules/sibling-15/value')
    assert cache.is_file() and (third/'node_modules/.pnpm/lib-60/node_modules/peer/value').read_text()=='60'


def virtual_view(f):
    f.call('npm','install','--package-lock-only','--offline','--ignore-scripts')
    f.call('git','add','package-lock.json')
    f.call('git','commit','-qm','locked')
    modules=f.repo/'node_modules'
    store=modules/'.bun'
    store.mkdir()
    root=f.new('watch')
    (root/'value').write_text('private')
    (f.repo/'value').write_text('main')
    cmd='test ! -L node_modules && test -d node_modules/.bun'
    f.bw('batch','watch','--','sh','-ec',cmd,':::','true')
    assert not (f.store/'.layout-v2').exists()
    (store/'src').symlink_to('../../value')
    f.bw('ready','parallel')
    cmd+=' && test "$(cat node_modules/.bun/src)" = private'
    f.bw('batch','watch','--','sh','-ec',cmd,':::','true')
    assert (f.store/'.layout-v2').is_file() and not os.path.lexists(root/'node_modules')
    assert (f.repo/'value').read_text()=='main'


def workspace_layout(f):
    library=f.repo/'packages/team'
    library.mkdir(parents=True)
    (library/'index.js').write_text('module.exports=42')
    f.call('git','add','packages')
    f.call('git','commit','-qm','workspace dependency')
    modules=f.repo/'node_modules'
    scope=modules/'@team'
    scope.mkdir()
    (scope/'local').symlink_to('../../packages/team')
    (modules/'self').symlink_to('..')
    (modules/'dep0/peer').symlink_to('../@team/local')
    (modules/'.bin').mkdir()
    (modules/'.bin/tool').symlink_to('../self/packages/team/index.js')
    for i in range(80):
        pkg=modules/f'pkg{i}'
        pkg.mkdir()
        (pkg/'library').symlink_to('../@team/local')
        for j in range(16):(pkg/f'dir-{j}').mkdir()
    first=Path(f.bw('ready','team/one').stdout.strip())
    cache=f.store/'.layout-v2'
    saved=cache.read_bytes()
    assert saved[:4]==bytes.fromhex('28b52ffd')
    inode=cache.stat().st_ino
    (first/'node_modules/self/packages/team/index.js').write_text('module.exports=99')
    assert f.call('node','-p','require("@team/local")',cwd=first).stdout.strip()=='99'
    assert (library/'index.js').read_text()=='module.exports=42'
    # A new destination can invalidate a link without changing any
    # directory in the source installation, including the layout root.
    second=f.new('team/two')
    d=second/'packages/team'
    d.rename(second/'renamed')
    d.symlink_to(library)
    f.bw('ready','team/two',ok=False)
    assert not os.path.lexists(second/'node_modules') and cache.stat().st_ino==inode
    d.unlink()
    d.symlink_to('../renamed')
    f.bw('ready','team/two')
    assert cache.stat().st_ino==inode
    for rel in ['@team/local','dep0/peer','pkg79/library']:
        assert (second/'node_modules'/rel).resolve()==second/'renamed'
    assert (second/'node_modules/.bin/tool').resolve()==second/'renamed/index.js'
    assert f.call('node','-p','require("@team/local")',cwd=second).stdout.strip()=='42'
    cache.write_bytes(saved[:-5])
    third=Path(f.bw('ready','team/three').stdout.strip())
    assert cache.read_bytes()==saved and (third/'node_modules/self').resolve()==third
    # Every partition matters, even after a successful cache hit.
    escape=modules/'pkg78/dir-15/escape'
    escape.symlink_to(f.lab)
    f.bw('ready','team/four',ok=False)
    assert not (Path(f.bw('path','team/four').stdout.strip())/'node_modules').exists()
    escape.unlink()
    (modules/'pkg78/dir-15/.npmrc').write_text('private')
    fourth=Path(f.bw('ready','team/four').stdout.strip())
    assert not (fourth/'node_modules/pkg78/dir-15/.npmrc').exists()
    assert (first/'packages/team/index.js').read_text()=='module.exports=99'


def nested_view(f):
    modules=f.repo/'node_modules'
    (f.repo/'source').write_text('main')
    (modules/'@team').mkdir()
    (modules/'@team/local').symlink_to('../../source')
    (modules/'dep0/peer').symlink_to('../@team/local')
    for branch in ['one','two']:
        root=f.new(branch)
        (root/'source').write_text(branch)
        for command in [('cat','node_modules/dep0/peer'),
                        ('node','-p','require("fs").readFileSync("node_modules/dep0/peer","utf8")')]:
            assert f.bw('view',branch,'--',*command).stdout.strip()==branch
            assert not os.path.lexists(root/'node_modules')
    assert (f.repo/'source').read_text()=='main'
    (root/'source').unlink()
    (root/'source').symlink_to(f.repo/'source')
    f.bw('view','two','--','touch','unexpected',ok=False)
    assert not (root/'unexpected').exists() and not os.path.lexists(root/'node_modules')


def workspace_view(f):
    # A writable layout may be cloned, but it cannot back a whole-tree
    # symlink. That would redirect self imports to the original checkout.
    f.call('npm','install','--package-lock-only','--offline','--ignore-scripts')
    f.call('git','add','package-lock.json')
    f.call('git','commit','-qm','locked')
    (f.repo/'node_modules/self').symlink_to('..')
    root=Path(f.bw('ready','work').stdout.strip())
    assert (root/'node_modules/self').resolve()==root
    cache=f.store/'.layout-v2'
    stamp=cache.stat().st_ino
    other=f.new('watch')
    (other/'local').write_text('here')
    script='test ! -L node_modules && test -f node_modules/self/local'
    f.bw('batch','watch','--','sh','-ec',script,':::','sh','-ec',script)
    assert cache.stat().st_ino==stamp and not os.path.lexists(other/'node_modules')
    assert not (f.repo/'local').exists()


def relocated_links(f):
    lib=f.repo/'lib'
    lib.mkdir()
    (lib/'index.js').write_text('source')
    f.call('git','add','lib')
    f.call('git','commit','-qm','lib')
    (f.repo/'node_modules/local').symlink_to('../lib')
    first=f.new('first')
    (first/'lib/index.js').write_text('local')
    f.bw('view','first','--tree','--','grep','local','node_modules/local/index.js')
    assert (f.store/'.installed').is_dir()
    root=f.new('second')
    (root/'lib').rename(root/'other')
    (root/'lib').symlink_to(lib)
    for cmd in [('view','second','--tree','--','touch','ran'),
                ('view','second','--','touch','ran'),
                ('run','second','--','bun','test','./build.js'),
                ('ready','second')]:
        result=f.bw(*cmd,ok=False)
        assert 'link' in result.stderr
        assert not (root/'ran').exists() and not os.path.lexists(root/'node_modules')
        assert not (root.parent/'.borrow').exists() and not (root.parent/'.hydrating').exists()
    (root/'lib').unlink()
    (root/'lib').symlink_to('other')
    (root/'other/index.js').write_text('other')
    assert 'reused installed tree' in f.bw('view','second','--tree','--','grep','other','node_modules/local/index.js').stderr
    f.bw('ready','second')
    assert (root/'node_modules/local').resolve()==root/'other'
    assert (lib/'index.js').read_text()=='source'


def filtered_links(f):
    pkg=f.repo/'node_modules/dep0'
    (pkg/'.env').symlink_to(f.lab/'secret')
    (pkg/'.git').mkdir()
    (pkg/'.git/escape').symlink_to('../../../../..')
    (f.lab/'secret').write_text('private')
    for name in ['cold','reused']:
        root=f.new(name)
        outcome=f.bw('view',name,'--tree','--','sh','-ec',
            'test ! -L node_modules/dep0/.env && test ! -e node_modules/dep0/.git && test -f node_modules/dep0/index.js')
        if name=='reused':assert 'reused installed tree' in outcome.stderr
        assert not (root/'node_modules').exists()
    active=Path(f.bw('ready','active').stdout.strip())/'node_modules/dep0'
    assert not os.path.lexists(active/'.env') and not (active/'.git').exists()
    assert (active/'index.js').is_file() and (f.lab/'secret').read_text()=='private'
    # These caches aren't removed by the private configuration filter.
    (pkg/'.next').mkdir()
    (pkg/'.next/escape').symlink_to(f.lab)
    f.bw('view','reused','--tree','--','touch','ran',ok=False)
    assert not (root/'ran').exists()


def local_install(f):
    shared=f.lab/'shared'
    shared.mkdir()
    (shared/'package.json').write_text(json.dumps(dict(name='shared',version='1.0.0')))
    (shared/'index.js').write_text('module.exports=19')
    root=f.new('local')
    manifest=dict(name='consumer',dependencies={'shared':'file:'+str(shared)})
    (root/'package.json').write_text(json.dumps(manifest))
    install=('run','local','--','npm','install','--offline','--ignore-scripts')
    f.bw(*install)
    pkg=root/'node_modules/shared'
    assert pkg.is_symlink() and pkg.resolve()==shared
    f.bw('ready','local')
    complete=root.parent/'complete'
    assert complete.read_bytes().endswith(b'manager-1\0')
    # The older format cannot distinguish an external npm link from an
    # accidentally escaping copied link. Preserve it and explain recovery.
    complete.write_bytes(complete.read_bytes()[:-len(b'manager-1\0')])
    result=f.bw('ready','local',ok=False)
    assert 'bw run local --' in result.stderr and pkg.resolve()==shared
    assert f.bw('path','local').stdout.strip()==str(root)
    f.bw(*install)
    f.bw('ready','local')
    assert f.call('node','-p','require("shared")',cwd=root).stdout.strip()=='19'
    assert (shared/'index.js').read_text()=='module.exports=19'


def prior_install(f):
    root=Path(f.bw('ready','older').stdout.strip())
    complete=root.parent/'complete'
    legacy=complete.read_bytes().split(b'\0')[0]+b'\0node_modules\0'
    complete.write_bytes(legacy)
    link=root/'node_modules/alias'
    link.symlink_to('../local')
    (root/'local').symlink_to(f.repo)
    changed=root/'node_modules/dep0/index.js'
    changed.write_text('my work')
    f.bw('ready','older',ok=False)
    f.bw('run','older','--','touch','ran',ok=False)
    assert complete.read_bytes()==legacy and not (root/'ran').exists()
    assert changed.read_text()=='my work' and link.is_symlink()
    (root/'local').unlink()
    (root/'local').mkdir()
    (root/'package-lock.json').write_text('{}')
    assert 'lockfile changed' in f.bw('ready','older').stderr
    assert status(f)['older']['packages']=='lock-changed'
    assert complete.read_bytes().startswith(legacy) and complete.read_bytes()!=legacy
    inode=complete.stat().st_ino
    (root/'package-lock.json').unlink()
    f.bw('ready','older')
    assert status(f)['older']['packages']=='private' and complete.stat().st_ino==inode
    assert changed.read_text()=='my work' and link.resolve()==root/'local'


def filtered_scopes(f):
    # One narrow directory can contain many scoped packages. Check the
    # private assembly on both sides of the parallel clone threshold.
    modules=f.repo/'node_modules'
    for count in (46,47,48):
        scope=modules/'@local'
        scope.mkdir(exist_ok=True)
        for i in range(count):
            pkg=scope/f'lib-{i}'
            pkg.mkdir(exist_ok=True)
            (pkg/'value').write_text(str(i))
        (scope/'.env.local').write_text('omit')
        root=Path(f.bw('ready',f'count-{count}').stdout.strip())
        copy=root/'node_modules/@local'
        assert sorted(p.name for p in copy.iterdir())==sorted(f'lib-{i}' for i in range(count))
        assert all((copy/f'lib-{i}/value').read_text()==str(i) for i in range(count))
        (copy/'lib-0/value').write_text('private')
        assert (scope/'lib-0/value').read_text()=='0'
        assert not os.path.lexists(root.parent/'.hydrating')
    hidden=scope/'lib-47/.npmrc'
    hidden.write_text('private')
    (scope/'lib-0/local').symlink_to('../../..')
    (scope/'lib-47/escape').symlink_to('../../../..')
    f.bw('ready','retry',ok=False)
    slot=f.store/'retry'
    assert not os.path.lexists(slot/'project/node_modules') and not os.path.lexists(slot/'.hydrating')
    (scope/'lib-47/escape').unlink()
    root=Path(f.bw('ready','retry').stdout.strip())
    assert (root/'node_modules/@local/lib-0/local').resolve()==root
    assert not os.path.lexists(root/'node_modules/@local/lib-47/.npmrc')
    assert (scope/'.env.local').read_text()=='omit' and hidden.read_text()=='private'
    assert (f.store/'count-48/project/node_modules/@local/lib-0/value').read_text()=='private'


def partitioned_packages(f):
    modules=f.repo/'node_modules'
    for i in range(112):
        path=modules/f'group {i}'
        path.mkdir()
        (path/'value').write_text(str(i))
        (path/'.ENV.local').write_text('private')
        (path/'link').symlink_to('../dep0/index.js')
    # One worker refusing an unsafe root must veto the entire launch.
    last=modules/'group 111'/'escape'
    last.symlink_to('../../..')
    f.bw('ready','blocked',ok=False)
    root=f.store/'blocked/project'
    assert not (root/'node_modules').exists() and not (root.parent/'.hydrating').exists()
    last.unlink()
    f.bw('ready','blocked')
    for i in range(112):
        path=root/'node_modules'/f'group {i}'
        assert (path/'value').read_text()==str(i)
        assert not (path/'.ENV.local').exists()
        assert (path/'link').resolve()==root/'node_modules/dep0/index.js'
    assert status(f)['blocked']['packages']=='private'


def relocation_chain(f):
    root=f.new('desk')
    modules=f.repo/'node_modules'
    lib=f.repo/'local'
    lib.mkdir()
    (lib/'inner').mkdir()
    (lib/'kept').write_text('inside')
    (modules/'linked').symlink_to('../local/inner/../kept')
    (root/'local').mkdir()
    shortcut=root/'local/inner'
    # Lexically safe but the symlink reaches the root before the final ..
    shortcut.symlink_to('..')
    (root.parent/'kept').write_text('outside')
    f.bw('ready','desk',ok=False)
    assert not (root/'node_modules').exists()
    shortcut.unlink()
    shortcut.symlink_to('inner')
    f.bw('ready','desk',ok=False)
    shortcut.unlink()
    shortcut.mkdir()
    (root/'local/kept').write_text('private')
    f.bw('ready','desk')
    assert (root/'node_modules/linked').read_text()=='private'
    assert (root.parent/'kept').read_text()=='outside'


def delayed_publication(f):
    import fcntl
    old=f.call('git','rev-parse','HEAD').stdout.strip()
    f.call('git','commit','-q','--allow-empty','-m','base')
    original=Path(f.bw('ready','existing').stdout.strip())
    cases=('ok','branch','marker','local')
    for name in cases:
        f.call('git','branch','topic/'+name)
    # Hold the scheduling lock beyond its budget. A stalled publisher must
    # not prevent other agents from using ordinary Git or finishing setup.
    with (f.store/'.layout-v2.publish.lock').open('a') as gate, ThreadPoolExecutor(len(cases)) as pool:
        fcntl.flock(gate,fcntl.LOCK_EX)
        jobs={name:pool.submit(f.bw,'ready',name,'--branch','topic/'+name,ok=name=='ok') for name in cases}
        roots={name:f.store/name/'project' for name in cases}
        until=time.monotonic()+8
        for name,root in roots.items():
            while not (root.parent/'base').exists() or (root.parent/'git-checkout').exists():
                assert time.monotonic()<until and not jobs[name].done()
                time.sleep(.005)
            assert not os.path.lexists(root/'node_modules')
        f.call('git','update-ref','refs/heads/topic/branch',old)
        (roots['marker'].parent/'base').rename(roots['marker'].parent/'preserved')
        local=roots['local']/'node_modules/dep0'
        local.mkdir(parents=True)
        (local/'note').write_text('keep')
        assert not jobs['ok'].done()
        assert f.bw('ready','existing').stdout.strip()==str(original)
        assert f.new('source').is_dir()
        for name,job in jobs.items():
            result=job.result(timeout=10)
            root=roots[name]
            if name=='ok':
                assert result.stdout.strip()==str(root)
                assert (root/'node_modules/dep0/index.js').read_text()=='export default 1'
            elif name=='local':
                assert 'workspace changed while waiting' in result.stderr
                assert (local/'note').read_text()=='keep'
                assert not (root.parent/'complete').exists()
            else:
                message='branch moved during checkout' if name=='branch' else str(root.parent/'base')
                assert message in result.stderr,result.stderr
                assert not os.path.lexists(root/'node_modules')
                assert not (root.parent/'complete').exists()
    assert not f.call('git','status','--porcelain').stdout


def native_configuration(f):
    f.call('git','branch','topic/config')
    for key,value in [('core.worktree',str(f.repo)),('extensions.refstorage','files')]:
        if key=='extensions.refstorage':
            f.call('git','config','core.repositoryformatversion','1')
        f.call('git','config',key,value)
        root=Path(f.bw('new','desk','--branch','topic/config').stdout.strip())
        assert not (root.parent/'files').exists()
        assert f.call('git','rev-parse','--show-toplevel',cwd=root).stdout.strip()==str(root)
        assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='topic/config'
        f.bw('remove','desk','--confirm')
        f.call('git','config','--unset',key)


def dirty_source(f):
    repo=f.repo
    contents={f'lib/d{i//10}/n{i}':str(i) for i in range(80)}
    contents.update({'-option':'yes','lib/a b\tc\nd':'tabs','package-lock.json':'{}'})
    for path,value in contents.items():
        (repo/path).parent.mkdir(parents=True,exist_ok=True)
        (repo/path).write_text(value)
    (repo/'.gitignore').write_text('node_modules/\n.env\n')
    f.call('git','add','.')
    f.call('git','commit','-qm','files')
    f.call('git','branch','topic/main')
    (repo/'-option').unlink()
    (repo/'lib/a b\tc\nd').write_text('edit')
    (repo/'lib/d0/n1').write_text('x')
    (repo/'lib/d0/n2').chmod(0o755)
    (repo/'lib/d0/add').write_text('staged')
    f.call('git','mv','lib/d1/n11','lib/moved')
    f.call('git','rm','-q','lib/d1/n12')
    f.call('git','add','lib/d0')
    (repo/'lib/d0/n1').write_text('y')
    (repo/'lib/d1/n12').write_text('replacement')
    (repo/'lib/d2/.env').write_text('local')
    (repo/'lib/d2/untracked').write_text('local')
    return contents


def dirty_checkout(f):
    contents=dirty_source(f)
    index=f.repo/'.git/index'
    saved=index.read_bytes()
    for cmd,name,opts in [('new','plain',[]),('ready','desk',['--branch','topic/main']),('new','copy',['--from','HEAD'])]:
        root=Path(f.bw(cmd,name,*opts).stdout.strip())
        assert (root.parent/'files').is_dir() and not (root.parent/'prepare').exists()
        assert f.call('git','branch','--show-current',cwd=root).stdout.strip()==('topic/main' if name=='desk' else name)
        assert not f.call('git','status','--porcelain',cwd=root).stdout
        assert all((root/path).read_text()==value for path,value in contents.items())
        assert not os.access(root/'lib/d0/n2',os.X_OK)
        assert all(not (root/path).exists() for path in ['lib/d0/add','lib/moved','lib/d2/.env','lib/d2/untracked'])
        assert (root/'node_modules/dep0/index.js').exists()==(cmd=='ready')
        (root/'lib/d0/n1').write_text(name)
        f.call('git','add','lib/d0/n1',cwd=root)
        assert (f.repo/'lib/d0/n1').read_text()=='y' and index.read_bytes()==saved
    (f.repo/'package-lock.json').write_text('{"changed":true}')
    f.bw('ready','stale',ok=False)
    assert not (f.store/'stale/project/node_modules').exists()
    assert index.read_bytes()==saved


def dirty_attribute_removal(f):
    # A converted nested file can keep the same Git object and cached
    # stats across branches, while its required checkout bytes change.
    src=f.repo/'lib'
    src.mkdir()
    for i in range(16):
        (src/f'n{i}').write_text('source')
    rules=src/'.gitattributes'
    rules.write_text('*.txt text eol=crlf\n')
    text=src/'a.txt'
    text.write_bytes(b'converted\r\n')
    f.call('git','add','lib')
    f.call('git','commit','-qm','rules')
    f.call('git','branch','topic/rules')
    # Build the selection in a disposable sibling, preserving the main
    # checkout's original CRLF bytes and cached identity.
    sibling=f.lab/'sibling'
    f.call('git','worktree','add','-qb','topic/plain',sibling)
    f.call('git','rm','-q','lib/.gitattributes',cwd=sibling)
    f.call('git','commit','-qm','no conversion',cwd=sibling)
    sibling=f.lab/'reference'
    f.call('git','worktree','add','-q','--detach',sibling,'topic/plain')
    expected=(sibling/'lib/a.txt').read_bytes()
    assert expected==b'converted\n' and text.read_bytes()==b'converted\r\n'
    rules.unlink()
    for name in ['unstaged','staged']:
        if name=='staged':f.call('git','add','-u','lib/.gitattributes')
        saved=(f.repo/'.git/index').read_bytes()
        root=Path(f.bw('new',name,'--from','topic/plain').stdout.strip())
        actual=(root/'lib/a.txt').read_bytes()
        assert actual==expected,(name,actual,expected)
        assert not f.call('git','status','--porcelain',cwd=root).stdout
        assert (f.repo/'.git/index').read_bytes()==saved and text.read_bytes()==b'converted\r\n'


def dirty_selection(f):
    # An existing feature changes the same file as both the source index
    # and the working copy. Its commit alone determines the checkout.
    import shutil
    dirty_source(f)
    before=f.call('git','rev-parse','HEAD').stdout.strip()
    sibling=f.lab/'branch'
    f.call('git','worktree','add','-qb','topic/other',sibling)
    (sibling/'lib/d0/n1').write_text('committed')
    (sibling/'lib/d3/n34').unlink()
    (sibling/'extra').mkdir()
    (sibling/'extra/name').write_text('feature')
    (sibling/'extra/name').chmod(0o755)
    f.call('git','add','.',cwd=sibling)
    f.call('git','commit','-qm','different',cwd=sibling)
    selected=f.call('git','rev-parse','HEAD',cwd=sibling).stdout.strip()
    f.call('git','worktree','remove',sibling)
    saved=(f.repo/'.git/index').read_bytes()
    shim=f.lab/'shim'
    shim.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['PATH']=str(shim)+':'+f.env['PATH']
    wrapper=shim/'git'
    wrapper.write_text("""#!/bin/sh
set -e
case "$*" in
  *"worktree add "*"--no-checkout"*) "$REAL_GIT" "$@"; exit 52 ;;
esac
exec "$REAL_GIT" "$@"
""")
    wrapper.chmod(0o755)
    f.bw('new','topic','--branch','topic/other',ok=False)
    wrapper.unlink()
    slot=f.store/'topic'
    assert (slot/'git-source').read_text()==selected
    root=Path(f.bw('recover','topic','--idle').stdout.strip())
    assert (slot/'base').read_text()==before
    assert 'extra/name' in f.bw('review','topic').stdout
    copy=Path(f.bw('ready','copy','--from',selected).stdout.strip())
    assert (copy.parent/'base').read_text()==selected
    assert (copy/'node_modules/dep0/index.js').read_text()=='export default 1'
    for path in [root,copy]:
        assert (path.parent/'files').is_dir()
        assert f.call('git','rev-parse','HEAD',cwd=path).stdout.strip()==selected
        assert not f.call('git','status','--porcelain',cwd=path).stdout
        assert (path/'lib/d0/n1').read_text()=='committed'
        assert not (path/'lib/d3/n34').exists() and not (path/'lib/d2/.env').exists()
        assert (path/'extra/name').read_text()=='feature' and os.access(path/'extra/name',os.X_OK)
    assert (f.repo/'.git/index').read_bytes()==saved
    assert (f.repo/'lib/d0/n1').read_text()=='y' and (f.repo/'lib/d3/n34').read_text()=='34'


def registration_extras(f):
    import shutil
    tools=f.lab/'tools'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
    *"worktree add "*"--no-checkout"*)
        "$REAL_GIT" "$@"
        echo preserve > "$UNEXPECTED"
        if test "$STOP" = yes; then exit 48; fi
        exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    (f.repo/'.gitignore').write_text('node_modules/\n*.ignored\n')
    f.call('git','commit','-qam','ignores')
    for name,leaf,stop in [('config','.env','no'),('hidden','data.ignored','no'),('early','extra','yes')]:
        slot=f.store/name
        root=slot/'project'
        f.env.update(UNEXPECTED=str(slot/'files'/leaf),STOP=stop)
        f.bw('new',name,ok=False)
        assert not (slot/'base').exists()
        (root/'notes').write_text('mine')
        f.bw('recover',name,'--idle',ok=False)
        assert not (slot/'base').exists()
        held=slot/'files'/leaf if (slot/'files'/leaf).exists() else root/leaf
        assert held.read_text().strip()=='preserve'
        held.rename(f.lab/name)
        f.bw('recover',name,'--idle')
        assert (root/'notes').read_text()=='mine' and (slot/'base').exists()


def historical_stack(f):
    # Fresh conversion reports this unnormalised historical blob as
    # modified. The raw bytes and executable mode must still agree.
    (f.repo/'.gitattributes').write_text('*.txt text eol=lf\n')
    f.call('git','add','.gitattributes')
    raw=f.repo/'raw file.txt'
    raw.write_bytes(b'raw\r\n')
    oid=f.call('git','hash-object','-w','--no-filters',raw.name).stdout.strip()
    f.call('git','update-index','--add','--cacheinfo','100644,'+oid+','+raw.name)
    f.call('git','commit','-qm','historical')
    f.call('git','checkout-index','-f','-u',raw.name)
    clone=f.lab/'legacy'
    f.call('git','clone','-q','--no-hardlinks',f.repo,clone)
    f.repo=clone
    # The native status check can re-convert a racily clean file.
    time.sleep(1.1)
    (clone/'.git/index').touch()
    assert not f.call('git','status','--porcelain').stdout
    parent=f.new('parent')
    assert (parent/raw.name).read_bytes()==raw.read_bytes()
    child=Path(f.bw('stack','parent','child').stdout.strip())
    slot=child.parent
    file=child/raw.name
    assert file.read_bytes()==b'raw\r\n'
    (slot/'base').rename(slot/'starting')
    file.write_bytes(b'bad\r\n')
    f.bw('recover','child','--idle',ok=False)
    assert file.read_bytes()==b'bad\r\n' and not (slot/'base').exists()
    file.write_bytes(raw.read_bytes())
    file.chmod(0o755)
    f.bw('recover','child','--idle',ok=False)
    file.chmod(0o644)
    f.bw('recover','child','--idle')
    assert (slot/'base').exists() and file.read_bytes()==raw.read_bytes()


def registration_edits(f):
    # Stop between staging and publication. Changing only ctime or mode
    # must invalidate the snapshot, including when Git ignores those fields.
    import shutil
    # Three fixture files and top give 257 entries across four ranges.
    for i in range(253):
        path=f.repo/f'lib/n{i}'
        path.parent.mkdir(exist_ok=True)
        path.write_text('original')
    (f.repo/'top').write_text('original')
    f.call('git','add','.')
    f.call('git','commit','-qm','stage')
    f.call('git','config','core.filemode','false')
    f.call('git','config','core.trustctime','false')
    f.call('git','config','core.checkStat','minimal')
    tools=f.lab/'bin'
    tools.mkdir()
    f.env.update(REAL_GIT=shutil.which('git',path=f.env['PATH']),PATH=str(tools)+':'+f.env['PATH'])
    shim=tools/'git'
    shim.write_text("""#!/bin/sh
set -eu
case "$*" in
  *"worktree add "*"--no-checkout"*)
    "$REAL_GIT" "$@"
    cd "$FILES"
    case "$CHANGE" in
        chmod) chmod +x "$LEAF" ;;
        edited) cp -p "$LEAF" "$HOME/stamp"; printf modified > "$LEAF"; touch -r "$HOME/stamp" "$LEAF" ;;
        none) : ;;
    esac
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    shim.chmod(0o755)
    for layout in ['clean','dirty']:
        if layout=='dirty':
            (f.repo/'lib/n0').write_text('staged')
            f.call('git','add','lib/n0')
            (f.repo/'lib/n0').write_text('mine')
        before=(f.repo/'.git/index').read_bytes()
        for i,(leaf,change) in enumerate([('top','edited'),('lib/n1','edited'),('lib/n2','chmod'),('lib/n0','edited'),('top','none')]):
            name=f'{layout}-{i}'
            slot=f.store/name
            f.env.update(CHANGE=change,LEAF=leaf,FILES=str(slot/'files'))
            root=slot/'project'
            options=['--from','HEAD'] if i in (1,3) else []
            if change=='none':
                assert Path(f.bw('new',name,*options).stdout.strip())==root
                assert not f.call('git','status','--porcelain',cwd=root).stdout
                assert (root/'lib/n0').read_text()=='original'
                continue
            f.bw('new',name,*options,ok=False)
            assert not (slot/'base').exists() and (slot/'files'/leaf).is_file()
            f.bw('recover',name,'--idle',ok=False)
            assert not (slot/'base').exists()
            path=root/leaf if (root/leaf).exists() else slot/'files'/leaf
            if change=='chmod':
                assert os.access(path,os.X_OK)
                path.chmod(0o644)
            else:
                assert path.read_text()=='modified'
                path.write_text('original')
            assert Path(f.bw('recover',name,'--idle').stdout.strip())==root
            assert not f.call('git','status','--porcelain',cwd=root).stdout
            assert (root/'lib/n0').read_text()=='original'
        assert (f.repo/'.git/index').read_bytes()==before
    assert (f.repo/'lib/n0').read_text()=='mine'
    assert f.call('git','show',':lib/n0').stdout=='staged'


def dirty_interrupt(f):
    import shutil
    dirty_source(f)
    saved=(f.repo/'.git/index').read_bytes()
    shim=f.lab/'shim'
    shim.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['PATH']=str(shim)+':'+f.env['PATH']
    wrapper=shim/'git'
    wrapper.write_text("""#!/bin/sh
set -e
case "$POINT:$*" in
  restore:*"checkout-index "*) exit 51 ;;
  invalid:*"checkout-index "*) "$REAL_GIT" "$@"; echo changed > ./-option; exit 0 ;;
  truncate:*"checkout-index "*) "$REAL_GIT" "$@"; echo oops > "$GIT_INDEX_FILE"; exit 0 ;;
  register:*"worktree add "*"--no-checkout"*) "$REAL_GIT" "$@"; exit 52 ;;
esac
exec "$REAL_GIT" "$@"
""")
    wrapper.chmod(0o755)
    for point in ['restore','invalid','truncate']:
        f.env['POINT']=point
        root=f.new(point)
        assert (root/'-option').read_text()=='yes'
        assert not (root.parent/'prepare').exists() and not (root.parent/'files').exists()
        assert not f.call('git','status','--porcelain',cwd=root).stdout
    f.env['POINT']='register'
    f.bw('new','register',ok=False)
    f.env.pop('POINT')
    assert status(f)['register']['state']=='interrupted'
    root=Path(f.bw('recover','register','--idle').stdout.strip())
    assert (root/'lib/d1/n12').read_text()=='12'
    assert not f.call('git','status','--porcelain',cwd=root).stdout
    assert (f.repo/'.git/index').read_bytes()==saved


def dirty_rename(f):
    dirty_source(f)
    (f.repo/'feature/nested').mkdir(parents=True)
    (f.repo/'feature/nested/a').write_text('private')
    (f.repo/'lib/d2/cafe\u0301').write_text('private')
    f.call('git','add','feature')
    f.call('git','mv','lib/d6','renamed')
    f.call('git','config','core.filemode','false')
    (f.repo/'lib/d3/n30').chmod(0o755)
    root=f.new('move')
    assert (root.parent/'files').is_dir()
    assert (root/'lib/d6/n61').read_text()=='61'
    assert not os.access(root/'lib/d3/n30',os.X_OK)
    assert not any((root/p).exists() for p in ['renamed','feature','lib/d2/cafe\u0301'])
    assert not f.call('git','status','--porcelain',cwd=root).stdout


def dirty_drift(f):
    import shutil
    dirty_source(f)
    shim=f.lab/'shim'
    shim.mkdir()
    f.env['REAL_GIT']=shutil.which('git',path=f.env['PATH'])
    f.env['PATH']=str(shim)+':'+f.env['PATH']
    wrapper=shim/'git'
    wrapper.write_text("""#!/bin/sh
set -e
case "$*" in
  *"check-attr "*)
    "$REAL_GIT" "$@"
    echo changed > "$HOME/demo ü/lib/d4/$RACE"
    exit 0 ;;
esac
exec "$REAL_GIT" "$@"
""")
    wrapper.chmod(0o755)
    for name,path in [('ignored','.env'),('edited','n43')]:
        f.env['RACE']=path
        root=f.new(name)
        assert not (root.parent/'files').exists() and not (root.parent/'prepare').exists()
        assert (f.repo/'lib/d4'/path).read_text()=='changed\n'
        assert not (root/'lib/d4/.env').exists() and (root/'lib/d4/n43').read_text()=='43'
        assert not f.call('git','status','--porcelain',cwd=root).stdout


def dirty_hooks(f):
    dirty_source(f)
    db=f.repo/'.git'
    moved=f.lab/'shared hooks'
    (db/'hooks').rename(moved)
    (db/'hooks').symlink_to(moved)
    saved=(db/'index').read_bytes()
    root=f.new('linked')
    assert not (root.parent/'files').exists()
    assert (root/'lib/d0/n1').read_text()=='1'
    assert (db/'index').read_bytes()==saved
    hook=moved/'post-index-change'
    hook.write_text('#!/bin/sh\necho "$PWD" >> "$HOME/calls"\n')
    hook.chmod(0o755)
    root=Path(f.bw('ready','existing','--branch','topic/main').stdout.strip())
    assert (root/'node_modules/dep0/index.js').is_file()
    assert set((f.lab/'calls').read_text().splitlines())=={str(root)}
    assert (db/'index').read_bytes()==saved


def dirty_fallback(f):
    dirty_source(f)
    f.call('git','update-index','--assume-unchanged','lib/d2/n22')
    (f.repo/'lib/d2/n22').write_text('hidden')
    root=f.new('flag')
    assert (root/'lib/d2/n22').read_text()=='22' and not (root.parent/'files').exists()
    f.call('git','update-index','--no-assume-unchanged','lib/d2/n22')
    (f.repo/'.gitattributes').write_text('lib/* text eol=crlf\n')
    root=f.new('untracked-rules')
    assert not (root/'.gitattributes').exists() and not (root.parent/'files').exists()
    f.call('git','add','.gitattributes')
    root=f.new('attrs')
    assert not (root/'.gitattributes').exists() and not (root.parent/'files').exists()
    assert (f.repo/'lib/d2/n22').read_text()=='hidden'


def parallel_ready(f):
    # The shared layout describes directories only. Files must always come
    # from the live installation, including a later edit with the same size.
    modules=f.repo/'node_modules'
    for i in range(64):
        path=modules/f'dep{i}/lib'
        path.mkdir(parents=True)
        (path/'name').write_text(str(i))
    names=[f'phase-{i}' for i in range(10)]
    for name in names:
        f.call('git','branch','topic/'+name)
    def open_one(name):
        root=Path(f.bw('ready',name,'--branch','topic/'+name).stdout.strip())
        assert f.call('git','branch','--show-current',cwd=root).stdout.strip()=='topic/'+name
        dep=root/'node_modules/dep63/lib/name'
        assert dep.read_text()=='63'
        dep.write_text(name)
        return root
    with ThreadPoolExecutor(10) as pool:
        roots=list(pool.map(open_one,names))
    assert len(set(roots))==len(names)
    assert all((root/'node_modules/dep63/lib/name').read_text()==name for root,name in zip(roots,names))
    cache=f.store/'.layout-v2'
    assert cache.is_file()
    original=modules/'dep63/lib/name'
    assert original.read_text()=='63'
    original.write_text('64')
    next_root=Path(f.bw('ready','later').stdout.strip())
    assert (next_root/'node_modules/dep63/lib/name').read_text()=='64'
    (modules/'dep63/lib/unsafe').symlink_to(f.lab)
    f.bw('ready','refuse',ok=False)
    assert not (f.store/'refuse/project/node_modules').exists()
    assert all((root/'node_modules/dep63/lib/name').read_text()==name for root,name in zip(roots,names))
    assert not f.call('git','status','--porcelain').stdout


if __name__=='__main__':
    if not __debug__:raise SystemExit('Enable Python assertions')
    for case in [agent_claims,discard_ignored,nothing_to_recover,registration_extras,historical_stack,registration_edits,scoped_layout,adjacent_scopes,filtered_checkout,repeated_merge,preserved_merge,checkout_settings,tracked_links,wide_delta,outside_links,preserved_times,checkout_guard,frozen_guard,omitted_registration,queued_registration,pending_registration,broken_registration,pending_pick,hidden_submodule,status_head,hidden_status,operation_status,status_drift,path_readers,list_failure,combined_lookup,selected_unborn,identical_recovery,replaced_objects,shallow_review,relative_include,identical_history,replacement_tree,ancestry_failure,transfer_checks,relative_global,relative_start,parallel_reopen,packed_drift,retry_occupied,parallel_branches,vanished_worktree,vanished_parent,service_cleanup,service_locks,ancestor_locks,fresh_directory_links,mixed_installations,nested_installation,many_installations,registration_retry,last_registration,parallel_removal,compile_link,cache_tracking,cache_case,cache_repositories,automatic_cache,removal_guards,first_install_cleanup,cache_replacements,cache_unborn,cache_aliases,directory_links,deep_packages,wide_packages,merge_collisions,merge_settings,merge_strategies,merge_repeat,merge_concurrent,index_hook,new_registration,mixed_virtual,virtual_layout,virtual_view,nested_view,workspace_layout,workspace_view,reftable_interrupt,unborn_refs,reftable_names,snapshot_advice,branch_case,branch_prefix_race,lock_advice,scoped_names,slot_aliases,dirty_attribute_removal,dirty_selection,dirty_checkout,dirty_interrupt,dirty_rename,dirty_drift,dirty_hooks,dirty_fallback,local_install,filtered_links,prior_install,ready_without_bun,relocated_links,relocation_chain,filtered_scopes,partitioned_packages,remove_queued,removal_rollback,removal_interrupt,removal_orphan,removal_monitor,removal_swap,removal_links,publication_progress,
                 registration_races,stalled_scan,delayed_ready,waiting_changes,publication_handoff,delayed_publication,native_configuration,parallel_ready,
                 inside_checkout,changed_branch,renamed_removal,renamed_marker,renamed_rollback,relative_registration,decomposed_registration,private_root_changes,nested_packages,
                 selection,preservation,active,existing_feature,native_ready,interrupted_checkout,writable_packages,
                 matching_tip,checkout_drift,divergent_branch,hook_invalidation,hook_environment,transfer_recovery,
                 converted_checkout,ordinary_tools]:
        with tempfile.TemporaryDirectory(dir='.') as scratch:
            case(Fixture(Path(scratch).resolve()))
            print('PASS',case.__name__,flush=True)

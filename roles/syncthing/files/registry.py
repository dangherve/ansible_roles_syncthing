#!/usr/bin/env python3
"""Controller-side replicated identity registry. Input/output: JSON on stdin/stdout.

Immutable content-addressed events form a per-host causal DAG. Backends only
append events, never overwrite existing history. No consensus is claimed.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ID = re.compile(r'[A-Z2-7]{7}(?:-[A-Z2-7]{7}){7}\Z')
KEY = re.compile(r'[0-9a-f]{64}\Z')


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def digest(event):
    return hashlib.sha256(encode(event).encode()).hexdigest()


def validate(key, event):
    if not KEY.fullmatch(key) or not isinstance(event, dict) or digest(event) != key:
        raise ValueError('invalid event digest')
    if set(event) != {'schema', 'host', 'device_id', 'parents', 'created'} or event['schema'] != 1:
        raise ValueError('unsupported registry event schema')
    if not isinstance(event['host'], str) or not event['host']:
        raise ValueError('invalid hostname')
    if event['device_id'] is not None and not ID.fullmatch(event['device_id']):
        raise ValueError('invalid device ID')
    if not isinstance(event['parents'], list) or any(not KEY.fullmatch(p) for p in event['parents']):
        raise ValueError('invalid parent list')
    return event


def run(args, data=None, timeout=30, env=None):
    return subprocess.run(args, input=data, text=True, capture_output=True, check=True,
                          timeout=timeout, env=env).stdout


def read_dir(path):
    path = Path(path)
    return {p.stem: json.loads(p.read_text()) for p in path.glob('*.json')}


def write_dir(path, events):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    for key, event in events.items():
        target = path / (key + '.json')
        if target.exists():
            if json.loads(target.read_text()) != event:
                raise ValueError('immutable event mismatch')
            continue
        # Atomic publication; a concurrent writer cannot replace the same key.
        fd, tmp = tempfile.mkstemp(dir=path)
        try:
            with os.fdopen(fd, 'w') as f:
                f.write(encode(event) + '\n')
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(tmp, target)
            except FileExistsError:
                if json.loads(target.read_text()) != event:
                    raise ValueError('immutable event mismatch')
        finally:
            os.unlink(tmp)


# Remote storage needs only SSH and Python 3, no installed role or root access.
SSH_CODE = '''import json,os,sys,tempfile
from pathlib import Path
p=Path(sys.argv[1]); events=json.load(sys.stdin)
if events: p.mkdir(parents=True,exist_ok=True,mode=0o700)
for k,v in events.items():
 t=p/(k+'.json')
 if not t.exists():
  fd,tmp=tempfile.mkstemp(dir=p)
  try:
   with os.fdopen(fd,'w') as f: json.dump(v,f,sort_keys=True); f.flush(); os.fsync(f.fileno())
   try: os.link(tmp,t)
   except FileExistsError: pass
  finally: os.unlink(tmp)
 if json.loads(t.read_text())!=v: raise ValueError('immutable event mismatch')
print(json.dumps({f.stem:json.loads(f.read_text()) for f in p.glob('*.json')}))
'''


class Backend:
    def __init__(self, cfg):
        self.c = cfg
        self.kind = cfg['type']
        self.timeout = int(cfg.get('timeout', 10))
        if self.timeout <= 0:
            raise ValueError('backend timeout must be positive')

    def transfer(self, events=None):
        c, kind, timeout = self.c, self.kind, self.timeout
        if kind == 'local':
            path = Path(c['path']).expanduser()
            if events is not None:
                write_dir(path, events)
            return read_dir(path)
        if kind == 'ssh':
            # OpenSSH configuration may supply ProxyJump, IdentityFile, etc.
            target = (c['user'] + '@' if c.get('user') else '') + c['host']
            if target.startswith('-'):
                raise ValueError('invalid SSH target')
            args = ['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                    '-o', f'ConnectTimeout={timeout}']
            if c.get('port'):
                args += ['-p', str(c['port'])]
            if c.get('identity_file'):
                args += ['-i', c['identity_file']]
            args += [target, 'python3 -c ' + shlex.quote(SSH_CODE) + ' ' + shlex.quote(c['path'])]
            return json.loads(run(args, encode(events or {}), timeout=timeout+10))
        if kind in ('mysql', 'mariadb'):
            import pymysql
            table = c.get('table', 'syncthing_registry_events')
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', table):
                raise ValueError('invalid SQL table name')
            ssl = {'ssl_ca': c['ssl_ca'], 'ssl_verify_cert': True, 'ssl_verify_identity': True} if c.get('ssl_ca') else {}
            if not ssl and not c.get('allow_insecure', False):
                raise ValueError('MariaDB requires ssl_ca or explicit allow_insecure')
            with pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'],
                                 password=c.get('password',''), database=c['database'],
                                 connect_timeout=timeout, read_timeout=timeout, write_timeout=timeout,
                                 autocommit=False, **ssl) as conn:
                with conn.cursor() as cur:
                    if not c.get('read_only', False):
                        cur.execute(f'CREATE TABLE IF NOT EXISTS `{table}` (id CHAR(64) PRIMARY KEY, body LONGTEXT NOT NULL) ENGINE=InnoDB')
                    for key, event in (events or {}).items():
                        cur.execute(f'INSERT INTO `{table}` (id,body) VALUES (%s,%s) ON DUPLICATE KEY UPDATE id=id', (key,encode(event)))
                    cur.execute(f'SELECT id,body FROM `{table}`')
                    result = {k:json.loads(v) for k,v in cur.fetchall()}
                    for k,v in (events or {}).items():
                        if result.get(k) != v:
                            raise ValueError('immutable event mismatch')
                conn.commit()
                return result
        if kind == 'redis':
            import redis
            tls = c.get('tls', True)
            if not tls and not c.get('allow_insecure', False):
                raise ValueError('Redis requires TLS or explicit allow_insecure')
            r = redis.Redis(host=c['host'], port=int(c.get('port',6379)), db=int(c.get('database',0)),
                            username=c.get('user'), password=c.get('password'), ssl=tls,
                            **({'ssl_ca_certs':c.get('ssl_ca'), 'ssl_cert_reqs':'required', 'ssl_check_hostname':True} if tls else {}),
                            socket_connect_timeout=timeout, socket_timeout=timeout, decode_responses=True)
            prefix = c.get('prefix','syncthing:registry:event:')
            if any(x in prefix for x in '*?[]\\'):
                raise ValueError('invalid Redis prefix')
            for key,event in (events or {}).items():
                r.set(prefix+key, encode(event), nx=True)
                if json.loads(r.get(prefix+key)) != event:
                    raise ValueError('immutable event mismatch')
            return {k[len(prefix):]:json.loads(r.get(k)) for k in r.scan_iter(match=prefix+'*')}
        if kind == 'git':
            env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_SSH_COMMAND='ssh -o BatchMode=yes -o StrictHostKeyChecking=yes')
            with tempfile.TemporaryDirectory() as tmp:
                branch = c.get('branch','main')
                run(['git','clone','--quiet','--single-branch','--branch',branch,'--',c['repository'],tmp], timeout=timeout+30, env=env)
                path = Path(tmp)/'events'
                if events is not None:
                    write_dir(path,events)
                    run(['git','-C',tmp,'add','--','events'],timeout=timeout,env=env) if any(path.glob('*.json')) else None
                    if run(['git','-C',tmp,'status','--porcelain'],timeout=timeout,env=env).strip():
                        run(['git','-C',tmp,'-c','user.name=Syncthing registry','-c','user.email=registry@example.invalid','commit','-m','Append registry events'],timeout=timeout,env=env)
                        # A concurrent push is never force-overwritten. Retry next run.
                        run(['git','-C',tmp,'push','origin','HEAD:'+branch],timeout=timeout+30,env=env)
                return read_dir(path)
        raise ValueError('unknown backend type')


def merge(target, incoming):
    for key,event in incoming.items():
        validate(key,event)
        if key in target and target[key] != event:
            raise ValueError('immutable event mismatch')
        target[key] = event


def heads(events):
    by_host = {}
    parents = set()
    for key,event in events.items():
        by_host.setdefault(event['host'],set()).add(key)
        for p in event['parents']:
            if p not in events or events[p]['host'] != event['host']:
                raise ValueError('missing or invalid causal parent; recover complete registry history')
            parents.add(p)
    return {h:sorted(keys-parents) for h,keys in by_host.items()}


def append(events, host, device, previous):
    event = {'schema':1,'host':host,'device_id':device,'parents':sorted(previous),
             'created':datetime.now(timezone.utc).isoformat()}
    events[digest(event)] = event


def reconcile(events, live, allowed, remove=(), reset=False, prune=True, approve=(), restore=(), use_offline=True):
    current = heads(events)
    remove = set(remove) | (set(current) if reset else set()) | (set(current)-set(allowed) if prune else set())
    # Explicit remove/reset is a revocation of cached identity, not a remote device reset.
    for host in sorted(set(current) | set(live) | remove):
        previous = current.get(host, [])
        values = {events[p]['device_id'] for p in previous}
        if host in remove:
            if values != {None} or len(previous)>1:
                append(events,host,None,previous)
            continue
        if host not in allowed:
            continue
        actual = live.get(host)
        if actual is not None and not ID.fullmatch(actual):
            raise ValueError(f'{host}: invalid live device ID')
        if len(values)>1:
            if not actual or host not in approve or (None in values and host not in restore):
                raise ValueError(f'{host}: concurrent identity/deletion conflict; verify live identity and explicitly approve')
            append(events,host,actual,previous)
        elif actual:
            if values == {None} and host not in restore:
                raise ValueError(f'{host}: identity was forgotten; explicitly restore it')
            if values and values != {actual} and values != {None} and host not in approve:
                raise ValueError(f'{host}: live device ID differs from registry; explicitly approve verified identity')
            if values != {actual} or len(previous)>1:
                append(events,host,actual,previous)
        elif len(previous)>1:
            # Concurrent identical values are safe; no timestamp ordering needed.
            append(events,host,next(iter(values)),previous)
    resolved = {}
    for host, previous in heads(events).items():
        if host not in allowed:
            continue
        values = {events[p]['device_id'] for p in previous}
        if len(values)>1:
            raise ValueError(f'{host}: unresolved registry conflict')
        value = next(iter(values))
        if value and (use_offline or host in live):
            resolved[host] = value
    if len(set(resolved.values())) != len(resolved):
        raise ValueError('duplicate device IDs in registry')
    return resolved


def main(cfg):
    live, allowed = cfg['live'], cfg['allowed']
    for option in ('remove', 'approve', 'restore'):
        value = cfg.get(option, [])
        if not isinstance(value, list) or any(not isinstance(h, str) or not h for h in value):
            raise ValueError(option + ' must be a list of hostnames')
    if not cfg.get('enabled',True):
        return {'ids':live,'warnings':[],'changed':False}
    configs = [b for b in cfg['backends'] if b.get('enabled',True)]
    if not configs or len({b['name'] for b in configs}) != len(configs):
        raise ValueError('configure at least one backend with unique names')
    if any(b['type'] not in ('local','ssh','mysql','mariadb','redis','git') for b in configs):
        raise ValueError('unsupported registry backend')
    events, available, warnings = {}, [], []
    for c in configs:
        backend = Backend(c)
        try:
            records = backend.transfer()
        except (ValueError, json.JSONDecodeError):
            raise ValueError(f"{c['name']}: invalid registry data or settings") from None
        except Exception as exc:
            # Never print driver exceptions: they may contain connection credentials.
            if c.get('required') or cfg.get('strict'):
                raise ValueError(f"{c['name']}: required backend read failed ({type(exc).__name__})") from None
            warnings.append(f"{c['name']}: unavailable ({type(exc).__name__})")
            continue
        merge(events,records)
        available.append((backend,records))
    if not available:
        # No registry is reachable. Live-only deployment is possible, but no
        # identity changes or deletion operations may be approved in this mode.
        if cfg.get('manage_only') or cfg.get('remove') or cfg.get('reset') or cfg.get('approve') or cfg.get('restore'):
            raise ValueError('no available registry backend for identity management')
        ids = {h:v for h,v in live.items() if h in allowed}
        if any(not ID.fullmatch(v) for v in ids.values()) or len(set(ids.values())) != len(ids):
            raise ValueError('invalid or duplicate live identities')
        warnings.append('No registry backend reachable; using live identities only. Nothing cached.')
        return {'ids':ids,'warnings':warnings,'changed':False}
    before = set(events)
    ids = reconcile(events,live,allowed,cfg.get('remove',[]),cfg.get('reset',False),cfg.get('prune',True),
                    cfg.get('approve',[]),cfg.get('restore',[]),cfg.get('allow_offline',True))
    # Replicate all history to any writable reachable replica; write parents first.
    ordered = {}
    def visit(key):
        if key not in ordered:
            for parent in events[key]['parents']:
                visit(parent)
            ordered[key] = events[key]
    for key in events:
        visit(key)
    changed, persisted = False, False
    observed = dict(events)
    for backend, records in available:
        c = backend.c
        if c.get('read_only'):
            continue
        missing = {k:v for k,v in ordered.items() if k not in records}
        if not missing:
            persisted = True
            continue
        try:
            result = backend.transfer(missing)
        except ValueError:
            raise ValueError(f"{c['name']}: invalid registry data or settings") from None
        except Exception as exc:
            if c.get('required') or cfg.get('strict'):
                raise ValueError(f"{c['name']}: required backend write failed ({type(exc).__name__})") from None
            warnings.append(f"{c['name']}: write failed ({type(exc).__name__}); retry next run")
            continue
        merge(observed,result)
        if not set(events).issubset(result):
            raise ValueError(f"{c['name']}: backend did not retain complete registry history")
        persisted, changed = True, True
    if (set(events) != before or cfg.get('manage_only')) and not persisted:
        raise ValueError('no writable backend persisted registry changes')
    if set(observed) != set(events):
        raise ValueError('concurrent registry update detected; rerun to reconcile before deployment')
    return {'ids':ids,'warnings':warnings,'changed':changed}


if __name__ == '__main__':
    try:
        print(json.dumps(main(json.load(sys.stdin))))
    except ValueError as exc:
        print(json.dumps({'error':str(exc)}))
    except Exception as exc:
        print(json.dumps({'error':'Registry operation failed: '+type(exc).__name__}))

# Syncthing Ansible role — extended edition

Debian / systemd, Syncthing stable-v2. Supports mixed inventory group and host names. Existing identity, database and API key handling remain intact. No master server or SSH delegation. Short built-in module names; ansible.posix.acl is the optional ACL module. No live deployment performed.

## Installation and migration

1. Back up your existing role, each Syncthing state directory and important data before changing configuration. Install this repository directly as the `syncthing` role in your Ansible roles directory. Merge examples with existing inventory; do not blindly overwrite your own vars. The archive includes no private keys or live credentials.
2. Install `ansible-galaxy collection install -r requirements.yml`. If using plaintext GUI passwords install controller dependencies in your Ansible environment (`pip install -r requirements-controller.txt`), or prefer your existing bcrypt hash.
3. Define the same folder IDs and `peers` membership on all participants. `peers` accepts groups and hostnames. Omitted/null/empty means all hosts in `syncthing_peer_group`. Group wins on name collision. All peers must belong to the main group. Verify actual paths and mounted filesystems. Do not point two folder IDs at the same directory.
4. Copy the example inventory and playbook into your Ansible project and adapt them. Execute `ansible-playbook -i inventory.ini syncthing.yml --list-hosts`, then `ansible-playbook -i inventory.ini syncthing.yml`. The first run must learn all required device IDs (or recover them from a trusted registry). Subsequent runs may omit or skip unreachable hosts. Use a dedicated single linear play with gather_facts: false and any_errors_fatal: true; do not use serial batches or free strategy. See the persistent device registry section below.
5. Review GUI and service logs. Existing identities are not regenerated. The role compares the effective managed XML on the controller, ignoring Syncthing-added unmanaged defaults and ordering. On a managed change it stops Syncthing, deploys directly to config.xml using template with backup: true, and applies the requested service state. No persistent comparison file is generated; the obsolete .ansible-config.xml is removed after applying pending handlers. Manual changes to managed values or folder/device membership are reverted. Unmanaged settings are left alone on an unchanged run but may be reset when the XML is regenerated. If deployment fails after stopping the service, correct the error and rerun; the previous configuration backup is available. The former syncthing_force_config option is no longer needed. Never recreate .stfolder automatically; it protects against missing mounts. Check mode is not supported by this release.

### Configuration validation

The role resolves local folder membership and validates inventory settings before attempting installation. Invalid folder IDs/types, unknown peer entries, unknown override hostnames, obsolete peer keys, invalid numeric values and duplicate normalized local paths stop the run. Nested paths are reported as warnings; paths reached through symlinks are not resolved by this check. Required live/cached identities and directory existence are checked later. Use a single linear play with `any_errors_fatal: true` to stop on a validation failure; correction and rerun is the recovery mechanism, not a cross-host rollback. An empty folder list is still supported deliberately (it removes existing managed folders). No cross-host membership comparison is performed.

## Folder settings

All extra settings optional. Keep one shared syncthing_folders list; avoid defining competing lists in groups because Ansible replaces lists. `host_overrides` is keyed by inventory hostname and recursively merges dictionaries; lists are replaced. Shared id/peers cannot be overridden. A local path must be absolute and exist unless explicitly created. Keep host membership symmetric. Local changes to paths require a verified migration including .stfolder; do not point a previously synchronized ID at an empty directory casually.

| Key | Default / semantics |
|---|---|
| id, path | Required shared ID and local absolute path (path may come from override) |
| label | ID |
| peers | All main group hosts |
| type | sendreceive; sendonly, receiveonly supported |
| paused | false |
| watch, watcher_delay | true, 10 seconds |
| rescan_interval | 3600 seconds, 0 disables periodic scans |
| create_directory | false; existing data permissions otherwise untouched |
| owner, group, mode | service user/group, 0750; applies only when create_directory=true |
| ignore_permissions | false; true avoids syncing permission bits |
| copy_ownership_from_parent | false; opt-in ownership inheritance |
| sync_ownership, send_ownership | false; remote ownership application/advertising |
| min_disk_free, min_disk_free_unit | 1, %; use GB, MB etc. as appropriate |
| max_conflicts | 10 (also restored when the option is removed); -1 unlimited, 0 disables copies |
| pull_order | random; alphabetic, smallestFirst, largestFirst, oldestFirst, newestFirst |
| copiers, hashers, puller_max_pending_kib | 0 (automatic/default) |
| max_concurrent_writes | 2 |
| ignore_patterns | omitted leaves .stignore untouched; [] clears it; specified list replaces the complete file |
| versioning | omitted: disabled in generated config |
| acl_enabled | false |
| acl_parents | explicit parent paths to grant service user traversal |
| acl_recursive | false; true changes existing descendants, potentially expensive |
| acl_default | true when ACL enabled; inheritance on directories |
| acl_entries | default service user; each entry entity, etype (user/group), permissions (rwX), default_permissions (rwx) |

### ACL and ownership

ACL permissions are opt-in and can alter effective ACL masks. `ignore_permissions: true` is recommended when keeping local ACL policy. Default ACLs apply to new children subject to creation mode. Ansible does not remove old ACL entries when you remove them from YAML. Inspect `getfacl` first; never grant access to unrelated parent directories. `acl_recursive: true` may affect a large tree. For example:

```yaml
acl_enabled: true
acl_parents: [/home/exampleuser]
acl_recursive: true
acl_default: true
acl_entries:
  - entity: syncthing
  - entity: exampleuser
  - entity: photoprism
```

All referenced users/groups must exist. `syncthing_allow_chown: true` grants CAP_CHOWN and CAP_FOWNER through systemd, increasing privileges across the host. Prefer group/ACL access and leave this off unless ownership inheritance or synchronization is genuinely required. Existing unchanged files are not recursively chowned. If you turn off the capability the updated systemd drop-in is applied on the next role run. `syncthing_extra_groups` appends supplementary groups for accounts created/managed by this role; the role restarts the running service after membership changes (unless it already stopped/started for XML deployment).

### Versioning

```yaml
versioning:
  type: staggered
  cleanup_interval: 3600
  params:
    maxAge: '31536000'
```

Supported types: empty string (disabled), trashcan (`cleanoutDays`), simple (`keep`, `cleanoutDays`), staggered (`maxAge` seconds), external (`command`). `path` overrides .stversions; ensure writable, on the same filesystem and outside other synchronized trees. Local modifications are not archived locally; receiving peers archive versions when applying remote changes. Each peer retains its own versions. Versioning is not a backup.

## Peer connectivity and bandwidth

`examples/host_vars/<host>.yml`: `syncthing_peer_addresses: [dynamic, 'tcp://192.0.2.1:22000']` defines how others reach this host. `syncthing_device_addresses` is an optional alias that takes precedence. Keep dynamic for fallback discovery. Per-local-machine `syncthing_device_overrides` maps remote hostnames to addresses, compression (metadata/always/never), paused, max_send_kbps, max_recv_kbps, max_request_kib. These settings are directional; set the corresponding values on each host if required.

Global `syncthing_max_send_kbps`/`syncthing_max_recv_kbps` use KiB/s (0 unlimited), `syncthing_limit_bandwidth_in_lan` false keeps LAN exempt; `syncthing_max_folder_concurrency` 0 uses automatic scheduling, `syncthing_reconnection_interval` 60 seconds. Use existing discovery/listener/relay/NAT/STUN variables for connectivity. No firewall or VPN setup is performed.

## GUI credentials

Existing bcrypt hash takes precedence. For plaintext set syncthing_gui_password plus persistent 22-character bcrypt salt (valid bcrypt base64, generated once) in Ansible Vault; password hashing is deterministic across runs. If both are empty, no password is generated. GUI defaults to localhost HTTPS; API key is preserved unless specified. Never share the same device certificate/key between hosts. Keep API keys and GUI credentials private. GUI exposed on non-loopback addresses requires HTTPS and credentials; restrict with VPN/firewall.

## Prometheus / Grafana

Native /metrics is served by the GUI/API listener. The optional `syncthing_monitoring_enabled` task checks the endpoint using the existing API key, without logging it. `syncthing_monitoring_url` is an optional base URL override, `syncthing_monitoring_validate_certs` defaults true, `syncthing_monitoring_ca_path` is optional trusted CA file on the managed host. Configure a trusted certificate with a SAN matching the URL. No separate exporter is required. The probe is disabled by default and does not configure Prometheus remotely.

Use monitoring/prometheus-scrape.yml as a merge example (modern Prometheus http_headers support required), monitoring/alerts.yml for alerts, monitoring/grafana-queries.md for panel queries. Replace placeholder targets, supply keys privately and trusted CA paths on the Prometheus machine, load the rules file in Prometheus, check with promtool. GUI bound to localhost is not reachable remotely: use an authenticated private VPN endpoint or trusted reverse proxy; do not expose GUI/API publicly just for metrics. Native metrics vary by Syncthing version. No Grafana dashboard or Prometheus server is installed by this role.

## References

- https://docs.syncthing.net/users/config.html
- https://docs.syncthing.net/users/versioning.html
- https://docs.syncthing.net/users/metrics.html
- https://docs.ansible.com/projects/ansible/latest/collections/ansible/posix/acl_module.html

## Peer selection explained

Only set `peers` on folders. Example: `peers: [storage_servers, workstation]` expands the group `storage_servers` and adds host `workstation`. `syncthing_peer_group` is the main eligibility group. `folder_entries` is the input list, `folder_peers` is the expanded list, `peer_hosts` is the internal list stored on each resolved folder, and `syncthing_peer_hosts` is the union of remote peers for the current machine. `item` is the current loop element, not an inventory variable. Migrate legacy `peer_group` and `peer_groups` keys before deployment: validation rejects them rather than silently sharing with all eligible machines.

## Configuration examples

See defaults/main.yml for annotated defaults and a full commented folder example, examples/group_vars/syncthing.yml for a complete shared folder example, and the host-specific example in `examples/host_vars/` for machine-specific settings. Merge examples with existing variables rather than replacing them blindly. Timestamped config.xml backups contain secrets and should be retained securely and periodically reviewed.


## Persistent device registry and offline hosts

The controller keeps the association between inventory hostname and Syncthing device ID. It never stores the Syncthing private key, API key or GUI password in registry records. The controller is not a Syncthing master; file synchronization is still peer-to-peer.

### Minimal deployment

The defaults enable a controller-local registry at `{{ playbook_dir }}/.cache/syncthing`. Seed it once while each required device is reachable, or use a previously populated trusted backend. If a required device has never been registered and is offline, the role refuses to render incomplete XML. The role does not import IDs from existing peer XML automatically.

Use a dedicated play:

```yaml
- hosts: syncthing
  gather_facts: false
  become: true
  strategy: linear
  any_errors_fatal: true
  roles:
    - syncthing
```

Disabling automatic fact gathering is essential: otherwise Ansible can mark the offline host unreachable before this role probes it. The role skips hosts reporting `UNREACHABLE` during its initial connection probe (including SSH authentication failures; Ansible cannot reliably distinguish all of these from an offline machine). Review the reported warnings. Actual installation/initialization failures, and later connection losses, still fail normally. The `linear` strategy and a single batch are required; use `--limit` if desired once all required peers have known identities. The role requires Ansible Core 2.15 or newer (for the `normpath` filter). All registry variables must be shared across the play's hosts, not independently overridden in host_vars. Do not apply this role in a play whose later tasks must also execute on unreachable hosts.

```bash
ansible-playbook -i inventory.ini syncthing.yml
ansible-playbook -i inventory.ini syncthing.yml --limit server1
```

When an offline machine returns it retains its old configuration until a subsequent deployment reaches it. If all selected devices are offline, the normal play ends without deploying anything. Management-only mode can still access storage backends without contacting managed Syncthing devices.

### Configure multiple shared storage instances

Define `syncthing_cache_backends` once in examples/group_vars/syncthing.yml. Each list entry has a unique `name` and a `type`. Types may be repeated freely. Only local is enabled by default. See the fully commented defaults for every setting.

```yaml
syncthing_cache_backends:
  - name: local
    type: local
    path: "{{ playbook_dir }}/.cache/syncthing"
  - name: ssh_site_a
    type: ssh
    host: storage-a.example.com
    user: registry
    path: /srv/ansible-cache/syncthing
  - name: ssh_site_b
    type: ssh
    host: storage-b.example.com
    user: registry
    path: /srv/ansible-cache/syncthing
  - name: db_site_a
    type: mysql
    host: db-a.example.com
    database: ansible
    user: registry
    password: "{{ vault_cache_password_a }}"
    ssl_ca: /etc/ssl/certs/database-ca.pem
  - name: db_site_b
    type: mysql
    host: db-b.example.com
    database: ansible
    user: registry
    password: "{{ vault_cache_password_b }}"
    ssl_ca: /etc/ssl/certs/database-ca.pem
```

| Backend | Requirements | Storage |
|---|---|---|
| local | Controller Python standard library; writable directory | Immutable JSON event files |
| ssh | OpenSSH client, pretrusted host keys, noninteractive key authentication, remote Python 3 and writable absolute path | Immutable JSON files |
| mysql / mariadb | PyMySQL on controller, existing database, TLS CA (unless explicitly opting out), dedicated account with SELECT/INSERT/UPDATE/CREATE for registry table | One row per event |
| redis | redis Python package on controller, TLS by default, dedicated namespace, persistent/no-eviction Redis | One key per event, no TTL |
| git | Git on controller, private initialized repository and branch, noninteractive credentials, push permission | `events/` directory in dedicated repo |

SSH uses the controller's OpenSSH configuration, including ProxyJump and agent authentication; `host` is a resolvable hostname or SSH alias, not automatically mapped through Ansible inventory aliases. The path must be dedicated to this registry; do not point it at Syncthing's data directory. For optional database dependencies install into the same Python environment used by ansible-playbook:

```bash
python -m pip install -r requirements-registry.txt
```

Only install the relevant dependencies if preferred: `PyMySQL` for MariaDB, `redis` for Redis. Protect credentials with Ansible Vault. TLS verification is enabled by default for remote databases; `allow_insecure: true` permits unencrypted connections only when intentionally configured. SSH always verifies known host keys. Do not expose registry databases publicly. Git commits use a generic registry author; push conflicts are never force-overwritten, and failed optional writes can be retried next run.

Common optional instance properties: `enabled: true`, `required: false`, `read_only: false`, `timeout: 10` (seconds; SSH/Git operations have extra time for the transfer). `syncthing_cache_strict: true` makes every enabled backend required. Read-only instances contribute history but are not repaired. At least one writable backend must persist new registry events when a cache is available. If no backend can be reached in non-strict mode, an ordinary run can use live IDs only (no changes are recorded); required offline peers without IDs still fail validation. Explicit registry maintenance requires writable storage. Use separate directories, SQL tables, Redis prefixes or Git repositories per inventory; all configured backends must be trusted replicas of the same registry. A local directory may itself be synchronized by Syncthing, but this is not a separate backend and has a bootstrap dependency. Do not store the controller's local registry in a public source-code repository; `.cache/` is ignored by the included `.gitignore`.

### Reconciliation and consistency

The registry uses immutable content-addressed JSON events. Each event records a hostname, ID (or null for deletion), timestamp, schema version and parent event hashes. Parents establish causal order, rather than treating a wall-clock time or an isolated revision number as authoritative. The manager unions history from all available replicas, checks hashes and parents, verifies live identities and detects duplicate active IDs, and copies missing events to writable replicas. Offline replicas catch up on subsequent runs. Concurrent identical changes merge; divergent identity or deletion/replacement histories fail until explicitly approved against a live device. Event hashes detect accidental corruption, not malicious changes by a trusted storage operator; restrict write access.

This is **eventual consistency**, not consensus or quorum. If a controller can see only stale replicas, it cannot know about a deletion or replacement recorded elsewhere. Avoid simultaneous identity changes during partitions; for authoritative changes, bring all replicas online and use `syncthing_cache_strict: true`. Strict mode checks availability but does not implement distributed transactions or a quorum protocol. A crash or partial write can leave a subset updated; rerun to repair, and recover any missing causal parents from backups if necessary. Multiple endpoints on a replicated MariaDB cluster can be configured but are not independent failure domains.

### Remove, reset and restore identities

Cache maintenance uses the same playbook and registry options but skips all remote installation/configuration tasks:

```bash
ansible-playbook syncthing.yml -e '{"syncthing_cache_manage_only":true,"syncthing_cache_remove":["workstation"]}'
ansible-playbook syncthing.yml -e '{"syncthing_cache_manage_only":true,"syncthing_cache_reset":true}'
```

Removal/reset appends deletion markers (tombstones) instead of physically deleting history. Reset forgets all **known** identities, not unknown records stranded on unavailable replicas. Keep tombstones indefinitely so a stale replica cannot resurrect a known deleted identity. To permanently stop sharing, also remove the hostname from folder membership or the main Syncthing inventory group and redeploy remaining hosts. Cache-only removal does not modify any existing config.xml, certificate, database or synchronized data. A tombstoned peer still required by your inventory causes deployment to fail until restored or excluded. The role's automatic pruning (`syncthing_cache_prune: true`) uses full inventory group membership, not `--limit`. Do not run against a partial or stale inventory when pruning is enabled. All pruning controllers must use the current complete inventory from master; disable pruning on a development controller if testing inventory edits. A production controller may still prune a development-only host, so merge membership changes before using the shared registry or use a separate test namespace.

Explicitly verify the new or existing ID on the actual device before restoring a forgotten host or approving a changed ID. Run with the host reachable:

```bash
ansible-playbook syncthing.yml -e '{"syncthing_cache_restore":["workstation"]}'
ansible-playbook syncthing.yml -e '{"syncthing_cache_approve":["workstation"]}'
```

If resolving concurrent deletion and replacement of a hostname, both lists are required. Approvals are per-run; do not leave them enabled in group_vars. If truly erasing historical device IDs is necessary, stop all controllers and coordinate physical removal of all registry copies and their backups, then reseed from verified live devices. This is distinct from normal tombstone-based removal and cannot guarantee stale replicas will not reappear unless all copies are accounted for.

### Validation

Run `python tests/validate.py` (requires PyYAML and Jinja2) and `python -m unittest discover -s tests -p "test_*.py"`. The XML comparison tests cover native defaults, formatting, membership/address removals, versioning removal and changed settings. They use synthetic XML, not a live Syncthing service. The latter exercises local replicas, stale replication, concurrent conflicts, tombstones, explicit restoration, duplicate IDs, optional and required outages, read-only backends, corruption detection, a real local Git repository and the SSH-side helper locally. Live SSH, MariaDB, Redis and Ansible/Syncthing deployment require testing on the target infrastructure. Keep a backup of the previous role and Syncthing configuration before deployment.

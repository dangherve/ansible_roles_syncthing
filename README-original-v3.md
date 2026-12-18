# HISTORICAL REFERENCE ONLY — not current deployment instructions

# Syncthing Ansible role v3

Debian/systemd; intended for Syncthing 2.x. Short built-in module names. No external Ansible collection required. Run the single-play `syncthing.yml` across all peers. Linear strategy with all peers in the same batch is required; do not use serial batches, free strategy, or limit the play to a subset unless all required peer IDs are already available. 

## Deployment

1. Replace example inventory addresses. Define folder groups and the central `syncthing_folders` list in group_vars/syncthing.yml. Each folder has a unique ID; use the same ID across hosts. Host-specific folder paths can be configured by overriding the list (ensure matching IDs and peer groups). Avoid defining the same list in several groups: Ansible replaces lists rather than merging them.
2. Ensure folder paths exist and the service user can read/write them. Set `create_directory: true` on a `syncthing_folders` entry to create/manage that directory on members of its peer group. Optional `owner`, `group`, and `mode` default to the service user, service group and 0750. Omitted or false leaves filesystem permissions untouched and requires the directory to exist. Existing photo directories are not changed by default. Verify mounts before running.
3. Run `ansible-playbook -i inventory.ini syncthing.yml` (add `--ask-vault-pass` if needed). Initialization creates a unique persistent identity per host. Configuration uses hostvars and folder group membership to authorize peers and folders automatically.
4. GUI defaults to localhost with self-signed HTTPS. Use `ssh -L 8384:127.0.0.1:8384 server1` and https://localhost:8384. For LAN access bind to the LAN IP, set GUI user and bcrypt hash using Vault, and restrict TCP 8384 to LAN/VPN. Generate a hash using `htpasswd -nBC 12 admin` and keep the portion after the colon. Existing generated API key is preserved unless explicitly overridden.

## Connectivity

Each host's `syncthing_peer_addresses` is the list of addresses other hosts use to reach it. Default `[dynamic]` uses public discovery and relay services. For static VPN addresses define in host_vars/server1.yml, for example:

```yaml
syncthing_peer_addresses:
  - tcp://10.10.0.1:22000
  - quic://10.10.0.1:22000
```

Do the equivalent for each host. For private static VPN only set global discovery, relays and NAT to false, local discovery as desired, listen addresses to explicit TCP/QUIC endpoints (not `default`), and STUN keepalive start/min to 0. Set STUN servers to your own server if using STUN. For private discovery set `syncthing_discovery_servers` to your HTTPS endpoint(s), with certificate pinning `?id=DEVICE-ID` if required. Remove `default`. For private relay use an explicit `relay://...` listener URI and enable relays. This archive configures clients only; it does not install discovery, STUN or relay servers, VPN or firewall rules.

## Configuration ownership and upgrades

The role generates config.xml from a Jinja template. It preserves existing certificate/key and database files and reads the schema version from the existing XML. Existing custom folders/devices/options not declared in the template will be removed on first application or forced reapply. Back up the state directory before deploying. If using the original role, stop the service and set `syncthing_config_dir` to the existing directory (often /var/lib/syncthing/.local/state/syncthing) or migrate its entire contents first. Never copy device keys between hosts. Check the effective service environment for conflicting overrides.

The role compares rendered XML to a persistent last-desired snapshot to avoid repeated restarts caused by Syncthing expanding default XML fields. Manual GUI changes are therefore not automatically reverted on an unchanged run; set `-e syncthing_force_config=true` to reapply. Do not manually edit the snapshot. Existing service restart may be needed after package updates. The minimal template relies on Syncthing defaults for omitted fields; review after major upgrades. Check mode on a fresh host is not supported. No live deployment test was performed.

Synchronization propagates deletions and is not a backup. Do not synchronize live MariaDB data or Syncthing's own state. Verify permissions, disk mounts, and initial folder contents before enabling bidirectional synchronization.

References: https://apt.syncthing.net/ ; https://docs.syncthing.net/users/config ; https://docs.syncthing.net/users/syncthing

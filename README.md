# ansible-bind-ubuntu

Ansible role that installs and configures BIND9 as a primary authoritative DNS server on Ubuntu 22.04 and 24.04. Supports TSIG-authenticated zone transfers to secondaries.

## Requirements

- Ansible 2.12+
- Target hosts running Ubuntu 22.04 (Jammy) or 24.04 (Noble)
- Become (sudo) privileges on target hosts

## Installation

Clone this repo and reference the role directly, or copy `roles/bind9` into your existing roles path.

```bash
git clone https://github.com/yourorg/ansible-bind-ubuntu.git
cd ansible-bind-ubuntu
```

## Quick Start

```bash
ansible-playbook -i inventory/hosts.ini site.yml
```

---

## Role Variables

All variables are defined in [`roles/bind9/defaults/main.yml`](roles/bind9/defaults/main.yml) with safe defaults.

| Variable | Default | Description |
|---|---|---|
| `bind9_listen_on` | `[any]` | IPv4 addresses/ACLs to listen on |
| `bind9_listen_on_v6` | `[any]` | IPv6 addresses/ACLs to listen on |
| `bind9_allow_query` | `[any]` | Who may send DNS queries |
| `bind9_forwarders` | `[]` | Upstream resolvers (empty = recursion disabled) |
| `bind9_zone_dir` | `/etc/bind/zones` | Directory for zone db files on the target |
| `bind9_zones` | `[]` | List of zones to create (see examples below) |
| `bind9_tsig_keys` | `[]` | TSIG keys for zone transfer auth |
| `bind9_allow_transfer_ips` | `[]` | IPs allowed to transfer without a TSIG key |

---

## Examples

### Minimal — single zone, no TSIG

A simple authoritative server with one zone and no transfer restrictions.

```yaml
# host_vars/ns1.example.com.yml
bind9_zones:
  - name: example.com
    ttl: 3600
    soa:
      ns: ns1.example.com.
      email: hostmaster@example.com
      serial: 2024010101
      refresh: 3600
      retry: 900
      expire: 604800
      minimum: 300
    nameservers:
      - ns1.example.com.
    records:
      - name: "@"
        type: A
        value: 192.0.2.1
      - name: ns1
        type: A
        value: 192.0.2.1
      - name: www
        type: A
        value: 192.0.2.10
      - name: mail
        type: A
        value: 192.0.2.20
      - name: "@"
        type: MX
        value: "10 mail.example.com."
```

---

### TSIG zone transfers with a pre-shared secret

Store the base64 TSIG secret in Ansible Vault so it is never in plaintext.

```bash
# Generate a key on any system with BIND installed
tsig-keygen -a hmac-sha256 transfer-key
# Output:
# key "transfer-key" {
#     algorithm hmac-sha256;
#     secret "abc123base64==";
# };
```

```bash
# Encrypt the secret with Ansible Vault
ansible-vault encrypt_string 'abc123base64==' --name 'tsig_secret'
```

```yaml
# group_vars/dns_servers.yml
bind9_tsig_keys:
  - name: transfer-key
    algorithm: hmac-sha256
    secret: !vault |
      $ANSIBLE_VAULT;1.1;AES256
      ...vault ciphertext...

bind9_zones:
  - name: example.com
    ttl: 3600
    soa:
      ns: ns1.example.com.
      email: hostmaster@example.com
      serial: 2024010101
      refresh: 3600
      retry: 900
      expire: 604800
      minimum: 300
    nameservers:
      - ns1.example.com.
    records:
      - name: "@"
        type: A
        value: 192.0.2.1
      - name: ns1
        type: A
        value: 192.0.2.1
```

Run the playbook, supplying the vault password:

```bash
ansible-playbook -i inventory/hosts.ini site.yml --ask-vault-pass
```

---

### Auto-generated TSIG secret

Leave `secret` empty and the role runs `tsig-keygen` on the target host. The generated secret is written into `named.conf.local` but **is not saved anywhere else** — retrieve it from the server after the run if you need to configure secondaries.

```yaml
bind9_tsig_keys:
  - name: transfer-key
    algorithm: hmac-sha256
    secret: ""
```

After the play completes, retrieve the key from the primary:

```bash
ssh ns1.example.com sudo grep -A3 'key "transfer-key"' /etc/bind/named.conf.local
```

---

### Multiple zones on one server

```yaml
bind9_tsig_keys:
  - name: transfer-key
    algorithm: hmac-sha256
    secret: !vault |
      $ANSIBLE_VAULT;1.1;AES256
      ...

bind9_zones:
  - name: example.com
    ttl: 3600
    soa:
      ns: ns1.example.com.
      email: hostmaster@example.com
      serial: 2024010101
      refresh: 3600
      retry: 900
      expire: 604800
      minimum: 300
    nameservers:
      - ns1.example.com.
    records:
      - name: "@"
        type: A
        value: 192.0.2.1
      - name: www
        type: A
        value: 192.0.2.10

  - name: example.net
    ttl: 3600
    soa:
      ns: ns1.example.com.
      email: hostmaster@example.com
      serial: 2024010101
      refresh: 3600
      retry: 900
      expire: 604800
      minimum: 300
    nameservers:
      - ns1.example.com.
    records:
      - name: "@"
        type: A
        value: 198.51.100.1
      - name: www
        type: CNAME
        value: example.net.
```

---

### Lock down queries and transfers

Restrict queries to a corporate subnet and transfers to the secondary by IP as well as TSIG key.

```yaml
bind9_listen_on:
  - 192.0.2.1

bind9_allow_query:
  - 10.0.0.0/8
  - 192.168.0.0/16

bind9_tsig_keys:
  - name: transfer-key
    algorithm: hmac-sha512
    secret: !vault |
      $ANSIBLE_VAULT;1.1;AES256
      ...

# Redundant secondary IP as belt-and-suspenders alongside TSIG
bind9_allow_transfer_ips:
  - 198.51.100.5
```

---

### Inventory layout for multiple primaries

```ini
# inventory/hosts.ini
[dns_servers]
ns1.example.com ansible_host=192.0.2.1
ns1.example.net ansible_host=198.51.100.1

[dns_servers:vars]
ansible_user=ubuntu
ansible_become=true
```

Per-host zone data lives in `host_vars/`:

```
host_vars/
  ns1.example.com.yml   # bind9_zones for example.com
  ns1.example.net.yml   # bind9_zones for example.net
group_vars/
  dns_servers.yml       # shared bind9_tsig_keys, bind9_allow_query, etc.
```

---

## Verifying the deployment

**Check named is running:**

```bash
ansible dns_servers -i inventory/hosts.ini -m command -a "systemctl status named" --become
```

**Query the primary directly:**

```bash
dig @192.0.2.1 SOA example.com
dig @192.0.2.1 A www.example.com
```

**Test zone transfer with TSIG key:**

```bash
# Save the key to a file in nsupdate/dig key format
cat > /tmp/transfer.key <<EOF
key "transfer-key" {
    algorithm hmac-sha256;
    secret "abc123base64==";
};
EOF

dig @192.0.2.1 AXFR example.com -k /tmp/transfer.key
```

**Confirm transfer is refused without the key:**

```bash
dig @192.0.2.1 AXFR example.com
# Expected: Transfer failed (REFUSED or NOTAUTH)
```

---

## Updating a zone

Increment the serial number in `host_vars/` and re-run the playbook. The role validates zone syntax with `named-checkzone` before deploying and triggers a `rndc reload` via the handler.

```bash
ansible-playbook -i inventory/hosts.ini site.yml --tags zones
```

---

## File structure

```
ansible-bind-ubuntu/
├── site.yml
├── inventory/
│   └── hosts.ini
└── roles/bind9/
    ├── defaults/main.yml       # all variables
    ├── tasks/
    │   ├── main.yml            # orchestrator
    │   ├── install.yml         # apt packages
    │   ├── configure.yml       # named.conf.* + TSIG keys
    │   ├── zones.yml           # zone db files
    │   └── service.yml         # named service
    ├── handlers/main.yml       # reload / restart named
    ├── templates/
    │   ├── named.conf.options.j2
    │   ├── named.conf.local.j2
    │   └── zone.db.j2
    └── meta/main.yml
```

# Proactive Infrastructure Monitoring with Zabbix

Recorded Lab Project 02 implementation (PDF pages 26–27) for the existing Ubuntu 22.04 lab. This repository owns the deeper Zabbix setup and automation. Project 1 remains a separate combined Nagios/Zabbix submission and reads this same Zabbix instance; it must not install another server or database.

## Architecture and scope

Zabbix Server and its Apache/PHP frontend run on monitor01 (`192.168.56.17`). The existing MariaDB database remains on db01 (`192.168.56.12`, database `zabbix`, account `zabbix`). Agent 2 on db01, mc01, rmq01, app01, and web01 sends active checks to server TCP 10051 and accepts server passive checks on TCP 10050. The standard `Linux by Zabbix agent` template supplies CPU, memory, filesystem, disk, and interface/network metrics. The playbook sets the PHP frontend timezone to UTC, while dashboard users can select local display time. The API setup adds per-role listener checks, agent heartbeat, clock-drift monitoring, a host group, and role-aware auto-registration.

```mermaid
flowchart LR
  subgraph monitored[db01 mc01 rmq01 app01 web01]
    agent[Zabbix Agent 2]
  end
  agent -->|active TCP 10051| server[Zabbix Server monitor01]
  server -->|passive TCP 10050| agent
  server --> database[(Existing MariaDB zabbix DB on db01)]
  frontend[Apache PHP frontend] --> server
  dashboard[Workshop global dashboard] --> frontend
```

The Zabbix database sharing db01 with the monitored MariaDB service is a workshop convenience and a monitoring dependency. It is not an HA or recommended production topology. The custom TCP/HTTP items check listener availability; they do not prove a database query, queue operation, cache response, or application transaction. The Nginx/Tomcat items check an HTTP listener response where configured.

## Files

- `inventory/lab.json`: server and five agent addresses/roles.
- `playbooks/deploy-server.yml`: guarded official-repository/package setup, external DB/schema preflight, protected configs, validation, and service start.
- `playbooks/install-agents.yml`: independently guarded Agent 2 install and configuration on the five app VMs.
- `templates/`: server, frontend, and Agent 2 config templates.
- `scripts/schema-import.sh`: refuses non-empty databases and imports only with two explicit flags.
- `scripts/configure-zabbix-api.py`: dry-run by default; idempotently creates workshop host/template groups, service and time triggers, and five auto-registration actions.
- `scripts/verify-lab.py`: read-only frontend/API/10051 connectivity preflight.
- `group_vars/vault.yml.example`: example only; actual secret file is ignored.

## Prerequisites and secure credentials

Use Python 3 and Ansible on the control machine, SSH reachability to the lab, and Ubuntu 22.04 ARM64 or amd64 VMs. Zabbix 7.0 LTS is an engineering choice to fit the existing MariaDB 10.6 and Ubuntu 22.04/PHP 8.1 baseline: its [official requirements](https://www.zabbix.com/documentation/7.0/en/manual/installation/requirements) allow MariaDB 10.5+ and PHP 8.0+, while [Zabbix 8.0 requirements](https://www.zabbix.com/documentation/8.0/en/manual/installation/requirements) specify MariaDB 10.11+ and PHP 8.2+. Zabbix 7.0 [full support ends June 30, 2027 and limited support ends June 30, 2029](https://www.zabbix.com/life_cycle_and_release_policy.html), so plan a future database/PHP/Zabbix upgrade rather than treating this compatibility choice as a long-term production target. Confirm official package availability for the VM architecture before applying. Do not pass database or API passwords on command lines.

The server play expects the *existing* `zabbix` database credentials in Ansible Vault. Create the ignored file and encrypt it interactively:

    git clone https://github.com/Hany-Hosny/proactive-infrastructure-monitoring-zabbix.git
    cd proactive-infrastructure-monitoring-zabbix
    cp group_vars/vault.yml.example group_vars/vault.yml
    chmod 600 group_vars/vault.yml
    $EDITOR group_vars/vault.yml
    ansible-vault encrypt group_vars/vault.yml

The DB credential is never inferred. The server play writes a root-only temporary MariaDB client file, performs a read-only connection/schema check, and removes the temporary file even on task failure. Its Zabbix and frontend credential configs are mode 0640 and Ansible suppresses secret-bearing task output.

If schema import is still needed, first prepare packages on monitor01 with the server play's explicit flag. A failed schema preflight occurs after packages are staged with service auto-start suppressed and before application configuration or service start. On monitor01, create `/root/zabbix-db.cnf` from `examples/db-client.cnf.example` using a protected editor and enforce mode 0600. For example, run `sudo install -m 600 /dev/null /root/zabbix-db.cnf` and `sudoedit /root/zabbix-db.cnf`, then copy the example keys while entering the existing password. Invoke the local script via Ansible's `script` module so the schema stays on monitor01. Import only after independently confirming this is the intended empty Zabbix database. The script refuses any existing tables and never drops or resets a database:

    ansible monitor01 -m script -a 'scripts/schema-import.sh --defaults-file /root/zabbix-db.cnf --schema /usr/share/zabbix-sql-scripts/mysql/server.sql.gz' --become
    ansible monitor01 -m script -a 'scripts/schema-import.sh --defaults-file /root/zabbix-db.cnf --schema /usr/share/zabbix-sql-scripts/mysql/server.sql.gz --import-empty --confirm-empty-database' --become

Both flags are required for import. This operation writes the initial schema. Recheck the database name, host, account grants, and zero-table preflight immediately beforehand. Do not use it to repair or overwrite a populated database.

## Apply sequence

Review inventory and playbooks, check SSH connectivity, and run the repository's local validations first. Set a private key path through your normal Vagrant/SSH setup; do not copy private keys here. Server packages/configuration and the agents are deliberately separate commands:

    ansible-playbook --syntax-check playbooks/deploy-server.yml --ask-vault-pass
    ansible-playbook playbooks/deploy-server.yml --ask-vault-pass -e zabbix_apply_confirmed=true
    ansible-playbook playbooks/install-agents.yml -e zabbix_agents_apply_confirmed=true

The first server run installs packages but suppresses package-triggered service starts, probes db01, validates server/PHP/Apache configuration, and starts services only after the existing schema is confirmed. Existing `zabbix_server.conf` causes a refusal unless reviewed and explicitly opted into with `zabbix_manage_existing_install=true`; Ansible keeps backups of replaced config files. If a run staged packages then stopped at the missing-schema check, review the package-created default config before retrying with `-e zabbix_manage_existing_install=true`.

The agent play also refuses an existing `/etc/zabbix/zabbix_agent2.conf` unless reviewed and explicitly opted into with `-e zabbix_manage_existing_agent_config=true`. It backs up files it replaces. If a package-only attempt leaves a default config after a later validation failure, review it before enabling the takeover flag on retry.

After the frontend is configured and the standard Zabbix templates are available, configure host groups/templates and auto-registration through the API. The API login/token needs Admin or Super Admin configuration permissions to create groups, templates, hosts, and actions. Zabbix 7.0 supplies out-of-the-box templates; if `Linux by Zabbix agent` is missing, import the matching 7.0 Linux template from the [official template repository](https://git.zabbix.com/projects/ZBX/repos/zabbix/browse/templates/os/linux?at=release%2F7.0) in Data collection → Templates. The [official template documentation](https://www.zabbix.com/documentation/7.0/en/manual/config/templates_out_of_the_box) describes the UI import. The API script fails safely when the standard template is absent and does not overwrite it. It prompts for a Zabbix login if no token file is supplied. For API token authentication, create a protected token file (mode 0600); do not put the token in shell history:

    python3 scripts/configure-zabbix-api.py
    python3 scripts/configure-zabbix-api.py --apply
    python3 scripts/configure-zabbix-api.py --token-file /secure/path/zabbix-api-token --apply

Without `--apply` the API provisioner is a dry run. Auto-registration metadata is an identifier, not a secret or an authentication mechanism; keep 10050/10051 restricted to the lab network and configure TLS PSK/certificates for production.

## Templates, triggers, and dashboard

`Linux by Zabbix agent` supplies the standard OS-level CPU, memory, filesystem, disk, and network items. The API-created role templates add simple checks for MariaDB 3306, Memcached 11211, RabbitMQ 5672, Tomcat HTTP 8080, and Nginx HTTP 80. Each role template includes the active `lab.agent.status` heartbeat; the time template evaluates `fuzzytime(system.localtime,5m)` to detect unsynchronized clocks. Outage triggers use a two-minute service check window and the active-agent heartbeat alerts after five minutes without data. Review and tune these lab thresholds against real service SLOs.

After data arrives, manually create a “Workshop Global Infrastructure” dashboard in the Zabbix UI; the dashboard is not provisioned by the repository scripts. Add host availability, CPU utilization, memory utilization, filesystem utilization, network traffic, service listener problems, agent heartbeat, and clock-drift widgets; group the view by `Workshop Linux servers`. Availability gaps in history and problem events show Nginx/RabbitMQ outages and recovery. Configure the frontend and system timezone to match the operators' chosen timezone.

## Validation and troubleshooting

Run local checks without connecting to the VMs:

    bash scripts/validate-local.sh

The local checks validate inventory JSON, Python tests and syntax, shell syntax, and optionally YAML and Ansible syntax when their tools are installed. During this documentation review the checks passed; Ansible syntax checks were skipped because Ansible was not installed. No server, agent, API, database, or dashboard was deployed or verified by these checks.

After a later approved deployment, run read-only endpoint checks from the control machine:

    python3 scripts/verify-lab.py
    ansible monitor01 -m command -a 'zabbix_server -T -c /etc/zabbix/zabbix_server.conf' --become
    ansible application_hosts -m command -a 'zabbix_agent2 -T -c /etc/zabbix/zabbix_agent2.conf' --become
    ansible monitor01 -m command -a 'systemctl --no-pager --full status zabbix-server apache2' --become

If hosts remain unavailable, check server/agent logs (`journalctl -u zabbix-server`, `journalctl -u zabbix-agent2`), effective hostnames, `HostMetadata`, firewall paths 10050/10051, frontend API URL, server database grants/connectivity, and time sync. Confirm active agents show `lab.agent.status` and that interface IPs in Zabbix match the inventory. A TCP port open alone is not an application-level health check.

## Acceptance criteria

- One Zabbix deployment uses the existing db01 database; no duplicate DB is created.
- Server and frontend configuration validates before service start/restart; DB connectivity and schema existence are checked first.
- Five Agent 2 hosts use both active and passive paths, with metadata-based auto-registration.
- Standard Linux metrics cover CPU, memory, disk/filesystem, and network.
- Role checks, agent heartbeat, and five-minute clock drift produce meaningful problem events.
- Credentials are vaulted/protected; schema import requires an empty-database check and two explicit flags.
- Dashboard includes infrastructure metrics and outage/clock/service availability state.

## PDF mapping and engineering decisions

Pages 26–27 call for Zabbix server/frontend with MySQL, Linux agents, template linking, host auto-registration, active/passive checks, ports 10050/10051, global dashboard, service outage detection, and clock sync checks. Those components are implemented in the playbook, Agent 2 templates, API provisioner, validation scripts, and dashboard instructions. MariaDB 10.6 compatibility, ARM64 package selection, protected secret handling, a separate time template, and per-role simple-check templates are implementation decisions that make the lab safe and match its existing state. This repository is intended to supply the Zabbix deployment used by the related combined-monitoring project; a current shared deployment was not verified during documentation review.

## Related work and attribution

- [Combined Nagios and Zabbix monitoring lab](https://github.com/Hany-Hosny/enterprise-infrastructure-monitoring-nagios-zabbix): a separate overlay for the same intended lab baseline. Review its prerequisites before applying either project.
- [VProfile on-premises lab](https://github.com/Hany-Hosny/Building-a-Multi-Tier-Java-Web-Application-On-Premises): the related multi-tier VM environment.

This repository implements a workshop monitoring exercise; its history attributes the lab to Hany Hosny. The standard Zabbix template is upstream material. Dashboard creation remains a manual step and the acceptance criteria above are targets, not evidence of a verified current deployment.

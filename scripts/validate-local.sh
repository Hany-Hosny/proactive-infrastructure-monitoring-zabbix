#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
python3 -m json.tool inventory/lab.json >/dev/null
python3 -m unittest discover -s tests -v
python3 -m py_compile scripts/configure-zabbix-api.py scripts/verify-lab.py tests/test_api_templates.py
bash -n scripts/schema-import.sh scripts/validate-local.sh
if command -v ruby >/dev/null; then
  ruby -e 'require "yaml"; ARGV.each { |f| YAML.load_file(f); puts "PASS YAML #{f}" }' group_vars/all.yml group_vars/vault.yml.example playbooks/deploy-server.yml playbooks/install-agents.yml
fi
if command -v ansible-playbook >/dev/null; then
  ansible-playbook --syntax-check playbooks/deploy-server.yml
  ansible-playbook --syntax-check playbooks/install-agents.yml
else
  echo "SKIP Ansible playbook syntax check: ansible-playbook is not installed locally."
fi
echo "PASS local static checks; no VM, package, API, service, or database operation was run."

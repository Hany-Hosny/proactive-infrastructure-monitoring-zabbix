#!/usr/bin/env python3
"""Idempotently prepare Zabbix host groups, templates, and auto-registration."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


ROLES: dict[str, tuple[str, str, str]] = {
    "db": ("MariaDB TCP 3306", "net.tcp.service[tcp,,3306]", "MariaDB listener is unavailable"),
    "memcached": ("Memcached TCP 11211", "net.tcp.service[tcp,,11211]", "Memcached listener is unavailable"),
    "rabbitmq": ("RabbitMQ AMQP TCP 5672", "net.tcp.service[tcp,,5672]", "RabbitMQ listener is unavailable"),
    "tomcat": ("Tomcat HTTP 8080", "net.tcp.service[http,,8080]", "Tomcat HTTP listener is unavailable"),
    "nginx": ("Nginx HTTP 80", "net.tcp.service[http,,80]", "Nginx HTTP listener is unavailable"),
}
GROUP = "Workshop Linux servers"
TEMPLATE_GROUP = "Workshop templates"
LINUX_TEMPLATE = "Linux by Zabbix agent"
TIME_TEMPLATE = "Workshop time synchronization"


class ZabbixAPI:
    def __init__(self, url: str, credential: str, auth_header: bool):
        self.url = url
        self.credential = credential
        self.auth_header = auth_header
        self.request_id = 0

    def call(self, method: str, params: dict[str, Any]) -> Any:
        self.request_id += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params, "id": self.request_id}
        headers = {"Content-Type": "application/json-rpc"}
        if self.auth_header:
            headers["Authorization"] = "Bearer " + self.credential
        elif self.credential:
            body["auth"] = self.credential
        request = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = json.load(response)
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"API request failed ({method}): {exc}") from exc
        if "error" in payload:
            raise RuntimeError(f"Zabbix API {method} failed: {payload['error'].get('data', payload['error'])}")
        return payload["result"]


def item_spec(name: str, key: str, item_type: int, delay: str = "60s") -> dict[str, Any]:
    return {
        "name": name, "key_": key, "type": item_type, "value_type": 3,
        "delay": delay, "history": "7d", "trends": "30d", "status": 0,
    }


def template_specs() -> dict[str, dict[str, Any]]:
    """Return declarative workshop service and time templates for API setup/tests."""
    result: dict[str, dict[str, Any]] = {
        TIME_TEMPLATE: {
            "item": item_spec("System local clock", "system.localtime", 0),
            "trigger": {"description": "Host clock differs from Zabbix server by over 5 minutes", "expression": "fuzzytime(/Workshop time synchronization/system.localtime,5m)=0", "priority": 3},
        }
    }
    for role, (name, key, message) in ROLES.items():
        template_name = f"Workshop service {role}"
        result[template_name] = {
            "role": role,
            "service_item": item_spec(name, key, 3),
            "service_trigger": {"description": message, "expression": f"min(/Workshop service {role}/{key},2m)=0", "priority": 4},
            "agent_item": item_spec("Agent active-check heartbeat", "lab.agent.status", 7, "60s"),
            "agent_trigger": {"description": "Agent active heartbeat missing for 5 minutes", "expression": f"nodata(/Workshop service {role}/lab.agent.status,5m)=1", "priority": 3},
        }
    return result


def get_or_create(api: ZabbixAPI, method: str, getter_params: dict[str, Any], creator_params: dict[str, Any], id_key: str) -> str:
    found = api.call(method + ".get", getter_params)
    if found:
        return str(found[0][id_key])
    created = api.call(method + ".create", creator_params)
    return str(created[id_key + "s"][0])


def ensure_template(api: ZabbixAPI, name: str, group_id: str, spec: dict[str, Any] | None = None) -> str:
    found = api.call("template.get", {"filter": {"host": [name]}, "output": ["templateid", "host"]})
    if found:
        template_id = str(found[0]["templateid"])
    else:
        created = api.call("template.create", {"host": name, "name": name, "groups": [{"groupid": group_id}]})
        template_id = str(created["templateids"][0])
    if spec is None:
        return template_id
    item_fields = ("item", "service_item", "agent_item")
    desired_items = {spec[field]["key_"]: spec[field] for field in item_fields if field in spec}
    present_items = api.call("item.get", {"hostids": [template_id], "output": ["itemid", "key_"]})
    present_keys = {item["key_"] for item in present_items}
    for key, item in desired_items.items():
        if key not in present_keys:
            api.call("item.create", {**item, "hostid": template_id})
    # Zabbix simple checks are executed by the server and do not use an agent interface.
    desired_triggers = [spec[field] for field in ("trigger", "service_trigger", "agent_trigger") if field in spec]
    present_triggers = api.call("trigger.get", {"hostids": [template_id], "output": ["description", "expression"]})
    existing_triggers = {(trigger["description"], trigger["expression"]) for trigger in present_triggers}
    for trigger in desired_triggers:
        if (trigger["description"], trigger["expression"]) not in existing_triggers:
            api.call("trigger.create", trigger)
    return template_id


def auth(api_url: str, token_file: str | None) -> ZabbixAPI:
    if token_file or os.environ.get("ZABBIX_API_TOKEN_FILE"):
        path = token_file or os.environ["ZABBIX_API_TOKEN_FILE"]
        token = open(path, encoding="utf-8").read().strip()
        if not token:
            raise RuntimeError("API token file is empty")
        import stat
        if stat.S_IMODE(os.stat(path).st_mode) != 0o600:
            raise RuntimeError("API token file must have mode 0600")
        return ZabbixAPI(api_url, token, True)
    username = input("Zabbix API username: ")
    password = getpass.getpass("Zabbix API password: ")
    unauthenticated = ZabbixAPI(api_url, "", False)
    token = unauthenticated.call("user.login", {"username": username, "password": password})
    return ZabbixAPI(api_url, str(token), False)


def provision(api: ZabbixAPI) -> None:
    group_id = get_or_create(api, "hostgroup", {"filter": {"name": [GROUP]}, "output": ["groupid"]}, {"name": GROUP}, "groupid")
    template_group_id = get_or_create(api, "templategroup", {"filter": {"name": [TEMPLATE_GROUP]}, "output": ["groupid"]}, {"name": TEMPLATE_GROUP}, "groupid")
    linux = api.call("template.get", {"filter": {"host": [LINUX_TEMPLATE]}, "output": ["templateid"]})
    if not linux:
        raise RuntimeError(f"Built-in template {LINUX_TEMPLATE!r} is missing; import the standard Zabbix templates first")
    linux_id = str(linux[0]["templateid"])
    specs = template_specs()
    time_id = ensure_template(api, TIME_TEMPLATE, template_group_id, specs[TIME_TEMPLATE])
    role_ids = {role: ensure_template(api, f"Workshop service {role}", template_group_id, specs[f"Workshop service {role}"]) for role in ROLES}

    names = list(ROLES)
    host_map = api.call("host.get", {"output": ["hostid", "host"], "selectGroups": ["groupid"], "selectParentTemplates": ["templateid"], "filter": {"host": ["db01", "mc01", "rmq01", "app01", "web01"]}})
    for host in host_map:
        role = {"db01": "db", "mc01": "memcached", "rmq01": "rabbitmq", "app01": "tomcat", "web01": "nginx"}[host["host"]]
        present_groups = {str(group["groupid"]) for group in host.get("groups", [])}
        present_templates = {str(template["templateid"]) for template in host.get("parentTemplates", [])}
        groups_to_add = [] if group_id in present_groups else [{"groupid": group_id}]
        templates_to_add = [{"templateid": item_id} for item_id in (linux_id, time_id, role_ids[role]) if item_id not in present_templates]
        if groups_to_add or templates_to_add:
            api.call("host.massadd", {"hosts": [{"hostid": host["hostid"]}], "groups": groups_to_add, "templates": templates_to_add})
    print(f"Found {len(host_map)} pre-existing named hosts; missing hosts will be added through active-agent registration.")

    existing_actions = api.call("action.get", {"output": ["actionid", "name"], "filter": {"name": [f"Workshop autoregister {role}" for role in ROLES]}})
    existing_names = {action["name"] for action in existing_actions}
    for role in names:
        action_name = f"Workshop autoregister {role}"
        if action_name in existing_names:
            continue
        metadata = f"devops-workshop-zabbix role={role}"
        api.call("action.create", {
            "name": action_name,
            "eventsource": 2,
            "status": 0,
            "filter": {"evaltype": 0, "conditions": [{"conditiontype": 24, "operator": 2, "value": metadata}]},
            "operations": [
                {"operationtype": 2},
                {"operationtype": 4, "opgroup": [{"groupid": group_id}]},
                {"operationtype": 6, "optemplate": [{"templateid": linux_id}, {"templateid": time_id}, {"templateid": role_ids[role]}]},
            ],
        })
    print("Workshop host group, Linux/time/service templates, and five role-specific auto-registration actions are ready.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://192.168.56.17/zabbix/api_jsonrpc.php")
    parser.add_argument("--token-file", help="0600 file containing an API token; never pass the token as an argument")
    parser.add_argument("--apply", action="store_true", help="perform idempotent API writes; default mode only reports planned objects")
    args = parser.parse_args()
    specs = template_specs()
    if not args.apply:
        print("Dry run. Planned service templates: " + ", ".join(name for name in specs if name.startswith("Workshop service")))
        print(f"Planned shared time template and {len(ROLES)} auto-registration actions. Re-run with --apply to write through the Zabbix API.")
        return 0
    try:
        api = auth(args.api_url, args.token_file)
        version = api.call("apiinfo.version", {}) if api.auth_header else None
        if version:
            print(f"Connected to Zabbix API {version}")
        provision(api)
    except (RuntimeError, OSError, KeyError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

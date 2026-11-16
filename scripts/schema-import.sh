#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
  echo "Usage: $0 --defaults-file /protected/client.cnf --schema /path/server.sql.gz [--import-empty --confirm-empty-database]" >&2
}

cnf=
schema=
allow_import=0
confirm_empty=0
while (($#)); do
  case "$1" in
    --defaults-file) cnf=${2:?missing credentials path}; shift 2 ;;
    --schema) schema=${2:?missing schema path}; shift 2 ;;
    --import-empty) allow_import=1; shift ;;
    --confirm-empty-database) confirm_empty=1; shift ;;
    *) usage; exit 2 ;;
  esac
done
if [[ -z "$cnf" || -z "$schema" || ! -r "$cnf" ]]; then usage; exit 2; fi
mode=$(python3 -c 'import os,stat,sys; print(format(stat.S_IMODE(os.stat(sys.argv[1]).st_mode), "o"))' "$cnf")
if [[ "$mode" != 600 ]]; then
  echo "Refusing credentials file unless permissions are exactly 0600." >&2
  exit 1
fi

count=$(mysql --defaults-extra-file="$cnf" --batch --skip-column-names \
  --execute "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='zabbix';")
if [[ ! "$count" =~ ^[0-9]+$ ]]; then
  echo "Could not read a valid table count; refusing to import." >&2
  exit 1
fi
if [[ "$count" != 0 ]]; then
  echo "Refusing to import: database already contains $count tables. No data was changed." >&2
  exit 1
fi
if [[ ! -r "$schema" ]]; then
  echo "Database is empty, but the schema file is not readable: $schema" >&2
  exit 1
fi
if ((allow_import != 1 || confirm_empty != 1)); then
  echo "Read-only preflight passed: database has zero tables. Import needs both explicit flags." >&2
  exit 0
fi
echo "Importing initial schema into verified empty database. This is a write operation." >&2
set -o pipefail
gzip -dc -- "$schema" | mysql --defaults-extra-file="$cnf" zabbix
echo "Initial schema import command completed; this script does not drop or reset databases."

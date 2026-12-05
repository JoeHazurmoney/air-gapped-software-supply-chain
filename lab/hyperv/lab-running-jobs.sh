#!/bin/bash
# Lists running CI jobs on both lab GitLabs. Run on the PXE VM: ssh ... 'bash -s' < lab-running-jobs.sh
# One line per running job: "<gitlab> <runner> job <id> <project>". Nothing if none.
# "UNKNOWN <gitlab>" if a GitLab does not answer. Always exits 0. Never prints tokens.
S="$HOME/bootc/lab/.lab-secrets"

api() { # api <base-url> <token-file> <path>
    local tok
    tok="glpat-$(cat "$S/$2")" || return 1
    curl -sS -f --max-time 30 --cacert "$S/lab-ca.crt" -H "PRIVATE-TOKEN: $tok" "$1$3" 2>/dev/null
}

check() { # check <label> <base-url> <token-file>
    local label=$1 url=$2 tf=$3 runners ids id jobs lines
    runners=$(api "$url" "$tf" "/api/v4/runners/all?per_page=100") || { echo "UNKNOWN $label"; return 0; }
    ids=$(printf '%s' "$runners" | python3 -c 'import json,sys
for r in json.load(sys.stdin): print(r["id"])' 2>/dev/null) || { echo "UNKNOWN $label"; return 0; }
    for id in $ids; do
        jobs=$(api "$url" "$tf" "/api/v4/runners/$id/jobs?status=running") || { echo "UNKNOWN $label"; return 0; }
        lines=$(printf '%s' "$jobs" | python3 -c '
import json,sys
label,rid=sys.argv[1],sys.argv[2]
for j in json.load(sys.stdin):
    p=j.get("project") or {}
    print(label,rid,"job",j["id"],p.get("path_with_namespace") or p.get("name_with_namespace") or p.get("name") or "?")' "$label" "$id" 2>/dev/null) || { echo "UNKNOWN $label"; return 0; }
        if [ -n "$lines" ]; then printf '%s\n' "$lines"; fi
    done
}

check vet-git01 https://10.77.0.130 gitlab-api-token
check dmz-git01 https://10.77.0.121 dmz-git01-gitlab-api-token
exit 0

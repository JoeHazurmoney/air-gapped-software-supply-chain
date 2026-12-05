#!/bin/bash
# Tests for the import-bundle wrapper (P1-F7-S2, #159): lab/playbooks/templates/import-bundle.sh.j2.
# The template holds only plain {{ name }} values, so this script fills them with sed and fixed
# values. Then it runs the wrapper with podman, systemctl, findmnt, df, restorecon, logger and curl
# replaced by stubs on PATH. Each stub writes one line to calls.log: the name, then each argument
# in [brackets]. Nothing here touches a real container, mount or service.
# Run it in the import-tools image:  bash tests/test_wrapper.sh   (the runner's `wrapper` target)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TEMPLATE=${TEMPLATE:-$HERE/../../playbooks/templates/import-bundle.sh.j2}

BUNDLE=target-a-2000.01-1
CAT=test-rpm
UNIT=run-media-transfer.mount
MOUNT=/media/transfer
WHERE=/run/media/transfer
STORE_URL=https://10.77.0.140
REGISTRY=10.77.0.140:5000
TOOLS_IMAGE=registry.test/bootstrap/import-tools@sha256:1111
BASE_IMAGE=registry.test/bootstrap/almalinux@sha256:2222
NEW_SUM=$(printf 'REPOMD-OK\n' | sha256sum | cut -d' ' -f1)
RECORD_CHANGED='{"event": "import", "bundle": "'$BUNDLE'", "result": "imported", "code": null, "alias_changed": true, "host": "tgta-import01"}'
RECORD_SAME='{"event": "import", "bundle": "'$BUNDLE'", "result": "imported", "code": null, "alias_changed": false, "host": "tgta-import01"}'

pass=0
failed=0

# ---- one test's world --------------------------------------------------------------------------
setup() {
  T=$(mktemp -d)
  export T STATE=$T/state
  mkdir -p "$T/bin" "$STATE" "$T/scratch" "$T/ca" "$T/alias" "$T/src"
  : > "$T/calls.log"
  render > "$T/import-bundle"
  chmod +x "$T/import-bundle"
  make_stubs
  export PATH="$T/bin:$PATH"
  export SC_IMPORT_PAUSE=0 SC_IMPORT_TRIES=3
  printf 'NEW\n' > "$T/alias/alias.caddy"
  printf 'OLD\n' > "$STATE/alias.caddy.prev"
  printf '%s %s\n' "$CAT" "$NEW_SUM" > "$STATE/alias-check.txt"
  printf '%s\n' "$RECORD_CHANGED" > "$T/import.out"
  printf '{"ok": true, "problems": []}\n' > "$T/closure.out"
}

render() {
  local text
  text=$(cat "$TEMPLATE") || return 1
  local pair name value
  for pair in \
    "ansible_managed=Ansible managed" \
    "transfer_media_unit=$UNIT" "transfer_media_where=$WHERE" "transfer_media_mount=$MOUNT" \
    "import_tools_image=$TOOLS_IMAGE" "import_closure_image=$BASE_IMAGE" \
    "import_store_url=$STORE_URL" "import_registry=$REGISTRY" \
    "import_state_dir=$STATE" "import_scratch_dir=$T/scratch" "import_ca_dir=$T/ca" \
    "import_log_tag=sc-import" "import_password_secret=tgta-import-password" \
    "import_alias_file=$T/alias/alias.caddy" "import_caddy_unit=caddy-nexus" \
    "nexus_data_dir=/var/lib/blobstore/nexus-data"; do
    name=${pair%%=*}
    value=${pair#*=}
    text=${text//"{{ $name }}"/$value}
  done
  printf '%s\n' "$text"
}

make_stubs() {
  cat > "$T/stub.sh" <<'EOF'
log() {
  local name=$1; shift
  { printf '%s' "$name"; for a in "$@"; do printf ' [%s]' "$a"; done; printf '\n'; } >> "$T/calls.log"
}
stub_podman() {
  log podman "$@"
  case " $* " in
    *closure_check.py*)
      cat "$T/closure.out"
      return "${CLOSURE_RC:-0}" ;;
    *import_bundle.py*)
      local line
      while IFS= read -r line; do
        printf '%s\n' "$line"
        case "$line" in
          CLOSURE\ *)
            # like the real container: wait for the reply file, then read it
            for _ in $(seq 1 100); do [ -e "$STATE/closure.reply" ] && break; sleep 0.05; done
            cp "$STATE/closure.reply" "$T/reply.seen" 2>/dev/null || true ;;
        esac
      done < "$T/import.out"
      return "${IMPORT_RC:-0}" ;;
  esac
}
stub_systemctl() {
  log systemctl "$@"
  [ "${SYSTEMCTL_FAIL:-}" = "$1" ] && return 1
  if [ "${SYSTEMCTL_FAIL_ONCE:-}" = "$1" ] && [ ! -e "$T/.systemctl-failed-once" ]; then
    : > "$T/.systemctl-failed-once"
    return 1
  fi
  return 0
}
stub_findmnt() {
  log findmnt "$@"
  echo "${FINDMNT_OPTS:-ro,nodev,nosuid,noexec,context=system_u:object_r:container_file_t:s0}"
}
stub_df() {
  log df "$@"
  printf '     Avail\n 123456789\n'
}
stub_restorecon() {
  log restorecon "$@"
  if [ -n "${RESTORECON_FAIL_ONCE:-}" ] && [ ! -e "$T/.restorecon-failed-once" ]; then
    : > "$T/.restorecon-failed-once"
    return 1
  fi
  return 0
}
stub_logger() { log logger "$@"; }
stub_curl() {
  log curl "$@"
  local out=""
  while [ $# -gt 0 ]; do
    case "$1" in -o|--output) out=$2; shift ;; esac
    shift
  done
  case "${CURL_MODE:-ok}" in
    fail) return 22 ;;
    badhash) [ -z "$out" ] || printf 'SOMETHING-ELSE\n' > "$out" ;;
    *) [ -z "$out" ] || printf 'REPOMD-OK\n' > "$out" ;;
  esac
}
EOF
  local n
  for n in podman systemctl findmnt df restorecon logger curl; do
    printf '#!/bin/bash\n. "%s/stub.sh"\nstub_%s "$@"\n' "$T" "$n" > "$T/bin/$n"
    chmod +x "$T/bin/$n"
  done
}

# run the wrapper; sets RC and OUT (its output). Arguments go to the wrapper.
run_wrapper() {
  OUT=$("$T/import-bundle" "$@" 2>&1)
  RC=$?
}

# ---- checks ------------------------------------------------------------------------------------
die() {
  echo "    $*" >&2
  echo "    --- calls.log ---" >&2
  sed 's/^/    /' "$T/calls.log" >&2
  echo "    --- wrapper output ---" >&2
  printf '%s\n' "${OUT:-}" | sed 's/^/    /' >&2
  exit 1
}
has() { grep -qF -- "$1" "$T/calls.log" || die "calls.log lacks: $1"; }
lacks() { ! grep -qF -- "$1" "$T/calls.log" || die "calls.log has, and should not: $1"; }
line_of() { grep -nF -m1 -- "$1" "$T/calls.log" | cut -d: -f1; }
last_line_of() { grep -nF -- "$1" "$T/calls.log" | tail -n 1 | cut -d: -f1; }
import_call() { grep -F 'import_bundle.py' "$T/calls.log" | grep '^podman' | head -n 1; }
closure_call() { grep -F 'closure_check.py' "$T/calls.log" | grep '^podman' | head -n 1; }
count_of() { grep -cF -- "$1" "$T/calls.log" || true; }
inode() { stat -c %i "$1"; }

# ---- the tests ---------------------------------------------------------------------------------
test_template_has_only_plain_values() {
  grep -qF '{{' "$TEMPLATE" || die "the template has no values at all"
  local left
  left=$(render | grep -F -e '{{' -e '{%' -e '{#' || true)
  [ -z "$left" ] || die "a value was not filled: $left"
  bash -n "$T/import-bundle" || die "the rendered wrapper does not parse"
  head -n 1 "$T/import-bundle" | grep -qx '#!/bin/bash' || die "no bash shebang"
  grep -q '^set -euo pipefail$' "$T/import-bundle" || die "no set -euo pipefail"
}

test_wrapper_restores_alias() {
  CURL_MODE=fail
  export CURL_MODE
  printf 'NEW\n' > "$T/alias/alias.caddy"
  local before
  before=$(inode "$T/alias/alias.caddy")
  run_wrapper
  [ "$(cat "$T/alias/alias.caddy")" = OLD ] || die "alias.caddy is not back to the old text: $(cat "$T/alias/alias.caddy")"
  [ "$(inode "$T/alias/alias.caddy")" = "$before" ] || die "alias.caddy changed its inode"
  [ "$RC" -ne 0 ] || die "the wrapper exited 0 after a failed check"
  has 'logger [-t] [sc-import] [--] [COMMIT_FAILED'
  [ "$(count_of 'systemctl [restart] [caddy-nexus]')" = 2 ] || die "caddy-nexus was not restarted twice"
  [ "$(count_of 'restorecon')" = 2 ] || die "restorecon did not run twice"
}

test_wrapper_restores_alias_on_a_wrong_hash() {
  CURL_MODE=badhash
  export CURL_MODE
  run_wrapper
  [ "$(cat "$T/alias/alias.caddy")" = OLD ] || die "alias.caddy was not restored after a wrong hash"
  [ "$RC" -ne 0 ] || die "exit 0 after a wrong hash"
  has 'COMMIT_FAILED'
}

test_wrapper_keeps_a_good_alias() {
  run_wrapper
  [ "$RC" -eq 0 ] || die "exit $RC for a good import"
  [ "$(cat "$T/alias/alias.caddy")" = NEW ] || die "a good alias was changed"
  [ "$(count_of 'systemctl [restart] [caddy-nexus]')" = 1 ] || die "caddy-nexus should restart once"
  lacks COMMIT_FAILED
  has "curl"
  has "[--cacert] [$T/ca/lab-ca.crt]"
  has "$STORE_URL/repository/raw-hosted/repos/current/$CAT/repodata/repomd.xml"
}

test_no_alias_change_leaves_caddy_alone() {
  printf '%s\n' "$RECORD_SAME" > "$T/import.out"
  run_wrapper
  [ "$RC" -eq 0 ] || die "exit $RC"
  has 'import_bundle.py'
  lacks 'restorecon'
  lacks 'systemctl [restart]'
  lacks 'curl'
}

test_wrapper_uses_real_unit() {
  run_wrapper
  has "systemctl [start] [$UNIT]"
  has "systemctl [stop] [$UNIT]"
  [ "$(line_of "systemctl [start] [$UNIT]")" -lt "$(line_of "systemctl [stop] [$UNIT]")" ] || die "stop came before start"
  has "findmnt [--noheadings] [--output] [OPTIONS] [$WHERE]"
}

test_the_mount_stops_after_a_failure() {
  IMPORT_RC=1
  export IMPORT_RC
  run_wrapper
  [ "$RC" -ne 0 ] || die "exit 0 after the import failed"
  has "systemctl [start] [$UNIT]"
  has "systemctl [stop] [$UNIT]"
}

test_the_mount_stops_when_it_is_not_read_only() {
  FINDMNT_OPTS=rw,nodev,nosuid,noexec
  export FINDMNT_OPTS
  run_wrapper
  [ "$RC" -ne 0 ] || die "a writable media was accepted"
  has "systemctl [stop] [$UNIT]"
  lacks 'import_bundle.py'
}

test_media_with_only_a_ro_look_alike_is_refused() {
  FINDMNT_OPTS=rw,nodev,errors=ro,nosuid
  export FINDMNT_OPTS
  run_wrapper
  [ "$RC" -ne 0 ] || die "rw with a look-alike option was accepted"
  lacks 'import_bundle.py'
}

test_media_bind_has_no_relabel() {
  run_wrapper
  local call
  call=$(import_call)
  [ -n "$call" ] || die "no import container was run"
  case "$call" in *"[$MOUNT:/media:ro]"*) ;; *) die "the media bind is not $MOUNT:/media:ro: $call" ;; esac
  case "$call" in *"$MOUNT:/media:ro,"*) die "the media bind has a flag after ro: $call" ;; esac
  local arg
  for arg in $(printf '%s\n' "$call" | grep -o '\[[^]]*/media:[^]]*\]'); do
    case "$arg" in *:z*|*:Z*|*,z*|*,Z*) die "a media bind relabels: $arg" ;; esac
  done
}

test_source_option_binds_that_folder_and_skips_the_mount() {
  printf 'CLOSURE %s
%s
' "$BUNDLE" "$RECORD_SAME" > "$T/import.out"
  run_wrapper --source "$T/src"
  [ "$RC" -eq 0 ] || die "exit $RC"
  local call
  call=$(import_call)
  case "$call" in *"[$T/src:/media:ro,z]"*) ;; *) die "the source bind is not <dir>:/media:ro,z: $call" ;; esac
  lacks "systemctl [start]"
  lacks "systemctl [stop]"
  lacks findmnt
  case "$(closure_call)" in *"[$T/src:/media:ro,z]"*) ;; *) die "the closure container did not get the source folder" ;; esac
}

test_wrapper_runs_restorecon_before_restart() {
  run_wrapper
  local r s
  r=$(line_of 'restorecon [-v] ['"$T"'/alias/alias.caddy]')
  s=$(line_of 'systemctl [restart] [caddy-nexus]')
  [ -n "$r" ] || die "restorecon -v did not run on the alias file"
  [ -n "$s" ] || die "caddy-nexus was not restarted"
  [ "$r" -lt "$s" ] || die "restorecon ran after the restart"
}

test_restore_runs_restorecon_before_its_restart() {
  CURL_MODE=fail
  export CURL_MODE
  run_wrapper
  local last_r last_s
  last_r=$(last_line_of 'restorecon')
  last_s=$(last_line_of 'systemctl [restart] [caddy-nexus]')
  [ "$last_r" -lt "$last_s" ] || die "the restore restarted caddy before restorecon"
}

test_import_container_options() {
  run_wrapper
  local call
  call=$(import_call)
  local want
  for want in '[run] [--rm]' '[--network] [host]' '[--memory] [700m]' \
    "[-v] [$STATE:/state:Z]" "[-v] [$T/scratch:/scratch:Z]" "[-v] [$T/ca:/ca:ro,Z]" \
    "[-v] [$T/alias/alias.caddy:/alias/alias.caddy:z]" \
    '[--secret] [tgta-import-password]' '[--env] [SC_BLOBSTORE_FREE=123456789]' \
    "[--env] [SC_STORE_URL=$STORE_URL]" "[--env] [SC_REGISTRY=$REGISTRY]" "[$TOOLS_IMAGE]"; do
    case "$call" in *"$want"*) ;; *) die "the import container lacks $want" ;; esac
  done
  has "df [-B1] [--output=avail] [/var/lib/blobstore/nexus-data]"
}

test_closure_has_network_and_ca() {
  printf 'CLOSURE %s\n%s\n' "$BUNDLE" "$RECORD_SAME" > "$T/import.out"
  run_wrapper
  [ "$RC" -eq 0 ] || die "exit $RC"
  local call
  call=$(closure_call)
  [ -n "$call" ] || die "no closure container was run"
  local want
  for want in '[--network] [host]' '[--memory] [700m]' "[-v] [$T/ca:/ca:ro,z]" "[-v] [$MOUNT:/media:ro]" \
    "[-v] [$T/scratch:/scratch:z]" "[$BASE_IMAGE]" \
    "[--mount] [type=image,source=$TOOLS_IMAGE,destination=/opt/import,rw=false]" \
    "[python3] [/opt/import/opt/import/bin/closure_check.py] [/media/$BUNDLE] [$BUNDLE] [$STORE_URL] [/ca/lab-ca.crt] [/scratch/dnf-cache]"; do
    case "$call" in *"$want"*) ;; *) die "the closure container lacks $want" ;; esac
  done
  case "$call" in *"$MOUNT:/media:ro,"*) die "the closure media bind has a flag after ro" ;; esac
  case "$call" in *"[--secret]"*) die "the closure container got the password" ;; esac
  # It runs while the import container does. A second :Z relabel would take /ca and /scratch from the first.
  case "$call" in *":Z]"*) die "the closure container relabels privately (:Z) while the import container runs: $call" ;; esac
}

test_the_closure_answer_reaches_the_import_container() {
  printf 'CLOSURE %s\n%s\n' "$BUNDLE" "$RECORD_SAME" > "$T/import.out"
  printf 'noise from dnf\n{"ok": false, "problems": ["nothing provides libfoo.so.1"]}\n' > "$T/closure.out"
  run_wrapper
  [ -e "$T/reply.seen" ] || die "the import container never saw closure.reply"
  grep -qF 'nothing provides libfoo.so.1' "$T/reply.seen" || die "the reply is not the closure output"
  [ ! -e "$STATE/closure.reply.tmp" ] || die "closure.reply.tmp was left behind"
}

test_a_bad_closure_name_is_refused_without_running_a_container() {
  printf 'CLOSURE ../../etc\n%s\n' "$RECORD_SAME" > "$T/import.out"
  run_wrapper
  [ -z "$(closure_call)" ] || die "a closure container ran for a bad name"
  grep -qF '"ok": false' "$T/reply.seen" || die "no failing reply for a bad name"
}

test_a_closure_container_that_fails_gives_a_failing_reply() {
  printf 'CLOSURE %s\n%s\n' "$BUNDLE" "$RECORD_SAME" > "$T/import.out"
  CLOSURE_RC=125
  export CLOSURE_RC
  : > "$T/closure.out"
  run_wrapper
  grep -qF '"ok": false' "$T/reply.seen" || die "no failing reply when the closure container failed"
}

test_the_last_line_is_logged() {
  printf 'VERIFY %s\n%s\n' "$BUNDLE" "$RECORD_SAME" > "$T/import.out"
  run_wrapper
  has "logger [-t] [sc-import] [--] [$RECORD_SAME]"
  [ "$(count_of 'logger')" = 1 ] || die "more than one line was logged"
}

test_the_exit_code_follows_the_import() {
  IMPORT_RC=1
  export IMPORT_RC
  run_wrapper
  [ "$RC" -eq 1 ] || die "exit $RC, wanted 1"
}

test_wrapper_refuses_when_not_root() {
  printf '#!/bin/bash\necho 1000\n' > "$T/bin/id"
  chmod +x "$T/bin/id"
  run_wrapper
  [ "$RC" -ne 0 ] || die "a non-root run was accepted"
  lacks 'podman'
  lacks 'systemctl'
}

test_an_unknown_option_is_refused() {
  run_wrapper --bogus
  [ "$RC" -ne 0 ] || die "an unknown option was accepted"
  lacks 'podman'
}

test_a_second_run_is_refused() {
  command -v flock > /dev/null || { echo "    (skipped: no flock in this image)"; return 0; }
  ( exec 9> "$STATE/.import.lock"; flock -n 9 || exit 1; run_wrapper; [ "$RC" -ne 0 ] || die "a second run was accepted while one holds the lock" )
}

test_a_failing_first_restart_restores_the_alias() {
  SYSTEMCTL_FAIL_ONCE=restart
  export SYSTEMCTL_FAIL_ONCE
  run_wrapper
  [ "$(cat "$T/alias/alias.caddy")" = OLD ] || die "a caddy that would not start left the bad alias in place"
  [ "$RC" -ne 0 ] || die "exit 0 after caddy would not start"
  has 'COMMIT_FAILED'
  [ "$(count_of 'systemctl [restart] [caddy-nexus]')" = 2 ] || die "caddy-nexus was not restarted again after the restore"
}

test_a_failing_first_restorecon_restores_the_alias() {
  RESTORECON_FAIL_ONCE=1
  export RESTORECON_FAIL_ONCE
  run_wrapper
  [ "$(cat "$T/alias/alias.caddy")" = OLD ] || die "a failing restorecon left the bad alias in place"
  [ "$RC" -ne 0 ] || die "exit 0 after restorecon failed"
  has 'COMMIT_FAILED'
}

test_a_missing_prev_file_is_logged_as_not_restored() {
  CURL_MODE=fail
  export CURL_MODE
  rm -f "$STATE/alias.caddy.prev"
  run_wrapper
  [ "$RC" -ne 0 ] || die "exit 0 with no alias to restore"
  has 'logger [-t] [sc-import] [--] [COMMIT_FAILED ALIAS NOT RESTORED'
  lacks 'put back'
}

test_a_failing_restore_restart_is_logged_as_not_restored() {
  CURL_MODE=fail
  SYSTEMCTL_FAIL=restart
  export CURL_MODE SYSTEMCTL_FAIL
  run_wrapper
  [ "$RC" -ne 0 ] || die "exit 0 after the restore failed"
  has 'COMMIT_FAILED ALIAS NOT RESTORED'
  lacks 'put back'
}

test_caddy_that_does_not_come_back_is_logged_as_not_restored() {
  SYSTEMCTL_FAIL=is-active
  export SYSTEMCTL_FAIL
  run_wrapper
  [ "$RC" -ne 0 ] || die "exit 0 with caddy down"
  has 'COMMIT_FAILED ALIAS NOT RESTORED'
  lacks 'put back'
}

test_a_restored_alias_says_so() {
  CURL_MODE=fail
  export CURL_MODE
  run_wrapper
  has 'COMMIT_FAILED'
  has 'put back'
  lacks 'ALIAS NOT RESTORED'
}

test_the_mount_stops_after_commit_failed() {
  CURL_MODE=fail
  export CURL_MODE
  run_wrapper
  has "systemctl [stop] [$UNIT]"
}

test_both_containers_never_pull() {
  printf 'CLOSURE %s\n%s\n' "$BUNDLE" "$RECORD_SAME" > "$T/import.out"
  run_wrapper
  case "$(import_call)" in *"[--pull] [never]"*) ;; *) die "the import container can pull an image" ;; esac
  case "$(closure_call)" in *"[--pull] [never]"*) ;; *) die "the closure container can pull an image" ;; esac
}

test_stale_files_from_a_killed_run_are_not_used() {
  printf '%s\n' "$RECORD_CHANGED" > "$STATE/.last-line"
  printf '3\n' > "$STATE/.rc.OLD123"
  : > "$T/import.out"
  run_wrapper
  [ ! -e "$STATE/.rc.OLD123" ] || die "a stale .rc file was left"
  lacks "alias_changed"
  has 'the import container gave no result'
  lacks 'restorecon'
}

test_an_alias_check_with_no_entries_fails() {
  : > "$STATE/alias-check.txt"
  run_wrapper
  [ "$(cat "$T/alias/alias.caddy")" = OLD ] || die "an empty alias-check.txt passed with nothing checked"
  [ "$RC" -ne 0 ] || die "exit 0 with nothing checked"
  has 'COMMIT_FAILED'
}

test_a_missing_alias_check_file_fails() {
  rm -f "$STATE/alias-check.txt"
  run_wrapper
  [ "$(cat "$T/alias/alias.caddy")" = OLD ] || die "a missing alias-check.txt passed"
  [ "$RC" -ne 0 ] || die "exit 0 with nothing checked"
}

test_the_playbook_pulls_every_image_the_wrapper_runs() {
  local pb="$HERE/../../playbooks/import_station.yml"
  grep -q 'import_tools_image, import_base_image, import_closure_image' "$pb" || die "import_station.yml does not pull all three images"
}

# The bootc image's /usr is read-only, and sudo's secure_path leaves out other folders (ruling
# F7S2-wrapper-path). So the command lives under /var/usrlocal/sbin and operators use the full path.
test_the_wrapper_path_is_the_writable_bootc_one() {
  local vars="$HERE/../../inventory/group_vars/target_stores.yml"
  local pb="$HERE/../../playbooks/import_station.yml"
  grep -qx 'import_wrapper_path: /var/usrlocal/sbin/import-bundle' "$vars" || die "import_wrapper_path is not /var/usrlocal/sbin/import-bundle"
  if grep -rn '/usr/local/sbin' "$vars" "$pb" "$HERE/../../playbooks/import_station_checks.yml" "$HERE/../../playbooks/templates/import-bundle.sh.j2"; then
    die "something still names /usr/local/sbin"
  fi
}

test_the_playbook_makes_the_wrapper_folder_before_the_template() {
  local pb="$HERE/../../playbooks/import_station.yml"
  local dir_line tpl_line
  dir_line=$(grep -n 'path: "{{ import_wrapper_path | dirname }}"' "$pb" | head -n 1 | cut -d: -f1)
  tpl_line=$(grep -n 'src: import-bundle.sh.j2' "$pb" | head -n 1 | cut -d: -f1)
  [ -n "$dir_line" ] || die "the playbook does not make the wrapper's folder"
  [ -n "$tpl_line" ] && [ "$dir_line" -lt "$tpl_line" ] || die "the folder task is not before the template task"
  sed -n "$((dir_line - 3)),$((dir_line + 6))p" "$pb" | grep -q 'state: directory' || die "the folder task is not state: directory"
  sed -n "$((dir_line - 3)),$((dir_line + 6))p" "$pb" | grep -q 'mode: "0755"' || die "the folder is not 0755"
}

# ---- run them ----------------------------------------------------------------------------------
for t in $(declare -F | awk '{print $3}' | grep '^test_'); do
  if ( setup; "$t" ); then
    echo "ok - $t"
    pass=$((pass + 1))
  else
    echo "FAIL - $t"
    failed=$((failed + 1))
  fi
done
echo "Ran $((pass + failed)) wrapper tests: $pass passed, $failed failed"
[ "$failed" -eq 0 ]

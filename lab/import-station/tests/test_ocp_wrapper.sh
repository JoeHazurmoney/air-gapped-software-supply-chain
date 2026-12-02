#!/bin/bash
# Tests for the ocp-load wrapper (P1-F8-S5, #176): lab/playbooks/templates/ocp-load.sh.j2.
# The harness below (render, the stubs, the setup folder) is a copy of tests/test_wrapper.sh's, cut down
# to what this wrapper calls. It is copied, not shared, because sharing would mean editing a passing
# test, and the two wrappers need different stubs. Each stub writes one line to calls.log: the name,
# then each argument in [brackets]. Nothing here touches a real container.
# Run it in the import-tools image:  bash tests/test_ocp_wrapper.sh   (the runner's `wrapper` target)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TEMPLATE=${TEMPLATE:-$HERE/../../playbooks/templates/ocp-load.sh.j2}

BUNDLE=target-a-2000.01-1
STORE_URL=https://10.77.0.140
REGISTRY=10.77.0.140:5000
TOOLS_IMAGE=registry.test/bootstrap/import-tools@sha256:1111
MEMORY_MB=1900
RECORD='{"event": "ocp-load", "bundle": "'$BUNDLE'", "catalog": "redhat-operator-index", "result": "loaded", "code": null, "host": "tgta-import01"}'

pass=0
failed=0

# ---- one test's world --------------------------------------------------------------------------
setup() {
  T=$(mktemp -d)
  export T STATE=$T/state
  mkdir -p "$T/bin" "$STATE" "$T/scratch" "$T/ca" "$T/src"
  : > "$T/calls.log"
  render > "$T/ocp-load"
  chmod +x "$T/ocp-load"
  make_stubs
  export PATH="$T/bin:$PATH"
  printf '%s\n' "$RECORD" > "$T/load.out"
}

render() {
  local text
  text=$(cat "$TEMPLATE") || return 1
  local pair name value
  for pair in \
    "ansible_managed=Ansible managed" \
    "import_tools_image=$TOOLS_IMAGE" \
    "import_store_url=$STORE_URL" "import_registry=$REGISTRY" \
    "import_state_dir=$STATE" "import_scratch_dir=$T/scratch" "import_ca_dir=$T/ca" \
    "import_password_secret=tgta-import-password" \
    "ocp_load_log_tag=sc-ocp-load" "ocp_load_memory_mb=$MEMORY_MB"; do
    name=${pair%%=*}
    value=${pair#*=}
    text=${text//"{{ $name }}"/$value}
  done
  printf '%s\n' "$text"
}

make_stubs() {
  cat > "$T/stub.sh" <<'STUBS'
log() {
  local name=$1; shift
  { printf '%s' "$name"; for a in "$@"; do printf ' [%s]' "$a"; done; printf '\n'; } >> "$T/calls.log"
}
stub_podman() {
  log podman "$@"
  cat "$T/load.out"
  return "${LOAD_RC:-0}"
}
stub_logger() { log logger "$@"; }
stub_id() { echo "${FAKE_UID:-0}"; }
STUBS
  local n
  for n in podman logger id; do
    printf '#!/bin/bash\n. "%s/stub.sh"\nstub_%s "$@"\n' "$T" "$n" > "$T/bin/$n"
    chmod +x "$T/bin/$n"
  done
}

# run the wrapper; sets RC and OUT (its output). Arguments go to the wrapper.
run_wrapper() {
  OUT=$("$T/ocp-load" "$@" 2>&1)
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
count_of() { grep -cF -- "$1" "$T/calls.log" || true; }
podman_call() { grep '^podman' "$T/calls.log" | head -n 1; }

# ---- the tests ---------------------------------------------------------------------------------
test_template_has_only_plain_values() {
  grep -qF '{{' "$TEMPLATE" || die "the template has no values at all"
  local left
  left=$(render | grep -F -e '{{' -e '{%' -e '{#' || true)
  [ -z "$left" ] || die "a value was not filled: $left"
  bash -n "$T/ocp-load" || die "the rendered wrapper does not parse"
  head -n 1 "$T/ocp-load" | grep -qx '#!/bin/bash' || die "no bash shebang"
  grep -q '^set -euo pipefail$' "$T/ocp-load" || die "no set -euo pipefail"
}

test_not_root_exits_2() {
  FAKE_UID=1000
  export FAKE_UID
  run_wrapper "$BUNDLE"
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 for a non-root run"
  lacks 'podman'
}

test_missing_bundle_exits_2() {
  run_wrapper
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 with no bundle"
  run_wrapper --source "$T/src"
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 with only --source"
  lacks 'podman'
}

test_odd_arguments_exit_2() {
  run_wrapper "$BUNDLE" --bogus
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 for an unknown option"
  run_wrapper "$BUNDLE" "$BUNDLE"
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 for two bundles"
  run_wrapper "$BUNDLE" --source
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 for --source with no folder"
  run_wrapper "$BUNDLE" --source "$T/nowhere"
  [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 for a --source that is not a folder"
  lacks 'podman'
}

test_bad_bundle_name_exits_2() {
  local bad
  for bad in '../../etc' 'target-a-2000.01' 'target-a-2000.1-1' 'target-a-2000.01-1x' 'target-b-2000.01-1' 'x;target-a-2000.01-1'; do
    run_wrapper "$bad"
    [ "$RC" -eq 2 ] || die "exit $RC, wanted 2 for the name $bad"
  done
  lacks 'podman'
}

test_busy_lock_is_refused() {
  command -v flock > /dev/null || { echo "    (skipped: no flock in this image)"; return 0; }
  (
    exec 9> "$STATE/.import.lock"
    flock -n 9 || exit 1
    run_wrapper "$BUNDLE"
    [ "$RC" -eq 1 ] || die "exit $RC, wanted 1 while the lock is held"
    local last
    last=$(printf '%s\n' "$OUT" | tail -n 1)
    case "$last" in *'"code": "OCP_BUSY"'*) ;; *) die "the last line has no OCP_BUSY: $last" ;; esac
    case "$last" in *'"result": "refused"'*) ;; *) die "the last line is not a refusal: $last" ;; esac
    has "logger [-t] [sc-ocp-load] [--] [$last]"
    lacks 'podman'
  )
}

test_podman_arguments() {
  run_wrapper "$BUNDLE"
  [ "$RC" -eq 0 ] || die "exit $RC"
  local call want
  call=$(podman_call)
  [ -n "$call" ] || die "no container was run"
  for want in '[run] [--rm]' '[--pull] [never]' '[--network] [host]' "[--memory] [${MEMORY_MB}m]" \
    "[-v] [$STATE:/state:Z]" "[-v] [$T/scratch:/scratch:Z]" "[-v] [$T/ca:/ca:ro,Z]" \
    '[--secret] [tgta-import-password]' \
    "[--env] [SC_STORE_URL=$STORE_URL]" "[--env] [SC_REGISTRY=$REGISTRY]" "[--env] [SC_HOST=" \
    "[$TOOLS_IMAGE] [python3] [/opt/import/bin/ocp_load.py] [$BUNDLE]"; do
    case "$call" in *"$want"*) ;; *) die "the container call lacks $want" ;; esac
  done
  case "$call" in *"--source"*|*":/source"*) die "a plain run got a source option or mount" ;; esac
  case "$call" in *"[$BUNDLE]") ;; *) die "the bundle is not the last argument (no catalog argument is allowed)" ;; esac
  case "$call" in *"/media"*) die "the media is mounted: $call" ;; esac
  [ "$(count_of 'podman')" = 1 ] || die "podman ran more than once"
}

test_source_adds_a_read_only_mount_and_the_flag() {
  run_wrapper "$BUNDLE" --source "$T/src"
  [ "$RC" -eq 0 ] || die "exit $RC"
  local call
  call=$(podman_call)
  case "$call" in *"[-v] [$T/src:/source:ro,z]"*) ;; *) die "no read-only source mount: $call" ;; esac
  case "$call" in *"[$BUNDLE] [--source] [/source]") ;; *) die "the command does not end with the bundle and --source /source: $call" ;; esac
  # The same with the flag first.
  : > "$T/calls.log"
  run_wrapper --source "$T/src" "$BUNDLE"
  [ "$RC" -eq 0 ] || die "exit $RC with --source first"
  case "$(podman_call)" in *"[$BUNDLE] [--source] [/source]") ;; *) die "--source first gave a different command" ;; esac
}

test_last_line_goes_to_the_journal_and_the_exit_code_is_passed_on() {
  printf 'LOADING %s\n%s\n' "$BUNDLE" "$RECORD" > "$T/load.out"
  run_wrapper "$BUNDLE"
  [ "$RC" -eq 0 ] || die "exit $RC"
  has "logger [-t] [sc-ocp-load] [--] [$RECORD]"
  [ "$(count_of 'logger')" = 1 ] || die "more than one line was logged"
  case "$(printf '%s\n' "$OUT" | tail -n 1)" in "$RECORD") ;; *) die "the record is not the last line of the output" ;; esac
  LOAD_RC=1
  export LOAD_RC
  : > "$T/calls.log"
  run_wrapper "$BUNDLE"
  [ "$RC" -eq 1 ] || die "exit $RC, wanted the container's 1"
  LOAD_RC=125
  : > "$T/calls.log"
  run_wrapper "$BUNDLE"
  [ "$RC" -eq 125 ] || die "exit $RC, wanted the container's 125"
}

test_a_container_with_no_output_is_still_logged() {
  : > "$T/load.out"
  LOAD_RC=125
  export LOAD_RC
  run_wrapper "$BUNDLE"
  [ "$RC" -eq 125 ] || die "exit $RC, wanted 125"
  has 'the container gave no result (exit 125)'
}

test_stale_files_from_a_killed_run_are_not_used() {
  printf '%s\n' "$RECORD" > "$STATE/.ocp-last-line"
  printf '3\n' > "$STATE/.ocp-rc.OLD123"
  : > "$T/load.out"
  run_wrapper "$BUNDLE"
  [ ! -e "$STATE/.ocp-rc.OLD123" ] || die "a stale rc file was left"
  lacks '"result": "loaded"'
  has 'the container gave no result'
}

test_the_password_never_appears_in_a_call() {
  SC_PASSWORD_FILE=/leak/path-sentinel
  SC_TEST_PASSWORD=hunter2-sentinel
  export SC_PASSWORD_FILE SC_TEST_PASSWORD
  run_wrapper "$BUNDLE" --source "$T/src"
  [ "$RC" -eq 0 ] || die "exit $RC"
  lacks 'hunter2-sentinel'
  lacks 'path-sentinel'
  lacks 'PASSWORD'
  lacks 'password-file'
  # The one mention is the secret's name, handed to --secret.
  [ "$(grep -oF 'tgta-import-password' "$T/calls.log" | wc -l)" -eq 1 ] || die "the secret's name appears more than once"
  case "$OUT" in *hunter2-sentinel*) die "the password reached the output" ;; esac
}

test_the_wrapper_takes_the_one_lock() {
  # ocp_load.py takes no lock, so the wrapper must take the shared one and hold it over the run.
  grep -q 'flock -n 9' "$TEMPLATE" || die "the template does not take the lock"
  grep -q '\.import\.lock' "$TEMPLATE" || die "the template does not use .import.lock"
}

test_the_playbook_installs_the_wrapper_after_the_import_one() {
  local pb="$HERE/../../playbooks/import_station.yml"
  local a b
  a=$(grep -n 'src: import-bundle.sh.j2' "$pb" | head -n 1 | cut -d: -f1)
  b=$(grep -n 'src: ocp-load.sh.j2' "$pb" | head -n 1 | cut -d: -f1)
  [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ] || die "the playbook does not install ocp-load after import-bundle"
  sed -n "$b,$((b + 8))p" "$pb" | grep -qF 'dest: "{{ ocp_load_wrapper_path }}"' || die "the ocp-load task has the wrong dest"
  sed -n "$b,$((b + 8))p" "$pb" | grep -qF 'mode: "0755"' || die "the ocp-load task is not mode 0755"
  sed -n "$b,$((b + 8))p" "$pb" | grep -qF 'validate: bash -n %s' || die "the ocp-load task does not validate"
}

test_the_wrapper_path_is_the_writable_bootc_one() {
  grep -qx 'ocp_load_wrapper_path: /var/usrlocal/sbin/ocp-load' "$HERE/../../inventory/group_vars/target_stores.yml" \
    || die "ocp_load_wrapper_path is not /var/usrlocal/sbin/ocp-load"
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
echo "Ran $((pass + failed)) ocp wrapper tests: $pass passed, $failed failed"
[ "$failed" -eq 0 ]

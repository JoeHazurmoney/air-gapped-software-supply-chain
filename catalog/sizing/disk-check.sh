# Sourced by run.sh. Kept apart so a test can run it with stubbed df and stat.
# check_disk <image_bytes> <scratch_dir> <graphroot>: returns 1, with a message, if there is not
# enough room. Every unreadable number refuses; the check never passes by accident.

free_bytes() {
    local avail
    avail=$(df -B1 --output=avail "$1" | tail -n 1 | tr -d ' ')
    case "${avail}" in
        ''|*[!0-9]*) echo "run.sh: cannot read free space on $1" >&2; return 1 ;;
    esac
    echo "${avail}"
}

check_disk() {
    local bytes=$1 scratch=$2 graphroot=$3 need a_free g_free a_dev g_dev
    case "${bytes}" in
        ''|*[!0-9]*|0) echo "run.sh: could not read the baseline image size (got '${bytes}')" >&2; return 1 ;;
    esac
    # Three times the image's layers (the pull, its container, dnf's cache in the scratch root) plus 2 GiB.
    need=$(( bytes * 3 + 2 * 1024 * 1024 * 1024 ))
    a_free=$(free_bytes "${scratch}") || return 1
    g_free=$(free_bytes "${graphroot}") || return 1
    a_dev=$(stat -c %d "${scratch}") || { echo "run.sh: cannot stat ${scratch}" >&2; return 1; }
    g_dev=$(stat -c %d "${graphroot}") || { echo "run.sh: cannot stat ${graphroot}" >&2; return 1; }
    if [ "${a_dev}" = "${g_dev}" ]; then
        # One filesystem serves both, so the two needs add up.
        [ "${a_free}" -ge $(( need * 2 )) ] || {
            echo "run.sh: not enough disk: ${scratch} and ${graphroot} share a filesystem with ${a_free} bytes free, need $(( need * 2 ))" >&2
            return 1
        }
        return 0
    fi
    [ "${a_free}" -ge "${need}" ] || { echo "run.sh: not enough disk on ${scratch}: ${a_free} bytes free, need ${need}" >&2; return 1; }
    [ "${g_free}" -ge "${need}" ] || { echo "run.sh: not enough disk on ${graphroot}: ${g_free} bytes free, need ${need}" >&2; return 1; }
}

"""The follow-up pipeline the promote job writes (story P1-F5-S1, #142).

`render` makes the YAML of a child pipeline. The parent job (`promote-auto`) uploads it as an
artifact and a trigger job runs it. The child holds:
  - approve and refuse jobs, one pair, only when items wait for a person. Both are manual, and
    both read `waiting.json` from the parent pipeline's artifacts, so they act on the list that
    pipeline made. A record that changed since then is `STALE`, and nothing moves.
  - a trigger job that tells the manifests project to propose a change, when something was promoted.
  - a single no-op job when there is nothing to do, because GitLab refuses a pipeline with no jobs.
The YAML is built by hand from values this module checks, so no text from a record or a drop can
reach it. The vetting job must never import this module. Python 3.12, standard library only.
"""
import re

_DIGITS = re.compile(r"[0-9]{1,18}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
MANIFESTS_PROJECT = "supply-chain/manifests"
TAGS = "[promote-job]"


def _need_id(value):
    if not isinstance(value, str) or not _DIGITS.fullmatch(value):
        raise ValueError("the parent pipeline id must be digits")
    return value


def _propose(name, needs, commit, pid):
    """A trigger job for the manifests project. `needs` is a job name or None.

    `commit` is the index commit as a literal when known. Otherwise the job takes PROMOTED_COMMIT from
    the dotenv report of the job it needs. `pid` is the parent pipeline id. PROMOTED_FROM is written out
    here, not as "$PROMOTED_FROM": a job variable that names itself is not expanded, so the manifests
    project got the text "$PROMOTED_FROM" (found live, P1-F5-S1).
    """
    lines = ["%s:" % name, "  stage: propose"]
    if needs:
        lines += ["  needs: [%s]" % needs]
    # The manifests project may have no pipeline a trigger can start yet (P1-F1-S8). A failed trigger
    # must not turn a finished promotion red.
    lines += ["  allow_failure: true"]
    lines += ["  trigger:", "    project: %s" % MANIFESTS_PROJECT, "    branch: main", "  variables:",
              '    PROMOTED_FROM: "$CI_PROJECT_URL/-/pipelines/%s"' % pid]
    # The literal "$PROMOTED_COMMIT" is on purpose (Ruling S): a rule cannot read a dotenv value, so an approve that
    # promotes nothing still starts this job. P1-F1-S8's bridge must refuse any value that is not 40 hex.
    lines.append('    PROMOTED_COMMIT: "%s"' % (commit if commit else "$PROMOTED_COMMIT"))
    return lines


def _manual(name, mode, environment):
    # timeout: the approve job moves an OpenShift set, which can take longer than the project's default hour.
    return ["%s:" % name, "  stage: decide", "  tags: %s" % TAGS, "  image: $VET_TOOLS_IMAGE",
            "  resource_group: vetting", "  timeout: 2h", "  when: manual", "  allow_failure: true",
            "  environment:", "    name: %s" % environment,
            "  needs:", "    - pipeline: $PARENT_PIPELINE_ID", "      job: promote-auto", "      artifacts: true",
            "  script:", "    - python3 bin/promote.py %s" % mode,
            "  artifacts:", "    when: always", "    paths: [promote-report.json, promote.env]",
            "    reports:", "      dotenv: promote.env"]


def render(promoted, waiting, parent_pipeline_id, promoted_commit=None):
    """The child pipeline's YAML text.

    `promoted`: this run moved something. `waiting`: the items that need a person (a list; its length
    decides whether the approve and refuse jobs exist). `parent_pipeline_id`: the id of the pipeline
    that made this file, as digits. `promoted_commit`: the index commit, or None.
    """
    pid = _need_id(str(parent_pipeline_id))
    if promoted_commit is not None and not (isinstance(promoted_commit, str) and _COMMIT.fullmatch(promoted_commit)):
        raise ValueError("the promoted commit must be 40 hex digits")
    waits = bool(waiting)
    out = ["# Child pipeline of pipeline %s, made by bin/promote.py. Do not edit." % pid,
           "# promoted: %s, waiting for a person: %d item(s)" % ("yes" if promoted else "no", len(waiting)),
           "stages: [decide, propose]",
           "variables:",
           '  PARENT_PIPELINE_ID: "%s"' % pid,
           '  PROMOTED_FROM: "$CI_PROJECT_URL/-/pipelines/%s"' % pid,
           ""]
    jobs = []
    if promoted:
        jobs.append(_propose("propose-manifests-auto", None, promoted_commit, pid))
    if waits:
        jobs.append(_manual("approve-promotion", "approve", "promote/approved"))
        jobs.append(_manual("refuse-promotion", "refuse", "promote/refused"))
        jobs.append(_propose("propose-manifests-approved", "approve-promotion", None, pid))
    if not jobs:
        jobs.append(["nothing-to-do:", "  stage: decide", "  tags: %s" % TAGS, "  image: $VET_TOOLS_IMAGE",
                     "  script:", '    - echo "nothing was promoted and nothing waits for a person"'])
    for job in jobs:
        out += job + [""]
    return "\n".join(out)

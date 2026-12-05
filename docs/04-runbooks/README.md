# Runbooks

A runbook is a page of steps for one job. Pick the job you need and follow its page. Every runbook says at the top whether it is lab only or carries to production.

Each runbook has the same shape. It says when to use it and what to do before you start. Then come the steps, a check that it worked, and what to do if something goes wrong.

## How to read the scope

- **Lab only.** The job exists because of how the lab is built. A production site would do something else.
- **Mostly lab.** Part of the job carries over, and the page says which part.
- **Carries to production.** The job is the same in production. The steps still use the lab's hosts and addresses, because that is what was proven. Each such page has an "In the lab" line that says so. Hosts and addresses are listed in [lab hosts](../06-reference/lab-hosts.md).

A step the lab never ran sits in a block that starts "Not yet proven". No step is invented.

## Lab housekeeping

| Runbook | Scope | Who uses it |
|---|---|---|
| [Start up and shut down the lab](start-up-and-shut-down-the-lab.md) | Lab only | The lab admin |
| [Reach the GitLabs and Nexus from Windows](reach-gitlab-and-nexus-from-windows.md) | Lab only | Anyone who works in the lab from a Windows PC |
| [Back up the lab secrets](back-up-the-lab-secrets.md) | Lab only | The lab admin |
| [Find the provisioning VM and run Ansible on it](find-the-provisioning-vm-and-run-ansible.md) | Lab only | The lab admin |
| [Snapshot the lab and restore from it](snapshot-the-lab-and-restore-from-it.md) | Lab only | The lab admin |

## Catalog and intake

| Runbook | Scope | Who uses it |
|---|---|---|
| [Add a product to the catalog](add-a-product-to-the-catalog.md) | Carries to production | A catalog reviewer |
| [Move a product to a new version](move-a-product-to-a-new-version.md) | Carries to production | A catalog reviewer |
| [Work Renovate's merge requests](work-renovate-merge-requests.md) | Carries to production | A catalog reviewer |
| [Run and check a DMZ acquisition](run-and-check-a-dmz-acquisition.md) | Carries to production | An operator at the DMZ acquire step |
| [Review an import and handle a reject](review-an-import-and-handle-a-reject.md) | Carries to production | An operator at the intake step |

## Vetting and approval

| Runbook | Scope | Who uses it |
|---|---|---|
| [Read a vetting verdict](read-a-vetting-verdict.md) | Carries to production | A reviewer of vetting results |
| [Approve and promote content](approve-and-promote-content.md) | Carries to production | An approver |

## Bundles and targets

| Runbook | Scope | Who uses it |
|---|---|---|
| [Review the manifest bot's merge request and lock a target](review-the-manifest-bot-mr-and-lock-a-target.md) | Carries to production | A release reviewer |
| [Build a bundle and write it to media](build-a-bundle-and-write-it-to-media.md) | Carries to production | A release operator |
| [Import a bundle at a target](import-a-bundle-at-a-target.md) | Carries to production | The operator on the import station |
| [Follow one release end to end](follow-one-release-end-to-end.md) | Carries to production | Anyone new who wants the whole path in one story |
| [Load OpenShift content](load-openshift-content.md) | Carries to production | The OpenShift platform owner and the import operator |
| [Patch a dnf host](patch-a-dnf-host.md) | Carries to production | The owner of a package-mode host |
| [Pull an approved image](pull-an-approved-image.md) | Carries to production | A service owner on a podman host |
| [Upgrade an image-mode host](upgrade-an-image-mode-host.md) | Carries to production | The owner of an image-mode host |
| [Walk the Gate 1 chain by hand](gate-1-trace.md) | Carries to production | An auditor or an operator |

## Upkeep

| Runbook | Scope | Who uses it |
|---|---|---|
| [Plan work around the quiet windows](plan-work-around-the-quiet-windows.md) | Mostly lab | Anyone who schedules lab work |
| [Rotate tokens and certificates](rotate-tokens-and-certificates.md) | Carries to production | The lab admin |
| [Free disk space in the stores](free-disk-space-in-the-stores.md) | Carries to production | The lab admin |

## Look up a code

A code is a short name, such as `OCP_BUSY`, that a tool prints when it stops. The [codes page](../06-reference/codes.md) says what each code means and what to do. Use it with any runbook above.

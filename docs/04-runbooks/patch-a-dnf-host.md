# Patch a package-mode host in target A

**Scope:** Carries to production

**In the lab:** The steps use the lab's host tgta-pilot01 and the advisory `ALSA-2026:100744`. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for the owner of a plain AlmaLinux or RHEL host in target A. You patch it with `dnf`, as you always have. The packages come from target A's own store, not the internet.

In the lab, the host is tgta-pilot01 and the advisory is `ALSA-2026:100744`. It replaces three nginx packages. The design is on [page 09](../03-as-built/09-pilots-and-gate-1.md).

## When to use it

Use it when a patch notice names an advisory for your package-mode host. Use it also when you need a package that a bundle carries. The host patches itself from target A's store.

## Before you start

- A bundle must already be imported on tgta-import01. The import station does that (page [06](../03-as-built/06-target-a-store.md)).
- An admin must have set the host up. That is `pilot_dnf.yml`, run from the PXE VM. It trusts the lab CA, imports the vendor keys (three keys, one file per repo), and writes `/etc/yum.repos.d/target-a.repo`. You don't do that part.
- In the lab, keep out of the quiet windows on [page 05](../03-as-built/05-lab-and-operations.md#quiet-windows).

If `dnf repolist` shows any repo that is not named `target-a-...`, stop. Tell the admin.

## Command 1: patch by advisory

```bash
sudo dnf upgrade --advisory ALSA-2026:100744
```

Use the advisory ID that the patch notice gives you. This installs only the packages that the advisory names.

**What it prints.** A line `Upgrading:` with the three packages, nginx, nginx-core and nginx-filesystem. Each shows `from target-a-almalinux-10-appstream`. Then a `Transaction Summary` of `Upgrade 3 Packages`, and `Complete!`. In the lab it was about 706 KB and took 2 seconds.

**Check it worked.** Run `rpm -q nginx`. In the lab it says `nginx-1.26.3-16.el10_3.3.alma.1.x86_64`. The old build was `1.26.3-16.el10_3.1.alma.3`.

If dnf asks whether to import a key, answer no and stop. The admin already imported the keys. A prompt means one is missing or has changed.

## Command 2: install the runner

```bash
sudo dnf install gitlab-runner-19.6.1-1
sudo systemctl disable --now gitlab-runner
```

The second line stops the runner. Nothing registers it, so it would only log errors.

**What it prints.** A transaction that lists `gitlab-runner`, `gitlab-runner-helper-images` and their dependencies, each from a `target-a-...` repo. It ends with `Complete!`. The helper images are a large package, about 526 MiB, so it takes a few minutes.

**Check it worked.** `gitlab-runner --version` prints 19.6.1.

**Status.** This command is proven on bundle `target-a-2026.11-4` (2026-11-30). The runner needs `tar`, and the first bundle, `target-a-2026.11-3`, had none. On a bundle without `tar`, dnf stops with an error about a missing dependency and installs nothing. That is the right result. Don't work around it.

## Check it worked

Each command above has its own check. The admin can also run read-only checks from the PXE VM.

- Tag `repos` confirms that only the four `target-a-...` repos are enabled, so it catches a vendor repo file that an update switched back on.
- Tag `after` confirms the new build and runs `rpm -K` on each new package.
- Tag `runner` confirms the runner. It also confirms that every package came from a `target-a-...` repo.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf_checks.yml --limit tgta-pilot01 --tags repos
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf_checks.yml --limit tgta-pilot01 --tags after
lab/run-tools.sh ansible-playbook lab/playbooks/pilot_dnf_checks.yml --limit tgta-pilot01 --tags runner
```

## If something goes wrong

If dnf can't find a package, stop. Do not fix it on the host.

- Don't use `--nogpgcheck`, and don't set `gpgcheck=0`.
- Don't enable a vendor repo, and don't add another repo.
- Don't download an RPM from anywhere and install it by hand.

A missing package means the bundle is incomplete for this host. The fix is in the catalog. A reviewer adds the package, it is vetted, and a new bundle carries it. Then it is imported. The same path every other package takes.

Send the admin these three things:
- the exact command you ran;
- the full dnf error, which names the package;
- the output of `dnf repolist`.


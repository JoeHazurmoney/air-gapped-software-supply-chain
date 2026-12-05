# Rotate tokens and certificates

This runbook is for the lab admin. It lists every token, password and certificate the lab uses, and says where each one lives and when it ends. It then gives the rotation steps the lab has run. Where the lab has never run a step, the page says so.

**Scope:** Carries to production. Any site with bots, shared passwords and TLS certificates must replace them before they end or leak.

**In the lab:** The tokens are [GitLab](../06-reference/glossary.md#gitlab) tokens on dmz-git01 (10.77.0.121) and vet-git01 (10.77.0.130). The intake password is on vet-store01. Every secret file sits on the PXE VM, in the lab secrets folder. A lab CA signs the certificates, and it stands in for a customer's PKI. See [lab hosts](../06-reference/lab-hosts.md).

## When to use it

Use it in one of these cases:

- A token's end date is about a month away. The lab's bot tokens last 364 days, and nothing warns you when one ends.
- A token or password may have leaked.
- A job can no longer sign in to GitLab or Nexus, and the log shows a refusal.
- A playbook says a bot token has the wrong role, and tells you to rotate.
- A certificate is within 30 days of its end.

## Before you start

- Run every command in this page from the repo root on the PXE VM, in a fresh lab copy. The commands use `lab/run-tools.sh`, which runs [Ansible](../06-reference/glossary.md#ansible) in a tools container.
- Never add `-vvv` to these playbooks. At that level Ansible prints the GitLab API token in each request's headers. The wider fix is issue [#62](https://github.com/JoeHazurmoney/architecture-software-supply-chain/issues/62), in [PR #70](https://github.com/JoeHazurmoney/architecture-software-supply-chain/pull/70). It is still open.
- Keep out of the [quiet windows](../06-reference/glossary.md#quiet-window). A rotation changes the lab. See [plan work around the quiet windows](plan-work-around-the-quiet-windows.md).
- Back up the secrets folder first, or at least know when it was last backed up. See [back up the lab secrets](back-up-the-lab-secrets.md). A rotation writes a new file there.
- Never paste a token or password into a ticket, a chat or a log. The sources show names and file paths only, and so does this page.

## What the lab has

The lab secrets folder is `/bootc/lab/.lab-secrets` inside the tools container. The lab README writes it as `~/bootc/lab/.lab-secrets` under the lab admin's home. dmz-git01's files start with `dmz-git01-`. vet-git01's own GitLab files have no prefix. Its bot files take the host name instead, such as `vet-git01-bundles-bot-token`.

```mermaid
flowchart LR
  subgraph PXE["PXE VM: control node"]
    SF[("Lab secrets folder")]
    PB["Ansible playbook"]
  end
  subgraph GL["GitLab: dmz-git01 or vet-git01"]
    API["GitLab API"]
    VAR["CI variable<br/>protected, masked"]
  end
  JOB["Job on a protected branch"]
  PB -->|"1 ask: does GitLab accept the stored token"| API
  API -->|"2 refused, or rotation asked for"| PB
  PB -->|"3 revoke old, make new token"| API
  PB -->|"4 write new token file"| SF
  PB -->|"5 update variable"| VAR
  VAR --> JOB
```

### Tokens

Dates come from the GitLab snapshot of 2026-12-04, in `snapshots/2026-12-04/gitlab/`. That snapshot lists each token's name, role and end date, and never its value. A token made after that day is not in it.

| Token | What it is for | Where it lives | Ends | What breaks when it ends |
|---|---|---|---|---|
| `ansible` on vet-git01 | Admin API token for every playbook | `gitlab-api-token` file; made by `gitlab.yml` | 2027-11-21 (365 days) | Playbooks get 401 from that GitLab. |
| `ansible` on dmz-git01 | The same, for the DMZ GitLab | `dmz-git01-gitlab-api-token` file | 2027-11-22 | Playbooks get 401 from that GitLab. |
| `renovate-bot` on the DMZ catalog | Renovate and the finishing job | `RENOVATE_TOKEN` variable on the renovate project; `dmz-git01-renovate-bot-token` file | 364 days from creation. Not in the snapshot. | The daily job stops signing in. |
| `intake-bot` on `bundles` | The intake job writes the ledger | `vet-git01-bundles-bot-token` file; `BUNDLES_TOKEN` | 2027-11-23 | The intake job cannot record a drop. |
| `catalog-import-bot` on the vet catalog | The import job opens merge requests | `vet-git01-catalog-bot-token` file; `CATALOG_TOKEN` | 2027-11-25 | The catalog import job stops. |
| `vetting-bot` on `bundles` | The vetting job writes verdict records | `vet-git01-bundles-vetting-bot-token` file; `BUNDLES_TOKEN` at scope `*` | 2027-11-24 | Vetting cannot push its records. |
| `vetting-issue-bot` on the vetting project | Opens one issue per rejected item | `vet-git01-vetting-issue-bot-token` file; `VET_ISSUE_TOKEN` variable | 2027-11-28 | Rejected items open no issue. |
| `promotion-bot` on `promotions` | Pushes the promotion index | `vet-git01-promotions-bot-token` file; `PROMOTIONS_TOKEN` | 2027-11-28 | The promote job cannot write the index. |
| `promotion-bot` on `bundles` | Reads the `drops` and `vetting` branches | `vet-git01-bundles-promotion-bot-token` file; `BUNDLES_TOKEN` at scope `promote/*` | 2027-11-28 | The promote job cannot read the records. |
| `manifest-bot` (a user token) | The [manifest bot](../06-reference/glossary.md#manifest-bot) proposes lock merge requests | `vet-git01-manifest-bot-token` file; `MANIFEST_BOT_TOKEN` variable | 2027-11-28 | The bot cannot open its merge requests. |
| `release-bot` on `release` | The full build pushes its record to `builds` | `vet-git01-release-bot-token` file; `RELEASE_BOT_TOKEN` variable | 2027-11-28 | A build cannot record itself. |
| `media-bot` on `release` | The media write pushes its record to `transfers` | `vet-git01-release-media-bot-token` file; `MEDIA_BOT_TOKEN` at scope `media/*` | 2027-11-29 | The media write cannot record. |

All the project tokens above, and `manifest-bot`'s, are made for 364 days. GitLab's own maximum is the reason, per the playbook comments. Each is made again only when GitLab refuses the stored one.

Short-lived test tokens are left out. The checks playbooks make `gitlab-checks` and `promotion-checks` for 2 days. The snapshot lists `t9-play` as revoked, with an end date of 2026-11-30.

### Passwords and other secrets

| Secret | What it is for | Where it lives | Ends | What breaks when it changes |
|---|---|---|---|---|
| `dmz-intake` password | The DMZ's upload login to the intake gateway | `nexus-dmz-intake-password` file; variable `INTAKE_TOKEN` at scope `drop/*`; the Caddy hash on vet-store01 | Does not end. | The five drop jobs get 401 until the variable matches. |
| `RH_PULL_SECRET_B64` | The `acquire-ocp` job pulls from Red Hat's registry | `rh-registry-auth.json` file; variable scope `drop/ocp` | Not stated in any source. | The `acquire-ocp` job cannot pull. |
| GitLab root password | Admin sign-in | `gitlab-root-password` file, with the host prefix | Does not end. | Nobody can sign in as admin. |
| `vet-dev` password | The checks' test account | `gitlab-dev-password` file | Does not end. | The checks cannot sign in as `vet-dev`. |
| Nexus admin passwords | Admin sign-in to each Nexus | `nexus-admin-password` and `tgta-nexus-admin-password` files | Does not end. | Playbooks cannot configure that Nexus. |
| Nexus secrets key | Encrypts the secrets Nexus stores | `nexus-secrets-key` file; `/var/lib/nexus-secrets/secrets.json` on vet-store01 | Does not end. | Nexus cannot read the secrets it stored. |
| `vet-maint` password | The wrong-person test account, a Maintainer on the vetting project | `gitlab-maint-password` file, with the host prefix | None stated. | The wrong-person check cannot sign in. |
| Nexus service-account passwords | One login per job role on vet-store01: `intake-job`, `intake-logger`, `vetting`, `promotion` and `bundle` | `nexus-intake-job-password`, `nexus-intake-logger-password`, `nexus-vetting-password`, `nexus-promotion-password` and `nexus-bundle-password` files | None stated. | That job cannot sign in to Nexus. |
| The same passwords as CI variables | The job copies of four of them | `INTAKE_JOB_PASSWORD`, `VETTING_JOB_PASSWORD`, `PROMOTION_PASSWORD` and `NEXUS_PASSWORD`, all masked and protected | None stated. | The job gets 401 from Nexus. |
| `import` password | The import station's login to target A's Nexus | `tgta-nexus-import-password` file; the podman secret `tgta-import-password` on tgta-import01 | None stated. | The import cannot sign in. |
| Target A's Nexus secrets key | Encrypts the secrets that Nexus stores on tgta-import01 | `tgta-nexus-secrets-key` file | None stated. | That Nexus cannot read the secrets it stored. |
| Lab registry password | Basic-auth login to the lab registry, used by `as_built.yml` to read pins | `registry-password` file | None stated. | `as_built.yml` stops at its first registry read. |
| SSH key for management | The lab admin's login to the lab hosts | `id_ecdsa` file | None stated. | Ansible cannot reach the hosts. |
| Runner tokens (`glrt-`) | Each runner's own login to its GitLab | In each runner's config on its host | Not stated in any source. | The runner stops taking jobs. |

The two Nexus secrets keys are not tokens you rotate. They are keys you back up. See [back up the lab secrets](back-up-the-lab-secrets.md).

### Certificates

| Certificate | What it is for | Where it lives | Lifetime and renewal | What breaks when it ends |
|---|---|---|---|---|
| The lab CA (`lab-ca.crt`, `lab-ca.key`) | Signs every lab server certificate | The lab secrets folder on the PXE VM | Made by the bootc-airgap roles. Its lifetime is not in this repo. | Every host that trusts it refuses every server certificate. |
| GitLab, on vet-git01 and dmz-git01 | HTTPS for each GitLab | Made by `gitlab.yml`. The key is made on the host and never leaves it. | Valid 825 days, starting 2 days back. `gitlab.yml` makes a new one when it is within 30 days of its end. | Clients refuse the connection. |
| `caddy-nexus` and `caddy-intake` | HTTPS for each Nexus and the intake gateway | Made by `nexus.yml`, through `lab_tls_cert.yml`. EC P-384 key, signed by the lab CA. | The same: 825 days, and a new one within 30 days of the end. | Hosts and jobs refuse the store. |
| The registry on the PXE VM | The lab registry | bootc-airgap, not this repo | Not in this repo. | Hosts cannot pull. |

Copies of the lab CA also sit on hosts that must trust it. Replacing the CA means replacing every copy:

- `/etc/containers/certs.d/10.77.0.140:5000/ca.crt` and `/etc/pki/ca-trust/source/anchors/lab-ca.crt` on the pilots.
- `/etc/sc-import/ca/lab-ca.crt` on the import station.
- `certs/lab-ca.crt` in each runner's config.
- The `INTAKE_CA` and `LAB_CA` variables.

The 2-day back-date is on purpose. Hyper-V guest clocks can lag. An install on acquire01 once failed because a new certificate was not yet valid on its clock.

## Step 1: find what ends soon

The 2026-12-04 snapshot holds the end dates in the table above. The earliest live end is the `ansible` token on vet-git01, on 2027-11-21.

Put a reminder in your calendar a month before the first one. Then add a reminder for each token you make from now on.

> **Not yet proven.** No source records a command that lists every token's end date in one place. The snapshot playbook does record them, because it reads `expires_at` for each token. It is a heavy read-only run, about 17 MB, so it is a poor reminder tool. The GitLab pages for project and group tokens should show the dates too. The sources do not show anyone using them for that. Also, nothing in the lab warns before an end date. The Renovate guide says so in plain words.

## Step 2: rotate the intake password

This rotation was run live. It changes the store, the gateway and the DMZ's variable together.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/intake_credential.yml -e intake_rotate=true
```

What it does, in order:

1. It writes a new random password to `nexus-dmz-intake-password`.
2. It updates the `dmz-intake` account in Nexus.
3. It writes a new hash for `caddy-intake` and restarts that container.
4. It updates `INTAKE_TOKEN` on dmz-git01's `supply-chain/acquire` project.

Run it outside the intake window, :17 to :30 UTC, and outside the nightly one. Without the flag, a second run changes nothing.

```mermaid
sequenceDiagram
  participant PB as Playbook on the PXE VM
  participant F as Secrets file
  participant N as Nexus and caddy-intake on vet-store01
  participant G as dmz-git01 variable INTAKE_TOKEN
  PB->>F: 1 write new password
  PB->>N: 2 change the account, write the hash, restart caddy-intake
  PB->>G: 3 update the masked variable
  Note over N,G: the old password now gets 401 at the gateway
```

## Step 3: make a bot token again

Use this when a bot token has ended, or GitLab refuses it. The playbook asks GitLab whether the stored token works. If GitLab says no, it revokes the old tokens of that name and makes a new one. It then stores the new token in its file. Renovate's playbook also updates the variable.

For Renovate's token, run the playbook from the repo root. The lab ran this form to make the token.

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/renovate_bot.yml
```

The playbook also stops, and says to rotate, if the stored token is not a Developer on the catalog.

Each other bot has its own playbook. It makes the token the same way, as part of a larger setup that changes nothing on a second run:

| Token | Playbook |
|---|---|
| `intake-bot`, `catalog-import-bot` | `intake_job.yml` |
| `vetting-bot`, `vetting-issue-bot` | `vetting_job.yml` |
| both `promotion-bot` tokens | `promotion_job.yml` |
| `manifest-bot`, `release-bot` | `release_job.yml` |
| `media-bot` | `media_job.yml` |

> **Not yet proven.** The flag that forces a new Renovate token is documented, and no note records a run of it:
>
> `lab/run-tools.sh ansible-playbook lab/playbooks/renovate_bot.yml -e renovate_rotate=true`
>
> The playbook's header says what it does. It forgets the stored token, makes a new one and revokes the old one. Then it updates the variable. Use it at once if the token may have leaked.

> **Not yet proven.** No lab token has ever ended, because the lab is young. The earliest end is 2027-11-21. The playbooks are written to make a new token when GitLab refuses the old one. No record shows that path ending in a working job. Only `renovate_bot.yml` has a rotate flag. For the other bots, the sources do not say how to force a new token before the old one ends. The lab README adds one fact. A token made before a role change keeps its old role until you delete it. They also do not say whether each job's variable updates by itself. After you make a token, run the matching checks playbook and read it. For example, `promotion_checks.yml --tags setup` only reads.

## Step 4: certificates

Nothing runs on a timer. A certificate is renewed only when someone runs the playbook that made it. The playbooks check the end date on each run, and issue a new certificate within 30 days of it.

> **Not yet proven.** The lab certificates are valid for 825 days. No renewal has ever run. The code reads the current certificate. If it is not valid for 30 more days, the code signs a new one. It then restarts the service that uses it through a handler. The steps would be to run `gitlab.yml --limit <host>` for a GitLab, and `nexus.yml` for a Nexus. Nobody has run them near an end date, so the order and the restarts are untested. Replacing the lab CA itself is also unproven. Its lifetime is set in the bootc-airgap roles, outside this repo. Every copy listed in "Certificates" would need replacing, and so would every server certificate.

## Step 5: the other secrets

> **Not yet proven.** The sources give one rotation here. To replace the Red Hat service account's credential, replace `rh-registry-auth.json` and run `acquire_pull_secret.yml` again. The lab README documents it, and no note records a run. For the rest, the sources give no rotation steps at all:
>
> - The GitLab root password, the `vet-dev` password and both Nexus admin passwords are made once, on first use, as random files.
> - The `ansible` API token is re-seeded by `gitlab.yml` only when GitLab answers 401.
> - The runner `glrt-` tokens are made at registration.
> - The five Nexus service-account passwords, the `import` password, the `vet-maint` password, the registry password and the SSH key have no rotation step in any source. The same is true of target A's Nexus secrets key.
> - Changing a service-account password also means updating the matching CI variable. No source records how.
>
> Their lifetimes are not stated, except the `ansible` token's, which the snapshot shows as 365 days. Before you change any of them, remember the backups. The saved copy of `gitlab-secrets.json` and the Nexus secrets key must match the live ones.

## Check it worked

For the intake password:

- Run `lab/run-tools.sh ansible-playbook lab/playbooks/intake_reach_checks.yml`. It reads the four variables back, never printing the token. It then uploads a 1 KB file to the intake from a job container, and expects 201. Keep it out of the quiet windows, because it writes.
- The old password should get 401 at the gateway, and the new one should work. The lab proved this by hand, not in a playbook.

For a bot token:

- Run the matching checks playbook. For catalog-import-bot it is `catalog_import_checks.yml`. Its first check prints the token's role, scopes and end date.
- Open the job that uses the token, on a protected branch, and run it. It should sign in.

For a certificate: the service should answer over HTTPS with a certificate that chains to the lab CA. `gitlab_checks.yml` and `nexus_checks.yml` check this for GitLab and Nexus.

## If something goes wrong

- **A job stops signing in after a rotation.** The new token may not have reached the variable. Run the owning playbook again. A second run changes nothing when all is well.
- **The playbook says the token is not a Developer.** Run it with the rotate flag. See the Not yet proven block in step 3.
- **A playbook fails and prints only "censored".** The tasks hide errors on purpose, so that no token shows. Read GitLab's own log on the host.
- **The intake gateway returns 401 for the DMZ's jobs.** The variable and the Nexus password differ. Rotate again with step 2. It writes the file first, then updates both sides.
- **You think a token has leaked.** Rotate it at once, then read the project's job logs for the old value. The lab filters traces now, after one job trace showed a short piece of an expired job token.
- **You lose the secrets folder.** The files cannot be rebuilt from this page. See [back up the lab secrets](back-up-the-lab-secrets.md).

Vendor signing keys are a different job. A vendor can rotate its key, and the acquire job then fails on the signature. That is covered in the catalog change guide (`catalog/CHANGING.md`).

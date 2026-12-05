# Load OpenShift content into target A

**Scope:** Carries to production

**In the lab:** The steps use the lab's host tgta-import01, the registry `10.77.0.140:5000` and the store `https://10.77.0.140`. See [lab hosts](../06-reference/lab-hosts.md).

This runbook is for the OpenShift platform owner and for the operator on tgta-import01. You run `ocp-load` to put a bundle's operator images into target A's own registry. You also get the cluster files that point a cluster at that registry. Nothing comes from the internet.

In the lab, the registry is `10.77.0.140:5000` and the store is `https://10.77.0.140`. The design is on [page 09](../03-as-built/09-pilots-and-gate-1.md).

## When to use it

Run it after `import-bundle` says `imported`. The bundle must be imported first, because `ocp-load` reads the bundle's OpenShift archive from the store. It does not read the media.

The two commands are separate on purpose. A failed OpenShift load never rolls back the packages and images that the pilots use.

An import and a load can't run together. Both take the same lock. The second one says `OCP_BUSY` and changes nothing. In the lab, keep out of the quiet windows on [page 05](../03-as-built/05-lab-and-operations.md#quiet-windows).

## Before you start

- You need a root shell on tgta-import01, through `sudo`.
- Know the bundle name, such as `target-a-2026.11-4`. The `import-bundle` result line names it.
- Check the free space. The load needs about 10 GB of scratch space in `/var/tmp/sc-import-scratch`, and it deletes that space when it ends. It refuses with `OCP_NO_SPACE` when free space is under 2.2 times the archive.
- Check the memory. In the lab the host has about 4.6 GB. The load stays inside a 1,900 MB container cap. Stop and ask the admin if available memory is under 800 MB.

## The command

```bash
sudo systemd-run --wait --pty /var/usrlocal/sbin/ocp-load target-a-2026.11-4
```

Use the full path. The bootc image's `/usr` is read-only, so the command lives in `/var/usrlocal/sbin`. Sudo's `secure_path` leaves that folder out, so the short name does not work.

`systemd-run` keeps a dropped ssh session from killing the load halfway. The load pushes images, so an interrupt is a real risk.

**What the lab ran.** The live run used `systemd-run --unit=... --collect`, with its output sent to a file, because Ansible has no terminal. The command above, with `--wait --pty`, was not run as typed in the lab.

**What it does.** It checks the archive's hashes, and it runs oc-mirror once as a dry run. It then pushes the images to the registry, and it checks the cluster files and every image. It publishes the files last. The lab load took 39 seconds.

## Read the last line

The last line is one JSON record. The same line goes to the journal:

```bash
journalctl -t sc-ocp-load -n 3 -o cat
```

**A good result.** `"result": "loaded"` means the load finished and every check passed. `"result": "already-loaded"` means this bundle was loaded before, and nothing changed. Both exit 0.

In the lab, the first load ended with `loaded`, `"code": null` and `"images": 4`. It named `catalog_pinned` and `catalog_rebuilt`, which are two different digests. It listed three cluster files: an IDMS, a CatalogSource and a ClusterCatalog.

For a bad result, see "If something goes wrong" below.

## Where the cluster files are

The load publishes them to `raw-hosted`, with no login needed to read them:

```text
https://10.77.0.140/repository/raw-hosted/ocp-cluster/<bundle>/ocp-operators/
```

The folder holds:
- `idms-oc-mirror.yaml`: the ImageDigestMirrorSet, which sends each vendor repository to the target's registry.
- `cs-redhat-operator-index-sha256-<hex>.yaml`: the CatalogSource.
- `cc-redhat-operator-index-sha256-<hex>.yaml`: the ClusterCatalog.
- `load-record.json`: the record, plus every image reference by digest.

In the lab, bundle `target-a-2026.11-4` published these four files. All four answered HTTP 200 with no login. The IDMS held two mirror sets. One sent `registry.redhat.io/compliance` to `10.77.0.140:5000/ocp/compliance`. The other sent `registry.access.redhat.com/ubi10` to `10.77.0.140:5000/ocp/ubi10`.

Every mirror field starts with `10.77.0.140:5000/ocp/`. The load checks that before it publishes anything.

**The newest bundle with a `load-record.json` is the current one.** There is no `current` alias for cluster files. The first bundle's files stay where they are.

## How a cluster owner applies them

The lab has no cluster, so nothing here was applied. This is the way it is meant to work.

1. Fetch the files from the folder above. Check that each mirror starts with the target's registry.
2. Apply the IDMS first, with `oc apply -f idms-oc-mirror.yaml`. It is the same for every bundle, so a later bundle doesn't change it. By the design's reasoning, a changed IDMS can restart the nodes of a real cluster in turn. The lab has no cluster, so this was not tested.
3. Apply the CatalogSource, or the ClusterCatalog on a cluster that uses it. It names the rebuilt catalog by a tag that holds the catalog's digest, so it can't move.
4. Install the operator from the catalog, as usual. The cluster pulls every image by digest from `10.77.0.140:5000`.

The cluster also needs to trust the registry's CA. That is part of the cluster's own setup.

## Check it worked

From a pilot such as tgta-pilot02, read one image by its digest with no login:

```bash
skopeo inspect --raw --no-creds docker://10.77.0.140:5000/ocp/ubi10/ubi-minimal@sha256:<digest>
```

The `<digest>` comes from `load-record.json`. The bytes should hash to that digest. In the lab, all four images answered this way, and each hashed to its digest.

The admin can run the read-only checks from the PXE VM:

```bash
lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --tags loaded
lab/run-tools.sh ansible-playbook lab/playbooks/ocp_load_checks.yml --tags pilot --limit tgta-pilot02
```

## If something goes wrong

**A bad result.** `"result": "refused"` means nothing was pushed. `"result": "failed"` means oc-mirror had started, and the load put the tags back. Both exit 1. A usage error or a missing `sudo` exits 2.

Each one carries a `"code"`.

| Code | What it means | What to do |
|---|---|---|
| `OCP_BUSY` | An import or another load holds the lock. | Wait until it ends, then run it again. |
| `STORE_DOWN` | The store failed, or an unexpected fault came before the push. This is the import's own code, reused. The message names the fault type only. | Check `nexus` and `caddy-nexus` on tgta-import01, then run it again. If you stopped the run, this is expected. |
| `OCP_NOT_IMPORTED` | The bundle has no import marker. | Run `import-bundle` first. A bundle that failed or rolled back can't be loaded. |
| `OCP_NO_SPACE` | The scratch folder has less than 2.2 times the archive. | Free some disk. The message gives both figures. |
| `OCP_VERSION_MISMATCH` | The oc-mirror in the image is not the release the bundle was built with. | Tell the admin. The image needs a rebuild that matches the bundle. |
| `OCP_HASH_MISMATCH` | A file differs from `BUNDLE-MANIFEST`, or is not in the store. | Don't load it. The archive changed after the import. Ask for a new bundle. |
| `OCP_PLAN_MISMATCH` | The dry run or the image set differs from `images.txt`. | Read the message. The bundle is wrong, so ask for a rebuild. |
| `OCP_MIRROR_FAILED` | oc-mirror failed, ran past 1,800 seconds, or was interrupted. A log that names a foreign host gets `OCP_FOREIGN_HOST` instead, even when oc-mirror also failed. | Read the message. The load put the tags back. Fix the cause and run it again. If you stopped the run, this is expected. |
| `OCP_FOREIGN_HOST` | oc-mirror's log named a host that is not allowed. This wins over `OCP_MIRROR_FAILED`, because with no route out a foreign host also makes oc-mirror fail. | Stop. This is a finding, not a retry. Tell the admin, and never add a route out. |
| `OCP_FOREIGN_MIRROR` | A cluster file names a registry other than the target's. | Don't use the files. Ask for a rebuild. Nothing was published. |
| `OCP_CATALOG_MISMATCH` | The rebuilt catalog is missing, or the CatalogSource leads somewhere else. | Don't use the files. Tell the admin. Nothing was published. |
| `OCP_IMAGE_MISSING` | An image doesn't answer by its digest. | The load failed after the push. Run it again once the store is healthy. |
| `OCP_PUBLISH_FAILED` | A cluster file or the record could not be stored, or an existing file differs. | Read the message. Check `raw-hosted`. A file that is already there with other content needs the admin. |
| `OCP_ROLLBACK_INCOMPLETE` | The load failed, and some tags could not be put back. The record's `cause` holds the first code. | Read the tag list in `/var/lib/sc-import/ocp-runs/`. Tell the admin before you run it again. |

## Run it again

- **After `already-loaded`:** nothing to do. The bundle is loaded.
- **After a refusal:** nothing was pushed. Fix the cause in the table, then run the same command.
- **After a failure:** the load put the tags back, and it deleted its work folder. Run the same command. oc-mirror skips every blob that is already in the registry.
- **After a crash, a kill or a dropped session:** the next run clears the old work folder first. A kill does not put the tags back, so read the next item. If `already-loaded` appears, check that the files exist.
- **To stop a run:** press Ctrl-C once and wait. The load then puts the tags back and cleans up. A kill (`kill -9`, or the out-of-memory killer) skips both, so `ocp/` tags may stay changed. The journal in `/var/lib/sc-import/ocp-runs/` lists every tag as it was before the push. Tell the admin.
- **A load never deletes an image by digest.** A digest is shared with earlier bundles, so a delete could break one that works.

## A note on `--source`

`ocp-load <bundle> --source <dir>` reads the archive's files from a folder. It is for tests only. Never use it on real content.

It skips the `already-loaded` check, so it always runs the whole load. Each file is still hashed against `BUNDLE-MANIFEST`. A file in the folder replaces the same-named file in the store.

## What this does not do

- It applies nothing to a cluster. The lab has none.
- It checks no image signature on target A. The `.sig` tags are in the registry, and a check of them is Phase 2.
- It never loads the OpenShift release payload. The image set config leaves it out.

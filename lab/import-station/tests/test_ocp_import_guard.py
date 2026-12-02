"""The import must not trip over `ocp/...` repos (P1-F8-S5, #176).

`ocp-load` puts operator images into target A's docker-hosted under `ocp/<vendor path>`. The next
`import-bundle` snapshots every repo there, so `Store.tags` has to cope with whatever oc-mirror left.
And the bare catalog id `ocp` is reserved, so a repo of that name never sits beside `ocp/...`.

Spec section 7.
"""
import os
import unittest

import fakes
import import_bundle as ib
import runhelp
import store as store_mod
from runhelp import RunCase
from test_load import StoreCase

OCP_REPO = "ocp/redhat/redhat-operator-index"


def component(name, version, digest=None):
    """A docker component as Nexus search returns it. With no digest it has a blob asset only."""
    assets = [{"path": "v2/%s/blobs/sha256:00" % name, "checksum": {"sha256": "00" * 32}}]
    if digest:
        assets.append({"path": "v2/%s/manifests/%s" % (name, version), "checksum": {"sha256": digest}})
    return {"id": "c-%s-%s" % (name, version), "name": name, "version": version, "assets": assets}


class OcpTagsTests(StoreCase):
    def test_tags_skips_a_manifestless_component_in_an_ocp_repo(self):
        self.nexus.components = [component(OCP_REPO, "v4.22", "aa" * 32), component(OCP_REPO, "odd")]
        self.assertEqual(self.store().tags(OCP_REPO),
                         {"v4.22": ("c-%s-v4.22" % OCP_REPO, "sha256:" + "aa" * 32)})

    def test_tags_still_raises_for_other_repos(self):
        name = "almalinux-bootc-10.3"
        self.nexus.components = [component(name, "10.3-2026.01", "aa" * 32), component(name, "odd")]
        with self.assertRaisesRegex(store_mod.StoreError, "no manifest asset"):
            self.store().tags(name)

    def test_tags_reads_digest_and_sig_versions_in_an_ocp_repo(self):
        digest_version = "sha256:" + "bb" * 32
        sig_version = "sha256-" + "bb" * 32 + ".sig"
        self.nexus.components = [component(OCP_REPO, digest_version, "bb" * 32),
                                 component(OCP_REPO, sig_version, "cc" * 32)]
        self.assertEqual(self.store().tags(OCP_REPO),
                         {digest_version: ("c-%s-%s" % (OCP_REPO, digest_version), "sha256:" + "bb" * 32),
                          sig_version: ("c-%s-%s" % (OCP_REPO, sig_version), "sha256:" + "cc" * 32)})

    def test_snapshot_through_the_real_store_skips_a_manifestless_ocp_component(self):
        # The import-level tests below use FakeStore, which never calls `Store.tags`. This one goes
        # through the real store, so it proves the guard at the import's own call.
        self.nexus.components = [component(OCP_REPO, "v4.22", "aa" * 32), component(OCP_REPO, "odd")]
        alias = os.path.join(self.dir, "alias.caddy")
        taken = ib.snapshot(self.store(), alias)
        self.assertEqual(list(taken["docker"][OCP_REPO]), ["v4.22"])


class OcpImportTests(RunCase):
    def seed_ocp(self):
        """Three `ocp/...` repos: one tag, one digest version and one `.sig` tag."""
        digest = "sha256:" + "11" * 32
        self.seed_image("ocp/redhat/redhat-operator-index", "v4.22", "sha256:" + "aa" * 32)
        self.seed_image("ocp/compliance/file-integrity-operator-bundle", digest, "sha256:" + "bb" * 32)
        self.seed_image("ocp/compliance/file-integrity-operator-bundle",
                        "sha256-" + "11" * 32 + ".sig", "sha256:" + "cc" * 32)
        self.seed_image("ocp/openshift4/ose-cli", "v4.22", "sha256:" + "dd" * 32)

    def ocp_only(self, snap):
        return {repo: tags for repo, tags in snap["docker"].items() if repo.startswith("ocp/")}

    def test_import_leaves_ocp_repos_alone(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        self.seed_ocp()
        before = self.ocp_only(ib.snapshot(self.store, self.alias))
        code, record, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertEqual(record["result"], "imported")
        after = self.ocp_only(ib.snapshot(self.store, self.alias))
        self.assertEqual(len(after), 3)
        self.assertEqual(after, before)

    def test_a_failed_import_rolls_back_with_ocp_repos_present(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        self.seed_ocp()
        before = ib.snapshot(self.store, self.alias)
        code, record, _ = self.run_main(reply={"ok": False, "problems": ["nothing provides missing-dep"]})
        self.assertEqual((code, record["result"], record["code"]), (1, "failed", "NOT_CLOSED"))
        self.assertEqual(ib.snapshot(self.store, self.alias), before)


class ReservedIdTests(unittest.TestCase):
    def test_catalog_id_ocp_is_reserved(self):
        with self.assertRaises(ib.BundleError) as ctx:
            ib._catalog("ocp", "test")
        self.assertEqual(ctx.exception.code, "BAD_MANIFEST")
        self.assertEqual(ib._catalog("ocp-operators", "test"), "ocp-operators")


if __name__ == "__main__":
    unittest.main()

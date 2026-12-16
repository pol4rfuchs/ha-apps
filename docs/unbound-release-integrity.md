# Unbound release integrity

Unbound is manually versioned, outside Release Please. Renovate updates the
Dockerfile first. Workflow 25 creates the separate app-version bump PR after
verifying the upstream tarball. Review the upstream changes and merge that PR
manually. Workflow 32 must not merge these PRs automatically.

Workflow 03 skips Unbound on a main push if its app version did not change.
Other apps retain their existing publish behavior. A deliberate Unbound
release (including a manual dispatch) must have matching source and app
versions and must not overwrite an existing version manifest. The registry
preflight fails closed on authentication, availability and unexpected errors.
Unbound publishes in this reusable workflow are serialized across triggers.

The AMD64 smoke test must confirm the binary version, local DNS resolution and
startup without fatal errors before promoting latest. It does not replace a
real HAOS or ARM64 runtime test. The immutable version manifest is pushed before
the smoke test, so if the gate fails, investigate and prepare a new HA revision;
do not overwrite the failed version or promote it without validation. Retrying
an interrupted build before the version manifest exists can replace staging
architecture tags.

The historical 1.26.2-ha10-pol4r1 tag was republished with the 1.26.3 binary
after Renovate PR #1115. This fix does not restore or delete historical GHCR
images; the corrected 1.26.3-ha1-pol4r1 metadata is handled by PR #1121.

Run the regression tests locally:

```sh
python3 -m unittest discover -s scripts/tests -p test_unbound_release_guard.py -v
```

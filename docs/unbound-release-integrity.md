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

## Version rule: raise haNN, reset pol4rN to 1

The app version has the form `<upstream>-haNN-pol4rN`. Home Assistant compares
versions with AwesomeVersion: at an unchanged upstream part it offers an update
only if `haNN` is higher. Raising only `pol4rN` leaves the update entity
(`update.unbound_update`) at `off`, so users never see the release (this is why
PR #1134 raised `ha2-pol4r2` to `ha3-pol4r1`). The rule is therefore: for the same
upstream version raise `haNN` and reset `pol4rN` to 1. A new upstream version
starts at `-ha1-pol4r1`, as workflow 25 sets it. A falling upstream part is rejected.

Workflow 00 enforces this on every pull request against `main`. It compares `unbound/config.yaml`
with the base branch, offline and without registry access. Run the same check locally:

```sh
git show origin/main:unbound/config.yaml > /tmp/unbound-base-config.yaml
python3 scripts/unbound_release_guard.py --check-bump /tmp/unbound-base-config.yaml
```

Run the regression tests locally:

```sh
python3 -m unittest discover -s scripts/tests -p test_unbound_release_guard.py -v
```

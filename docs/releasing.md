# Releasing

**Nothing is published yet, and no workflow can publish.** CI builds and tests wheels, then throws
them away.

The first release will be 0.0.1. Before it:

1. The published packages do something useful. An empty upload does not reserve a name safely.
2. Every wheel contains the Apache-2.0 licence text and the notice. They are only in the root of the
   repository today.
3. `sh scripts/check.sh` passes on the commit to be released.
4. The version is the same in `Cargo.toml` and in every `pyproject.toml` under `packages/`. A test
   checks this.
5. `CHANGELOG.md` describes the release.
6. Uploads use PyPI's trusted publishing, so that no long-lived token is stored.

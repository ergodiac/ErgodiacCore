# Releasing

**Nothing is published yet.** The first release will be 0.0.1. This page is for the maintainer. It
assumes that you have never published a package.

[PyPI](https://pypi.org/) is the public index that `pip install` reads. An upload is public at once
and cannot be taken back, and a version number can never be used again. A mistake is repaired with a
new version.

## How it works

The workflow [release.yml](../.github/workflows/release.yml) runs only when you start it, on `main`.
The `native` and `build` jobs build and test the files without permissions. Then the workflow waits
for your approval before it uploads each package:

| Stage | Packages | Why then |
|---|---|---|
| 1 | `ergodiac-core`, `ergodiac-sdk`, `ergodiac-native` | They need no other Ergodiac package |
| 2 | `ergodiac-engine`, `ergodiac-games-kaboom`, `ergodiac-viewers` | They need `ergodiac-core` |
| 3 | `ergodiac` | It needs the five Python packages in stages 1 and 2 |

A stage starts only when the one before it has finished, so everything on PyPI can be installed at
any moment. No password is stored: GitHub proves to PyPI which workflow is asking (*trusted
publishing*), and PyPI answers with a key that lasts 15 minutes.

`ergodiac-native` is optional and contains the Rust supervisor. It ships alongside the other
packages starting at 0.0.1, as two Linux wheels tagged `manylinux_2_28` for x86_64 and aarch64.
With only wheels on PyPI, `pip` reports no matching distribution on Windows and macOS. A source
archive would make it try to compile code that only runs on Linux.

## Once, before the first release

### 1. The PyPI account

1. Register at <https://pypi.org/account/register/> and confirm the email address. PyPI does not
   accept a new project from an account without a confirmed address.
2. In the account settings, choose "Generate recovery codes". Keep them where you can reach them
   without your phone and computer, such as on paper. PyPI asks for one of them, to check.
3. Add a second step for the login: a security key, or an app that makes codes. Add two if you can.
   PyPI requires at least one. If you lose them all and the recovery codes, nobody can publish a
   repair.

Do not make an API token. This set-up does not use one.

### 2. Seven environments on GitHub

Do this **before** step 3. If the workflow runs and an environment is missing, GitHub creates it
without any protection.

In the repository, open Settings, then Environments, then "New environment". Make one for each name:

- `pypi-ergodiac-core`
- `pypi-ergodiac-sdk`
- `pypi-ergodiac-native`
- `pypi-ergodiac-engine`
- `pypi-ergodiac-games-kaboom`
- `pypi-ergodiac-viewers`
- `pypi-ergodiac`

In each one:

1. Tick "Required reviewers", and add yourself. Leave "Prevent self-review" off, or you cannot
   approve a release that you started.
2. Untick "Allow administrators to bypass configured protection rules".
3. Press "Save protection rules".
4. Under "Deployment branches and tags", choose "Selected branches and tags", and add the branch
   `main`.

In Settings, Actions, General, check that these actions are allowed: `actions/upload-artifact`,
`actions/download-artifact` and `pypa/gh-action-pypi-publish`.

### 3. Pending publishers on PyPI

A *pending publisher* tells PyPI which workflow may create a project that does not exist yet. Open
<https://pypi.org/manage/account/publishing/> and fill in the GitHub form:

| Field | Value |
|---|---|
| PyPI project name | the package, such as `ergodiac-core` |
| Owner | `ergodiac` |
| Repository name | `ErgodiacCore` |
| Workflow name | `release.yml` |
| Environment name | `pypi-` and the package, such as `pypi-ergodiac-core` |

PyPI allows **three pending publishers at a time**, and one stops being pending when its package is
uploaded. So for the first release:

| When | Add publishers for |
|---|---|
| Before you start | `ergodiac-core`, `ergodiac-sdk`, `ergodiac-native` |
| After stage 1 | `ergodiac-engine`, `ergodiac-games-kaboom`, `ergodiac-viewers` |
| After stage 2 | `ergodiac` |

A pending publisher does not reserve the name. Until the upload, someone else can take it.

## Every release

### 1. Prepare a pull request

First bring the build tools up to date. Their versions are fixed in the root `pyproject.toml`, so that a
release never takes a version that appeared a moment ago. Set `exclude-newer` there to a day that has
passed. The date also holds for every other package: `uv lock` takes nothing newer. This command then
prints the versions for the list `build-constraint-dependencies` beside it:

```sh
printf 'hatchling\neditables\n' | uv pip compile - --no-header --no-annotate
```

The Rust package is built with Maturin and Zig. Their versions are fixed in `scripts/check_wheels.py`.

1. Set the version everywhere. For example, from 0.0.0 to 0.0.1:

   ```sh
   sed -i 's/0\.0\.0/0.0.1/' Cargo.toml packages/*/pyproject.toml
   uv lock
   cargo update --workspace
   git diff
   ```

   The version is also in the lines between our packages, such as `ergodiac-core==0.0.1`. Check in
   the diff that nothing else changed. A test fails if one place is forgotten.
2. In `CHANGELOG.md`, describe the release under its number and date.
3. **For the first release only**, correct the sentences that say that nothing is published: in
   `README.md`, `SECURITY.md`, `CHANGELOG.md` and at the top of this page. Check that each
   `packages/*/README.md` still describes its package, because it becomes the page on PyPI.
   - In [Your first bot](your-first-bot.md), switch both installation commands to PyPI. Try
     [A bot for Kaboom](kaboom-bot.md) with that installation. It downloads its own example.
   - In [Running a match](running-a-match.md), give the PyPI commands for `ergodiac-native` and
     for installing `ergodiac-sdk` into `packages`. Update the note about version 0.0.0.
   - In [Writing a game](writing-a-game.md), install the checker with
     `uv pip install "ergodiac-engine[check]"`.
4. Decide whether every package does something useful. PyPI may remove empty projects that only hold
   a name. If a package is empty, take it out of the workflow and out of any dependencies on it
   before release.
5. Run `sh scripts/check.sh`, merge the pull request, and wait until the `ci` check is green on
   `main`.

### 2. Start and approve

1. On GitHub, open Actions, then "release", then "Run workflow". Choose the branch `main` and type
   the version, such as `0.0.1`.
2. Wait for the job `build`. Among other things, it asks PyPI whether any of the seven packages already
   has this version, and stops if one has it or if PyPI cannot be asked. If the job fails, this run
   published nothing. Repair the cause and start again.
3. The run now waits for you. Press "Review deployments", tick the environments of stage 1, and press
   "Approve and deploy". Only you should be able to do this.
4. For the first release, add the next pending publishers now (see above). Then approve stage 2 in
   the same way, and at the end stage 3. GitHub waits for up to 30 days.

To stop, press "Reject". What was already uploaded stays, and does no harm: no package on PyPI is
missing one that it needs.

### 3. Check, and mark the commit

1. On a computer without the repository, in a new folder:

   ```sh
   python -m venv trial
   trial/bin/pip install ergodiac==0.0.1    # on Windows: trial\Scripts\pip
   trial/bin/ergodiac --version             # on Windows: trial\Scripts\ergodiac
   ```

2. Read the seven pages on PyPI, such as <https://pypi.org/project/ergodiac/>.
3. On GitHub, make a release with the new tag `v0.0.1` on the commit that the workflow built, and
   copy the text of the changelog into it.

## When something goes wrong

| What happened | What to do |
|---|---|
| The version already exists on PyPI | Release the next version. If only part of the upload went through in an earlier run, you can press "Re-run failed jobs" in that run to finish it with the same files. Starting a new run for that version will fail this check |
| PyPI could not be asked | Nothing was published by this run. Start again later |
| An upload failed with `invalid-publisher` or `invalid-pending-publisher` | A name differs between PyPI and the workflow. Correct the publisher on PyPI, then press "Re-run failed jobs". This uses the same files, for up to 30 days |
| "A pending trusted publisher matching this configuration has already been registered" | Two packages have the same environment name in the form. Each needs its own |
| A re-run failed with "File already exists" | Some files from that job had already arrived. Do not work around it: release the next version |
| A package is wrong | Release the next version with the repair, then *yank* the bad one |
| A release has a security problem | The same, and quickly. Then publish a security advisory on GitHub (Security tab) |
| Someone else could have published | Remove the publishers on PyPI (each project, "Manage", "Publishing"), change the password, then follow PyPI's page on [security alerts](https://docs.pypi.org/your-account/security-alerts/) |

**To yank** a release: open `https://pypi.org/manage/project/NAME/releases/`, then Options, then
Yank, and give the reason. `pip` then skips that version, unless someone asks for exactly that one.
Do it for all seven packages, and start with `ergodiac`. A yank can be taken back.

**Do not delete** a release. It breaks the installation of everyone who asks for that version, and
the number stays used.

## What a version number promises

- All packages have the same version and are released together, even if only one of them changed.
  Dependencies between packages require the same version.
- **0.0.x promises nothing.** Any release may change names, formats and behaviour. The changelog says
  what changed.
- **0.x.y, from 0.1.0:** a change that can break a bot, a game or an organiser's program raises `x`.
  Everything else raises `y`.
- **From 1.0.0** we follow [Semantic Versioning](https://semver.org/): only a new first number may
  break something.
- The bot protocol, the replay format and the random numbers have version numbers of their own, in
  `specs/`.
- Only the latest release gets security repairs until 1.0 ([SECURITY.md](../SECURITY.md)).

## Not verified

This page was written on 2026-12-26 from the documentation of PyPI, PyPA and GitHub, before the
first release. Correct it after the first one. These points were not tried:

- The workflow has never run on GitHub. The build commands were run by hand on x86_64 Linux. The
  archive checks used a copy of the x86_64 wheel under the aarch64 filename. The aarch64 build and
  the artifact transfer between jobs still need a run on GitHub.
- That a job without any permissions can check out this public repository. If it cannot, `native`
  fails and nothing is published. Then give `native` and `build` the permission `contents: read`.
- The names of buttons and fields on PyPI and GitHub may differ a little.
- The limit of three pending publishers, and the need for different environments, are not in PyPI's
  documentation. They were read in the
  [source of PyPI](https://github.com/pypi/warehouse/blob/main/warehouse/accounts/views.py).
- On 2026-12-26, PyPI had no page for any of the seven names. That does not prove that they can be
  used: PyPI also refuses names that are too similar to another one, and shows no page for a project
  without a release.
- The size and time were measured on Linux with Python 3.12 only: `pip` downloads and installs
  `ergodiac` with an empty cache in 16 to 21 seconds on a busy computer. It downloads about 5 MB and
  takes 12 MB on the disk, most of it Pydantic. Nobody has tried it with `pip` on Windows or macOS.

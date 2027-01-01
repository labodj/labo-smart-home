# Quality Gate

Run these commands from the corresponding repository root. Firmware builds and
hardware-dependent checks have separate entry points.

| Repository                                                                              | Local checks                                                                                                                                                                                                                                                                                |
| --------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| labo-smart-home                                                                         | `npm run check` for the launcher and demo, then `npm run smoke:firmware` for real starter builds                                                                                                                                                                                            |
| lsh-bridge                                                                              | `npm run check`, then `pio test -e native_json -e native_msgpack -e native_runtime -e native_runtime_msgpack` and `python3 tools/update_lsh_protocol.py --protocol-root vendor/lsh-protocol --check`. Firmware runs build the pinned standalone project and two or all six stable profiles. |
| lsh-core                                                                                | `npm run check` and `python3 tools/update_lsh_protocol.py --protocol-root vendor/lsh-protocol --check`. CI also builds and statically checks the public examples.                                                                                                                           |
| lsh-protocol                                                                            | `python3 tools/generate_lsh_protocol.py --check`, `python3 -m unittest discover -s tests` (requires msgpack and jsonschema), and `python3 tools/check_consumer_drift.py` with the three consumers checked out alongside it                                                                  |
| labo-smart-home-coordinator, homie-home-assistant-discovery, and both Node-RED packages | `npm run check` in each repository                                                                                                                                                                                                                                                          |
| homie-esp8266                                                                           | Use the Makefile targets for the feature under test, including `make python-check` for the OTA updater. The PlatformIO workflow defines the firmware matrix and host-test prerequisites.                                                                                                    |
| async-mqtt-client                                                                       | `sh tests/host/run.sh` for transport regressions. CI also checks the package and builds two board profiles on the short path, three on full runs.                                                                                                                                           |

## How much CI runs

- For recognized documentation, images and citation metadata, verify guides, examples,
  assets, metadata and applicable archives without compiling firmware.
- For ordinary component code, run its tests, contract checks and representative builds.
  The launcher separates fast checks from the firmware job.
- For release tags, full manual runs and changes with uncertain impact, keep all
  relevant targets. Build settings and mixed changes take the conservative path. Real
  Node-RED editor tests use the installable packages. Both the Core and the launcher run
  their regular suites on Linux. On Windows the Core regenerates an existing project and
  checks its IDs. The launcher tests a portable installation separately.

## Conventions for npm-based checks

Use `npm run check` in the affected package. The launcher and firmware projects use Node
LTS for documentation checks. TypeScript packages build with TypeScript 7 and use
TypeScript 6 for lint and tests.

On ordinary changes the four npm projects run quality on Node 26 and compatibility on 22
and 24, including installed-package checks on Node 18 and 20 in the quality job. Pure
documentation edits use `check:docs` and still build and inspect the shipped package and
its links. Tags and uncertain diffs always run the full checks.

Run `python scripts/maintain_packages.py` in `labo-smart-home` to compare the
Coordinator with one or more adjacent packages. The report lists present and missing
packages. Use `--require-all` when maintaining all four together. Either checkout name
works for the Discovery node (`node-red-contrib-homie-home-assistant-discovery` or
`node-red-contrib-homie-ha-discovery`). Two distinct copies or a mismatched package name
stop the comparison.

Change the Coordinator copy first. Review the report and use the full `--sync` option to
copy `package-tools.mjs`, `package-manifest.mjs` and the workflow up to
`End of shared package checks`. Check the resulting diffs. The tool verifies all
boundaries before writing. Editor tests, release archives and publishing stay local to
each package. Each repository also works independently.

## Images

Use `assets/lsh.svg` for the project logo. Each component has its own mark. The SVG
switches palettes with the theme. Keep the background transparent and the project name
in text. Check the mark at 96 px on light and dark backgrounds.

Keep logos and diagrams in self-contained SVG files with a `viewBox`. Strip editor
metadata and comments. Keep the older image URLs used by published packages and release
guides available.

Use WebP for photos and screenshots. Remove metadata, including camera, location and
document identifiers. Check the picture itself for personal details as well. Git keeps
earlier versions even after a file is replaced.

```bash
cwebp -q 83 -m 6 -sharp_yuv -metadata none photo.jpg -o photo.webp
cwebp -z 9 -metadata none screenshot.png -o screenshot.webp
gif2webp -m 6 -min_size -metadata none led.gif -o led.webp
```

Check the result with `webpinfo -diag` and update any links. The launcher checks its
assets during the documentation job. Keep uncompressed originals outside Git.

## Starter firmware check

From `labo-smart-home`, with PlatformIO Core installed, run:

```bash
npm run smoke:firmware
```

The test builds the archive and runs each installation's copy in a clean directory. It
checks the `new --core` starter without an extra equivalent build. It compiles a guided
project with two named controllers and the `new --bridge` Core and ESP32 pair. It checks
the IDE default after a rename, adds Bridges in stages, edits one button, compares the
ID lock and the untouched binary, and verifies the network files. Uploads are previews
only. To check unpublished firmware with sibling checkouts set
`LSH_LOCAL_REPOSITORIES_ROOT` to their parent directory first.

Install Mosquitto to include the isolated loopback broker tests in `npm run check`.
Linux CI runs the primary checks on Python 3.12 alongside the Python 3.11 tests on the
same runner. CI precompiles the sibling Core tools once per interpreter so repeated
read-only generator calls can reuse the bytecode. Each suite has a separate environment,
test cache, PlatformIO directory and log. Both must pass before the example checks and
firmware job. CI verifies that PlatformIO is present and installs Mosquitto. The broker
tests cover retained replies, a disconnected controller and a stale published state. The
same check parses the command reference, checks local Markdown links and runs the demo.
When editing onboarding commands, update this test and the generated project guide
together.

Tag and manual **CI & Release** runs test a moved project on Windows. A manual run also
checks portability on macOS. The manual workflow executes the full checks even when you
select a tag. Only a version tag push can start publication. The portable test uses a
real archive, runs without PlatformIO and compares the lock before and after expansion.
On Linux it runs in the regular suite.

### Check the Coordinator and Node-RED together

Keep Core, the launcher, Coordinator and LSH Logic in sibling directories. To test a
local Coordinator before publication, use disposable checkouts. From the launcher
directory, build the library and install that exact archive in LSH Logic.

```bash
cd ../labo-smart-home-coordinator
npm ci
npm run build
archive=$(npm pack --ignore-scripts --silent)
trial=$(mktemp -d)
git -C ../node-red-contrib-lsh-logic archive HEAD | tar -xf - -C "$trial"
npm --prefix "$trial" install --ignore-scripts --save "$PWD/$archive"
npm --prefix "$trial" ls --depth=0 labo-smart-home-coordinator
diff -qr dist "$trial/node_modules/labo-smart-home-coordinator/dist"
cd ../labo-smart-home
LSH_COORDINATOR_CLI="$PWD/../labo-smart-home-coordinator/dist/cli.js" \
LSH_LOGIC_ROOT="$trial" \
uv run --locked python scripts/check_examples.py
```

This checks generated files, editor callbacks, effective options and subscriptions
without a broker. For the published CLI and flow checks alone, run `npm ci` in the
launcher and omit both environment variables.

For a proposed cross-repository change, use **Actions → Candidate compatibility**.
Supply full commit SHAs for Core, Coordinator and LSH Logic. The job installs the actual
candidate tarball in a temporary copy of the wrapper and checks its installed version
and compiled files. A different candidate version never changes the release pin. It runs
the whole LSH Logic suite, including the three editor imports and the JSON and
MessagePack network-click scenarios. Ordinary CI uses the pinned Core and locked
Coordinator.

## Try a Node-RED node

For unpublished changes, keep the desired node and its npm library beside this checkout.
Use Node.js LTS, npm and Python. Pick either command or omit the last argument to build
both.

```bash
python scripts/pack_nodes.py logic
python scripts/pack_nodes.py discovery
```

Each `dist/*.tgz` contains its local library. A content-based preview version lets
Node-RED distinguish builds. Only temporary copies get this version. No checkout needs
an npm install and nothing is published.

Back up your Node-RED user directory, including flows, credentials and settings, and
note the installed versions before changing an active runtime. If local uploads are
enabled, use **Manage palette → Install → Upload** with the node archive. Restart
Node-RED to load the replacement. Check the version and existing flows before deploying
changes. The update affects every use of that node. Restore the original installation
from your backup for a full rollback.

## Build a launcher from source

From a checkout containing `src/`, create a launcher and an editable example. This
example assumes the `lsh-core` checkout is beside this repository.

```bash
python scripts/build_launcher.py lsh-stack.pyz
python lsh-stack.pyz new test-home --core
cd test-home
python lsh-stack.pyz dev local core --repositories-root ../..
```

For the full local build, create a new project with `--bridge` and use
`dev local --repositories-root ../..`. This also needs `lsh-bridge` and `homie-esp8266`
beside this repository. A local launcher can share a version number with the last
release. Use the [matching schema](./schemas/lsh_stack.schema.json).

## Release preflight

Write the release notes in `.github/releases/vX.Y.Z.md` before tagging. Explain what
changed and who needs to act. For a breaking change, include the upgrade steps and a
check the reader can run. Link to the relevant upgrade guide from follow-up patches.
GitHub adds the comparison link. Keep any later corrections in the repository and on the
release page, leaving the published tag in place.

Push the version commit to `main` and wait for its CI run. In a clean checkout run
`bash scripts/check_release.sh` and create the new tag at the printed commit only after
the check passes. Never move an existing tag. The tag job repeats the check and
publishes the tested zipapp. Only full, successful pushes to `main` produce a reusable
launcher. A tag can reuse it when the run, repository, commit and archive SHA-256 all
match. A missing, expired, unreadable or mismatched archive triggers another full build.
Documentation-only runs do not upload reusable artifacts. Review the resolved firmware
dependencies and phase timings in the job summary. The Bridge repository tests zero
capacity in the full matrix. On tags it reports matching build inputs from a recent
successful push for the same commit, then builds every profile regardless of the
comparison.

## Verify a download

Open the [release](https://github.com/labodj/labo-smart-home/releases) for your version.
For releases marked **Immutable**, use a recent [GitHub CLI](https://cli.github.com/)
and run the commands under **Verify the download** in the release notes. The commands
include the actual repository, tag, filename and commit. Run them in the download folder
before opening the file. Change `file` if you picked a different attachment.

1. `gh release verify` checks GitHub's signed record of the tag, commit and assets.
2. `gh release verify-asset` checks your copy against that record.
3. `gh attestation verify` checks the build signature, the exact workflow and source
   revision, the tag and the use of a GitHub-hosted runner.

If a check fails, stop and confirm the filename and version. Older releases predate
these checks. Use the named attachments for verification. GitHub generates the two
automatic source downloads separately. These checks identify the origin of the file.
Review the linked source and workflow to assess what the build does.

### Maintaining the release workflows

The [release action](./.github/actions/release/action.yml) runs in each project's own
tag workflow. Other repositories pin it to a reviewed commit of this repository. When
updating it, run `npm run check:release`, review the diff, wait for the main CI to pass
and update the full SHA in each caller. The release tooling is independent of local
builds, firmware and installed packages.

Before the first release or after a repository transfer, an administrator should run
`gh api repos/OWNER/REPO/immutable-releases --jq .enabled` and confirm `true`. Keep the
default branch protected against forced pushes and deletion. Protect existing `v*` tags
from updates and deletion. Require full commit SHAs for external Actions. Commit release
notes and the matching version, including `CITATION.cff`, on the default branch. Wait
for a successful push run on that exact commit before pushing the version tag. Homie
uses `develop` and `ci.yml` for this check, Async MQTT uses `master`, and the other
repositories use `main`.

Tag jobs run the full checks. A separate job downloads the tested files, checks the
inventory and verifies build attestations before staging a draft. The publishing job is
the only job with release write access. It publishes the draft once the expected files
and any registry checks pass, then verifies GitHub's immutable record.

- For npm, keep trusted publishing assigned to the repository's `ci.yaml` workflow. The
  job verifies the exact tarball and npm's provenance signature against the same
  workflow, tag and commit. After publishing, the job polls for the version and then for
  its provenance, allowing up to ten minutes per lookup. Only reads are retried. Publish
  the exact library version before its Node-RED node.
- Core, Bridge and Homie upload the tested library archive to PlatformIO. A clean
  installation must match every packaged file, allowing for registry compression and the
  installer's own `.piopm` metadata.
- If indexing or a service fails, use **Re-run failed jobs** to retain the original
  build. A retry can add missing files to the draft. It checks files already present and
  never overwrites them. Investigate different or incomplete files before retrying.
  Registry publication and GitHub publication are separate operations. A registry
  version may already be available while GitHub still has a draft.
- Correct a published binary by shipping a new version. Release notes can be corrected
  separately. Keep the existing tag and assets intact.

### Optional personal signatures

The build and release signatures work independently of a maintainer's personal key. To
add personal signatures,
[configure a signing key](https://docs.github.com/en/authentication/managing-commit-signature-verification)
and register its public key for signing with GitHub. Use `git commit -S` for the version
commit and `git tag -s vX.Y.Z -m "Release vX.Y.Z"` after its successful CI run. Check
the signatures locally with `git verify-commit HEAD` and `git verify-tag vX.Y.Z`.

To require GitHub verification of both objects for future releases, set the repository
Actions variable `LSH_REQUIRE_SIGNATURES` to `true` only after confirming the key works.
Leave it unset or `false` for the default behavior. This checks verified signatures
without restricting them to a particular key. No personal private key belongs in CI.

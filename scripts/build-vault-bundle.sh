#!/bin/bash
# Build the self-contained release-shaped vault tree consumed by Dex Desktop.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUTPUT_DIR="${1:-$REPO_ROOT/dist}"

_phase() {
  if [ "${DEX_VAULT_BUNDLE_PHASE_TIMING:-}" = "1" ]; then
    printf 'vault-bundle phase %s at %s\n' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >&2
  fi
}
_phase start
DISTIGNORE="$REPO_ROOT/.distignore"
PRODUCT_AGENTS_TEMPLATE="$REPO_ROOT/core/harnesses/templates/product-AGENTS.md"

if [ ! -f "$DISTIGNORE" ]; then
  echo "Error: .distignore not found at $DISTIGNORE" >&2
  exit 1
fi

if [ ! -f "$PRODUCT_AGENTS_TEMPLATE" ] || [ -L "$PRODUCT_AGENTS_TEMPLATE" ]; then
  echo "Error: product AGENTS template is missing or not a regular file: $PRODUCT_AGENTS_TEMPLATE" >&2
  exit 1
fi
PRODUCT_AGENTS_TEMPLATE_SIZE=$(wc -c < "$PRODUCT_AGENTS_TEMPLATE" | tr -d '[:space:]')
if [ "$PRODUCT_AGENTS_TEMPLATE_SIZE" -eq 0 ] || [ "$PRODUCT_AGENTS_TEMPLATE_SIZE" -gt 4096 ]; then
  echo "Error: product AGENTS template must be a non-empty file no larger than 4 KiB." >&2
  exit 1
fi

# Reject unsafe source inputs before staging or running npm.
_phase before-tau-source-check
python3 "$REPO_ROOT/scripts/check-tau-removal.py" --source-root "$REPO_ROOT"
_phase after-tau-source-check

VERSION="$(node -p "require('$REPO_ROOT/package.json').version")"
mkdir -p "$OUTPUT_DIR"
OUTPUT_DIR="$(cd "$OUTPUT_DIR" && pwd)"
TARBALL="$OUTPUT_DIR/dex-vault-bundle-v$VERSION.tar.gz"
CHECKSUM="$TARBALL.sha256"
BRIDGE_ASSET="$OUTPUT_DIR/dex-update-bridge-v$VERSION.py"
BRIDGE_CHECKSUM="$BRIDGE_ASSET.sha256"
STAGING_DIR="$(mktemp -d "${TMPDIR:-/tmp}/dex-vault-bundle.XXXXXX")"
ALL_FILES="$(mktemp "${TMPDIR:-/tmp}/dex-vault-all.XXXXXX")"
EXCLUDED_FILES="$(mktemp "${TMPDIR:-/tmp}/dex-vault-excluded.XXXXXX")"
INCLUDED_FILES="$(mktemp "${TMPDIR:-/tmp}/dex-vault-included.XXXXXX")"
JOURNEY_PROTOCOL_CHECK="$(mktemp "${TMPDIR:-/tmp}/dex-update-journey.XXXXXX")"
trap 'rm -rf "$STAGING_DIR" "$ALL_FILES" "$EXCLUDED_FILES" "$INCLUDED_FILES" "$JOURNEY_PROTOCOL_CHECK"' EXIT

cd "$REPO_ROOT"

# The release catalog records HEAD as its source commit. Refuse a bundle whose
# protocol, parser, generator, or referenced adapter/runner bytes come from the
# working tree instead of that exact commit.
SOURCE_COMMIT="$(git rev-parse --verify 'HEAD^{commit}')"
PROTOCOL_SOURCE_PATHS=(
  "core/update/journey-protocol-v1.json"
  "core/update/journey_protocol.py"
  "scripts/dex_update_bridge.py"
  "scripts/generate-update-journey-protocol.py"
  "scripts/release_fleet.py"
  "scripts/release_fleet_executor.py"
)
if ! git diff --quiet "$SOURCE_COMMIT" -- "${PROTOCOL_SOURCE_PATHS[@]}"; then
  echo "Error: protocol inputs differ from recorded source commit $SOURCE_COMMIT." >&2
  echo "Commit the protocol, parser, generator, bridge, runner, and executor bytes before building." >&2
  exit 1
fi

# The bundle must carry the protocol for these exact committed source artifacts.
_phase before-protocol-generate
python3 "$REPO_ROOT/scripts/generate-update-journey-protocol.py" \
  --output "$JOURNEY_PROTOCOL_CHECK"
if ! cmp -s "$JOURNEY_PROTOCOL_CHECK" "$REPO_ROOT/core/update/journey-protocol-v1.json"; then
  echo "Error: core/update/journey-protocol-v1.json is stale for this source tree." >&2
  echo "Run python3 scripts/generate-update-journey-protocol.py and commit the result." >&2
  exit 1
fi
_phase after-protocol-check

# Match build-release.sh's .distignore removals without copying ignored local
# files such as .env. Include untracked, non-ignored files so the script is
# testable before a lane is committed.
git ls-files --cached --others --exclude-standard | while IFS= read -r file; do
  [ -e "$file" ] && printf '%s\n' "$file"
done | LC_ALL=C sort -u > "$ALL_FILES"

sh "$REPO_ROOT/scripts/resolve-distignore-files.sh" \
  "$DISTIGNORE" "$ALL_FILES" "$EXCLUDED_FILES" "$INCLUDED_FILES"

_phase before-rsync-staging
rsync -a --files-from="$INCLUDED_FILES" ./ "$STAGING_DIR/"
_phase after-rsync-staging

# The contributor AGENTS.md is intentionally excluded by .distignore. Install
# the product bootstrap from the canonical template before building the
# installed-files manifest so the archive and release branch agree byte-for-byte.
cp -- "$PRODUCT_AGENTS_TEMPLATE" "$STAGING_DIR/AGENTS.md"
chmod 0644 "$STAGING_DIR/AGENTS.md"
if ! cmp -s "$PRODUCT_AGENTS_TEMPLATE" "$STAGING_DIR/AGENTS.md"; then
  echo "Error: staged product AGENTS bootstrap does not match its canonical template." >&2
  exit 1
fi

# Match the release branch exactly: historic updaters can write these bytes
# before the replacement updater module has been installed.
python3 "$REPO_ROOT/scripts/compose-vault-gitignore.py" "$STAGING_DIR/.gitignore"

# The release branch ships only the line-ending rules of .gitattributes, and
# its installed-files manifest lists that file, so the bundle carries the same.
python3 "$REPO_ROOT/scripts/compose-release-gitattributes.py" "$STAGING_DIR/.gitattributes"

# Keep package metadata identical to the release branch transformation.
node - "$STAGING_DIR/package.json" <<'NODE'
const fs = require('node:fs');
const packagePath = process.argv[2];
const pkg = JSON.parse(fs.readFileSync(packagePath, 'utf8'));
delete pkg.devDependencies;
for (const name of [
  'test:hooks',
  'test:scripts',
  'test:integrations',
  'check:connections-contract',
  'test:connections-consumer-smoke',
]) {
  if (pkg.scripts) delete pkg.scripts[name];
}
fs.writeFileSync(packagePath, `${JSON.stringify(pkg, null, 2)}\n`);
NODE

python3 "$REPO_ROOT/core/utils/update_verifier.py" \
  --write-legacy-profile "$STAGING_DIR/System/.release-evidence-profile.json" \
  --release-version "$VERSION"

# The release manifest describes caller-owned shipped content. Production
# node_modules is deliberately an artifact addition, not update-managed vault
# content, so it is excluded from the manifest just as on the release branch.
mkdir -p "$STAGING_DIR/System"
: > "$STAGING_DIR/System/.release-catalog.json"
# The whole-tree hash table is generated below alongside the catalog; seed it
# empty for the same reason as the catalog — the manifest is built from find,
# and the generator requires the manifest to list the table it will write.
mkdir -p "$STAGING_DIR/core/lifecycle/catalog"
: > "$STAGING_DIR/core/lifecycle/catalog/release-hashes.json"
(
  cd "$STAGING_DIR"
  # Ignore macOS metadata junk (AppleDouble ._* forks, .DS_Store) so the manifest
  # stays in agreement with the archive, which is likewise stripped of it below.
  find . \( -type f -o -type l \) ! -name '._*' ! -name '.DS_Store'
) | sed 's|^\./||' | grep -v '^System/\.installed-files\.manifest$' | LC_ALL=C sort \
  > "$STAGING_DIR/System/.installed-files.manifest"
printf '%s\n' 'System/.installed-files.manifest' >> "$STAGING_DIR/System/.installed-files.manifest"
LC_ALL=C sort -u -o "$STAGING_DIR/System/.installed-files.manifest" \
  "$STAGING_DIR/System/.installed-files.manifest"
python3 "$REPO_ROOT/core/utils/manifest.py" \
  --validate-file "$STAGING_DIR/System/.installed-files.manifest" \
  --require-lifecycle-contracts

python3 "$REPO_ROOT/scripts/generate-release-catalog.py" \
  --release-root "$STAGING_DIR" \
  --channel release \
  --source-commit "$SOURCE_COMMIT"
python3 "$REPO_ROOT/scripts/check-catalog-coverage.py" --release-root "$STAGING_DIR"

# The staged tree is the release input. Check it before npm can execute or
# access a registry.
_phase before-tau-tree-check
python3 "$REPO_ROOT/scripts/check-tau-removal.py" --tree "$STAGING_DIR"

_phase before-npm-ci
(
  cd "$STAGING_DIR"
  npm ci --omit=dev --ignore-scripts
)
_phase after-npm-ci
# npm creates command shims as symlinks. Dex does not execute dependency CLIs
# from the vault bundle, so remove them rather than weakening the no-symlink
# distribution contract.
rm -rf "$STAGING_DIR/node_modules/.bin"

rm -f "$TARBALL" "$CHECKSUM" "$BRIDGE_ASSET" "$BRIDGE_CHECKSUM"
(
  cd "$STAGING_DIR"
  # COPYFILE_DISABLE=1 stops macOS bsdtar from synthesizing AppleDouble ._*
  # entries from extended attributes (they are not real files on disk, so the
  # find-based manifest above never lists them). The --exclude flags are
  # belt-and-braces for any stray on-disk macOS metadata, matching the manifest.
  COPYFILE_DISABLE=1 tar --exclude='._*' --exclude='.DS_Store' -czf "$TARBALL" .
)
_phase after-tarball
python3 "$REPO_ROOT/scripts/check-tau-removal.py" --archive "$TARBALL"
(
  cd "$OUTPUT_DIR"
  shasum -a 256 "$(basename "$TARBALL")" > "$(basename "$CHECKSUM")"
)

# Historic package installs cannot discover this bridge from their own frozen
# update code. Publish the exact reviewed bridge as a first-class release asset
# so the documented one-time rescue route has something real to acquire.
if [ ! -f "$REPO_ROOT/scripts/dex_update_bridge.py" ] || [ -L "$REPO_ROOT/scripts/dex_update_bridge.py" ]; then
  echo "Error: update bridge source is not a regular file." >&2
  exit 1
fi
cp "$REPO_ROOT/scripts/dex_update_bridge.py" "$BRIDGE_ASSET"
chmod 0644 "$BRIDGE_ASSET"
(
  cd "$OUTPUT_DIR"
  shasum -a 256 "$(basename "$BRIDGE_ASSET")" > "$(basename "$BRIDGE_CHECKSUM")"
)

echo "Built $TARBALL"
echo "Checksum $CHECKSUM"
echo "Bridge $BRIDGE_ASSET"
echo "Bridge checksum $BRIDGE_CHECKSUM"
_phase done

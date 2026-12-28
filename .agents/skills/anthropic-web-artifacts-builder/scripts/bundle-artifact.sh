#!/bin/bash
set -e

echo "📦 Bundling React app to single HTML artifact..."

# Check if we're in a project directory
if [ ! -f "package.json" ]; then
  echo "❌ Error: No package.json found. Run this script from your project root."
  exit 1
fi

# Check if index.html exists
if [ ! -f "index.html" ]; then
  echo "❌ Error: No index.html found in project root."
  echo "   This script requires an index.html entry point."
  exit 1
fi

# Parcel 2.16.4 stops with "Undefined dialect json" on newer @lezer/lr releases.
# Parcel gets it through @mischnic/json-sourcemap, so adding it to this project
# would not change the copy Parcel loads, and overriding it everywhere would
# downgrade code editors that need a newer one.
PARCEL_PARSER="@mischnic/json-sourcemap>@lezer/lr"
PNPM_MAJOR=$(pnpm --version | cut -d. -f1)
WORKSPACE_OVERRIDES=""
if [ "$PNPM_MAJOR" -ge 10 ]; then
  WORKSPACE_OVERRIDES=$(pnpm config get --json overrides)
fi
# pnpm 11 stopped reading overrides from package.json. pnpm 10 reads both files,
# but any overrides in package.json hide all of those in pnpm-workspace.yaml.
if [ "$PNPM_MAJOR" -ge 11 ] ||
  { [ -n "$WORKSPACE_OVERRIDES" ] && [ "$(npm pkg get pnpm.overrides)" = "{}" ]; }; then
  # Setting one key fails on pnpm 10 and 11, and setting the whole map replaces
  # it, so the project's own overrides go back in with the new one.
  # pnpm 12 also takes them grouped under "rules", and then refuses any beside it.
  pnpm config set --location=project --json overrides "$(
    node -p '
      const own = JSON.parse(process.argv[1] || "{}") ?? {};
      (own.rules instanceof Object ? own.rules : own)[process.argv[2]] = "1.4.2";
      JSON.stringify(own);
    ' "$WORKSPACE_OVERRIDES" "$PARCEL_PARSER"
  )"
else
  npm pkg set "pnpm.overrides[$PARCEL_PARSER]=1.4.2"
fi

# Install bundling dependencies
echo "📦 Installing bundling dependencies..."
# pnpm 12 exits non-zero over Parcel's skipped build scripts, which the prebuilt
# binaries make unnecessary.
pnpm add -D --config.strict-dep-builds=false \
  parcel @parcel/config-default parcel-resolver-tspaths html-inline \
  @parcel/transformer-inline-string @parcel/optimizer-data-url

# Parcel's own config turns an imported image into an empty object, and its
# "url:" form points at a file the single page does not carry, so images go into
# the page as data URLs. The "bundle-text:" and "data-url:" lines keep the image
# rule off those two forms: it would encode the first and encode the second twice.
# EARLIER_PARCELRC is what this script used to write. A project that still has it
# unchanged gets the new config; any other .parcelrc is the project's own.
EARLIER_PARCELRC='{
  "extends": "@parcel/config-default",
  "resolvers": ["parcel-resolver-tspaths", "..."]
}'
if [ ! -f ".parcelrc" ] || [ "$(cat .parcelrc)" = "$EARLIER_PARCELRC" ]; then
  echo "🔧 Creating Parcel configuration with path alias and image support..."
  cat > .parcelrc << 'EOF'
{
  "extends": "@parcel/config-default",
  "resolvers": ["parcel-resolver-tspaths", "..."],
  "transformers": {
    "*.{png,jpg,jpeg,webp,gif,avif,svg}": ["...", "@parcel/transformer-inline-string"]
  },
  "optimizers": {
    "bundle-text:*.svg": [],
    "data-url:*.{png,jpg,jpeg,webp,gif,avif,svg}": ["@parcel/optimizer-data-url"],
    "*.{png,jpg,jpeg,webp,gif,avif,svg}": ["...", "@parcel/optimizer-data-url"]
  }
}
EOF
fi

# Clean previous build
echo "🧹 Cleaning previous build..."
rm -rf dist bundle.html

# Build with Parcel
echo "🔨 Building with Parcel..."
pnpm exec parcel build index.html --dist-dir dist --no-source-maps

# Inline everything into single HTML
echo "🎯 Inlining all assets into single HTML file..."
pnpm exec html-inline dist/index.html > bundle.html

# Get file size
FILE_SIZE=$(du -h bundle.html | cut -f1)

echo ""
echo "✅ Bundle complete!"
echo "📄 Output: bundle.html ($FILE_SIZE)"
echo ""
echo "You can now use this single HTML file as an artifact in Claude conversations."
echo "To test locally: open bundle.html in your browser"
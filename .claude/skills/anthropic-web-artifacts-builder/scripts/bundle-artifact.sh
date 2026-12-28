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
# Parcel gets it through another package, so adding it to this project would not
# change the copy Parcel loads. This hook does, and pnpm 9 and 12 both read it;
# each reads "overrides" from a different file.
if [ ! -f ".pnpmfile.cjs" ]; then
  cat > .pnpmfile.cjs << 'EOF'
module.exports = {
  hooks: {
    readPackage(pkg) {
      if (pkg.dependencies?.["@lezer/lr"]) pkg.dependencies["@lezer/lr"] = "1.4.2";
      return pkg;
    },
  },
};
EOF
fi

# Install bundling dependencies
echo "📦 Installing bundling dependencies..."
# pnpm 12 exits non-zero over Parcel's skipped build scripts, which the prebuilt
# binaries make unnecessary.
pnpm add -D --config.strict-dep-builds=false \
  parcel @parcel/config-default parcel-resolver-tspaths html-inline

# Create Parcel config with tspaths resolver
if [ ! -f ".parcelrc" ]; then
  echo "🔧 Creating Parcel configuration with path alias support..."
  cat > .parcelrc << 'EOF'
{
  "extends": "@parcel/config-default",
  "resolvers": ["parcel-resolver-tspaths", "..."]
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
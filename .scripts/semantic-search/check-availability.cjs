#!/usr/bin/env node
/**
 * Check if semantic search is available and functional.
 * 
 * Used by skills and hooks to decide search strategy:
 * - If available: use qmd for semantic search
 * - If not: fall back to grep/file search
 * 
 * Usage:
 *   node check-availability.cjs              # JSON output
 *   node check-availability.cjs --quiet      # Exit code only (0=available, 1=not)
 *   node check-availability.cjs --can-embed  # Exit code only (0=`qmd embed` needs no download)
 *
 * `notice` is set when search is off because setup is unfinished: show it to the user.
 * 
 * As module:
 *   const { checkSemanticSearch } = require('./check-availability.cjs');
 *   const status = checkSemanticSearch();
 *   if (status.available) { ... }
 */

const path = require('path');
const { execSync, spawnSync } = require('child_process');

const VAULT_ROOT = path.resolve(__dirname, '..', '..');
const MODEL_CHECK = `
import json
from core.utils.qmd_query import QMD_SETUP_UNFINISHED, missing_qmd_models
print(json.dumps({"missing": sorted(missing_qmd_models()), "notice": QMD_SETUP_UNFINISHED}))
`;

// qmd downloads any model it lacks as soon as it searches or embeds, so an
// unanswered check counts as "not available".
function checkModels() {
  const candidates = [
    process.env.DEX_PYTHON,
    path.join(VAULT_ROOT, '.venv', 'bin', 'python'),
    path.join(VAULT_ROOT, '.venv', 'Scripts', 'python.exe'),
    'python3',
    'python',
  ].filter(Boolean);
  for (const python of candidates) {
    const run = spawnSync(python, ['-c', MODEL_CHECK], { cwd: VAULT_ROOT, encoding: 'utf-8' });
    if (run.status === 0) return JSON.parse(run.stdout);
  }
  return null;
}

function checkSemanticSearch() {
  try {
    // Check if qmd binary exists
    execSync(process.platform === 'win32' ? 'where qmd' : 'which qmd', { stdio: 'pipe' });
  } catch {
    return {
      available: false,
      reason: 'qmd not installed. Run /enable-semantic-search to set up.',
      fallback: 'grep',
      collections: [],
      pendingEmbeddings: 0
    };
  }

  try {
    // Check if index exists and has content
    const output = execSync('qmd status', { stdio: 'pipe', encoding: 'utf-8' });

    // Parse collection names
    const collections = [];
    const collRegex = /^\s{2}(\w+)\s+\(qmd:\/\/\w+\/\)/gm;
    let match;
    while ((match = collRegex.exec(output)) !== null) {
      collections.push(match[1]);
    }

    // Parse document count
    const docsMatch = output.match(/Total:\s+(\d+)\s+files/);
    const totalDocs = docsMatch ? parseInt(docsMatch[1]) : 0;

    // Parse vector count
    const vecMatch = output.match(/Vectors:\s+(\d+)/);
    const totalVectors = vecMatch ? parseInt(vecMatch[1]) : 0;

    // Parse pending count
    const pendMatch = output.match(/Pending:\s+(\d+)/);
    const pendingEmbeddings = pendMatch ? parseInt(pendMatch[1]) : 0;

    if (totalDocs === 0) {
      return {
        available: false,
        reason: 'qmd installed but no files indexed. Run /enable-semantic-search.',
        fallback: 'grep',
        collections: [],
        pendingEmbeddings: 0
      };
    }

    const models = checkModels();
    if (!models || models.missing.length > 0) {
      return {
        available: false,
        reason: models
          ? `Models not confirmed as downloaded: ${models.missing.join(', ')}`
          : 'Dex could not check for the models. Run /dex-doctor.',
        ...(models && { notice: models.notice }),
        canEmbed: Boolean(models) && !models.missing.includes('embedding'),
        fallback: 'grep',
        collections,
        pendingEmbeddings
      };
    }

    return {
      available: true,
      canEmbed: true,
      message: `Semantic search ready: ${totalDocs} files, ${totalVectors} vectors, ${collections.length} collections`,
      collections,
      totalDocs,
      totalVectors,
      pendingEmbeddings,
      hasCollections: collections.length > 0,
      fallback: null
    };
  } catch (e) {
    return {
      available: false,
      reason: `qmd status failed: ${e.message}`,
      fallback: 'grep',
      collections: [],
      pendingEmbeddings: 0
    };
  }
}

// If run directly, output result
if (require.main === module) {
  const quiet = process.argv.includes('--quiet');
  const status = checkSemanticSearch();

  if (process.argv.includes('--can-embed')) {
    process.exit(status.canEmbed ? 0 : 1);
  } else if (quiet) {
    process.exit(status.available ? 0 : 1);
  } else {
    console.log(JSON.stringify(status, null, 2));
  }
}

module.exports = { checkSemanticSearch };

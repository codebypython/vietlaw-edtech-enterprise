import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(frontendRoot, "..");

const IGNORE_DIRS = new Set([
  ".git",
  ".venv",
  "venv",
  "node_modules",
  "dist",
  "build",
  "playwright-report",
  "test-results",
  "__pycache__",
  ".pytest_cache",
  ".mypy_cache",
  ".ruff_cache",
]);

const TEXT_EXTENSIONS = new Set([
  ".py",
  ".ts",
  ".tsx",
  ".js",
  ".mjs",
  ".cjs",
  ".css",
  ".html",
  ".json",
  ".md",
  ".yml",
  ".yaml",
  ".ps1",
  ".sql",
]);

const EMOJI_REGEX =
  /[\u{1F300}-\u{1F9FF}\u{1FA00}-\u{1FAFF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u;

const HEX_COLOR_REGEX = /#[0-9a-fA-F]{3,8}\b/g;

function walkFiles(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (IGNORE_DIRS.has(entry.name)) {
      continue;
    }
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkFiles(full, out);
    } else {
      out.push(full);
    }
  }
  return out;
}

const failures = [];

// 1. Scan entire repo for .db/.sqlite files and decorative emojis
const allRepoFiles = walkFiles(repoRoot);
for (const file of allRepoFiles) {
  const rel = path.relative(repoRoot, file).replace(/\\/g, "/");
  const ext = path.extname(file).toLowerCase();

  if (ext === ".db" || ext === ".sqlite" || ext === ".sqlite3") {
    failures.push(`[SQLITE_FORBIDDEN] Found database artifact: ${rel}`);
    continue;
  }

  if (TEXT_EXTENSIONS.has(ext) && !rel.startsWith(".env")) {
    const content = fs.readFileSync(file, "utf8");
    const m = EMOJI_REGEX.exec(content);
    if (m) {
      const codePoint = m[0].codePointAt(0)?.toString(16).toUpperCase();
      failures.push(`[EMOJI_FORBIDDEN] Found decorative symbol U+${codePoint} in ${rel}`);
    }
  }
}

// 2. Scan frontend/src (excluding styles/tokens.css) for hardcoded hex colors & localStorage misuse
const srcDir = path.join(frontendRoot, "src");
const srcFiles = walkFiles(srcDir);
for (const file of srcFiles) {
  const rel = path.relative(frontendRoot, file).replace(/\\/g, "/");
  if (rel === "src/styles/tokens.css" || rel === "src/api/schema.d.ts") {
    continue;
  }
  const content = fs.readFileSync(file, "utf8");
  const hexMatches = content.match(HEX_COLOR_REGEX);
  if (hexMatches && hexMatches.length > 0) {
    failures.push(
      `[HEX_HARDCODE_FORBIDDEN] Found hardcoded hex ${hexMatches.join(", ")} in frontend/${rel}`
    );
  }
  if (
    content.includes("localStorage") &&
    rel !== "src/lib/authStorage.ts" &&
    rel !== "src/lib/theme.ts"
  ) {
    failures.push(`[LOCALSTORAGE_SESSION_FORBIDDEN] Unexpected localStorage usage in frontend/${rel}`);
  }
}

// 3. Verify bundled fonts in frontend/dist/assets contain ONLY latin + vietnamese .woff2
const distAssets = path.join(frontendRoot, "dist", "assets");
if (!fs.existsSync(distAssets)) {
  failures.push("[DIST_MISSING] frontend/dist/assets does not exist. Run npm run build first.");
} else {
  const assetFiles = fs.readdirSync(distAssets);
  const fontFiles = assetFiles.filter((f) => /\.(woff2?|ttf|otf)$/i.test(f));
  if (fontFiles.length === 0) {
    failures.push("[FONTS_MISSING] No bundled offline font files found in frontend/dist/assets.");
  }
  const allowedFontRx = /-(latin|vietnamese)-\d+-(normal|italic)-[a-zA-Z0-9_-]+\.woff2$/;
  for (const font of fontFiles) {
    if (!allowedFontRx.test(font) || font.includes("latin-ext") || font.includes("cyrillic") || font.includes("greek")) {
      failures.push(`[FONT_SUBSET_VIOLATION] Disallowed font subset/format bundled: ${font}`);
    }
  }
  console.log(`[FONT_AUDIT_OK] Bundled ${fontFiles.length} .woff2 files (strictly latin + vietnamese).`);
}

if (failures.length > 0) {
  console.error("[ANTI_SLOP_FAIL] Detected violations:");
  for (const f of failures) {
    console.error(` - ${f}`);
  }
  process.exit(1);
}

console.log(
  "[ANTI_SLOP_PASS] 0 hardcoded hex in TSX/TS, 0 SQLite files, 0 decorative emojis, 0 localStorage session leaks, 100% latin+vietnamese woff2 fonts."
);

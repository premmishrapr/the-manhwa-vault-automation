import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT_DIR = path.resolve(__dirname, "..");

const REGISTRY_PATH = path.join(ROOT_DIR, "assets", "character_registry.json");
const LOCAL_VAULT_DIR = path.join(ROOT_DIR, "assets", "characters");
const CHAR_CACHE_DIR = path.join(ROOT_DIR, "cache", "characters");
const COVER_CACHE_DIR = path.join(ROOT_DIR, "cache", "covers");
const PLACEHOLDER_DIR = path.join(ROOT_DIR, "cache", "placeholders");

const ANILIST_API_URL = "https://graphql.anilist.co";
const JIKAN_API_URL = "https://api.jikan.moe/v4";
const USER_AGENT = "The-Manhwa-Vault/1.0 (https://github.com/premmishrapr/the-manhwa-vault-automation)";
const IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];

const CHAR_AMP = String.fromCharCode(38);
const CHAR_LT = String.fromCharCode(60);
const CHAR_GT = String.fromCharCode(62);
const CHAR_DQUOTE = String.fromCharCode(34);
const CHAR_SQUOTE = String.fromCharCode(39);
const CHAR_SLASH = String.fromCharCode(47);
const CHAR_BSLASH = String.fromCharCode(92);

const FANDOM_WIKI_MAP = [
  { key: "sololeveling", api: "https://solo-leveling.fandom.com/api.php" },
  { key: "jujutsukaisen", api: "https://jujutsu-kaisen.fandom.com/api.php" },
  { key: "omniscientreader", api: "https://omniscient-readers-viewpoint.fandom.com/api.php" },
  { key: "berserk", api: "https://berserk.fandom.com/api.php" },
  { key: "towerofgod", api: "https://towerofgod.fandom.com/api.php" },
  { key: "chainsawman", api: "https://chainsaw-man.fandom.com/api.php" },
];

function replaceSubstr(text, target, replacement) {
  const src = String(text || "");
  if (!target) return src;
  let result = "";
  let i = 0;
  while (i < src.length) {
    if (src.startsWith(target, i)) {
      result += replacement;
      i += target.length;
    } else {
      result += src[i];
      i += 1;
    }
  }
  return result;
}

function compactAlphaNum(value) {
  const raw = String(value || "").toLowerCase();
  let out = "";
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    const ok = (ch >= "a" && ch <= "z") || (ch >= "0" && ch <= "9");
    if (ok) out += ch;
  }
  return out;
}

function safeSlug(value) {
  const raw = String(value || "episode").toLowerCase();
  let out = "";
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    const isAlphaNum = (ch >= "a" && ch <= "z") || (ch >= "0" && ch <= "9");
    out += isAlphaNum ? ch : "_";
  }
  while (out.includes("__")) {
    out = replaceSubstr(out, "__", "_");
  }
  while (out.startsWith("_")) {
    out = out.slice(1);
  }
  while (out.endsWith("_")) {
    out = out.slice(0, -1);
  }
  return out || "episode";
}

function titleCaseFromKey(key) {
  const cleaned = replaceSubstr(String(key || "character"), "_", " ");
  const parts = cleaned.split(" ");
  const words = [];
  for (let i = 0; i < parts.length; i++) {
    const w = parts[i];
    if (w) {
      words.push(w.charAt(0).toUpperCase() + w.slice(1));
    }
  }
  return words.join(" ") || "Character";
}

function escapeXml(str) {
  let s = String(str || "");
  s = replaceSubstr(s, CHAR_AMP, CHAR_AMP + "amp;");
  s = replaceSubstr(s, CHAR_LT, CHAR_AMP + "lt;");
  s = replaceSubstr(s, CHAR_GT, CHAR_AMP + "gt;");
  s = replaceSubstr(s, CHAR_DQUOTE, CHAR_AMP + "quot;");
  s = replaceSubstr(s, CHAR_SQUOTE, CHAR_AMP + "apos;");
  return s;
}

function escapeRegexLiteral(str) {
  const specials = [
    CHAR_BSLASH,
    String.fromCharCode(94),
    String.fromCharCode(36),
    String.fromCharCode(46),
    String.fromCharCode(124),
    String.fromCharCode(63),
    String.fromCharCode(42),
    String.fromCharCode(43),
    String.fromCharCode(40),
    String.fromCharCode(41),
    String.fromCharCode(91),
    String.fromCharCode(93),
    String.fromCharCode(123),
    String.fromCharCode(125),
  ];
  let out = String(str || "");
  for (let i = 0; i < specials.length; i++) {
    const sp = specials[i];
    out = replaceSubstr(out, sp, CHAR_BSLASH + sp);
  }
  return out;
}

function isVariantFileName(fileName, baseKey) {
  const lower = String(fileName || "").toLowerCase();
  const prefix = String(baseKey || "").toLowerCase() + "_";
  if (!lower.startsWith(prefix)) return false;

  let validExt = false;
  let extLen = 0;
  for (let i = 0; i < IMAGE_EXTENSIONS.length; i++) {
    const ext = IMAGE_EXTENSIONS[i];
    if (lower.endsWith(ext)) {
      validExt = true;
      extLen = ext.length;
      break;
    }
  }
  if (!validExt) return false;

  const middle = lower.slice(prefix.length, lower.length - extLen);
  if (!middle) return false;
  for (let i = 0; i < middle.length; i++) {
    if (middle[i] < "0" || middle[i] > "9") return false;
  }
  return true;
}

function findExistingImagesInDir(dir, baseKey) {
  if (!fs.existsSync(dir)) return [];
  const primary = [];
  const variants = [];

  for (let i = 0; i < IMAGE_EXTENSIONS.length; i++) {
    const ext = IMAGE_EXTENSIONS[i];
    const exactPath = path.join(dir, `${baseKey}${ext}`);
    if (fs.existsSync(exactPath) && fs.statSync(exactPath).size > 0) {
      primary.push(exactPath);
    }
  }

  const files = fs.readdirSync(dir).sort();
  for (let i = 0; i < files.length; i++) {
    const file = files[i];
    if (isVariantFileName(file, baseKey)) {
      const full = path.join(dir, file);
      if (fs.statSync(full).size > 0) {
        variants.push(full);
      }
    }
  }

  return [...primary, ...variants];
}

function findCachedFile(dir, slug) {
  if (!fs.existsSync(dir)) return null;
  for (let i = 0; i < IMAGE_EXTENSIONS.length; i++) {
    const ext = IMAGE_EXTENSIONS[i];
    const candidate = path.join(dir, `${slug}${ext}`);
    if (fs.existsSync(candidate) && fs.statSync(candidate).size > 1024) {
      return candidate;
    }
  }
  return null;
}

async function fetchJson(url, options = {}) {
  const res = await fetch(url, {
    ...options,
    headers: {
      "User-Agent": USER_AGENT,
      Accept: "application/json",
      ...(options.headers || {}),
    },
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} fetching ${url}`);
  }
  return await res.json();
}

function detectImageExtension(contentType, buf, url) {
  const ct = String(contentType || "").toLowerCase();
  if (ct.includes("png")) return ".png";
  if (ct.includes("webp")) return ".webp";
  if (ct.includes("jpeg") || ct.includes("jpg")) return ".jpg";

  if (buf.length >= 4 && buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47) {
    return ".png";
  }
  if (buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
    return ".jpg";
  }
  if (buf.length >= 12 && buf.toString("ascii", 0, 4) === "RIFF" && buf.toString("ascii", 8, 12) === "WEBP") {
    return ".webp";
  }

  const lowerUrl = String(url || "").toLowerCase();
  if (lowerUrl.includes(".png")) return ".png";
  if (lowerUrl.includes(".webp")) return ".webp";
  return ".jpg";
}

async function downloadImageToFile(imageUrl, targetDir, baseName) {
  fs.mkdirSync(targetDir, { recursive: true });
  const res = await fetch(imageUrl, {
    headers: {
      "User-Agent": USER_AGENT,
      Accept: "image/png,image/jpeg,image/webp,image/*,*/*;q=0.8",
    },
  });
  if (!res.ok) {
    throw new Error(`Failed to download image (${res.status}): ${imageUrl}`);
  }
  const contentType = res.headers.get("content-type") || "";
  const arrayBuf = await res.arrayBuffer();
  const buf = Buffer.from(arrayBuf);
  if (buf.length < 1024) {
    throw new Error(`Downloaded image too small (${buf.length} bytes): ${imageUrl}`);
  }

  const ext = detectImageExtension(contentType, buf, imageUrl);
  const outPath = path.join(targetDir, `${baseName}${ext}`);
  fs.writeFileSync(outPath, buf);
  return outPath;
}

async function resolveViaAniListCharacter(displayName) {
  const query = `
    query ($search: String) {
      Character(search: $search) {
        id
        name { full }
        image { large medium }
      }
    }
  `;
  const data = await fetchJson(ANILIST_API_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables: { search: displayName } }),
  });
  const char = data?.data?.Character;
  const imgUrl = char?.image?.large || char?.image?.medium;
  if (imgUrl && !imgUrl.includes("default.jpg")) {
    return { imageUrl: imgUrl, matchedName: char?.name?.full || displayName };
  }
  return null;
}

async function resolveViaJikanCharacter(displayName) {
  const url = `${JIKAN_API_URL}/characters?q=${encodeURIComponent(displayName)}&limit=3`;
  const data = await fetchJson(url);
  const items = Array.isArray(data?.data) ? data.data : [];
  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    const imgUrl = item?.images?.jpg?.image_url || item?.images?.webp?.image_url;
    if (imgUrl && !imgUrl.includes("questionmark")) {
      return { imageUrl: imgUrl, matchedName: item?.name || displayName };
    }
  }
  return null;
}

async function fetchFandomPageImage(fandomApiUrl, pageTitle) {
  if (!fandomApiUrl || !pageTitle) return null;
  const cleanTitle = replaceSubstr(String(pageTitle).trim(), " ", "_");
  const url =
    `${fandomApiUrl}?action=query&titles=${encodeURIComponent(cleanTitle)}` +
    `&prop=pageimages&piprop=original&redirects=1&format=json`;
  const data = await fetchJson(url);
  const pages = Object.values(data?.query?.pages || {});
  for (let i = 0; i < pages.length; i++) {
    const page = pages[i];
    if (!page || page.missing !== undefined) continue;
    const src = page.original?.source;
    if (src && typeof src === "string" && src.startsWith("http")) {
      return { pageTitle: page.title || cleanTitle, imageUrl: src };
    }
  }
  return null;
}

function getSeriesWikiApi(seriesName) {
  const compact = compactAlphaNum(seriesName);
  for (let i = 0; i < FANDOM_WIKI_MAP.length; i++) {
    if (compact.includes(FANDOM_WIKI_MAP[i].key)) {
      return FANDOM_WIKI_MAP[i].api;
    }
  }
  return null;
}

async function resolveViaFandomWiki(entry, seriesName) {
  const wikiApi = entry.fandom_wiki || getSeriesWikiApi(seriesName);
  if (!wikiApi) return null;

  const titlesToTry = [entry.fandom_page, entry.display_name].filter(Boolean);
  for (let i = 0; i < titlesToTry.length; i++) {
    const t = titlesToTry[i];
    try {
      const hit = await fetchFandomPageImage(wikiApi, t);
      if (hit?.imageUrl) return hit;
    } catch {
      // Try next title
    }
  }
  return null;
}

async function fetchSeriesCoverFromAniList(seriesName) {
  const slug = safeSlug(seriesName);
  const cached = findCachedFile(COVER_CACHE_DIR, slug);
  if (cached) {
    return { path: cached, source: "cover_cache" };
  }

  let cleanSearch = replaceSubstr(String(seriesName || ""), CHAR_SLASH, " ");
  cleanSearch = cleanSearch.split(String.fromCharCode(8212))[0].split(":")[0].trim();

  const query = `
    query ($search: String) {
      Media(search: $search, sort: POPULARITY_DESC) {
        title { english romaji }
        coverImage { extraLarge large }
      }
    }
  `;

  const queriesToTry = [seriesName, cleanSearch].filter(Boolean);
  for (let i = 0; i < queriesToTry.length; i++) {
    const q = queriesToTry[i];
    try {
      const data = await fetchJson(ANILIST_API_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, variables: { search: q } }),
      });
      const imgUrl = data?.data?.Media?.coverImage?.extraLarge || data?.data?.Media?.coverImage?.large;
      if (imgUrl) {
        const downloaded = await downloadImageToFile(imgUrl, COVER_CACHE_DIR, slug);
        return { path: downloaded, source: "anilist_series_cover" };
      }
    } catch (err) {
      console.warn(`[character_engine] AniList cover lookup warning (${q}): ${err.message}`);
    }
  }

  return null;
}

function generateStylizedManhwaCardSvg(characterKey, entry) {
  fs.mkdirSync(PLACEHOLDER_DIR, { recursive: true });
  const outPath = path.join(PLACEHOLDER_DIR, `${characterKey}.svg`);
  const displayName = (entry?.display_name || titleCaseFromKey(characterKey)).toUpperCase();
  const accent = entry?.accent_color || "#00D4FF";
  const words = displayName.split(" ").filter(Boolean);
  let initials = "";
  for (let i = 0; i < words.length && initials.length < 2; i++) {
    if (words[i].length > 0) {
      initials += words[i][0];
    }
  }

  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="900" height="1200" viewBox="0 0 900 1200">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#050811"/>
      <stop offset="55%" stop-color="#0B1324"/>
      <stop offset="100%" stop-color="#03050A"/>
    </linearGradient>
    <radialGradient id="aura" cx="50%" cy="42%" r="54%">
      <stop offset="0%" stop-color="${accent}" stop-opacity="0.58"/>
      <stop offset="68%" stop-color="${accent}" stop-opacity="0.12"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="0"/>
    </radialGradient>
    <pattern id="halftone" width="20" height="20" patternUnits="userSpaceOnUse">
      <circle cx="10" cy="10" r="2.8" fill="${accent}" fill-opacity="0.14"/>
    </pattern>
  </defs>
  <rect width="900" height="1200" fill="url(#bg)"/>
  <rect width="900" height="1200" fill="url(#halftone)"/>
  <rect width="900" height="1200" fill="url(#aura)"/>
  <g stroke="${accent}" stroke-opacity="0.28" stroke-width="4">
    <line x1="450" y1="470" x2="40" y2="80"/>
    <line x1="450" y1="470" x2="860" y2="80"/>
    <line x1="450" y1="470" x2="20" y2="480"/>
    <line x1="450" y1="470" x2="880" y2="480"/>
    <line x1="450" y1="470" x2="90" y2="960"/>
    <line x1="450" y1="470" x2="810" y2="960"/>
  </g>
  <g transform="translate(450 500)">
    <polygon points="0,-290 210,-160 250,180 0,300 -250,180 -210,-160" fill="#070D19" stroke="${accent}" stroke-width="7"/>
    <path d="M -210 340 C -205 140, -135 55, 0 55 C 135 55, 205 140, 210 340 Z" fill="#111C30" stroke="#000000" stroke-width="9"/>
    <ellipse cx="0" cy="-65" rx="95" ry="120" fill="#17243D" stroke="#000000" stroke-width="9"/>
    <polygon points="-58,-75 -14,-56 -48,-40" fill="${accent}"/>
    <polygon points="58,-75 14,-56 48,-40" fill="${accent}"/>
    <circle cx="0" cy="145" r="76" fill="${accent}" stroke="#000000" stroke-width="8"/>
    <text x="0" y="168" font-family="Impact, Arial Black, sans-serif" font-size="68" font-weight="900" fill="#050811" text-anchor="middle">${escapeXml(initials)}</text>
  </g>
  <rect x="52" y="965" width="796" height="160" rx="10" fill="#050811" stroke="#000000" stroke-width="10"/>
  <rect x="64" y="977" width="772" height="136" rx="6" fill="#0B1324" stroke="${accent}" stroke-width="5"/>
  <text x="450" y="1055" font-family="Impact, Arial Black, sans-serif" font-size="52" font-weight="900" fill="#FFFFFF" text-anchor="middle" letter-spacing="2">${escapeXml(displayName)}</text>
  <text x="450" y="1096" font-family="Arial Black, sans-serif" font-size="22" font-weight="700" fill="${accent}" text-anchor="middle" letter-spacing="3">THE MANHWA VAULT ARCHIVE</text>
</svg>`;

  fs.writeFileSync(outPath, svg, "utf-8");
  return outPath;
}

function generateCoverPlaceholderSvg(seriesName, year, issueTag, accent = "#00D4FF") {
  fs.mkdirSync(PLACEHOLDER_DIR, { recursive: true });
  const slug = safeSlug(`${seriesName}_${year || ""}`);
  const outPath = path.join(PLACEHOLDER_DIR, `cover_${slug}.svg`);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920">
  <defs>
    <linearGradient id="cbg" x1="0" y1="0" x2="0.4" y2="1">
      <stop offset="0%" stop-color="#03060E"/>
      <stop offset="50%" stop-color="#0A1428"/>
      <stop offset="100%" stop-color="#020409"/>
    </linearGradient>
    <radialGradient id="cglow" cx="50%" cy="38%" r="55%">
      <stop offset="0%" stop-color="${accent}" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="0"/>
    </radialGradient>
    <pattern id="cbenday" width="28" height="28" patternUnits="userSpaceOnUse">
      <circle cx="14" cy="14" r="3.5" fill="${accent}" fill-opacity="0.14"/>
    </pattern>
  </defs>
  <rect width="1080" height="1920" fill="url(#cbg)"/>
  <rect width="1080" height="1920" fill="url(#cbenday)"/>
  <rect width="1080" height="1920" fill="url(#cglow)"/>
  <rect x="60" y="180" width="960" height="1560" fill="none" stroke="${accent}" stroke-opacity="0.25" stroke-width="8"/>
  <text x="540" y="960" font-family="Impact, Arial Black, sans-serif" font-size="68" fill="#FFFFFF" fill-opacity="0.10" text-anchor="middle">${escapeXml((seriesName || "THE MANHWA VAULT").toUpperCase())}</text>
  <text x="540" y="1030" font-family="Arial Black, sans-serif" font-size="30" fill="${accent}" fill-opacity="0.25" text-anchor="middle">${escapeXml((issueTag || "").toUpperCase())}</text>
</svg>`;
  fs.writeFileSync(outPath, svg, "utf-8");
  return outPath;
}

export async function resolveSingleCharacter(characterKey, entry, registry, allowPlaceholder, seriesName = "") {
  const localImages = findExistingImagesInDir(LOCAL_VAULT_DIR, characterKey);
  if (localImages.length > 0) {
    return {
      character_key: characterKey,
      display_name: entry.display_name,
      accent_color: entry.accent_color,
      source_layer: "layer1_local_vault",
      primary_path: localImages[0],
      variant_paths: localImages,
    };
  }

  const cachedExact = findCachedFile(CHAR_CACHE_DIR, characterKey);
  if (cachedExact) {
    return {
      character_key: characterKey,
      display_name: entry.display_name,
      accent_color: entry.accent_color,
      source_layer: "layer2_cache",
      primary_path: cachedExact,
      variant_paths: [cachedExact],
    };
  }

  try {
    const fandomHit = await resolveViaFandomWiki(entry, seriesName);
    if (fandomHit?.imageUrl) {
      const downloaded = await downloadImageToFile(fandomHit.imageUrl, CHAR_CACHE_DIR, characterKey);
      return {
        character_key: characterKey,
        display_name: entry.display_name,
        accent_color: entry.accent_color,
        source_layer: "layer2_fandom_wiki",
        fandom_page: fandomHit.pageTitle,
        primary_path: downloaded,
        variant_paths: [downloaded],
      };
    }
  } catch (err) {
    console.warn(`[character_engine] Fandom wiki warning (${entry.display_name}): ${err.message}`);
  }

  try {
    const aniHit = await resolveViaAniListCharacter(entry.display_name);
    if (aniHit?.imageUrl) {
      const downloaded = await downloadImageToFile(aniHit.imageUrl, CHAR_CACHE_DIR, characterKey);
      return {
        character_key: characterKey,
        display_name: entry.display_name,
        accent_color: entry.accent_color,
        source_layer: "layer2_anilist_api",
        matched_name: aniHit.matchedName,
        primary_path: downloaded,
        variant_paths: [downloaded],
      };
    }
  } catch (err) {
    console.warn(`[character_engine] AniList API warning (${entry.display_name}): ${err.message}`);
  }

  try {
    const jikanHit = await resolveViaJikanCharacter(entry.display_name);
    if (jikanHit?.imageUrl) {
      const downloaded = await downloadImageToFile(jikanHit.imageUrl, CHAR_CACHE_DIR, characterKey);
      return {
        character_key: characterKey,
        display_name: entry.display_name,
        accent_color: entry.accent_color,
        source_layer: "layer2_jikan_mal",
        matched_name: jikanHit.matchedName,
        primary_path: downloaded,
        variant_paths: [downloaded],
      };
    }
  } catch (err) {
    console.warn(`[character_engine] Jikan API warning (${entry.display_name}): ${err.message}`);
  }

  const cardPath = generateStylizedManhwaCardSvg(characterKey, entry);
  return {
    character_key: characterKey,
    display_name: entry.display_name,
    accent_color: entry.accent_color,
    source_layer: allowPlaceholder ? "offline_test_placeholder" : "layer3_manhwa_stylized_card",
    primary_path: cardPath,
    variant_paths: [cardPath],
  };
}

export async function resolveEpisodeAssets({
  scriptData,
  outManifestPath = path.join(ROOT_DIR, "data", "assets_manifest.json"),
  allowPlaceholder = false,
}) {
  let registry = {};
  if (fs.existsSync(REGISTRY_PATH)) {
    const registryRaw = JSON.parse(fs.readFileSync(REGISTRY_PATH, "utf-8"));
    registry = registryRaw.characters || {};
  }

  const seriesName = scriptData.series_name || scriptData.seriesName || "The Manhwa Vault";
  const requiredKeys = new Set();
  for (const k of scriptData.allowed_character_keys || []) {
    if (k) requiredKeys.add(String(k));
  }
  for (const shot of scriptData.shots || []) {
    if (shot?.character_key) requiredKeys.add(String(shot.character_key));
    if (shot?.secondary_character_key) requiredKeys.add(String(shot.secondary_character_key));
  }
  if (scriptData.lead_character_key) {
    requiredKeys.add(String(scriptData.lead_character_key));
  }

  const resolvedCharacters = {};
  for (const key of requiredKeys) {
    const dynamicMeta = scriptData.character_metadata?.[key] || {};
    const rawDisplay = dynamicMeta.display_name || titleCaseFromKey(key);
    const entry = registry[key] || {
      display_name: rawDisplay,
      fandom_page: dynamicMeta.fandom_page || replaceSubstr(rawDisplay, " ", "_"),
      base_character_key: dynamicMeta.base_character_key || key,
      accent_color: dynamicMeta.accent_color || "#00D4FF",
      aliases: dynamicMeta.aliases || [],
    };
    resolvedCharacters[key] = await resolveSingleCharacter(key, entry, registry, allowPlaceholder, seriesName);
  }

  const year = scriptData.year || "";
  const issueTag = scriptData.shots?.[0]?.issue_tag || `${seriesName.toUpperCase()} • ${year || "MANHWA VAULT"}`;

  let coverInfo = null;
  if (!allowPlaceholder) {
    try {
      coverInfo = await fetchSeriesCoverFromAniList(seriesName);
    } catch (err) {
      console.warn(`[character_engine] Cover lookup warning: ${err.message}`);
    }
  }

  if (!coverInfo) {
    const leadKey = scriptData.lead_character_key || Array.from(requiredKeys)[0];
    const leadAccent = resolvedCharacters[leadKey]?.accent_color || "#00D4FF";
    const fallbackCover = generateCoverPlaceholderSvg(seriesName, year, issueTag, leadAccent);
    coverInfo = { path: fallbackCover, source: "themed_backdrop_fallback" };
  }

  const manifest = {
    generated_at: new Date().toISOString(),
    series_name: seriesName,
    cover_path: coverInfo.path,
    cover_source: coverInfo.source,
    characters: resolvedCharacters,
  };

  if (outManifestPath) {
    fs.mkdirSync(path.dirname(outManifestPath), { recursive: true });
    fs.writeFileSync(outManifestPath, JSON.stringify(manifest, null, 2), "utf-8");
  }

  return manifest;
}

function parseCliArgs(argv) {
  const args = {
    script: path.join(ROOT_DIR, "data", "script.json"),
    out: path.join(ROOT_DIR, "data", "assets_manifest.json"),
    allowPlaceholder: false,
    testCharacter: "",
  };
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (token === "--script" && argv[i + 1]) {
      args.script = path.resolve(ROOT_DIR, argv[++i]);
    } else if (token === "--out" && argv[i + 1]) {
      args.out = path.resolve(ROOT_DIR, argv[++i]);
    } else if (token === "--allow-placeholder") {
      args.allowPlaceholder = true;
    } else if (token === "--test-character" && argv[i + 1]) {
      args.testCharacter = String(argv[++i]).trim();
    }
  }
  return args;
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  (async () => {
    const args = parseCliArgs(process.argv.slice(2));
    if (args.testCharacter) {
      const registryRaw = JSON.parse(fs.readFileSync(REGISTRY_PATH, "utf-8"));
      const registry = registryRaw.characters || {};
      const entry = registry[args.testCharacter] || {
        display_name: titleCaseFromKey(args.testCharacter),
        accent_color: "#00D4FF",
      };
      const res = await resolveSingleCharacter(args.testCharacter, entry, registry, args.allowPlaceholder);
      console.log(JSON.stringify(res, null, 2));
      return;
    }

    if (!fs.existsSync(args.script)) {
      console.error(`[character_engine] Script file not found: ${args.script}`);
      process.exit(1);
    }
    const scriptData = JSON.parse(fs.readFileSync(args.script, "utf-8"));
    const manifest = await resolveEpisodeAssets({
      scriptData,
      outManifestPath: args.out,
      allowPlaceholder: args.allowPlaceholder,
    });
    console.log(
      `[character_engine] Resolved ${Object.keys(manifest.characters).length} character(s) and cover (${manifest.cover_source}) -> ${args.out}`
    );
  })().catch((err) => {
    console.error(`[character_engine] Fatal error: ${err.message}`);
    process.exit(1);
  });
}

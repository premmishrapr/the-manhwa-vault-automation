import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath, pathToFileURL } from "node:url";
import puppeteer from "puppeteer-core";
import { resolveEpisodeAssets } from "./assets/character_engine.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const DEFAULT_SCRIPT_PATH = path.join(__dirname, "data", "script.json");
const DEFAULT_LINES_PATH = path.join(__dirname, "data", "lines.json");
const DEFAULT_AUDIO_PATH = path.join(__dirname, "audio", "mix.m4a");
const DEFAULT_MANIFEST_PATH = path.join(__dirname, "data", "assets_manifest.json");
const DEFAULT_OUT_VIDEO = path.join(__dirname, "output", "short.mp4");
const DEFAULT_OUT_THUMB = path.join(__dirname, "output", "thumbnail.jpg");
const COMPOSITOR_HTML = path.join(__dirname, "compositor.html");

function parseArgs(argv) {
  const opts = {
    script: DEFAULT_SCRIPT_PATH,
    lines: DEFAULT_LINES_PATH,
    audio: DEFAULT_AUDIO_PATH,
    manifest: DEFAULT_MANIFEST_PATH,
    outVideo: DEFAULT_OUT_VIDEO,
    outThumb: DEFAULT_OUT_THUMB,
    compositor: COMPOSITOR_HTML,
    width: 1080,
    height: 1920,
    allowPlaceholder: false,
    workers: Math.max(1, Math.min(4, Number(process.env.WORKERS || 3) || 3)),
  };
  for (let i = 0; i < argv.length; i++) {
    const t = argv[i];
    if (t === "--script" && argv[i + 1]) opts.script = path.resolve(__dirname, argv[++i]);
    else if (t === "--lines" && argv[i + 1]) opts.lines = path.resolve(__dirname, argv[++i]);
    else if (t === "--audio" && argv[i + 1]) opts.audio = path.resolve(__dirname, argv[++i]);
    else if (t === "--manifest" && argv[i + 1]) opts.manifest = path.resolve(__dirname, argv[++i]);
    else if (t === "--out-video" && argv[i + 1]) opts.outVideo = path.resolve(__dirname, argv[++i]);
    else if (t === "--out-thumb" && argv[i + 1]) opts.outThumb = path.resolve(__dirname, argv[++i]);
    else if (t === "--compositor" && argv[i + 1]) opts.compositor = path.resolve(__dirname, argv[++i]);
    else if (t === "--width" && argv[i + 1]) opts.width = Math.max(640, Number(argv[++i]) || 1080);
    else if (t === "--height" && argv[i + 1]) opts.height = Math.max(480, Number(argv[++i]) || 1920);
    else if (t === "--workers" && argv[i + 1]) opts.workers = Math.max(1, Math.min(4, Number(argv[++i]) || 3));
    else if (t === "--allow-placeholder") opts.allowPlaceholder = true;
  }
  return opts;
}

function findChromeExecutable() {
  const envCandidates = [
    process.env.CHROME_PATH,
    process.env.PUPPETEER_EXECUTABLE_PATH,
    process.env.GOOGLE_CHROME_BIN,
  ].filter(Boolean);

  const platformCandidates =
    process.platform === "win32"
      ? [
          "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
          "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
          "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
          "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
        ]
      : process.platform === "darwin"
      ? [
          "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
      : [
          "/usr/bin/google-chrome",
          "/usr/bin/google-chrome-stable",
          "/usr/bin/chromium",
          "/usr/bin/chromium-browser",
          "/snap/bin/chromium",
        ];

  for (const candidate of [...envCandidates, ...platformCandidates]) {
    if (candidate && fs.existsSync(candidate)) {
      return candidate;
    }
  }
  throw new Error(
    "No Chrome/Chromium executable found. Set CHROME_PATH or install Google Chrome stable."
  );
}

function fileToDataUrl(filePath) {
  if (!filePath || !fs.existsSync(filePath)) return null;
  const ext = path.extname(filePath).toLowerCase();
  let mime = "image/jpeg";
  if (ext === ".png") mime = "image/png";
  else if (ext === ".webp") mime = "image/webp";
  else if (ext === ".svg") mime = "image/svg+xml";
  const b64 = fs.readFileSync(filePath).toString("base64");
  return `data:${mime};base64,${b64}`;
}

function dataUrlToBuffer(dataUrl) {
  const commaIdx = dataUrl.indexOf(",");
  if (commaIdx === -1) {
    throw new Error("Invalid JPEG data URL returned from compositor");
  }
  return Buffer.from(dataUrl.slice(commaIdx + 1), "base64");
}

async function createWorkerPool(executablePath, workerCount, compositorConfig, opts) {
  const launchArgs = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    `--window-size=${opts.width},${opts.height}`,
  ];

  const browsers = [];
  const pages = [];
  const workerErrors = [];

  const compositorUrl = pathToFileURL(opts.compositor).href;

  for (let i = 0; i < workerCount; i++) {
    const browser = await puppeteer.launch({
      executablePath,
      headless: true,
      args: launchArgs,
      defaultViewport: { width: opts.width, height: opts.height, deviceScaleFactor: 1 },
    });
    browsers.push(browser);

    const page = await browser.newPage();
    page.on("pageerror", (err) => {
      const msg = `[Worker ${i} pageerror] ${err?.message || err}`;
      console.error(msg);
      workerErrors.push(msg);
    });
    page.on("console", (msg) => {
      const type = msg.type();
      const text = msg.text();
      if (type === "error") {
        const errMsg = `[Worker ${i} console.error] ${text}`;
        console.error(errMsg);
        workerErrors.push(errMsg);
      } else if (type === "warning") {
        console.warn(`[Worker ${i} console.warn] ${text}`);
      }
    });

    await page.goto(compositorUrl, { waitUntil: "load" });

    const apiCheck = await page.evaluate(() => ({
      hasInit: typeof window.initCompositor === "function",
      hasFrame: typeof window.renderFrameToJpeg === "function",
      hasCover: typeof window.renderCoverToJpeg === "function",
    }));

    if (!apiCheck.hasInit || !apiCheck.hasFrame || !apiCheck.hasCover) {
      throw new Error(
        `Compositor API check failed on worker ${i}: ${JSON.stringify(apiCheck)}`
      );
    }

    await page.evaluate(async (cfg) => {
      return await window.initCompositor(cfg);
    }, compositorConfig);

    pages.push(page);
  }

  return {
    pages,
    workerErrors,
    async closeAll() {
      await Promise.all(
        browsers.map((b) =>
          b.close().catch((e) => console.warn(`[render.mjs] browser close warning: ${e.message}`))
        )
      );
    },
  };
}

async function runRender(opts) {
  if (!fs.existsSync(opts.script)) throw new Error(`Missing script.json: ${opts.script}`);
  if (!fs.existsSync(opts.lines)) throw new Error(`Missing lines.json: ${opts.lines}`);
  if (!fs.existsSync(opts.audio)) throw new Error(`Missing audio mix: ${opts.audio}`);
  if (!fs.existsSync(opts.compositor)) throw new Error(`Missing compositor HTML: ${opts.compositor}`);

  const scriptData = JSON.parse(fs.readFileSync(opts.script, "utf-8"));
  const linesData = JSON.parse(fs.readFileSync(opts.lines, "utf-8"));

  let assetsManifest;
  if (fs.existsSync(opts.manifest)) {
    assetsManifest = JSON.parse(fs.readFileSync(opts.manifest, "utf-8"));
  } else {
    assetsManifest = await resolveEpisodeAssets({
      scriptData,
      outManifestPath: opts.manifest,
      allowPlaceholder: opts.allowPlaceholder,
    });
  }

  const imagesPayload = {
    cover: fileToDataUrl(assetsManifest.cover_path),
    characters: {},
    shotScenes: [],
    shot_scenes: [],
  };

  for (const [charKey, charInfo] of Object.entries(assetsManifest.characters || {})) {
    const paths = Array.isArray(charInfo.variant_paths) && charInfo.variant_paths.length
      ? charInfo.variant_paths
      : [charInfo.primary_path];
    imagesPayload.characters[charKey] = paths.map((p) => fileToDataUrl(p)).filter(Boolean);
    if (imagesPayload.characters[charKey].length === 0) {
      throw new Error(`No readable image files encoded for character "${charKey}"`);
    }
  }

  if (Array.isArray(assetsManifest.shot_scenes)) {
    imagesPayload.shotScenes = assetsManifest.shot_scenes.map((sc) => ({
      shot_index: Number(sc.shot_index ?? 0),
      character_key: sc.character_key || "",
      dataUrl: fileToDataUrl(sc.image_path),
    }));
    imagesPayload.shot_scenes = imagesPayload.shotScenes.map((sc) => sc.dataUrl || null);
  }
  if (!imagesPayload.cover && imagesPayload.shot_scenes[0]) {
    imagesPayload.cover = imagesPayload.shot_scenes[0];
  }

  const compositorConfig = {
    script: scriptData,
    lines: linesData,
    assetsManifest,
    images: imagesPayload,
  };

  const executablePath = findChromeExecutable();
  console.log(`[render.mjs] Using browser: ${executablePath} (workers=${opts.workers})`);

  const pool = await createWorkerPool(executablePath, opts.workers, compositorConfig, opts);

  try {
    if (pool.workerErrors.length > 0) {
      throw new Error(`Compositor initialization produced browser errors: ${pool.workerErrors.join("; ")}`);
    }

    fs.mkdirSync(path.dirname(opts.outVideo), { recursive: true });
    fs.mkdirSync(path.dirname(opts.outThumb), { recursive: true });

    const coverDataUrl = await pool.pages[0].evaluate(() => window.renderCoverToJpeg(0.94));
    const coverBuf = dataUrlToBuffer(coverDataUrl);
    fs.writeFileSync(opts.outThumb, coverBuf);
    console.log(`[render.mjs] Rendered thumbnail -> ${opts.outThumb} (${coverBuf.length} bytes)`);

    const fps = Number(process.env.RENDER_FPS || linesData.fps || 60);
    const totalDuration = Number(linesData.total_duration || 48.0);
    const totalFrames = Math.max(1, Math.ceil(totalDuration * fps));
    const frameQuality = Number(process.env.FRAME_JPEG_QUALITY || 0.82);

    const ffmpegArgs = [
      "-y",
      "-f",
      "image2pipe",
      "-vcodec",
      "mjpeg",
      "-framerate",
      String(fps),
      "-i",
      "-",
      "-i",
      opts.audio,
      "-c:v",
      "libx264",
      "-vf",
      "format=yuv420p",
      "-pix_fmt",
      "yuv420p",
      "-r",
      String(fps),
      "-crf",
      "19",
      "-preset",
      "veryfast",
      "-c:a",
      "copy",
      "-shortest",
      "-movflags",
      "+faststart",
      opts.outVideo,
    ];

    const ffmpeg = spawn("ffmpeg", ffmpegArgs, { stdio: ["pipe", "pipe", "pipe"] });
    let ffmpegStderr = "";
    ffmpeg.stderr.on("data", (chunk) => {
      ffmpegStderr += chunk.toString();
    });

    const ffmpegClosed = once(ffmpeg, "close");

    const startTime = Date.now();
    for (let baseFrame = 0; baseFrame < totalFrames; baseFrame += opts.workers) {
      const batchPromises = [];
      for (let w = 0; w < opts.workers; w++) {
        const frameIdx = baseFrame + w;
        if (frameIdx >= totalFrames) break;
        const timeSec = frameIdx / fps;
        const page = pool.pages[w];
        batchPromises.push(
          page.evaluate(([t, q]) => window.renderFrameToJpeg(t, q), [timeSec, frameQuality])
        );
      }

      const dataUrls = await Promise.all(batchPromises);
      if (pool.workerErrors.length > 0) {
        throw new Error(`Browser errors during rendering: ${pool.workerErrors.join("; ")}`);
      }

      for (const dataUrl of dataUrls) {
        const buf = dataUrlToBuffer(dataUrl);
        if (!ffmpeg.stdin.write(buf)) {
          await once(ffmpeg.stdin, "drain");
        }
      }

      const completed = Math.min(totalFrames, baseFrame + opts.workers);
      if (completed % 300 === 0 || completed === totalFrames) {
        const elapsed = ((Date.now() - startTime) / 1000).toFixed(1);
        console.log(`[render.mjs] Rendered ${completed}/${totalFrames} frames (${elapsed}s)`);
      }
    }

    ffmpeg.stdin.end();
    const [exitCode] = await ffmpegClosed;
    if (exitCode !== 0) {
      throw new Error(`FFmpeg failed with exit code ${exitCode}:\n${ffmpegStderr.slice(-1500)}`);
    }

    if (pool.workerErrors.length > 0) {
      throw new Error(`Browser errors detected after render: ${pool.workerErrors.join("; ")}`);
    }

    const outSize = fs.statSync(opts.outVideo).size;
    console.log(`[render.mjs] Successfully encoded ${opts.outVideo} (${outSize} bytes)`);
  } finally {
    await pool.closeAll();
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  const opts = parseArgs(process.argv.slice(2));
  runRender(opts).catch((err) => {
    console.error(`[render.mjs] Fatal error: ${err.message}`);
    process.exit(1);
  });
}

<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>The Manhwa Vault — Anime Compositor</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 1080px;
      height: 1920px;
      overflow: hidden;
      background: #040711;
      font-family: "Impact", "Arial Black", "Segoe UI", sans-serif;
    }
    canvas {
      display: block;
      width: 1080px;
      height: 1920px;
    }
  </style>
</head>
<body>
  <canvas id="stage" width="1080" height="1920"></canvas>
  <script>
    const W = 1080;
    const H = 1920;
    const canvas = document.getElementById("stage");
    const ctx = canvas.getContext("2d");

    const THEMES = {
      cosmic_infinity: {
        bgTop: "#060b19",
        bgBottom: "#03050c",
        primary: "#38bdf8",
        secondary: "#f59e0b",
        accent: "#a855f7",
        particleColor: "rgba(224, 242, 254, 0.78)",
        fxMode: "snow"
      },
      symbiote_abyss: {
        bgTop: "#090614",
        bgBottom: "#030208",
        primary: "#8b5cf6",
        secondary: "#22d3ee",
        accent: "#ec4899",
        particleColor: "rgba(196, 181, 253, 0.75)",
        fxMode: "sparks"
      },
      scarlet_chaos: {
        bgTop: "#170509",
        bgBottom: "#050204",
        primary: "#ef4444",
        secondary: "#f97316",
        accent: "#facc15",
        particleColor: "rgba(254, 202, 202, 0.78)",
        fxMode: "embers"
      },
      doom_emerald: {
        bgTop: "#04140e",
        bgBottom: "#020806",
        primary: "#10b981",
        secondary: "#a3e635",
        accent: "#34d399",
        particleColor: "rgba(167, 243, 208, 0.72)",
        fxMode: "sparks"
      },
      gamma_horror: {
        bgTop: "#0b1405",
        bgBottom: "#030702",
        primary: "#84cc16",
        secondary: "#ef4444",
        accent: "#22c55e",
        particleColor: "rgba(217, 249, 157, 0.75)",
        fxMode: "embers"
      },
      classic_marvel: {
        bgTop: "#120818",
        bgBottom: "#05030a",
        primary: "#f43f5e",
        secondary: "#38bdf8",
        accent: "#facc15",
        particleColor: "rgba(255, 255, 255, 0.75)",
        fxMode: "sparks"
      }
    };

    function getTheme(name) {
      return THEMES[name] || THEMES.cosmic_infinity;
    }

    function clamp(v, min, max) {
      return Math.max(min, Math.min(max, v));
    }

    function easeOutCubic(t) {
      const x = clamp(t, 0, 1);
      return 1 - Math.pow(1 - x, 3);
    }

    function wrapLines(context, text, maxWidth, maxLines = 3) {
      const words = String(text || "").trim().split(/\s+/).filter(Boolean);
      if (!words.length) return [];
      const lines = [];
      let current = "";
      for (const word of words) {
        const candidate = current ? `${current} ${word}` : word;
        if (context.measureText(candidate).width <= maxWidth) {
          current = candidate;
        } else {
          if (current) lines.push(current);
          current = word;
          if (lines.length >= maxLines) break;
        }
      }
      if (current && lines.length < maxLines) {
        lines.push(current);
      }
      return lines;
    }

    function drawAnimeBackdrop(theme, timeSec, shotIndex, preset) {
      const grad = ctx.createLinearGradient(0, 0, W * 0.35, H);
      grad.addColorStop(0, theme.bgTop);
      grad.addColorStop(0.55, "#0b1222");
      grad.addColorStop(1, theme.bgBottom);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);

      const pulse = 0.5 + 0.5 * Math.sin(timeSec * 2.4 + shotIndex);
      const cx = W * (0.5 + 0.14 * Math.sin(timeSec * 0.9 + shotIndex));
      const cy = H * (0.42 + 0.08 * Math.cos(timeSec * 1.1 + shotIndex));
      const aura = ctx.createRadialGradient(cx, cy, 40, cx, cy, 760);
      aura.addColorStop(0, theme.primary + "55");
      aura.addColorStop(0.55, theme.accent + "22");
      aura.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = aura;
      ctx.fillRect(0, 0, W, H);

      // Subtle anime speed lines radiating from focal point
      ctx.save();
      ctx.translate(cx, cy);
      const rayCount = preset === "comicSplash" || preset === "characterClash" ? 28 : 18;
      for (let i = 0; i < rayCount; i++) {
        const angle = (i / rayCount) * Math.PI * 2 + timeSec * 0.12;
        const innerR = 240 + (i % 4) * 55;
        const outerR = 1280;
        ctx.strokeStyle = i % 2 === 0 ? theme.primary + "24" : theme.secondary + "1c";
        ctx.lineWidth = (i % 3 === 0 ? 3.5 : 1.8) + pulse * 0.8;
        ctx.beginPath();
        ctx.moveTo(Math.cos(angle) * innerR, Math.sin(angle) * innerR);
        ctx.lineTo(Math.cos(angle) * outerR, Math.sin(angle) * outerR);
        ctx.stroke();
      }
      ctx.restore();
    }

    function drawSceneImageCover(img, frameBox, timeSec, shotIndex, localProgress, preset) {
      const { x, y, w, h } = frameBox;
      ctx.save();
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, 26);
      ctx.clip();

      if (img && img.width > 0 && img.height > 0) {
        const baseScale = Math.max(w / img.width, h / img.height);
        const dir = shotIndex % 4;
        let zoom = 1.06 + 0.08 * easeOutCubic(localProgress);
        let panX = 0;
        let panY = 0;

        if (dir === 0) {
          panX = (0.5 - localProgress) * 44;
          panY = -12 * Math.sin(localProgress * Math.PI);
        } else if (dir === 1) {
          panX = (localProgress - 0.5) * 44;
          panY = 10 * Math.cos(localProgress * Math.PI);
        } else if (dir === 2) {
          zoom = 1.05 + 0.12 * easeOutCubic(localProgress);
          panY = (0.5 - localProgress) * 32;
        } else {
          zoom = 1.14 - 0.08 * easeOutCubic(localProgress);
          panX = Math.sin(timeSec * 1.4 + shotIndex) * 24;
        }

        if (preset === "characterClash" || preset === "comicSplash") {
          zoom += 0.04 * Math.abs(Math.sin(timeSec * 3.2));
        }

        const drawW = img.width * baseScale * zoom;
        const drawH = img.height * baseScale * zoom;
        const dx = x + (w - drawW) / 2 + panX;
        const dy = y + (h - drawH) / 2 + panY;

        ctx.drawImage(img, dx, dy, drawW, drawH);
      } else {
        const fallbackGrad = ctx.createLinearGradient(x, y, x + w, y + h);
        fallbackGrad.addColorStop(0, "#111827");
        fallbackGrad.addColorStop(1, "#030712");
        ctx.fillStyle = fallbackGrad;
        ctx.fillRect(x, y, w, h);
      }

      // Dramatic anime vignette & edge depth inside frame
      const vig = ctx.createRadialGradient(
        x + w * 0.5,
        y + h * 0.45,
        Math.min(w, h) * 0.25,
        x + w * 0.5,
        y + h * 0.5,
        Math.max(w, h) * 0.72
      );
      vig.addColorStop(0, "rgba(0,0,0,0)");
      vig.addColorStop(1, "rgba(2,6,23,0.72)");
      ctx.fillStyle = vig;
      ctx.fillRect(x, y, w, h);

      ctx.restore();

      // Crisp anime/manhwa panel border
      ctx.save();
      ctx.strokeStyle = "rgba(255,255,255,0.22)";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, 26);
      ctx.stroke();
      ctx.restore();
    }

    function drawParticles(theme, timeSec, shotIndex) {
      const count = theme.fxMode === "snow" ? 36 : 24;
      ctx.save();
      for (let i = 0; i < count; i++) {
        const seed = i * 97.3 + shotIndex * 31.7;
        const speedY = theme.fxMode === "embers" ? -190 - (i % 5) * 45 : 140 + (i % 5) * 38;
        const rawY = ((timeSec * speedY + seed * 13) % (H + 120) + (H + 120)) % (H + 120) - 60;
        const driftX =
          theme.fxMode === "snow"
            ? Math.sin(timeSec * 1.8 + seed) * 58 + ((seed * 19) % W)
            : Math.cos(timeSec * 2.4 + seed) * 42 + ((seed * 23) % W);
        const px = ((driftX % W) + W) % W;
        const radius = 2.2 + (i % 4) * 1.4;

        ctx.fillStyle = theme.particleColor;
        ctx.beginPath();
        ctx.arc(px, rawY, radius, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }

    function drawTopHud(shot, theme, scriptData) {
      const seriesTag = String(
        shot?.issue_tag ||
          `${scriptData?.series_name || "THE MANHWA VAULT"} • ${scriptData?.year || "LORE"}`
      ).toUpperCase();
      const headline = String(shot?.headline || scriptData?.topic || "").toUpperCase();

      ctx.save();
      ctx.fillStyle = "rgba(5, 10, 22, 0.84)";
      ctx.strokeStyle = theme.primary + "99";
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.roundRect(54, 68, W - 108, 56, 12);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = theme.secondary;
      ctx.font = "800 24px 'Arial Black', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(seriesTag.slice(0, 52), W / 2, 97);

      if (headline) {
        ctx.fillStyle = "#ffffff";
        ctx.font = "900 42px Impact, 'Arial Black', sans-serif";
        ctx.shadowColor = "rgba(0,0,0,0.9)";
        ctx.shadowBlur = 12;
        const hLines = wrapLines(ctx, headline, W - 110, 2);
        hLines.forEach((line, idx) => {
          ctx.fillText(line, W / 2, 168 + idx * 48);
        });
      }
      ctx.restore();
    }

    function drawSubtitleBox(lineText, theme, timeSec) {
      const text = String(lineText || "").trim();
      if (!text) return;

      ctx.save();
      const boxW = W - 96;
      const boxX = 48;
      const boxY = 1480;
      const boxH = 260;

      ctx.fillStyle = "rgba(4, 8, 18, 0.86)";
      ctx.strokeStyle = theme.primary + "aa";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.roundRect(boxX, boxY, boxW, boxH, 22);
      ctx.fill();
      ctx.stroke();

      // Left accent bar
      ctx.fillStyle = theme.secondary;
      ctx.fillRect(boxX, boxY + 22, 10, boxH - 44);

      ctx.font = "800 42px 'Segoe UI', Arial, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#f8fafc";
      ctx.shadowColor = "rgba(0, 0, 0, 0.95)";
      ctx.shadowBlur = 10;

      const wrapped = wrapLines(ctx, text, boxW - 76, 4);
      const lineHeight = 52;
      const startY = boxY + boxH / 2 - ((wrapped.length - 1) * lineHeight) / 2 + Math.sin(timeSec * 8) * 1.2;
      wrapped.forEach((ln, i) => {
        ctx.fillText(ln, W / 2 + 6, startY + i * lineHeight);
      });
      ctx.restore();
    }

    function drawSfxStamp(sfxWord, theme, localProgress) {
      const sfx = String(sfxWord || "").trim().toUpperCase();
      if (!sfx) return;

      const pop = Math.sin(clamp(localProgress * 2.2, 0, Math.PI));
      if (pop <= 0.05) return;

      ctx.save();
      ctx.translate(W - 220, 320);
      ctx.rotate(-0.14);
      ctx.scale(0.85 + pop * 0.25, 0.85 + pop * 0.25);

      ctx.fillStyle = theme.secondary;
      ctx.strokeStyle = "#050811";
      ctx.lineWidth = 6;
      ctx.font = "900 54px Impact, 'Arial Black', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.strokeText(sfx, 0, 0);
      ctx.fillText(sfx, 0, 0);
      ctx.restore();
    }

    function renderFrameToCanvas({
      scriptData,
      linesData,
      manifestData,
      imagesMap,
      timeSec,
      fps = 60,
      allowPlaceholder = false
    }) {
      const t = Math.max(0, Number(timeSec) || 0);
      const theme = getTheme(scriptData?.arc_theme);
      const shots = Array.isArray(scriptData?.shots) ? scriptData.shots : [];
      const lineItems = Array.isArray(linesData?.lines) ? linesData.lines : [];

      let activeShotIndex = 0;
      let activeLineText = "";
      let localProgress = 0;

      if (lineItems.length > 0) {
        const totalDur = Number(linesData?.total_duration || 0) || Math.max(8, lineItems.length * 4);
        const clampedT = Math.min(t, totalDur);
        let foundIdx = lineItems.length - 1;
        for (let i = 0; i < lineItems.length; i++) {
          const st = Number(lineItems[i]?.start ?? (i * totalDur) / lineItems.length);
          const en = Number(lineItems[i]?.end ?? ((i + 1) * totalDur) / lineItems.length);
          if (clampedT >= st && clampedT <= en) {
            foundIdx = i;
            const span = Math.max(0.05, en - st);
            localProgress = clamp((clampedT - st) / span, 0, 1);
            break;
          }
        }
        activeShotIndex = foundIdx;
        activeLineText = lineItems[foundIdx]?.text || scriptData?.lines?.[foundIdx] || "";
      } else {
        const count = Math.max(1, shots.length || scriptData?.lines?.length || 1);
        const perShot = 4.5;
        activeShotIndex = Math.floor(t / perShot) % count;
        localProgress = clamp((t % perShot) / perShot, 0, 1);
        activeLineText = scriptData?.lines?.[activeShotIndex] || "";
      }

      const shot = shots[activeShotIndex] || {
        preset: "panelAction",
        character_key: scriptData?.lead_character_key || "zhang_yi",
        headline: scriptData?.topic || "",
        issue_tag: scriptData?.series_name || "THE MANHWA VAULT",
        sfx_word: ""
      };

      let shakeX = 0;
      let shakeY = 0;
      if (localProgress < 0.14 && (shot.preset === "comicSplash" || shot.preset === "characterClash")) {
        const mag = (1 - localProgress / 0.14) * 10;
        shakeX = Math.sin(t * 65) * mag;
        shakeY = Math.cos(t * 73) * mag;
      }

      ctx.save();
      ctx.translate(shakeX, shakeY);

      drawAnimeBackdrop(theme, t, activeShotIndex, shot.preset);

      const shotScene = Array.isArray(manifestData?.shot_scenes)
        ? manifestData.shot_scenes.find((s) => Number(s.shot_index) === activeShotIndex)
        : null;
      const charKey = shot.character_key || scriptData?.lead_character_key || "zhang_yi";
      const charInfo = manifestData?.characters?.[charKey];
      const chosenPath =
        shotScene?.image_path ||
        charInfo?.variant_paths?.[activeShotIndex % Math.max(1, (charInfo?.variant_paths || []).length)] ||
        charInfo?.primary_path ||
        "";

      const mainImg = imagesMap.get(chosenPath) || imagesMap.get(charInfo?.primary_path) || null;

      if (shot.preset === "characterClash" && shot.secondary_character_key) {
        const secInfo = manifestData?.characters?.[shot.secondary_character_key];
        const secPath = secInfo?.primary_path || chosenPath;
        const secImg = imagesMap.get(secPath) || mainImg;
        drawSceneImageCover(
          mainImg,
          { x: 54, y: 270, w: W - 108, h: 560 },
          t,
          activeShotIndex,
          localProgress,
          shot.preset
        );
        drawSceneImageCover(
          secImg,
          { x: 54, y: 855, w: W - 108, h: 560 },
          t + 0.7,
          activeShotIndex + 1,
          localProgress,
          shot.preset
        );
      } else {
        drawSceneImageCover(
          mainImg,
          { x: 54, y: 270, w: W - 108, h: 1145 },
          t,
          activeShotIndex,
          localProgress,
          shot.preset
        );
      }

      drawParticles(theme, t, activeShotIndex);
      drawTopHud(shot, theme, scriptData);
      drawSfxStamp(shot.sfx_word, theme, localProgress);
      drawSubtitleBox(activeLineText, theme, t);

      // Subtle watermark in corner
      ctx.fillStyle = "rgba(255, 255, 255, 0.42)";
      ctx.font = "700 22px 'Arial Black', sans-serif";
      ctx.textAlign = "right";
      ctx.fillText("@ManhwaVaultDaily", W - 56, 1790);

      ctx.restore();
    }

    function renderCoverToJpeg({ scriptData, manifestData, imagesMap }) {
      const theme = getTheme(scriptData?.arc_theme);
      const leadKey = scriptData?.lead_character_key || "zhang_yi";
      const leadInfo = manifestData?.characters?.[leadKey];
      const coverPath =
        manifestData?.cover_path ||
        leadInfo?.variant_paths?.[0] ||
        leadInfo?.primary_path ||
        "";
      const bgImg = imagesMap.get(coverPath) || imagesMap.get(leadInfo?.primary_path) || null;

      ctx.clearRect(0, 0, W, H);
      drawAnimeBackdrop(theme, 1.2, 0, "comicSplash");

      if (bgImg && bgImg.width > 0 && bgImg.height > 0) {
        const scale = Math.max(W / bgImg.width, H / bgImg.height);
        const dw = bgImg.width * scale * 1.06;
        const dh = bgImg.height * scale * 1.06;
        ctx.save();
        ctx.globalAlpha = 0.78;
        ctx.drawImage(bgImg, (W - dw) / 2, (H - dh) / 2, dw, dh);
        ctx.restore();
      }

      // Top and bottom dark gradients so text pops cleanly
      const topGrad = ctx.createLinearGradient(0, 0, 0, 560);
      topGrad.addColorStop(0, "rgba(2, 6, 23, 0.94)");
      topGrad.addColorStop(1, "rgba(2, 6, 23, 0)");
      ctx.fillStyle = topGrad;
      ctx.fillRect(0, 0, W, 560);

      const botGrad = ctx.createLinearGradient(0, 1180, 0, H);
      botGrad.addColorStop(0, "rgba(2, 6, 23, 0)");
      botGrad.addColorStop(1, "rgba(2, 6, 23, 0.96)");
      ctx.fillStyle = botGrad;
      ctx.fillRect(0, 1180, W, H - 1180);

      // Top vault header pill
      ctx.fillStyle = theme.secondary;
      ctx.beginPath();
      ctx.roundRect(140, 110, W - 280, 68, 16);
      ctx.fill();

      ctx.fillStyle = "#040711";
      ctx.font = "900 32px Impact, 'Arial Black', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("THE MANHWA VAULT", W / 2, 145);

      // Bold thumbnail hook in center-lower focal zone
      const hookText = String(
        scriptData?.thumbnail_hook ||
          scriptData?.redacted_stamp ||
          scriptData?.topic ||
          "DARK LORE UNLOCKED"
      ).toUpperCase();

      ctx.font = "900 96px Impact, 'Arial Black', sans-serif";
      const hookLines = wrapLines(ctx, hookText, W - 120, 3);
      const startY = 1360;
      hookLines.forEach((ln, idx) => {
        const y = startY + idx * 110;
        ctx.lineWidth = 16;
        ctx.strokeStyle = "#030712";
        ctx.strokeText(ln, W / 2, y);
        ctx.fillStyle = idx === 0 ? theme.secondary : "#ffffff";
        ctx.fillText(ln, W / 2, y);
      });

      // Series & Part badge at bottom
      const partLabel = `${scriptData?.series_name || "MANHWA VAULT"} • ${scriptData?.part || "PART 1"}`.toUpperCase();
      ctx.fillStyle = "rgba(15, 23, 42, 0.9)";
      ctx.strokeStyle = theme.primary;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.roundRect(70, 1715, W - 140, 74, 14);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = "#f8fafc";
      ctx.font = "800 30px 'Arial Black', sans-serif";
      ctx.fillText(partLabel.slice(0, 44), W / 2, 1753);

      return canvas.toDataURL("image/jpeg", 0.88);
    }

    window.__VAULT_COMPOSITOR__ = {
      renderFrameToCanvas,
      renderCoverToJpeg
    };
  </script>
</body>
</html>

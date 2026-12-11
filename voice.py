import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

DEFAULT_VOICE = os.environ.get("TTS_VOICE", "en-US-AndrewNeural")
DEFAULT_RATE = os.environ.get("TTS_RATE", "+6%")
DEFAULT_PITCH = os.environ.get("TTS_PITCH", "-4Hz")
DEFAULT_FPS = max(24, min(60, int(os.environ.get("RENDER_FPS", "60") or "60")))

BACKUP_EDGE_VOICES = [
    "en-US-GuyNeural",
    "en-US-ChristopherNeural",
    "en-GB-RyanNeural",
]

MIN_TOTAL_DURATION = 34.0
MAX_TOTAL_DURATION = 43.0
TARGET_DURATION = 38.5
SAMPLE_RATE = 48000


def run_cmd(cmd, desc="command"):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{desc} failed (exit {proc.returncode}):\n{proc.stderr.strip()}")
    return proc


def probe_duration(file_path):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(file_path),
    ]
    proc = run_cmd(cmd, f"ffprobe duration ({file_path})")
    val = proc.stdout.strip()
    try:
        return max(0.05, float(val))
    except ValueError as exc:
        raise RuntimeError(f"Invalid duration from ffprobe for {file_path}: {val!r}") from exc


def build_weighted_word_timings(text, speech_start, speech_end):
    words = [w for w in re.split(r"\s+", str(text or "").strip()) if w]
    if not words:
        return []
    span = max(0.2, speech_end - speech_start)
    weights = []
    for w in words:
        alpha_len = len(re.sub(r"[^A-Za-z0-9]", "", w))
        punct_bonus = 1.4 if re.search(r"[.,!?;:—-]$", w) else 0.0
        weights.append(max(2.0, float(alpha_len) + punct_bonus))
    total_w = sum(weights)
    timings = []
    cursor = speech_start
    for w, wt in zip(words, weights):
        dur = span * (wt / total_w)
        timings.append({
            "word": w,
            "start": round(cursor, 4),
            "end": round(cursor + dur, 4),
        })
        cursor += dur
    if timings:
        timings[-1]["end"] = round(speech_end, 4)
    return timings


async def synthesize_line_edge_tts_once(text, out_mp3_path, voice, rate, pitch):
    import edge_tts

    try:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate,
            pitch=pitch,
            boundary="WordBoundary",
        )
    except TypeError:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate,
            pitch=pitch,
        )

    word_events = []
    audio_chunks = bytearray()

    async for chunk in communicate.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            audio_chunks.extend(chunk["data"])
        elif ctype == "WordBoundary":
            offset_sec = float(chunk.get("offset", 0)) / 10_000_000.0
            dur_sec = float(chunk.get("duration", 0)) / 10_000_000.0
            word_text = str(chunk.get("text", "")).strip()
            if word_text:
                word_events.append({
                    "word": word_text,
                    "start": offset_sec,
                    "end": offset_sec + max(0.05, dur_sec),
                })

    if not audio_chunks:
        raise RuntimeError(f"edge-tts returned empty audio for voice={voice}")

    Path(out_mp3_path).write_bytes(bytes(audio_chunks))
    return word_events


def synthesize_line_gtts(text, out_mp3_path):
    from gtts import gTTS

    tts = gTTS(text=text, lang="en", tld="com", slow=False)
    tts.save(str(out_mp3_path))
    if not Path(out_mp3_path).exists() or Path(out_mp3_path).stat().st_size < 100:
        raise RuntimeError("gTTS returned empty audio")
    return []


def synthesize_line_espeak(text, out_wav_path):
    espeak_bin = shutil.which("espeak-ng") or shutil.which("espeak")
    if not espeak_bin:
        raise RuntimeError("espeak-ng/espeak not installed")
    run_cmd([espeak_bin, "-v", "en-us", "-s", "168", "-w", str(out_wav_path), text], "espeak TTS")
    return []


async def synthesize_line_resilient(text, temp_dir, idx, voice, rate, pitch, target_dur):
    raw_mp3 = temp_dir / f"raw_{idx}.mp3"
    voices_to_try = [voice] + [v for v in BACKUP_EDGE_VOICES if v != voice]

    # Tier 1: edge-tts with retries and backup voices
    last_err = None
    for v_name in voices_to_try[:2]:
        for attempt in range(1, 3):
            try:
                words = await asyncio.wait_for(
                    synthesize_line_edge_tts_once(text, raw_mp3, v_name, rate, pitch),
                    timeout=25.0,
                )
                return raw_mp3, words, f"edge-tts:{v_name}"
            except Exception as exc:
                last_err = exc
                print(
                    f"[voice.py] WARN line {idx} edge-tts ({v_name}, attempt {attempt}) failed: {exc}",
                    flush=True,
                )
                await asyncio.sleep(1.5 * attempt)

    # Tier 2: gTTS fallback (real English voice, immune to edge-tts IP blocks)
    try:
        words = synthesize_line_gtts(text, raw_mp3)
        print(f"[voice.py] INFO line {idx} synthesized via gTTS fallback", flush=True)
        return raw_mp3, words, "gtts"
    except Exception as exc:
        print(f"[voice.py] WARN line {idx} gTTS fallback failed: {exc}", flush=True)

    # Tier 3: espeak-ng fallback if available on runner
    raw_espeak = temp_dir / f"espeak_{idx}.wav"
    try:
        words = synthesize_line_espeak(text, raw_espeak)
        print(f"[voice.py] INFO line {idx} synthesized via espeak fallback", flush=True)
        return raw_espeak, words, "espeak"
    except Exception as exc:
        print(f"[voice.py] WARN line {idx} espeak fallback failed: {exc}", flush=True)

    # Tier 4: Synthetic safety net so pipeline never crashes
    print(f"[voice.py] WARN line {idx} falling back to synthetic pulse (last edge err: {last_err})", flush=True)
    raw_syn = temp_dir / f"syn_{idx}.wav"
    _, words = synthesize_line_synthetic(text, raw_syn, target_dur, idx)
    return raw_syn, words, "synthetic-fallback"


def trim_line_audio_and_align_words(raw_path, trimmed_wav_path, raw_words, line_text):
    lead_trim = 0.0
    if raw_words and raw_words[0]["start"] > 0.065:
        lead_trim = max(0.0, raw_words[0]["start"] - 0.03)

    cmd = ["ffmpeg", "-y"]
    if lead_trim > 0.005:
        cmd.extend(["-ss", f"{lead_trim:.4f}"])
    cmd.extend([
        "-i",
        str(raw_path),
        "-af",
        "areverse,silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB,areverse,apad=pad_dur=0.03,aformat=sample_rates=48000:channel_layouts=stereo",
        "-c:a",
        "pcm_s16le",
        str(trimmed_wav_path),
    ])

    try:
        run_cmd(cmd, f"trim line audio {raw_path}")
        trimmed_dur = probe_duration(trimmed_wav_path)
        if trimmed_dur < 0.12:
            raise RuntimeError(f"Trimmed clip too short ({trimmed_dur:.3f}s)")
    except Exception as exc:
        print(f"[voice.py] WARN trim failed ({exc}); using raw normalized audio", flush=True)
        lead_trim = 0.0
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_path),
                "-af",
                "apad=pad_dur=0.03,aformat=sample_rates=48000:channel_layouts=stereo",
                "-c:a",
                "pcm_s16le",
                str(trimmed_wav_path),
            ],
            f"normalize raw audio {raw_path}",
        )
        trimmed_dur = probe_duration(trimmed_wav_path)

    aligned_words = []
    if raw_words:
        for w in raw_words:
            s = max(0.0, w["start"] - lead_trim)
            e = min(trimmed_dur, max(s + 0.05, w["end"] - lead_trim))
            if s < trimmed_dur:
                aligned_words.append({
                    "word": w["word"],
                    "start": round(s, 4),
                    "end": round(e, 4),
                })

    if not aligned_words:
        speech_end = max(0.25, trimmed_dur - 0.03)
        aligned_words = build_weighted_word_timings(line_text, 0.02, speech_end)

    return trimmed_dur, aligned_words


def synthesize_line_synthetic(text, out_wav_path, target_line_dur, line_idx):
    freq_base = 135 + (line_idx % 3) * 12
    expr = (
        f"0.16*sin(2*PI*{freq_base}*t)"
        f"+0.08*sin(2*PI*{freq_base * 2}*t)"
        f"*(0.65+0.35*sin(2*PI*3.6*t))"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"aevalsrc={expr}:s={SAMPLE_RATE}:d={target_line_dur:.4f}",
        "-af",
        f"afade=t=in:st=0:d=0.03,afade=t=out:st={max(0.05, target_line_dur - 0.04):.4f}:d=0.03,aformat=sample_rates=48000:channel_layouts=stereo",
        "-c:a",
        "pcm_s16le",
        str(out_wav_path),
    ]
    run_cmd(cmd, f"synthetic line {line_idx}")
    dur = probe_duration(out_wav_path)
    words = build_weighted_word_timings(text, 0.03, max(0.2, dur - 0.03))
    return dur, words


def build_atempo_chain(factor):
    filters = []
    remaining = float(factor)
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if abs(remaining - 1.0) > 0.002:
        filters.append(f"atempo={remaining:.6f}")
    return ",".join(filters) if filters else "anull"


def choose_interline_gap(line_idx, total_lines, shot_preset):
    if line_idx >= total_lines - 1:
        return 0.0
    # 0.36s dramatic dead-silence beat right before the Mid-Video Re-Hook
    if total_lines >= 5 and line_idx == (total_lines // 2) - 1:
        return 0.36
    if line_idx == 0:
        return 0.045
    if shot_preset in ("characterClash", "cliffhangerPanel", "cosmicReveal"):
        return 0.06
    return 0.035


def master_broadcast_audio(
    voice_concat_wav,
    out_m4a_path,
    total_duration,
    shot_starts,
    cliffhanger_start,
    rehook_start,
    temp_dir,
):
    voice_master_wav = temp_dir / "voice_master.wav"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(voice_concat_wav),
            "-af",
            (
                "highpass=f=80,"
                "acompressor=threshold=-18dB:ratio=3:attack=8:release=120:makeup=4dB,"
                "loudnorm=I=-14:TP=-1.5:LRA=6,"
                "aformat=sample_rates=48000:channel_layouts=stereo"
            ),
            "-c:a",
            "pcm_s16le",
            str(voice_master_wav),
        ],
        "voice broadcast chain",
    )

    bed_wav = temp_dir / "tension_bed.wav"
    fade_out_start = max(1.0, total_duration - 1.2)
    bed_expr = (
        "0.22*sin(2*PI*55*t)*(0.75+0.25*sin(2*PI*1.6*t))"
        "+0.12*sin(2*PI*82.41*t)*(0.7+0.3*sin(2*PI*0.4*t))"
        "+0.06*sin(2*PI*110*t)*(0.5+0.5*sin(2*PI*3.2*t))"
    )
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc={bed_expr}:s={SAMPLE_RATE}:d={total_duration:.4f}",
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=brown:seed=616:r={SAMPLE_RATE}:d={total_duration:.4f}",
            "-filter_complex",
            (
                "[0:a]lowpass=f=320,volume=0.35[drone];"
                "[1:a]bandpass=f=240:w=180,volume=0.22[tex];"
                "[drone][tex]amix=inputs=2:normalize=0,"
                f"afade=t=in:st=0:d=0.45,afade=t=out:st={fade_out_start:.4f}:d=1.1,"
                "aformat=sample_rates=48000:channel_layouts=stereo[bed]"
            ),
            "-map",
            "[bed]",
            "-c:a",
            "pcm_s16le",
            str(bed_wav),
        ],
        "synthesize tension bed",
    )

    hook_drop_wav = temp_dir / "sfx_hook_drop.wav"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=0.75*sin(2*PI*(115*exp(-2.8*t)+36)*t)*exp(-4.2*t):s={SAMPLE_RATE}:d=0.48",
            "-af",
            "lowpass=f=220,afade=t=in:st=0:d=0.01,afade=t=out:st=0.32:d=0.16,aformat=sample_rates=48000:channel_layouts=stereo",
            "-c:a",
            "pcm_s16le",
            str(hook_drop_wav),
        ],
        "synthesize hook drop SFX",
    )

    # Deep double-thump heartbeat ("lub-dub") for the 0.36s dead-silence twist moment
    heartbeat_wav = temp_dir / "sfx_heartbeat.wav"
    hb_expr = (
        "0.65*sin(2*PI*58*(t-0.02))*exp(-24*(t-0.02))*((t-0.02+abs(t-0.02))/(2*abs(t-0.02)+0.0001))"
        "+0.92*sin(2*PI*46*(t-0.17))*exp(-19*(t-0.17))*((t-0.17+abs(t-0.17))/(2*abs(t-0.17)+0.0001))"
    )
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc={hb_expr}:s={SAMPLE_RATE}:d=0.38",
            "-af",
            "lowpass=f=160,afade=t=in:st=0:d=0.01,afade=t=out:st=0.30:d=0.08,aformat=sample_rates=48000:channel_layouts=stereo",
            "-c:a",
            "pcm_s16le",
            str(heartbeat_wav),
        ],
        "synthesize heartbeat SFX",
    )

    whoosh_wav = temp_dir / "sfx_whoosh.wav"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=pink:seed=1963:r={SAMPLE_RATE}:d=0.26",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=0.45*sin(2*PI*72*t)*exp(-14*t):s={SAMPLE_RATE}:d=0.26",
            "-filter_complex",
            (
                "[0:a]bandpass=f=480:w=420,afade=t=in:st=0:d=0.05,afade=t=out:st=0.10:d=0.16,volume=0.32[w];"
                "[1:a]lowpass=f=180,volume=0.42[t];"
                "[w][t]amix=inputs=2:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[sfx]"
            ),
            "-map",
            "[sfx]",
            "-c:a",
            "pcm_s16le",
            str(whoosh_wav),
        ],
        "synthesize whoosh thump SFX",
    )

    riser_dur = min(1.8, max(0.6, cliffhanger_start))
    riser_start = max(0.0, cliffhanger_start - riser_dur)
    riser_wav = temp_dir / "sfx_riser.wav"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=white:seed=2005:r={SAMPLE_RATE}:d={riser_dur:.4f}",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=0.35*sin(2*PI*(65+95*(t/{riser_dur:.4f}))*t)*(t/{riser_dur:.4f}):s={SAMPLE_RATE}:d={riser_dur:.4f}",
            "-filter_complex",
            (
                "[0:a]bandpass=f=650:w=500,volume=0.16[noise];"
                "[1:a]lowpass=f=400,volume=0.28[tone];"
                f"[noise][tone]amix=inputs=2:normalize=0,afade=t=in:st=0:d={riser_dur*0.7:.4f},afade=t=out:st={max(0.05, riser_dur-0.12):.4f}:d=0.12,aformat=sample_rates=48000:channel_layouts=stereo[riser]"
            ),
            "-map",
            "[riser]",
            "-c:a",
            "pcm_s16le",
            str(riser_wav),
        ],
        "synthesize cliffhanger riser SFX",
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(voice_master_wav),
        "-i",
        str(bed_wav),
        "-i",
        str(hook_drop_wav),
        "-i",
        str(riser_wav),
        "-i",
        str(heartbeat_wav),
    ]

    # Skip whoosh right on the rehook cut so the dead-silence + heartbeat hits cleanly
    transition_times = [
        t for t in shot_starts[1:]
        if 0.7 < t < total_duration - 0.5
        and (rehook_start is None or abs(t - rehook_start) > 0.25)
    ]
    if len(transition_times) > 6:
        step = len(transition_times) / 6.0
        transition_times = [transition_times[int(i * step)] for i in range(6)]

    for _ in transition_times:
        cmd.extend(["-i", str(whoosh_wav)])

    filter_parts = [
        f"anullsrc=r={SAMPLE_RATE}:cl=stereo:d={total_duration:.4f}[silence]",
        "[2:a]adelay=150|150,volume=0.48[hook]",
        f"[3:a]adelay={int(round(riser_start * 1000))}|{int(round(riser_start * 1000))},volume=0.38[riser]",
    ]
    sfx_labels = ["[silence]", "[hook]", "[riser]"]

    if rehook_start is not None and rehook_start > 1.0:
        hb_ms = max(0, int(round((rehook_start - 0.36) * 1000)))
        filter_parts.append(f"[4:a]adelay={hb_ms}|{hb_ms},volume=0.82[hb]")
        sfx_labels.append("[hb]")

    for idx, t_sec in enumerate(transition_times):
        input_idx = 5 + idx
        ms = max(0, int(round((t_sec - 0.06) * 1000)))
        lbl = f"[wh{idx}]"
        filter_parts.append(f"[{input_idx}:a]adelay={ms}|{ms},volume=0.32{lbl}")
        sfx_labels.append(lbl)

    filter_parts.append(
        "".join(sfx_labels) + f"amix=inputs={len(sfx_labels)}:normalize=0:dropout_transition=0[sfxbus]"
    )
    filter_parts.append("[0:a]asplit=2[v_sc][v_mix]")

    if rehook_start is not None and rehook_start > 1.0:
        mute_s = max(0.0, rehook_start - 0.36)
        mute_e = rehook_start + 0.02
        filter_parts.append(
            "[1:a][v_sc]sidechaincompress=threshold=0.018:ratio=7:attack=12:release=260:makeup=1[bed_sc]"
        )
        filter_parts.append(
            f"[bed_sc]volume=volume=0:enable='between(t,{mute_s:.4f},{mute_e:.4f})'[bed_ducked]"
        )
    else:
        filter_parts.append(
            "[1:a][v_sc]sidechaincompress=threshold=0.018:ratio=7:attack=12:release=260:makeup=1[bed_ducked]"
        )

    filter_parts.append(
        "[v_mix][bed_ducked][sfxbus]amix=inputs=3:normalize=0:dropout_transition=0,"
        "alimiter=limit=0.89:attack=3:release=50,"
        "aformat=sample_rates=48000:channel_layouts=stereo[final]"
    )

    Path(out_m4a_path).parent.mkdir(parents=True, exist_ok=True)
    cmd.extend([
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[final]",
        "-t",
        f"{total_duration:.4f}",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out_m4a_path),
    ])
    run_cmd(cmd, "final audio mastering")


async def build_voiceover_and_mix(
    script_path,
    out_audio_path,
    out_lines_path,
    synthetic=False,
    voice=DEFAULT_VOICE,
    rate=DEFAULT_RATE,
    pitch=DEFAULT_PITCH,
):
    script_data = json.loads(Path(script_path).read_text(encoding="utf-8"))
    lines = script_data.get("lines") or []
    shots = script_data.get("shots") or []
    if not lines:
        raise ValueError("script.json contains no lines")

    with tempfile.TemporaryDirectory(prefix="e616_voice_") as tmp:
        temp_dir = Path(tmp)
        raw_line_clips = []
        engines_used = set()
        total_words = sum(max(1, len(re.split(r"\s+", str(l).strip()))) for l in lines)
        synthetic_word_dur = (TARGET_DURATION - 0.85) / max(1, total_words)

        for idx, line_text in enumerate(lines):
            text = str(line_text).strip()
            trimmed_wav = temp_dir / f"trimmed_{idx}.wav"
            w_count = max(1, len(re.split(r"\s+", text)))
            target_dur = max(1.6, w_count * synthetic_word_dur)

            if synthetic:
                dur, words = synthesize_line_synthetic(text, trimmed_wav, target_dur, idx)
                engines_used.add("synthetic-offline")
            else:
                raw_audio, raw_words, engine_name = await synthesize_line_resilient(
                    text, temp_dir, idx, voice, rate, pitch, target_dur
                )
                engines_used.add(engine_name)
                dur, words = trim_line_audio_and_align_words(raw_audio, trimmed_wav, raw_words, text)

            raw_line_clips.append({
                "index": idx,
                "text": text,
                "wav": trimmed_wav,
                "duration": dur,
                "words": words,
            })

        gaps = []
        for idx in range(len(raw_line_clips)):
            preset = shots[idx].get("preset", "panelAction") if idx < len(shots) else "panelAction"
            gaps.append(choose_interline_gap(idx, len(raw_line_clips), preset))

        opener_pad = 0.14
        tail_pad = 0.35
        speech_sum = sum(c["duration"] for c in raw_line_clips)
        gap_sum = sum(gaps)
        unscaled_total = opener_pad + speech_sum + gap_sum + tail_pad

        speed_factor = 1.0
        if unscaled_total > MAX_TOTAL_DURATION:
            avail_speech_and_gaps = MAX_TOTAL_DURATION - 0.55 - opener_pad - tail_pad
            speed_factor = max(1.0, (speech_sum + gap_sum) / max(10.0, avail_speech_and_gaps))
        elif unscaled_total < MIN_TOTAL_DURATION:
            extra_needed = MIN_TOTAL_DURATION - unscaled_total + 0.6
            if extra_needed <= 1.2:
                tail_pad += extra_needed
            else:
                tail_pad += 0.9
                remaining_target = MIN_TOTAL_DURATION + 0.5 - opener_pad - tail_pad
                speed_factor = max(0.84, (speech_sum + gap_sum) / max(10.0, remaining_target))

        timeline_lines = []
        cursor = opener_pad
        concat_inputs = []

        opener_wav = temp_dir / "opener_silence.wav"
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r={SAMPLE_RATE}:cl=stereo:d={opener_pad:.4f}",
                "-c:a",
                "pcm_s16le",
                str(opener_wav),
            ],
            "opener silence",
        )
        concat_inputs.append(opener_wav)

        for idx, clip in enumerate(raw_line_clips):
            final_clip_wav = clip["wav"]
            if abs(speed_factor - 1.0) > 0.005:
                scaled_wav = temp_dir / f"scaled_{idx}.wav"
                atempo_str = build_atempo_chain(speed_factor)
                run_cmd(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(clip["wav"]),
                        "-af",
                        f"{atempo_str},aformat=sample_rates=48000:channel_layouts=stereo",
                        "-c:a",
                        "pcm_s16le",
                        str(scaled_wav),
                    ],
                    f"tempo fit clip {idx}",
                )
                final_clip_wav = scaled_wav
                actual_dur = probe_duration(final_clip_wav)
                ratio = actual_dur / max(0.05, clip["duration"])
            else:
                actual_dur = clip["duration"]
                ratio = 1.0

            line_start = cursor
            line_end = cursor + actual_dur
            abs_words = []
            for w in clip["words"]:
                ws = line_start + w["start"] * ratio
                we = min(line_end, line_start + w["end"] * ratio)
                abs_words.append({
                    "word": w["word"],
                    "start": round(ws, 4),
                    "end": round(max(ws + 0.04, we), 4),
                })

            timeline_lines.append({
                "lineIndex": idx,
                "text": clip["text"],
                "start": round(line_start, 4),
                "end": round(line_end, 4),
                "duration": round(actual_dur, 4),
                "words": abs_words,
            })

            concat_inputs.append(final_clip_wav)
            cursor = line_end

            gap_sec = gaps[idx]
            if gap_sec > 0.005:
                gap_wav = temp_dir / f"gap_{idx}.wav"
                run_cmd(
                    [
                        "ffmpeg",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"anullsrc=r={SAMPLE_RATE}:cl=stereo:d={gap_sec:.4f}",
                        "-c:a",
                        "pcm_s16le",
                        str(gap_wav),
                    ],
                    f"gap silence {idx}",
                )
                concat_inputs.append(gap_wav)
                cursor += gap_sec

        projected_total = cursor + tail_pad
        if projected_total < MIN_TOTAL_DURATION:
            tail_pad += MIN_TOTAL_DURATION - projected_total + 0.25
        elif projected_total > MAX_TOTAL_DURATION:
            tail_pad = max(0.15, MAX_TOTAL_DURATION - cursor - 0.05)

        tail_wav = temp_dir / "tail_silence.wav"
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r={SAMPLE_RATE}:cl=stereo:d={tail_pad:.4f}",
                "-c:a",
                "pcm_s16le",
                str(tail_wav),
            ],
            "tail silence",
        )
        concat_inputs.append(tail_wav)

        concat_list = temp_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.as_posix()}'" for p in concat_inputs),
            encoding="utf-8",
        )
        voice_concat_wav = temp_dir / "voice_concat.wav"
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c:a",
                "pcm_s16le",
                str(voice_concat_wav),
            ],
            "concatenate voiceover clips",
        )

        total_duration = probe_duration(voice_concat_wav)
        total_duration = max(MIN_TOTAL_DURATION, min(MAX_TOTAL_DURATION, total_duration))

        shot_starts = [l["start"] for l in timeline_lines]
        cliffhanger_start = timeline_lines[-1]["start"]
        rehook_start = timeline_lines[len(timeline_lines) // 2]["start"] if len(timeline_lines) >= 5 else None

        master_broadcast_audio(
            voice_concat_wav=voice_concat_wav,
            out_m4a_path=Path(out_audio_path),
            total_duration=total_duration,
            shot_starts=shot_starts,
            cliffhanger_start=cliffhanger_start,
            rehook_start=rehook_start,
            temp_dir=temp_dir,
        )

        final_audio_dur = probe_duration(out_audio_path)
        payload = {
            "voice": ",".join(sorted(engines_used)) if engines_used else voice,
            "rate": rate,
            "pitch": pitch,
            "synthetic": bool(synthetic),
            "fps": DEFAULT_FPS,
            "total_duration": round(final_audio_dur, 4),
            "lines": timeline_lines,
        }
        Path(out_lines_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_lines_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")

        return payload


def main():
    parser = argparse.ArgumentParser(description="The Manhwa Vault Voiceover & Broadcast Mastering")
    parser.add_argument("--script", default="data/script.json", help="Input script.json path")
    parser.add_argument("--out-audio", default="audio/mix.m4a", help="Output mastered audio path")
    parser.add_argument("--out-lines", default="data/lines.json", help="Output word-timed lines.json path")
    parser.add_argument("--synthetic", action="store_true", help="Use offline synthetic audio for CI smoke tests")
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--rate", default=DEFAULT_RATE)
    parser.add_argument("--pitch", default=DEFAULT_PITCH)
    args = parser.parse_args()

    payload = asyncio.run(
        build_voiceover_and_mix(
            script_path=args.script,
            out_audio_path=args.out_audio,
            out_lines_path=args.out_lines,
            synthetic=args.synthetic,
            voice=args.voice,
            rate=args.rate,
            pitch=args.pitch,
        )
    )
    print(
        f"[voice.py] Mastered {payload['total_duration']:.2f}s audio -> {args.out_audio} "
        f"({len(payload['lines'])} lines, engine={payload['voice']})",
        flush=True,
    )


if __name__ == "__main__":
    main()

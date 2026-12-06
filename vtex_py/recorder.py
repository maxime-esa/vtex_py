"""Animation recorder for Minitel / MultiM Videotex playback.

Renders a MultiMProgram (multi-page ^DESSIN animation or single .VDT page)
into a single animated file:
  - Animated GIF  (.gif)  — lossless 8-color indexed palette via Pillow
  - Animated WebP (.webp) — lossless WebP animation via Pillow
  - Animated PNG  (.apng) — lossless APNG via Pillow
  - Video MP4/WebM (.mp4, .webm) — via ffmpeg if installed on PATH
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .emulm2 import EmulM2
from .fonts import PALETTE_COLOR, PALETTE_GREY
from .multim import MultiMProgram
from .screen import NATIVE_H, NATIVE_W, render_screen_indexed
from .vdtdisp import VDispScreen

SUPPORTED_PILLOW_EXTS = frozenset({".gif", ".webp", ".apng"})
SUPPORTED_FFMPEG_EXTS = frozenset({".mp4", ".webm"})


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def pillow_available() -> bool:
    try:
        import PIL.Image  # noqa: F401

        return True
    except ImportError:
        return False


@dataclass
class RecordOptions:
    """Configuration for recording a Minitel / MultiM animation."""

    speed: str = "4800"        # "1200", "4800", or "slideshow"
    grey_mode: bool = True
    scale: int = 2             # 1 => 320x250, 2 => 640x500
    fps: int = 20              # Sampling rate for streaming modes (50ms tick at 20fps)
    blink_enabled: bool = True
    reveal_masked: bool = False
    loop: bool = True
    end_hold_ms: int = 2000


@dataclass
class RecordResult:
    """Summary returned after saving a recording."""

    output_path: Path
    frame_count: int
    duration_ms: int
    file_size: int


ProgressCallback = Callable[[int, int], bool]


def _capture_frames(
    program: MultiMProgram,
    opts: RecordOptions,
    progress_cb: Optional[ProgressCallback] = None,
) -> tuple[list[bytes], list[int]]:
    """Simulate playback of `program` and return deduplicated (indexed_frames, durations_ms)."""
    vdisp = VDispScreen(use_drcs=True)
    emul = EmulM2(vdisp)
    emul.reset_full()

    buf = bytearray(NATIVE_W * NATIVE_H)
    frames: list[bytes] = []
    durations: list[int] = []
    elapsed_ms = 0

    fps = max(5, min(50, opts.fps))
    tick_ms = max(20, int(round(1000 / fps)))
    # Quantize tick_ms to multiples of 10ms for exact GIF timing
    tick_ms = max(20, (tick_ms // 10) * 10)

    def push_frame(dur_ms: int) -> None:
        nonlocal elapsed_ms
        if dur_ms <= 0:
            return
        blink_phase = opts.blink_enabled and ((elapsed_ms // 500) % 2 == 1)
        render_screen_indexed(
            emul,
            buf,
            blink_enabled=opts.blink_enabled,
            blink_phase=blink_phase,
            reveal_masked=opts.reveal_masked,
            show_cursor=False,
            cursor_phase=False,
        )
        snap = bytes(buf)
        if frames and frames[-1] == snap:
            durations[-1] += dur_ms
        else:
            frames.append(snap)
            durations.append(dur_ms)
        elapsed_ms += dur_ms

    def push_hold(total_ms: int) -> None:
        if total_ms <= 0:
            return
        if not opts.blink_enabled:
            push_frame(total_ms)
            return
        # Step in chunks aligned to 500ms blink phase boundaries so blinking animates smoothly
        rem = total_ms
        while rem > 0:
            to_next_blink = 500 - (elapsed_ms % 500)
            step = min(rem, to_next_blink)
            push_frame(step)
            rem -= step

    total_bytes = max(1, program.total_bytes)
    done_bytes = 0

    if opts.speed == "slideshow":
        bytes_per_sec = 0.0  # instant per MultiM frame
    else:
        try:
            baud = float(opts.speed)
            if baud <= 0:
                raise ValueError
            bytes_per_sec = baud / 10.0  # 10 bits/byte (1 start + 7 data + parity + 1 stop)
        except ValueError as exc:
            raise ValueError(
                f"Vitesse invalide '{opts.speed}' (attendu : un débit en bauds ex. 300, 600, 1200, 4800, ou 'slideshow')"
            ) from exc

    num_prog_frames = len(program.frames)

    for idx, fr in enumerate(program.frames):
        data = fr.data
        if bytes_per_sec <= 0.0:
            # Slideshow mode: render full MultiM frame instantaneously
            emul.emul_bytes(data)
            done_bytes += len(data)
            if progress_cb is not None and not progress_cb(done_bytes, total_bytes):
                raise InterruptedError("Enregistrement annulé")
        else:
            # Streaming mode: feed bytes incrementally at target baud rate
            pos = 0
            n = len(data)
            accum = 0.0
            step_bytes_float = bytes_per_sec * (tick_ms / 1000.0)
            while pos < n:
                accum += step_bytes_float
                take = int(accum)
                if take > 0:
                    accum -= take
                    end = min(n, pos + take)
                    emul.emul_bytes(data[pos:end])
                    done_bytes += end - pos
                    pos = end
                push_frame(tick_ms)
                if progress_cb is not None and not progress_cb(done_bytes, total_bytes):
                    raise InterruptedError("Enregistrement annulé")

        # Inter-frame pause / end hold
        if idx + 1 < num_prog_frames:
            next_fr = program.frames[idx + 1]
            if fr.delay_ms > 0:
                pause_ms = fr.delay_ms
            elif not data:
                pause_ms = 60
            elif next_fr.clears_screen:
                pause_ms = 1400 if bytes_per_sec <= 0.0 else 1100
            else:
                pause_ms = 450 if bytes_per_sec <= 0.0 else 180
            push_hold(pause_ms)
        else:
            push_hold(opts.end_hold_ms)

    if not frames:
        push_frame(1000)

    return frames, durations


def _save_pillow(
    output_path: Path,
    indexed_frames: list[bytes],
    durations: list[int],
    opts: RecordOptions,
) -> None:
    from PIL import Image

    ext = output_path.suffix.lower()
    pal = PALETTE_GREY if opts.grey_mode else PALETTE_COLOR
    flat_palette: list[int] = [c for rgb in pal for c in rgb] + [0] * (768 - 24)

    scale = max(1, opts.scale)
    target_size = (NATIVE_W * scale, NATIVE_H * scale)

    pil_frames: list[Image.Image] = []
    for raw in indexed_frames:
        im = Image.frombytes("P", (NATIVE_W, NATIVE_H), raw)
        im.putpalette(flat_palette)
        if scale > 1:
            im = im.resize(target_size, Image.Resampling.NEAREST)
        if ext == ".webp":
            im = im.convert("RGB")
        pil_frames.append(im)

    loop_val = 0 if opts.loop else 1

    if ext == ".gif":
        pil_frames[0].save(
            output_path,
            format="GIF",
            save_all=True,
            append_images=pil_frames[1:],
            duration=durations,
            loop=loop_val,
            optimize=True,
            disposal=1,
        )
    elif ext == ".webp":
        pil_frames[0].save(
            output_path,
            format="WEBP",
            save_all=True,
            append_images=pil_frames[1:],
            duration=durations,
            loop=loop_val,
            lossless=True,
            method=4,
        )
    elif ext == ".apng":
        pil_frames[0].save(
            output_path,
            format="PNG",
            save_all=True,
            append_images=pil_frames[1:],
            duration=durations,
            loop=loop_val,
        )
    else:
        raise ValueError(f"Format non supporté : {ext}")


def _save_ffmpeg(
    output_path: Path,
    indexed_frames: list[bytes],
    durations: list[int],
    opts: RecordOptions,
) -> None:
    from PIL import Image

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        raise RuntimeError(
            "ffmpeg est introuvable dans PATH. Utilisez .gif, .webp ou .apng, ou installez ffmpeg."
        )

    pal = PALETTE_GREY if opts.grey_mode else PALETTE_COLOR
    flat_palette: list[int] = [c for rgb in pal for c in rgb] + [0] * (768 - 24)

    scale = max(1, opts.scale)
    w, h = NATIVE_W * scale, NATIVE_H * scale
    out_fps = max(10, min(50, opts.fps))
    frame_ms = 1000.0 / out_fps

    ext = output_path.suffix.lower()
    if ext == ".mp4":
        codec_args = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
    elif ext == ".webm":
        codec_args = ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p", "-b:v", "0", "-crf", "24"]
    else:
        raise ValueError(f"Format vidéo non supporté : {ext}")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-s", f"{w}x{h}",
        "-pix_fmt", "rgb24",
        "-r", str(out_fps),
        "-i", "-",
        *codec_args,
        str(output_path),
    ]

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        err_acc = 0.0
        for raw, dur_ms in zip(indexed_frames, durations):
            im = Image.frombytes("P", (NATIVE_W, NATIVE_H), raw)
            im.putpalette(flat_palette)
            if scale > 1:
                im = im.resize((w, h), Image.Resampling.NEAREST)
            rgb_bytes = im.convert("RGB").tobytes()
            exact_reps = (dur_ms + err_acc) / frame_ms
            reps = max(1, int(round(exact_reps)))
            err_acc = (dur_ms + err_acc) - reps * frame_ms
            for _ in range(reps):
                proc.stdin.write(rgb_bytes)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg a échoué (code {rc}) : {stderr.strip()}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def record_program(
    program: MultiMProgram,
    output_path: Path | str,
    opts: Optional[RecordOptions] = None,
    progress_cb: Optional[ProgressCallback] = None,
) -> RecordResult:
    """Record `program` rendering to a single animated file (.gif, .webp, .apng, .mp4, .webm)."""
    if opts is None:
        opts = RecordOptions()

    out = Path(output_path)
    ext = out.suffix.lower()
    if not ext:
        out = out.with_suffix(".gif")
        ext = ".gif"

    if not pillow_available():
        raise RuntimeError(
            "Le module Python 'Pillow' est requis pour enregistrer les animations (pip install Pillow)."
        )

    indexed_frames, durations = _capture_frames(program, opts, progress_cb=progress_cb)

    if ext in SUPPORTED_PILLOW_EXTS:
        _save_pillow(out, indexed_frames, durations, opts)
    elif ext in SUPPORTED_FFMPEG_EXTS:
        _save_ffmpeg(out, indexed_frames, durations, opts)
    else:
        raise ValueError(
            f"Extension '{ext}' non supportée. Formats disponibles : .gif, .webp, .apng, .mp4, .webm"
        )

    return RecordResult(
        output_path=out,
        frame_count=len(indexed_frames),
        duration_ms=sum(durations),
        file_size=out.stat().st_size,
    )

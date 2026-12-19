"""CLI for encoding files into 60 Hz MegaCode streams and decoding recorded videos."""

from __future__ import annotations

import argparse
import base64
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import time
from typing import Iterator

import cv2
import numpy as np

from megacode.config import OFDMConfig
from megacode.static_code import StaticConfig, decode_static, encode_static
from megacode.stream import StreamHeader, decode_stream, encode_payload


_HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>MegaCode 60Hz Player</title>
<style>
  body { margin: 0; background: #111; color: #eee; font-family: system-ui, sans-serif;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         min-height: 100vh; }
  #bar { margin: 12px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  button { padding: 8px 16px; font-size: 14px; cursor: pointer; border-radius: 6px; border: 0;
           background: #2563eb; color: #fff; }
  img { max-width: 92vw; max-height: 82vh; image-rendering: pixelated; background: #fff; }
  code { background: #222; padding: 2px 6px; border-radius: 4px; }
</style>
</head>
<body>
  <div id="bar">
    <button id="toggle">Pause</button>
    <span id="status">Loading...</span>
    <span>FPS: <code id="fpsLabel"></code></span>
    <span>Frames: <code id="countLabel"></code></span>
  </div>
  <img id="stage" alt="MegaCode Frame" />
<script>
const FRAMES = __FRAMES_JSON__;
const FPS = __FPS__;
const intervalMs = 1000 / FPS;
const stage = document.getElementById("stage");
const statusEl = document.getElementById("status");
document.getElementById("fpsLabel").textContent = FPS;
document.getElementById("countLabel").textContent = FRAMES.length;

let idx = 0;
let playing = true;
let last = performance.now();

document.getElementById("toggle").onclick = () => {
  playing = !playing;
  document.getElementById("toggle").textContent = playing ? "Pause" : "Play";
};

function tick(now) {
  if (playing && now - last >= intervalMs) {
    last = now - ((now - last) % intervalMs);
    stage.src = "data:image/png;base64," + FRAMES[idx];
    statusEl.textContent = `Frame ${idx + 1} / ${FRAMES.length}`;
    idx = (idx + 1) % FRAMES.length;
  }
  requestAnimationFrame(tick);
}
if (FRAMES.length > 0) {
  stage.src = "data:image/png;base64," + FRAMES[0];
  requestAnimationFrame(tick);
}
</script>
</body>
</html>
"""


def _config_from_args(args: argparse.Namespace) -> OFDMConfig:
    return OFDMConfig(
        block_size=args.block_size,
        qam_order=args.qam_order,
        cell_px=args.cell_px,
        use_chroma=args.chroma,
        adaptive_bit_loading=args.adaptive,
    )


def _iter_video_frames(video_path: Path) -> Iterator[np.ndarray]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            yield frame
    finally:
        cap.release()


def cmd_encode(args: argparse.Namespace) -> int:
    """Encode an input file (or generated 1 MB demo) to HTML5 player, metadata, and optional MP4."""
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.demo_1mb:
        data = (
            b"MegaCode-1MB-Demo-Record:0123456789ABCDEF|" * 24967
        )[:1_048_576]
    else:
        data = Path(args.input).read_bytes()

    cfg = _config_from_args(args)
    header, frames_iter = encode_payload(
        data,
        cfg,
        compress=not args.no_compress,
        repair_ratio=args.repair_ratio,
    )

    frames_b64: list[str] = []
    writer: cv2.VideoWriter | None = None
    mp4_path = out_dir / "megacode.mp4"

    try:
        for _, frame_bgr in frames_iter:
            if args.mp4:
                if writer is None:
                    h, w, _ = frame_bgr.shape
                    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                    writer = cv2.VideoWriter(str(mp4_path), fourcc, float(args.fps), (w, h))
                writer.write(frame_bgr)

            if not args.no_html:
                ok, png_buf = cv2.imencode(".png", frame_bgr)
                if not ok:
                    raise RuntimeError("Failed to PNG-encode frame.")
                frames_b64.append(base64.b64encode(png_buf.tobytes()).decode("ascii"))
    finally:
        if writer is not None:
            writer.release()

    meta = {
        "config": asdict(cfg),
        "header": asdict(header),
        "fps": args.fps,
    }
    meta_path = out_dir / "meta.json"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    if not args.no_html:
        html = (
            _HTML_TEMPLATE
            .replace("__FRAMES_JSON__", json.dumps(frames_b64))
            .replace("__FPS__", str(args.fps))
        )
        (out_dir / "player.html").write_text(html, encoding="utf-8")

    print(
        f"Encoded {len(data):,} bytes -> {header.num_frames} frames "
        f"({header.transfer_length:,} bytes post-zstd, compressed={header.compressed}, "
        f"mtu={header.mtu}) into {out_dir}"
    )
    return 0


def cmd_decode(args: argparse.Namespace) -> int:
    """Decode a recorded video using meta.json and write the reconstructed file."""
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    cfg = OFDMConfig(**meta["config"])
    hdr = StreamHeader(**meta["header"])

    t0 = time.perf_counter()
    decoded = decode_stream(
        _iter_video_frames(Path(args.video)),
        cfg,
        transfer_length=hdr.transfer_length,
        mtu=hdr.mtu,
        compressed=hdr.compressed,
    )
    elapsed = time.perf_counter() - t0

    if decoded is None:
        print("Decode failed: insufficient valid packets in video.")
        return 1

    got_sha = hashlib.sha256(decoded).hexdigest()
    if got_sha != hdr.raw_sha256:
        print(f"SHA-256 mismatch! expected={hdr.raw_sha256} got={got_sha}")
        return 2

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(decoded)
    print(f"Decoded {len(decoded):,} bytes in {elapsed:.2f}s (SHA-256 verified) -> {out_path}")
    return 0


def cmd_encode_static(args: argparse.Namespace) -> int:
    """Encode a file into a single static color MegaCode PNG."""
    in_path = Path(args.input)
    data = in_path.read_bytes()
    cfg = StaticConfig(
        grid_size=args.grid_size,
        cell_px=args.cell_px,
        num_colors=args.num_colors,
        alignment_step=args.alignment_step,
        ecc_rate=args.ecc_rate,
    )
    frame = encode_static(data, filename=in_path.name, cfg=cfg)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(out_path), frame):
        raise RuntimeError(f"Failed to write image: {out_path}")
    print(
        f"Encoded {len(data):,} bytes into {out_path} "
        f"(grid={cfg.grid_size}, colors={cfg.num_colors}, ecc_rate={cfg.ecc_rate}, "
        f"max_bytes={cfg.max_bytes:,})"
    )
    return 0


def cmd_decode_static(args: argparse.Namespace) -> int:
    """Decode a static color MegaCode image and write the recovered file."""
    img = cv2.imread(str(args.input), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f"Could not read image: {args.input}")
    cfg = StaticConfig(
        grid_size=args.grid_size,
        cell_px=args.cell_px,
        num_colors=args.num_colors,
        alignment_step=args.alignment_step,
        ecc_rate=args.ecc_rate,
    )
    decoded = decode_static(img, cfg=cfg)
    if decoded is None:
        print("Decode failed.")
        return 1
    filename, data = decoded
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    print(f"Decoded {len(data):,} bytes (original filename: {filename}) -> {out_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="megacode", description="MegaCode v2 60Hz Visual Codec")
    sub = parser.add_subparsers(dest="command", required=True)

    enc = sub.add_parser("encode", help="Encode a file into an HTML5 player / MP4 + meta.json")
    enc.add_argument("input", nargs="?", help="Input file path (omit if using --demo-1mb)")
    enc.add_argument("--demo-1mb", action="store_true", help="Generate and encode a 1 MB demo payload")
    enc.add_argument("--out", required=True, help="Output directory")
    enc.add_argument("--fps", type=int, default=25, help="Playback FPS (20-30 recommended on 60 Hz)")
    enc.add_argument("--block-size", type=int, default=256, help="2D-OFDM block size (128, 256, or 384)")
    enc.add_argument("--qam-order", type=int, default=16, choices=[4, 16, 64], help="QAM order")
    enc.add_argument("--cell-px", type=int, default=3, help="Display pixels per OFDM cell")
    enc.add_argument("--chroma", action="store_true", help="Enable half-band Cb/Cr chroma OFDM")
    enc.add_argument("--adaptive", action="store_true", help="Enable adaptive 64/16/4-QAM bit-loading")
    enc.add_argument("--no-compress", action="store_true", help="Disable zstd compression")
    enc.add_argument("--repair-ratio", type=float, default=0.35, help="RaptorQ repair ratio")
    enc.add_argument("--mp4", action="store_true", help="Also write megacode.mp4")
    enc.add_argument("--no-html", action="store_true", help="Skip writing player.html")
    enc.set_defaults(func=cmd_encode)

    dec = sub.add_parser("decode", help="Decode a smartphone-recorded video using meta.json")
    dec.add_argument("video", help="Recorded video path (.mp4/.mov)")
    dec.add_argument("--meta", required=True, help="Path to meta.json from encode")
    dec.add_argument("--out", required=True, help="Reconstructed output file path")
    dec.set_defaults(func=cmd_decode)

    s_enc = sub.add_parser("encode-static", help="Encode a file into a single static MegaCode PNG")
    s_enc.add_argument("input", help="Input file path")
    s_enc.add_argument("--out", required=True, help="Output PNG path")
    s_enc.add_argument("--grid-size", type=int, default=128, choices=[128, 160, 192, 256])
    s_enc.add_argument("--cell-px", type=int, default=4)
    s_enc.add_argument("--num-colors", type=int, default=4, choices=[4, 8])
    s_enc.add_argument("--alignment-step", type=int, default=0)
    s_enc.add_argument(
        "--ecc-rate",
        default="high",
        choices=["high", "balanced", "rugged"],
        help="LDPC error-correction profile (high=0.81, balanced=0.66, rugged=0.50)",
    )
    s_enc.set_defaults(func=cmd_encode_static)

    s_dec = sub.add_parser("decode-static", help="Decode a static MegaCode image")
    s_dec.add_argument("input", help="Input image path")
    s_dec.add_argument("--out", required=True, help="Reconstructed output file path")
    s_dec.add_argument("--grid-size", type=int, default=128, choices=[128, 160, 192, 256])
    s_dec.add_argument("--cell-px", type=int, default=4)
    s_dec.add_argument("--num-colors", type=int, default=4, choices=[4, 8])
    s_dec.add_argument("--alignment-step", type=int, default=0)
    s_dec.add_argument(
        "--ecc-rate",
        default="high",
        choices=["high", "balanced", "rugged"],
        help="LDPC error-correction profile used when encoding",
    )
    s_dec.set_defaults(func=cmd_decode_static)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "encode" and not args.demo_1mb and not args.input:
        parser.error("encode requires an input file path or --demo-1mb")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

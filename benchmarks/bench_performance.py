"""Local system performance and optical-channel throughput benchmark for MegaCode v2."""

from __future__ import annotations

import time
import numpy as np

from megacode import fec, framing, ofdm
from megacode.config import OFDMConfig
from megacode.stream import decode_stream, encode_payload
from sim.channel import ChannelParams, simulate_channel


def bench_per_frame_latency(cfg: OFDMConfig, n_iters: int = 10) -> dict[str, float]:
    """Measure average CPU ms/frame for each stage of the encoder and decoder."""
    cap = ofdm.total_capacity_bits(cfg) if cfg.use_chroma else ofdm.data_capacity_bits(cfg)
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, size=cap, dtype=np.uint8)

    t_ofdm_enc = []
    t_render = []
    t_decode_frame = []
    t_ofdm_dec = []

    ch = ChannelParams(tilt_x=0.04, tilt_y=-0.03, blur_sigma=0.6, awgn_sigma=0.015, yuv420=True)

    for i in range(n_iters):
        t0 = time.perf_counter()
        blocks = ofdm.encode_frame_blocks(bits, cfg) if cfg.use_chroma else ofdm.encode_block(bits, cfg)
        t1 = time.perf_counter()
        frame = framing.render_frame(blocks, i, cfg)
        t2 = time.perf_counter()

        rx_bgr = simulate_channel(frame, ch)

        t3 = time.perf_counter()
        rx_blocks, _, is_torn = framing.decode_frame(rx_bgr, cfg)
        t4 = time.perf_counter()
        assert rx_blocks is not None and not is_torn
        rx_bits, llrs = ofdm.decode_frame_blocks(rx_blocks, cfg) if cfg.use_chroma else ofdm.decode_block(rx_blocks, cfg)
        t5 = time.perf_counter()

        t_ofdm_enc.append((t1 - t0) * 1e3)
        t_render.append((t2 - t1) * 1e3)
        t_decode_frame.append((t4 - t3) * 1e3)
        t_ofdm_dec.append((t5 - t4) * 1e3)

    ber = float(np.mean(rx_bits != bits))
    return {
        "ofdm_enc_ms": float(np.mean(t_ofdm_enc)),
        "render_ms": float(np.mean(t_render)),
        "geom_dec_ms": float(np.mean(t_decode_frame)),
        "ofdm_dec_ms": float(np.mean(t_ofdm_dec)),
        "raw_ber": ber,
        "raw_kb_per_frame": cap / 8192.0,
    }


def bench_1mb_e2e(cfg: OFDMConfig, compress: bool, label: str) -> None:
    """Measure end-to-end 1 MB transfer over simulated 60 Hz optical channel (20% drops/tears)."""
    size_bytes = 1_048_576
    if compress:
        # Realistic semi-compressible ~3x structured payload (JSON/log-like with varying values)
        rng = np.random.default_rng(77)
        chunk = rng.integers(ord("a"), ord("z") + 1, size=256, dtype=np.uint8).tobytes()
        lines = [
            f'{{"id":{i},"ts":176605{i:06d},"val":"{chunk[i % 128 : (i % 128) + 64].decode()}"}}\n'.encode()
            for i in range(12_000)
        ]
        payload = b"".join(lines)[:size_bytes]
    else:
        rng = np.random.default_rng(2026)
        payload = rng.integers(0, 256, size=size_bytes, dtype=np.uint8).tobytes()

    t_enc0 = time.perf_counter()
    repair = 0.55 if compress else 0.35
    hdr, frames_iter = encode_payload(payload, cfg, compress=compress, repair_ratio=repair)
    frames = list(frames_iter)
    t_enc = time.perf_counter() - t_enc0

    # Simulate optical channel with 10% dropped frames and 10% rolling-shutter torn frames
    ch_clean = ChannelParams(tilt_x=0.04, tilt_y=-0.03, blur_sigma=0.6, awgn_sigma=0.015, yuv420=cfg.use_chroma)
    rx_frames: list[np.ndarray] = []
    for i, (fidx, fbgr) in enumerate(frames):
        if i % 10 == 2:
            continue  # 10% dropped
        if i % 10 == 5 and i + 1 < len(frames):
            ch_torn = ChannelParams(
                tilt_x=0.04, tilt_y=-0.03, blur_sigma=0.6, awgn_sigma=0.015,
                yuv420=cfg.use_chroma, tear_row=0.5, seed=i
            )
            rx_frames.append(simulate_channel(fbgr, ch_torn, tx_bgr_next=frames[i + 1][1]))
        else:
            rx_frames.append(simulate_channel(fbgr, ch_clean))

    t_dec0 = time.perf_counter()
    recovered = decode_stream(
        rx_frames,
        cfg,
        transfer_length=hdr.transfer_length,
        mtu=hdr.mtu,
        compressed=hdr.compressed,
    )
    t_dec = time.perf_counter() - t_dec0
    assert recovered == payload, f"1 MB decode failed for {label}"

    # Effective goodput at 25 fps display rate
    tx_seconds_25fps = hdr.num_frames / 25.0
    goodput_mbps_25fps = (size_bytes * 8) / tx_seconds_25fps / 1e6
    print(
        f"[{label}] frame={cfg.frame_size}px | frames={hdr.num_frames} "
        f"| enc_cpu={t_enc:.2f}s | dec_cpu={t_dec:.2f}s "
        f"| @25fps={tx_seconds_25fps:.2f}s ({goodput_mbps_25fps:.2f} Mbps)"
    )


def main() -> None:
    print("=== 1. Per-Frame Stage Latency & Raw Capacity ===")
    configs = [
        ("N=256, 16QAM, Luma, cell=4", OFDMConfig(block_size=256, qam_order=16, cell_px=4, use_chroma=False)),
        ("N=256, 16QAM, Y+CbCr, cell=4", OFDMConfig(block_size=256, qam_order=16, cell_px=4, use_chroma=True)),
        ("N=384, 16QAM, Y+CbCr, cell=3", OFDMConfig(block_size=384, qam_order=16, cell_px=3, use_chroma=True)),
    ]
    for name, cfg in configs:
        m = bench_per_frame_latency(cfg, n_iters=5)
        print(
            f"{name:30s} | frame={cfg.frame_size}px | raw={m['raw_kb_per_frame']:.2f} KB/f "
            f"| enc={m['ofdm_enc_ms']:.1f}+{m['render_ms']:.1f}ms "
            f"| dec={m['geom_dec_ms']:.1f}+{m['ofdm_dec_ms']:.1f}ms | BER={m['raw_ber']:.4%}"
        )

    print("\n=== 2. End-to-End 1 MB Optical Stream (20% drops/tears) ===")
    bench_1mb_e2e(
        OFDMConfig(block_size=256, qam_order=16, cell_px=4, use_chroma=False),
        compress=False,
        label="1MB Random (Luma N=256)",
    )
    bench_1mb_e2e(
        OFDMConfig(block_size=256, qam_order=16, cell_px=4, use_chroma=True),
        compress=False,
        label="1MB Random (Y+CbCr N=256)",
    )
    bench_1mb_e2e(
        OFDMConfig(block_size=384, qam_order=16, cell_px=3, use_chroma=False),
        compress=False,
        label="1MB Random (Luma N=384, cell=3)",
    )
    bench_1mb_e2e(
        OFDMConfig(block_size=256, qam_order=16, cell_px=4, use_chroma=True),
        compress=True,
        label="1MB Text+zstd (Y+CbCr N=256)",
    )


if __name__ == "__main__":
    main()

"""Tests for two-tier FEC (LDPC + interleaver) and 1 MB end-to-end stream pipeline."""

import hashlib
import time

import numpy as np

from megacode.config import OFDMConfig
from megacode.fec import (
    DEFAULT_LDPC_K,
    DEFAULT_LDPC_N,
    deinterleave_bits,
    interleave_bits,
    ldpc_decode_llr,
    ldpc_encode,
)
from megacode.stream import decode_stream, encode_payload
from sim.channel import ChannelParams, simulate_channel


def test_ldpc_awgn_and_erasures() -> None:
    """LDPC decoder corrects 3% AWGN bit errors and 10% erasures cleanly and fast."""
    rng = np.random.default_rng(123)
    n_cw = 32
    info = rng.integers(0, 2, size=n_cw * DEFAULT_LDPC_K, dtype=np.uint8)
    cw = ldpc_encode(info)
    assert cw.size == n_cw * DEFAULT_LDPC_N
    # Verify systematic layout on first codeword
    assert np.array_equal(cw[:DEFAULT_LDPC_K], info[:DEFAULT_LDPC_K])

    # 1) ~3% raw bit error rate over soft AWGN (llrs > 0 -> 0, llrs < 0 -> 1)
    sigma = 0.53
    tx_bpsk = np.where(cw == 0, 1.0, -1.0)
    rx = tx_bpsk + rng.normal(0.0, sigma, size=tx_bpsk.shape)
    raw_ber = float(np.mean((rx < 0.0) != cw))
    assert raw_ber >= 0.025

    llrs = (2.0 * rx / (sigma ** 2)).astype(np.float32)
    t0 = time.perf_counter()
    decoded = ldpc_decode_llr(llrs, max_iter=25)
    dt_awgn = time.perf_counter() - t0
    assert np.array_equal(decoded, info), f"AWGN BER={np.mean(decoded != info):.6f}"
    assert dt_awgn < 1.0

    # 2) 10% erasures (LLR = 0.0)
    llrs_erased = np.where(cw == 0, 4.0, -4.0).astype(np.float32)
    erase_mask = rng.random(cw.size) < 0.10
    llrs_erased[erase_mask] = 0.0
    t0 = time.perf_counter()
    decoded_erased = ldpc_decode_llr(llrs_erased, max_iter=20)
    dt_erase = time.perf_counter() - t0
    assert np.array_equal(decoded_erased, info)
    assert dt_erase < 1.0


def test_interleaver_burst_erasure_recovery() -> None:
    """2D bit interleaver spreads a contiguous burst erasure across LDPC codewords."""
    rng = np.random.default_rng(99)
    n_cw = 16
    info = rng.integers(0, 2, size=n_cw * DEFAULT_LDPC_K, dtype=np.uint8)
    cw = ldpc_encode(info)
    tx = interleave_bits(cw)

    # Exact roundtrip check including odd length
    odd = rng.integers(0, 2, size=1003, dtype=np.uint8)
    assert np.array_equal(deinterleave_bits(interleave_bits(odd)), odd)

    # Zero out a contiguous 600-bit burst (~3.7% of frame, but >50% of one codeword if un-interleaved)
    llrs = np.where(tx == 0, 4.0, -4.0).astype(np.float32)
    llrs[2000:2600] = 0.0

    rx_llrs = deinterleave_bits(llrs)
    decoded = ldpc_decode_llr(rx_llrs, max_iter=20)
    assert np.array_equal(decoded, info)


def test_1mb_end_to_end_stream_with_drops_and_tears() -> None:
    """End-to-end 1 MB transfer over simulated optical channel with 20% dropped/torn frames."""
    rng = np.random.default_rng(2026)

    # 1 MB (1,048,576 bytes) structured/semi-compressible binary payload
    raw_size = 1_048_576
    chunk = np.tile(np.arange(256, dtype=np.uint8), raw_size // 256)
    noise = rng.integers(0, 16, size=raw_size, dtype=np.uint8)
    original = (chunk ^ noise).tobytes()
    assert len(original) == raw_size

    cfg = OFDMConfig(block_size=256, qam_order=16)
    header, tx_frames_iter = encode_payload(
        original, cfg, compress=True, repair_ratio=0.35
    )

    tx_frames = list(tx_frames_iter)
    assert len(tx_frames) == header.num_frames

    # Simulate optical channel + 20% dropped/torn frames (10% dropped, 10% torn)
    rx_frames: list[np.ndarray] = []
    drop_or_tear = rng.random(len(tx_frames))
    for i, (f_idx, tx_bgr) in enumerate(tx_frames):
        r = drop_or_tear[i]
        if r < 0.10:
            # Frame dropped completely
            continue
        if r < 0.20 and i + 1 < len(tx_frames):
            # Rolling-shutter tear with next frame (different F_n mod 3 parity)
            params = ChannelParams(
                tilt_x=0.04,
                blur_sigma=0.6,
                awgn_sigma=0.015,
                tear_row=0.5,
                seed=1000 + f_idx,
            )
            rx_bgr = simulate_channel(tx_bgr, params, tx_bgr_next=tx_frames[i + 1][1])
        else:
            params = ChannelParams(
                tilt_x=0.04,
                blur_sigma=0.6,
                awgn_sigma=0.015,
                seed=1000 + f_idx,
            )
            rx_bgr = simulate_channel(tx_bgr, params)
        rx_frames.append(rx_bgr)

    t0 = time.perf_counter()
    decoded = decode_stream(
        rx_frames,
        cfg,
        transfer_length=header.transfer_length,
        mtu=header.mtu,
        compressed=header.compressed,
    )
    decode_time_s = time.perf_counter() - t0

    assert decoded is not None, "Stream failed to decode 1 MB payload"
    assert decoded == original
    assert hashlib.sha256(decoded).hexdigest() == header.raw_sha256

    tx_duration_25fps = header.num_frames / 25.0
    sim_mbps = (raw_size * 8) / tx_duration_25fps / 1e6
    print(
        f"\n[1MB Stream] raw={raw_size} B, compressed={header.compressed} "
        f"({header.transfer_length} B), frames={header.num_frames} "
        f"(rx={len(rx_frames)}), decode_time={decode_time_s:.2f}s, "
        f"sim_rate@25fps={sim_mbps:.2f} Mbps"
    )

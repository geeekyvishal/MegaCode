"""Tests for multi-channel Luma (Y) + half-band Chroma (Cb, Cr) 2D-OFDM."""

from __future__ import annotations

import numpy as np

from megacode.config import OFDMConfig
from megacode.framing import decode_frame, render_frame
from megacode.ofdm import (
    build_subcarrier_plan,
    data_capacity_bits,
    decode_frame_blocks,
    encode_frame_blocks,
    total_capacity_bits,
)
from sim import ChannelParams, simulate_channel


def test_chroma_capacity_increase_and_subcarrier_plan() -> None:
    """Chroma mode strictly increases total capacity over luma-only mode."""
    cfg_luma = OFDMConfig(block_size=256, qam_order=16, use_chroma=False)
    cfg_chroma = OFDMConfig(block_size=256, qam_order=16, use_chroma=True)

    luma_cap = data_capacity_bits(cfg_luma)
    assert total_capacity_bits(cfg_luma) == luma_cap

    chroma_total = total_capacity_bits(cfg_chroma)
    chroma_plan = build_subcarrier_plan(
        cfg_chroma,
        rho_max_override=cfg_chroma.chroma_rho_max,
        qam_order_override=cfg_chroma.chroma_qam_order,
    )
    expected_chroma = 2 * chroma_plan.num_data * 2  # chroma_qam_order=4 -> 2 bps
    assert chroma_total == luma_cap + expected_chroma
    assert chroma_total > luma_cap


def test_encode_decode_frame_blocks_noiseless_roundtrip() -> None:
    """Noiseless encode_frame_blocks -> decode_frame_blocks roundtrip for 2D and 3D."""
    for use_chroma in (False, True):
        cfg = OFDMConfig(block_size=128, qam_order=16, use_chroma=use_chroma)
        cap = total_capacity_bits(cfg)
        rng = np.random.default_rng(100 + int(use_chroma))
        tx_bits = rng.integers(0, 2, size=cap, dtype=np.uint8)

        blocks = encode_frame_blocks(tx_bits, cfg)
        if use_chroma:
            assert blocks.shape == (cfg.padded_size, cfg.padded_size, 3)
            assert blocks.dtype == np.float32
            assert np.all((blocks >= 0.0) & (blocks <= 1.0))
        else:
            assert blocks.shape == (cfg.padded_size, cfg.padded_size)

        rx_bits, llrs = decode_frame_blocks(blocks, cfg, noise_var=0.01)
        assert rx_bits.shape == (cap,)
        assert llrs.shape == (cap,)
        assert np.array_equal(rx_bits, tx_bits)


def test_chroma_end_to_end_optical_channel_yuv420() -> None:
    """N=256, 16-QAM Y + QPSK Cb/Cr achieves BER < 0.02 through YUV420 + blur + tilt."""
    cfg_luma = OFDMConfig(block_size=256, qam_order=16, use_chroma=False)
    cfg = OFDMConfig(block_size=256, qam_order=16, use_chroma=True)

    cap = total_capacity_bits(cfg)
    assert cap > data_capacity_bits(cfg_luma)

    rng = np.random.default_rng(2026)
    tx_bits = rng.integers(0, 2, size=cap, dtype=np.uint8)

    tx_blocks = encode_frame_blocks(tx_bits, cfg)
    assert tx_blocks.shape == (cfg.padded_size, cfg.padded_size, 3)
    assert tx_blocks.dtype == np.float32

    tx_bgr = render_frame(tx_blocks, frame_idx=1, cfg=cfg)
    rx_bgr = simulate_channel(
        tx_bgr,
        ChannelParams(
            tilt_x=0.05,
            tilt_y=0.0,
            scale=0.85,
            blur_sigma=0.6,
            awgn_sigma=0.01,
            ambient_offset=0.02,
            yuv420=True,
            seed=42,
        ),
    )

    rx_blocks, parity, is_torn = decode_frame(rx_bgr, cfg)
    assert rx_blocks is not None
    assert rx_blocks.shape == (cfg.padded_size, cfg.padded_size, 3)
    assert parity == 1
    assert is_torn is False

    rx_bits, llrs = decode_frame_blocks(rx_blocks, cfg, noise_var=0.02)
    assert rx_bits.shape == (cap,)
    assert llrs.shape == (cap,)

    ber = float(np.mean(tx_bits != rx_bits))
    assert ber < 0.02, f"Expected BER < 0.02, got {ber:.4f}"

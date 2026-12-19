"""Tests for the synthetic optical channel simulator and end-to-end framing."""

import numpy as np
import pytest

from megacode.config import OFDMConfig
from sim import ChannelParams, linear_to_srgb, simulate_channel, srgb_to_linear


def test_srgb_linear_roundtrip() -> None:
    """Verify sRGB EOTF and OETF are inverses across [0, 1]."""
    vals = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    roundtrip = linear_to_srgb(srgb_to_linear(vals))
    np.testing.assert_allclose(roundtrip, vals, atol=1e-5)


def test_simulate_channel_canvas_and_dtype() -> None:
    """Verify output shape is 1.25x input and dtype is uint8."""
    tx = np.full((128, 128, 3), 200, dtype=np.uint8)
    params = ChannelParams(
        blur_sigma=0.0,
        awgn_sigma=0.0,
        ambient_offset=0.0,
        yuv420=False,
    )
    rx = simulate_channel(tx, params)
    assert rx.shape == (160, 160, 3)
    assert rx.dtype == np.uint8


def test_simulate_channel_rolling_shutter_tear() -> None:
    """Verify tear_row splices top of tx_bgr with bottom of tx_bgr_next."""
    top = np.full((128, 128, 3), 240, dtype=np.uint8)
    bot = np.full((128, 128, 3), 20, dtype=np.uint8)
    params = ChannelParams(
        scale=1.0,
        blur_sigma=0.0,
        awgn_sigma=0.0,
        ambient_offset=0.0,
        tear_row=0.5,
    )
    rx = simulate_channel(top, params, tx_bgr_next=bot)
    # Top quarter should be bright, bottom quarter should be dark.
    assert rx[rx.shape[0] // 4, rx.shape[1] // 2].mean() > 200
    assert rx[3 * rx.shape[0] // 4, rx.shape[1] // 2].mean() < 50


def test_simulate_channel_yuv420_and_glare() -> None:
    """Verify YUV420 roundtrip and glare hotspot execute cleanly."""
    rng = np.random.default_rng(7)
    tx = rng.integers(0, 256, size=(200, 200, 3), dtype=np.uint8)
    params = ChannelParams(
        tilt_x=0.1,
        tilt_y=-0.1,
        blur_sigma=0.7,
        awgn_sigma=0.015,
        ambient_offset=0.02,
        glare_amp=0.25,
        yuv420=True,
        seed=123,
    )
    rx = simulate_channel(tx, params)
    assert rx.shape == (250, 250, 3)
    assert rx.dtype == np.uint8


def test_end_to_end_clean_roundtrip() -> None:
    """End-to-end clean optical channel roundtrip achieves BER == 0.0."""
    ofdm = pytest.importorskip("megacode.ofdm")
    framing = pytest.importorskip("megacode.framing")

    cfg = OFDMConfig()
    rng = np.random.default_rng(0)
    tx_bits = rng.integers(0, 2, size=ofdm.data_capacity_bits(cfg), dtype=np.uint8)
    block = ofdm.encode_block(tx_bits, cfg)
    tx_bgr = framing.render_frame(block, 0, cfg)

    rx_bgr = simulate_channel(
        tx_bgr,
        ChannelParams(
            tilt_x=0.0,
            tilt_y=0.0,
            scale=0.85,
            blur_sigma=0.0,
            awgn_sigma=0.0,
            ambient_offset=0.0,
            yuv420=False,
        ),
    )
    rx_block, parity, is_torn = framing.decode_frame(rx_bgr, cfg)
    assert rx_block is not None
    assert parity == 0
    assert is_torn is False
    rx_bits, _ = ofdm.decode_block(rx_block, cfg)
    ber = float(np.mean(tx_bits != rx_bits))
    assert ber == 0.0


def test_end_to_end_moderate_optical_channel() -> None:
    """Moderate optical channel (tilt, blur, AWGN, YUV420) achieves BER < 0.02."""
    ofdm = pytest.importorskip("megacode.ofdm")
    framing = pytest.importorskip("megacode.framing")

    cfg = OFDMConfig()
    rng = np.random.default_rng(1)
    tx_bits = rng.integers(0, 2, size=ofdm.data_capacity_bits(cfg), dtype=np.uint8)
    block = ofdm.encode_block(tx_bits, cfg)
    tx_bgr = framing.render_frame(block, 1, cfg)

    rx_bgr = simulate_channel(
        tx_bgr,
        ChannelParams(
            tilt_x=0.08,
            tilt_y=-0.06,
            scale=0.85,
            blur_sigma=0.7,
            awgn_sigma=0.015,
            ambient_offset=0.02,
            yuv420=True,
            seed=42,
        ),
    )
    rx_block, parity, is_torn = framing.decode_frame(rx_bgr, cfg)
    assert rx_block is not None
    assert parity == 1
    assert is_torn is False
    rx_bits, _ = ofdm.decode_block(rx_block, cfg)
    ber = float(np.mean(tx_bits != rx_bits))
    assert ber < 0.02


def test_end_to_end_rolling_shutter_tear() -> None:
    """Rolling-shutter tear across two different frame_idx values sets is_torn."""
    ofdm = pytest.importorskip("megacode.ofdm")
    framing = pytest.importorskip("megacode.framing")

    cfg = OFDMConfig()
    rng = np.random.default_rng(2)
    n_bits = ofdm.data_capacity_bits(cfg)
    tx_bits_0 = rng.integers(0, 2, size=n_bits, dtype=np.uint8)
    tx_bits_1 = rng.integers(0, 2, size=n_bits, dtype=np.uint8)
    tx_bgr_0 = framing.render_frame(ofdm.encode_block(tx_bits_0, cfg), 0, cfg)
    tx_bgr_1 = framing.render_frame(ofdm.encode_block(tx_bits_1, cfg), 1, cfg)

    rx_bgr = simulate_channel(
        tx_bgr_0,
        ChannelParams(
            blur_sigma=0.5,
            awgn_sigma=0.01,
            tear_row=0.5,
            seed=99,
        ),
        tx_bgr_next=tx_bgr_1,
    )
    _, _, is_torn = framing.decode_frame(rx_bgr, cfg)
    assert is_torn is True

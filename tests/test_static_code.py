"""Tests for Static CMYK MegaCode encoder and decoder."""

import numpy as np
import pytest

from megacode.static_code import StaticConfig, decode_static, encode_static
from sim.channel import ChannelParams, simulate_channel


@pytest.mark.parametrize("grid_size", [128, 160, 192])
def test_static_clean_roundtrip(grid_size: int) -> None:
    """Clean encode -> decode roundtrip across all supported grid sizes."""
    cfg = StaticConfig(grid_size=grid_size)
    data = b"MegaCode Static CMYK test payload! " * 25
    frame = encode_static(data, filename="hello_utf8_🧪.txt", cfg=cfg)

    assert frame.shape == (cfg.frame_size, cfg.frame_size, 3)
    assert frame.dtype == np.uint8

    decoded = decode_static(frame, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "hello_utf8_🧪.txt"
    assert out == data


def test_static_incompressible_uncompressed_fallback() -> None:
    """Random incompressible bytes are stored uncompressed (flags=0) and roundtrip."""
    cfg = StaticConfig(grid_size=128)
    rng = np.random.default_rng(123)
    data = rng.bytes(1500)
    frame = encode_static(data, filename="random.bin", cfg=cfg)

    decoded = decode_static(frame, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "random.bin"
    assert out == data


def test_static_optical_channel_roundtrip() -> None:
    """Roundtrip through the synthetic optical channel with tilt, blur, AWGN, and YUV420."""
    cfg = StaticConfig(grid_size=128)
    data = (b"Static CMYK optical channel resilience check. " * 30)[:1200]
    tx_bgr = encode_static(data, filename="optical.dat", cfg=cfg)

    params = ChannelParams(
        tilt_x=0.04,
        blur_sigma=0.6,
        awgn_sigma=0.015,
        yuv420=True,
        seed=7,
    )
    rx_bgr = simulate_channel(tx_bgr, params)

    decoded = decode_static(rx_bgr, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "optical.dat"
    assert out == data


def test_static_capacity_exceeded_raises() -> None:
    """Encoding data larger than max_bytes raises ValueError."""
    cfg = StaticConfig(grid_size=128)
    rng = np.random.default_rng(99)
    oversized = rng.bytes(cfg.max_bytes + 100)
    with pytest.raises(ValueError, match="exceeds capacity"):
        encode_static(oversized, filename="too_big.bin", cfg=cfg)


def test_static_missing_finders_returns_none() -> None:
    """Blank frame without corner finders returns None instead of raising."""
    cfg = StaticConfig(grid_size=128)
    blank = np.full((cfg.frame_size, cfg.frame_size, 3), 255, dtype=np.uint8)
    assert decode_static(blank, cfg=cfg) is None


@pytest.mark.parametrize("grid_size", [128, 160, 192])
def test_static_8color_clean_roundtrip(grid_size: int) -> None:
    """Clean encode -> decode roundtrip for 8-color RGB cube across all grid sizes."""
    cfg = StaticConfig(grid_size=grid_size, num_colors=8)
    assert cfg.bits_per_cell == 3
    assert cfg.total_bits == grid_size * grid_size * 3

    rng = np.random.default_rng(42 + grid_size)
    data = rng.bytes(2000)
    frame = encode_static(data, filename="rgb8_test.bin", cfg=cfg)

    assert frame.shape == (cfg.frame_size, cfg.frame_size, 3)
    assert frame.dtype == np.uint8

    decoded = decode_static(frame, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "rgb8_test.bin"
    assert out == data


def test_static_8color_optical_channel_roundtrip() -> None:
    """8-color roundtrip through the synthetic optical channel with tilt, blur, AWGN, and YUV420."""
    cfg = StaticConfig(grid_size=128, num_colors=8)
    data = (b"Static 8-Color RGB Cube optical channel resilience check. " * 40)[:1800]
    tx_bgr = encode_static(data, filename="optical_rgb8.dat", cfg=cfg)

    params = ChannelParams(
        tilt_x=0.04,
        blur_sigma=0.6,
        awgn_sigma=0.015,
        yuv420=True,
        seed=7,
    )
    rx_bgr = simulate_channel(tx_bgr, params)

    decoded = decode_static(rx_bgr, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "optical_rgb8.dat"
    assert out == data


def test_static_invalid_num_colors_raises() -> None:
    """Unsupported num_colors values raise ValueError."""
    with pytest.raises(ValueError, match="num_colors"):
        StaticConfig(num_colors=6)


def test_static_256_alignment_clean_roundtrip() -> None:
    """Clean encode -> decode roundtrip for 256x256 CMYK with internal alignment markers."""
    cfg = StaticConfig(grid_size=256, cell_px=3, num_colors=4, alignment_step=64)
    assert cfg.max_bytes > 12000

    rng = np.random.default_rng(256)
    data = rng.bytes(12100)
    frame = encode_static(data, filename="grid256.bin", cfg=cfg)

    assert frame.shape == (cfg.frame_size, cfg.frame_size, 3)
    assert frame.dtype == np.uint8

    decoded = decode_static(frame, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "grid256.bin"
    assert out == data


def test_static_256_alignment_optical_channel_roundtrip() -> None:
    """256x256 CMYK (cell_px=3, alignment_step=64) carrying 12,000+ bytes through optical channel."""
    cfg = StaticConfig(grid_size=256, cell_px=3, num_colors=4, alignment_step=64)
    rng = np.random.default_rng(2026)
    data = rng.bytes(12100)
    tx_bgr = encode_static(data, filename="optical_256.bin", cfg=cfg)

    params = ChannelParams(
        tilt_x=0.04,
        tilt_y=-0.03,
        blur_sigma=0.6,
        awgn_sigma=0.015,
        yuv420=True,
        seed=7,
    )
    rx_bgr = simulate_channel(tx_bgr, params)

    decoded = decode_static(rx_bgr, cfg=cfg)
    assert decoded is not None
    filename, out = decoded
    assert filename == "optical_256.bin"
    assert out == data


@pytest.mark.parametrize("ecc_rate", ["high", "balanced", "rugged"])
def test_static_ecc_rates_roundtrip(ecc_rate: str) -> None:
    """All named LDPC rate profiles roundtrip cleanly and through the optical channel."""
    cfg = StaticConfig(grid_size=128, ecc_rate=ecc_rate)
    rng = np.random.default_rng(77)
    data = rng.bytes(min(1500, cfg.max_bytes - 64))
    tx_bgr = encode_static(data, filename=f"{ecc_rate}.bin", cfg=cfg)

    decoded_clean = decode_static(tx_bgr, cfg=cfg)
    assert decoded_clean is not None
    assert decoded_clean == (f"{ecc_rate}.bin", data)

    params = ChannelParams(
        tilt_x=0.04,
        blur_sigma=0.6,
        awgn_sigma=0.015,
        yuv420=True,
        seed=7,
    )
    rx_bgr = simulate_channel(tx_bgr, params)
    decoded_rx = decode_static(rx_bgr, cfg=cfg)
    assert decoded_rx is not None
    assert decoded_rx == (f"{ecc_rate}.bin", data)


def test_static_ecc_rate_capacity_ordering_and_validation() -> None:
    """Capacity strictly decreases from high -> balanced -> rugged; invalid raises."""
    cap_high = StaticConfig(grid_size=128, ecc_rate="high").max_bytes
    cap_bal = StaticConfig(grid_size=128, ecc_rate="balanced").max_bytes
    cap_rug = StaticConfig(grid_size=128, ecc_rate="rugged").max_bytes
    assert cap_high > cap_bal > cap_rug > 0

    with pytest.raises(ValueError, match="ecc_rate"):
        StaticConfig(ecc_rate="ultra")


def test_static_4side_calibration_survives_lighting_gradient() -> None:
    """4-side calibration bars with local gradient interpolation survive strong shading."""
    cfg = StaticConfig(grid_size=128, num_colors=4, ecc_rate="balanced")
    rng = np.random.default_rng(314)
    data = rng.bytes(1800)
    tx_bgr = encode_static(data, filename="shaded.bin", cfg=cfg)

    # Apply a strong diagonal illumination gradient (bright top-left -> dark bottom-right)
    h, w, _ = tx_bgr.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    illum = 1.0 - 0.55 * (0.5 * (xx / (w - 1)) + 0.5 * (yy / (h - 1)))
    rx_bgr = np.clip(tx_bgr.astype(np.float32) * illum[:, :, None], 0.0, 255.0).astype(np.uint8)

    decoded = decode_static(rx_bgr, cfg=cfg)
    assert decoded is not None
    assert decoded == ("shaded.bin", data)


def test_static_noise_variance_scales_with_awgn() -> None:
    """Per-shot noise variance estimator increases on noisier captures."""
    from megacode.static_code import _measure_calibration

    cfg = StaticConfig(grid_size=128, num_colors=4)
    clean = encode_static(b"variance test", filename="v.txt", cfg=cfg)
    rng = np.random.default_rng(5)
    noisy = np.clip(
        clean.astype(np.float32) + rng.normal(0.0, 45.0, size=clean.shape),
        0.0,
        255.0,
    ).astype(np.uint8)

    _, _, var_clean = _measure_calibration(clean, cfg)
    _, _, var_noisy = _measure_calibration(noisy, cfg)
    assert var_noisy > var_clean

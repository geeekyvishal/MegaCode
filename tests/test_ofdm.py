"""Unit tests for the 2D Spatial OFDM core codec."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.ndimage import gaussian_filter

from megacode.config import OFDMConfig
from megacode.ofdm import (
    _constellation_and_bits,
    bits_from_llrs,
    build_subcarrier_plan,
    data_capacity_bits,
    decode_block,
    demap_llr,
    encode_block,
    map_qam,
)


def test_subcarrier_plan_hermitian_symmetry_and_disjointness() -> None:
    cfg = OFDMConfig(block_size=128, rho_min=0.06, rho_max=0.72, pilot_step=4)
    plan = build_subcarrier_plan(cfg)
    n = cfg.block_size

    pilots = set(zip(plan.pilot_u.tolist(), plan.pilot_v.tolist()))
    pilots_conj = set(zip(plan.pilot_conj_u.tolist(), plan.pilot_conj_v.tolist()))
    data = set(zip(plan.data_u.tolist(), plan.data_v.tolist()))
    data_conj = set(zip(plan.data_conj_u.tolist(), plan.data_conj_v.tolist()))

    assert len(pilots) == plan.num_pilots > 0
    assert len(data) == plan.num_data > 0
    assert len(pilots_conj) == plan.num_pilots
    assert len(data_conj) == plan.num_data

    # All four sets must be pairwise disjoint.
    all_sets = [pilots, pilots_conj, data, data_conj]
    for i in range(len(all_sets)):
        for j in range(i + 1, len(all_sets)):
            assert all_sets[i].isdisjoint(all_sets[j])

    # Self-conjugate bins must be excluded.
    self_conj = {(0, 0), (n // 2, 0), (0, n // 2), (n // 2, n // 2)}
    for s in all_sets:
        assert s.isdisjoint(self_conj)

    # Arbitrary Hermitian assignment yields real-valued ifft2 (< 1e-12 imag).
    rng = np.random.default_rng(42)
    spectrum = np.zeros((n, n), dtype=np.complex128)
    rand_p = rng.normal(size=plan.num_pilots) + 1j * rng.normal(size=plan.num_pilots)
    rand_d = rng.normal(size=plan.num_data) + 1j * rng.normal(size=plan.num_data)
    spectrum[plan.pilot_u, plan.pilot_v] = rand_p
    spectrum[plan.pilot_conj_u, plan.pilot_conj_v] = np.conj(rand_p)
    spectrum[plan.data_u, plan.data_v] = rand_d
    spectrum[plan.data_conj_u, plan.data_conj_v] = np.conj(rand_d)

    spatial = np.fft.ifft2(spectrum, norm="ortho")
    assert np.max(np.abs(spatial.imag)) < 1e-12

    assert data_capacity_bits(cfg) == plan.num_data * cfg.bits_per_symbol


def test_subcarrier_plan_radial_bounds() -> None:
    cfg = OFDMConfig(block_size=64, rho_min=0.1, rho_max=0.6, pilot_step=4)
    plan = build_subcarrier_plan(cfg)
    n = cfg.block_size
    half = n / 2.0

    for u_arr, v_arr in [(plan.pilot_u, plan.pilot_v), (plan.data_u, plan.data_v)]:
        u_t = ((u_arr + n // 2) % n) - n // 2
        v_t = ((v_arr + n // 2) % n) - n // 2
        rho = np.sqrt((u_t / half) ** 2 + (v_t / half) ** 2)
        assert np.all(rho >= cfg.rho_min - 1e-12)
        assert np.all(rho <= cfg.rho_max + 1e-12)


@pytest.mark.parametrize("qam_order", [4, 16])
def test_qam_unit_power_gray_and_llr_roundtrip(qam_order: int) -> None:
    points, bit_table = _constellation_and_bits(qam_order)
    assert np.mean(np.abs(points) ** 2) == pytest.approx(1.0, abs=1e-12)

    # Gray code check: nearest neighbors in constellation differ by exactly 1 bit.
    dists = np.abs(points[:, None] - points[None, :])
    np.fill_diagonal(dists, np.inf)
    min_dist = np.min(dists)
    for i in range(qam_order):
        nn_indices = np.where(np.isclose(dists[i], min_dist))[0]
        assert nn_indices.size >= 2
        for j in nn_indices:
            hamming = int(np.sum(bit_table[i] != bit_table[j]))
            assert hamming == 1

    # Noiseless map -> demap_llr -> bits_from_llrs round-trip.
    rng = np.random.default_rng(123 + qam_order)
    bps = 2 if qam_order == 4 else 4
    tx_bits = rng.integers(0, 2, size=1000 * bps, dtype=np.uint8)
    syms = map_qam(tx_bits, qam_order)
    llrs = demap_llr(syms, qam_order, noise_var=0.05)
    rx_bits = bits_from_llrs(llrs)
    assert np.array_equal(rx_bits, tx_bits)

    # Sign consistency: bit 0 -> positive LLR, bit 1 -> negative LLR.
    assert np.all(llrs[tx_bits == 0] > 0)
    assert np.all(llrs[tx_bits == 1] < 0)

    # noise_var floor guard (>= 1e-6).
    llrs_zero = demap_llr(syms[:10], qam_order, noise_var=0.0)
    llrs_floor = demap_llr(syms[:10], qam_order, noise_var=1e-6)
    assert np.allclose(llrs_zero, llrs_floor)


@pytest.mark.parametrize("qam_order", [4, 16])
def test_encode_decode_noiseless_roundtrip(qam_order: int) -> None:
    cfg = OFDMConfig(block_size=128, cp_len=8, qam_order=qam_order)
    cap = data_capacity_bits(cfg)
    rng = np.random.default_rng(777 + qam_order)
    tx_bits = rng.integers(0, 2, size=cap, dtype=np.uint8)

    tx_block = encode_block(tx_bits, cfg)
    assert tx_block.shape == (cfg.padded_size, cfg.padded_size)
    assert float(np.min(tx_block)) >= 0.0
    assert float(np.max(tx_block)) <= 1.0

    # Verify 2D cyclic prefix wrap-around.
    cp = cfg.cp_len
    core = tx_block[cp:-cp, cp:-cp]
    assert np.allclose(tx_block[:cp, cp:-cp], core[-cp:, :])
    assert np.allclose(tx_block[-cp:, cp:-cp], core[:cp, :])
    assert np.allclose(tx_block[cp:-cp, :cp], core[:, -cp:])
    assert np.allclose(tx_block[cp:-cp, -cp:], core[:, :cp])

    rx_bits, llrs = decode_block(tx_block, cfg, noise_var=1e-3)
    assert rx_bits.shape == (cap,)
    assert llrs.shape == (cap,)
    ber = float(np.mean(rx_bits != tx_bits))
    assert ber == 0.0


def test_encode_zero_pads_short_payload() -> None:
    cfg = OFDMConfig(block_size=64, cp_len=4, qam_order=4)
    cap = data_capacity_bits(cfg)
    short_len = cap - 16
    rng = np.random.default_rng(99)
    short_bits = rng.integers(0, 2, size=short_len, dtype=np.uint8)

    tx_block = encode_block(short_bits, cfg)
    rx_bits, _ = decode_block(tx_block, cfg, noise_var=1e-3)

    assert np.array_equal(rx_bits[:short_len], short_bits)
    assert np.all(rx_bits[short_len:] == 0)


def test_decode_through_blur_shift_and_awgn() -> None:
    cfg = OFDMConfig(block_size=128, cp_len=8, qam_order=4)
    cap = data_capacity_bits(cfg)
    rng = np.random.default_rng(2026)
    tx_bits = rng.integers(0, 2, size=cap, dtype=np.uint8)

    tx_block = encode_block(tx_bits, cfg)

    # Simulate mild optical blur + 2-pixel spatial shift (within CP) + DC offset + AWGN.
    blurred = gaussian_filter(tx_block, sigma=0.65, mode="wrap")
    shifted = np.roll(blurred, shift=(2, -1), axis=(0, 1))
    rx_block = np.clip(0.85 * shifted + 0.05 + rng.normal(0.0, 0.015, size=shifted.shape), 0.0, 1.0)

    rx_bits, _ = decode_block(rx_block, cfg, noise_var=0.02)
    ber = float(np.mean(rx_bits != tx_bits))
    assert ber < 1e-3


def test_error_handling() -> None:
    cfg = OFDMConfig(block_size=64, cp_len=4, qam_order=4)
    cap = data_capacity_bits(cfg)

    with pytest.raises(ValueError):
        encode_block(np.zeros(cap + 1, dtype=np.uint8), cfg)

    with pytest.raises(ValueError):
        decode_block(np.zeros((10, 10), dtype=np.float64), cfg)

    with pytest.raises(ValueError):
        build_subcarrier_plan(OFDMConfig(block_size=63))

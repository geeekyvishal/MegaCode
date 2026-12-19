"""Unit and optical-channel tests for 64-QAM and adaptive bit-loading."""

import time
import numpy as np

from megacode import ofdm
from megacode.config import OFDMConfig
from megacode.stream import decode_stream, encode_payload
from sim.channel import ChannelParams, simulate_channel


def test_64qam_unit_power_and_llr_roundtrip() -> None:
    rng = np.random.default_rng(99)
    bits = rng.integers(0, 2, size=6 * 200, dtype=np.uint8)
    syms = ofdm.map_qam(bits, qam_order=64)
    assert np.isclose(np.mean(np.abs(syms) ** 2), 1.0, atol=0.15)
    llrs = ofdm.demap_llr(syms, qam_order=64, noise_var=0.01)
    assert np.array_equal(ofdm.bits_from_llrs(llrs), bits)


def test_adaptive_bit_loading_capacity_and_noiseless_roundtrip() -> None:
    cfg_uniform = OFDMConfig(block_size=128, qam_order=16, adaptive_bit_loading=False)
    cfg_adaptive = OFDMConfig(block_size=128, qam_order=16, adaptive_bit_loading=True)

    assert ofdm.data_capacity_bits(cfg_adaptive) > ofdm.data_capacity_bits(cfg_uniform)

    plan = ofdm.build_subcarrier_plan(cfg_adaptive)
    assert plan.tier_orders == (64, 16, 4)

    rng = np.random.default_rng(12)
    bits = rng.integers(0, 2, size=plan.total_bits, dtype=np.uint8)
    blk = ofdm.encode_block(bits, cfg_adaptive)
    rx_bits, _ = ofdm.decode_block(blk, cfg_adaptive)
    assert np.array_equal(rx_bits, bits)


def test_adaptive_bit_loading_1mb_optical_stream() -> None:
    cfg = OFDMConfig(
        block_size=384,
        qam_order=16,
        cell_px=3,
        use_chroma=False,
        adaptive_bit_loading=True,
    )
    rng = np.random.default_rng(2027)
    size_bytes = 1_048_576
    payload = rng.integers(0, 256, size=size_bytes, dtype=np.uint8).tobytes()

    hdr, frames_iter = encode_payload(payload, cfg, compress=False, repair_ratio=0.35)
    frames = list(frames_iter)

    ch_clean = ChannelParams(tilt_x=0.04, tilt_y=-0.03, blur_sigma=0.6, awgn_sigma=0.015)
    rx_frames: list[np.ndarray] = []
    for i, (_, fbgr) in enumerate(frames):
        if i % 10 == 2:
            continue  # 10% dropped
        if i % 10 == 5 and i + 1 < len(frames):
            ch_torn = ChannelParams(
                tilt_x=0.04, tilt_y=-0.03, blur_sigma=0.6, awgn_sigma=0.015,
                tear_row=0.5, seed=i
            )
            rx_frames.append(simulate_channel(fbgr, ch_torn, tx_bgr_next=frames[i + 1][1]))
        else:
            rx_frames.append(simulate_channel(fbgr, ch_clean))

    t0 = time.perf_counter()
    recovered = decode_stream(
        rx_frames,
        cfg,
        transfer_length=hdr.transfer_length,
        mtu=hdr.mtu,
        compressed=hdr.compressed,
    )
    dec_s = time.perf_counter() - t0
    assert recovered == payload

    tx_25 = hdr.num_frames / 25.0
    tx_30 = hdr.num_frames / 30.0
    mbps_25 = (size_bytes * 8) / tx_25 / 1e6
    mbps_30 = (size_bytes * 8) / tx_30 / 1e6
    print(
        f"\n[Adaptive 1MB N=384, cell=3] frames={hdr.num_frames} | dec_cpu={dec_s:.2f}s "
        f"| @25fps={tx_25:.2f}s ({mbps_25:.2f} Mbps) | @30fps={tx_30:.2f}s ({mbps_30:.2f} Mbps)"
    )

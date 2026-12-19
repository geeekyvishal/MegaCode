"""2D Spatial DCO-OFDM core codec for MegaCode v2."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.sparse import csr_matrix
from scipy.spatial import Delaunay, cKDTree

from megacode.config import OFDMConfig

_MIN_NOISE_VAR = 1e-6
_PILOT_SEED = 0x4D454741  # "MEGA"


@dataclass(frozen=True)
class SubcarrierPlan:
    """Hermitian-symmetric subcarrier allocation for a 2D-OFDM block.

    All indices are unshifted 2D-FFT coordinates in ``[0, block_size - 1]``.
    Every independent subcarrier ``(u, v)`` has a unique conjugate partner
    ``((-u) % N, (-v) % N)`` in the complementary half-plane.
    """

    block_size: int
    pilot_u: np.ndarray
    pilot_v: np.ndarray
    pilot_conj_u: np.ndarray
    pilot_conj_v: np.ndarray
    pilot_symbols: np.ndarray
    data_u: np.ndarray
    data_v: np.ndarray
    data_conj_u: np.ndarray
    data_conj_v: np.ndarray
    interp_matrix: csr_matrix
    tier_orders: tuple[int, ...]
    tier_indices: tuple[np.ndarray, ...]
    total_bits: int

    @property
    def num_pilots(self) -> int:
        """Number of independent pilot subcarriers."""
        return int(self.pilot_u.size)

    @property
    def num_data(self) -> int:
        """Number of independent data subcarriers."""
        return int(self.data_u.size)


def _to_shifted(coords: np.ndarray, n: int) -> np.ndarray:
    """Map unshifted FFT indices ``[0, n-1]`` to ``[-n/2, n/2-1]``."""
    return ((coords + n // 2) % n) - n // 2


def _bits_per_symbol(qam_order: int) -> int:
    """Return bits per QAM symbol for supported constellation orders."""
    if qam_order == 4:
        return 2
    if qam_order == 16:
        return 4
    if qam_order == 64:
        return 6
    raise ValueError(f"Unsupported qam_order={qam_order}; expected 4, 16, or 64.")


@lru_cache(maxsize=16)
def build_subcarrier_plan(
    cfg: OFDMConfig,
    rho_max_override: float | None = None,
    qam_order_override: int | None = None,
) -> SubcarrierPlan:
    """Build and cache the Hermitian-symmetric subcarrier plan for ``cfg``."""
    n = cfg.block_size
    if n <= 0 or n % 2 != 0:
        raise ValueError(f"block_size must be a positive even integer, got {n}.")
    if cfg.pilot_step <= 0:
        raise ValueError(f"pilot_step must be positive, got {cfg.pilot_step}.")

    use_adaptive = cfg.adaptive_bit_loading and rho_max_override is None
    if use_adaptive:
        rho_max = cfg.rho_4qam
    else:
        rho_max = cfg.rho_max if rho_max_override is None else rho_max_override
    qam_order = cfg.qam_order if qam_order_override is None else qam_order_override
    _bits_per_symbol(qam_order)

    half = n // 2
    u_grid, v_grid = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    u_tilde = _to_shifted(u_grid, n).astype(np.float64)
    v_tilde = _to_shifted(v_grid, n).astype(np.float64)
    rho = np.sqrt((u_tilde / half) ** 2 + (v_tilde / half) ** 2)

    cu_grid = (-u_grid) % n
    cv_grid = (-v_grid) % n

    # Canonical half-plane: (u, v) strictly precedes its conjugate partner
    # lexicographically. Self-conjugate bins ((0,0), (N/2,0), (0,N/2), (N/2,N/2))
    # have (u, v) == (cu, cv) and are automatically excluded.
    half_plane_mask = (u_grid < cu_grid) | ((u_grid == cu_grid) & (v_grid < cv_grid))
    active_mask = (rho >= cfg.rho_min) & (rho <= rho_max) & half_plane_mask

    pilot_lattice = (u_grid % cfg.pilot_step == 0) & (v_grid % cfg.pilot_step == 0)
    pilot_mask = active_mask & pilot_lattice
    data_mask = active_mask & (~pilot_lattice)

    pilot_u, pilot_v = np.nonzero(pilot_mask)
    data_u, data_v = np.nonzero(data_mask)

    if pilot_u.size == 0:
        raise ValueError(
            "Subcarrier plan contains 0 pilots; check rho_min, rho_max, and pilot_step."
        )
    if data_u.size == 0:
        raise ValueError(
            "Subcarrier plan contains 0 data subcarriers; check rho_min, rho_max, and pilot_step."
        )

    pilot_conj_u = (-pilot_u) % n
    pilot_conj_v = (-pilot_v) % n
    data_conj_u = (-data_u) % n
    data_conj_v = (-data_v) % n

    # Deterministic QPSK pilot symbols via SplitMix64 (matches Rust megacode-core).
    state = (_PILOT_SEED + n) & 0xFFFF_FFFF_FFFF_FFFF
    p_bits_list: list[int] = []
    for _ in range(pilot_u.size * 2):
        state = (state + 0x9E37_79B9_7F4A_7C15) & 0xFFFF_FFFF_FFFF_FFFF
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58_476D_1CE4_E5B9) & 0xFFFF_FFFF_FFFF_FFFF
        z = ((z ^ (z >> 27)) * 0x94D0_49BB_1331_11EB) & 0xFFFF_FFFF_FFFF_FFFF
        z = z ^ (z >> 31)
        p_bits_list.append(z & 1)
    pilot_bits = np.array(p_bits_list, dtype=np.uint8)
    pilot_symbols = map_qam(pilot_bits, qam_order=4)

    # Precompute sparse linear/nearest-neighbor interpolation matrix (pilots -> data).
    p_coords = np.column_stack(
        [
            np.concatenate([_to_shifted(pilot_u, n), _to_shifted(pilot_conj_u, n)]),
            np.concatenate([_to_shifted(pilot_v, n), _to_shifted(pilot_conj_v, n)]),
        ]
    ).astype(np.float64)
    d_coords = np.column_stack([_to_shifted(data_u, n), _to_shifted(data_v, n)]).astype(np.float64)

    tri = Delaunay(p_coords)
    simplices = tri.find_simplex(d_coords)
    n_data = d_coords.shape[0]
    n_pilots_all = p_coords.shape[0]

    rows_list: list[np.ndarray] = []
    cols_list: list[np.ndarray] = []
    vals_list: list[np.ndarray] = []

    inside_idx = np.where(simplices >= 0)[0]
    if inside_idx.size > 0:
        s_ids = simplices[inside_idx]
        X = tri.transform[s_ids, :2]
        Y = d_coords[inside_idx] - tri.transform[s_ids, 2]
        bary2 = np.einsum("ijk,ik->ij", X, Y)
        bary = np.column_stack([bary2, 1.0 - bary2.sum(axis=1)])
        verts = tri.simplices[s_ids]
        rows_list.append(np.repeat(inside_idx, 3))
        cols_list.append(verts.ravel())
        vals_list.append(bary.ravel())

    outside_idx = np.where(simplices < 0)[0]
    if outside_idx.size > 0:
        tree = cKDTree(p_coords)
        _, nn_cols = tree.query(d_coords[outside_idx])
        rows_list.append(outside_idx)
        cols_list.append(nn_cols)
        vals_list.append(np.ones(outside_idx.size, dtype=np.float64))

    interp_matrix = csr_matrix(
        (np.concatenate(vals_list), (np.concatenate(rows_list), np.concatenate(cols_list))),
        shape=(n_data, n_pilots_all),
        dtype=np.float64,
    )

    if use_adaptive:
        data_rho = rho[data_mask]
        idx_64 = np.where(data_rho < cfg.rho_64qam)[0]
        idx_16 = np.where((data_rho >= cfg.rho_64qam) & (data_rho < cfg.rho_16qam))[0]
        idx_4 = np.where(data_rho >= cfg.rho_16qam)[0]
        tiers_o: list[int] = []
        tiers_i: list[np.ndarray] = []
        for order, idx in ((64, idx_64), (16, idx_16), (4, idx_4)):
            if idx.size > 0:
                tiers_o.append(order)
                tiers_i.append(idx)
        tier_orders = tuple(tiers_o)
        tier_indices = tuple(tiers_i)
        total_bits = sum(idx.size * _bits_per_symbol(o) for o, idx in zip(tier_orders, tier_indices))
    else:
        tier_orders = (qam_order,)
        tier_indices = (np.arange(data_u.size, dtype=np.intp),)
        total_bits = int(data_u.size) * _bits_per_symbol(qam_order)

    return SubcarrierPlan(
        block_size=n,
        pilot_u=pilot_u,
        pilot_v=pilot_v,
        pilot_conj_u=pilot_conj_u,
        pilot_conj_v=pilot_conj_v,
        pilot_symbols=pilot_symbols,
        data_u=data_u,
        data_v=data_v,
        data_conj_u=data_conj_u,
        data_conj_v=data_conj_v,
        interp_matrix=interp_matrix,
        tier_orders=tier_orders,
        tier_indices=tier_indices,
        total_bits=total_bits,
    )


def data_capacity_bits(cfg: OFDMConfig) -> int:
    """Return the payload capacity of one 2D-OFDM block in bits."""
    return build_subcarrier_plan(cfg).total_bits


def _chroma_capacity_bits(cfg: OFDMConfig) -> int:
    """Return the payload capacity of a single chroma channel in bits."""
    plan = build_subcarrier_plan(
        cfg,
        rho_max_override=cfg.chroma_rho_max,
        qam_order_override=cfg.chroma_qam_order,
    )
    return plan.num_data * _bits_per_symbol(cfg.chroma_qam_order)


def total_capacity_bits(cfg: OFDMConfig) -> int:
    """Return total frame payload capacity in bits (luma only or Y + Cb + Cr)."""
    luma_bits = data_capacity_bits(cfg)
    if not cfg.use_chroma:
        return luma_bits
    return luma_bits + 2 * _chroma_capacity_bits(cfg)


def _constellation_and_bits(qam_order: int) -> tuple[np.ndarray, np.ndarray]:
    """Return unit-power Gray-coded constellation points and their bit labels."""
    if qam_order == 4:
        # 2 bits: (b0 -> I, b1 -> Q), 0 -> +1, 1 -> -1
        bits = np.array([[0, 0], [0, 1], [1, 0], [1, 1]], dtype=np.uint8)
        i_val = np.where(bits[:, 0] == 0, 1.0, -1.0)
        q_val = np.where(bits[:, 1] == 0, 1.0, -1.0)
        points = (i_val + 1j * q_val) / np.sqrt(2.0)
        return points, bits

    if qam_order == 16:
        # 4 bits: (b0, b1) -> I, (b2, b3) -> Q with Gray PAM-4:
        # 00 -> -3, 01 -> -1, 11 -> +1, 10 -> +3
        pam_map = {(0, 0): -3.0, (0, 1): -1.0, (1, 1): 1.0, (1, 0): 3.0}
        bits_list = []
        points_list = []
        for idx in range(16):
            b = [(idx >> (3 - k)) & 1 for k in range(4)]
            i_val = pam_map[(b[0], b[1])]
            q_val = pam_map[(b[2], b[3])]
            bits_list.append(b)
            points_list.append((i_val + 1j * q_val) / np.sqrt(10.0))
        return np.array(points_list, dtype=np.complex128), np.array(bits_list, dtype=np.uint8)

    if qam_order == 64:
        # 6 bits: (b0, b1, b2) -> I, (b3, b4, b5) -> Q with Gray PAM-8
        pam8 = {
            (0, 0, 0): -7.0,
            (0, 0, 1): -5.0,
            (0, 1, 1): -3.0,
            (0, 1, 0): -1.0,
            (1, 1, 0): 1.0,
            (1, 1, 1): 3.0,
            (1, 0, 1): 5.0,
            (1, 0, 0): 7.0,
        }
        bits_list = []
        points_list = []
        for idx in range(64):
            b = [(idx >> (5 - k)) & 1 for k in range(6)]
            i_val = pam8[(b[0], b[1], b[2])]
            q_val = pam8[(b[3], b[4], b[5])]
            bits_list.append(b)
            points_list.append((i_val + 1j * q_val) / np.sqrt(42.0))
        return np.array(points_list, dtype=np.complex128), np.array(bits_list, dtype=np.uint8)

    raise ValueError(f"Unsupported qam_order={qam_order}; expected 4, 16, or 64.")


def map_qam(bits: np.ndarray, qam_order: int) -> np.ndarray:
    """Map a 1D bit array to unit-average-power Gray-coded QAM symbols."""
    bits_arr = np.asarray(bits, dtype=np.uint8)
    if bits_arr.ndim != 1:
        raise ValueError(f"bits must be 1D, got shape {bits_arr.shape}.")

    bps = _bits_per_symbol(qam_order)
    if bits_arr.size % bps != 0:
        raise ValueError(
            f"bits length ({bits_arr.size}) must be a multiple of {bps} for {qam_order}-QAM."
        )

    points, _ = _constellation_and_bits(qam_order)
    grouped = bits_arr.reshape(-1, bps)
    weights = (1 << np.arange(bps - 1, -1, -1, dtype=np.uint8))
    indices = (grouped & 1) @ weights
    return points[indices]


def demap_llr(symbols: np.ndarray, qam_order: int, noise_var: float) -> np.ndarray:
    """Compute Max-Log-MAP LLRs (positive -> bit 0, negative -> bit 1)."""
    sym = np.asarray(symbols, dtype=np.complex128).ravel()
    points, bit_table = _constellation_and_bits(qam_order)
    bps = bit_table.shape[1]
    n0 = max(float(noise_var), _MIN_NOISE_VAR)

    # Squared Euclidean distance to every constellation point: shape (M, qam_order)
    d2 = np.abs(sym[:, None] - points[None, :]) ** 2

    llrs = np.empty((sym.size, bps), dtype=np.float64)
    for bit_idx in range(bps):
        mask_1 = bit_table[:, bit_idx] == 1
        mask_0 = ~mask_1
        min_d2_1 = np.min(d2[:, mask_1], axis=1)
        min_d2_0 = np.min(d2[:, mask_0], axis=1)
        llrs[:, bit_idx] = (min_d2_1 - min_d2_0) / n0

    return llrs.ravel()


def bits_from_llrs(llrs: np.ndarray) -> np.ndarray:
    """Make hard bit decisions from LLRs (positive -> 0, negative -> 1)."""
    return (np.asarray(llrs) < 0.0).astype(np.uint8)


def _encode_channel_block(
    bits: np.ndarray,
    cfg: OFDMConfig,
    rho_max: float | None = None,
    qam_order: int | None = None,
) -> np.ndarray:
    """Encode bits into a single 2D DCO-OFDM spatial block with CP in ``[0, 1]``."""
    bits_arr = np.asarray(bits, dtype=np.uint8)
    if bits_arr.ndim != 1:
        raise ValueError(f"bits must be 1D, got shape {bits_arr.shape}.")

    plan = build_subcarrier_plan(
        cfg, rho_max_override=rho_max, qam_order_override=qam_order
    )
    cap = plan.total_bits
    if bits_arr.size > cap:
        raise ValueError(f"bits length ({bits_arr.size}) exceeds block capacity ({cap}).")

    if bits_arr.size < cap:
        padded = np.zeros(cap, dtype=np.uint8)
        padded[: bits_arr.size] = bits_arr
        bits_arr = padded

    data_syms = np.empty(plan.num_data, dtype=np.complex128)
    offset = 0
    for order, idx in zip(plan.tier_orders, plan.tier_indices):
        n_bits = idx.size * _bits_per_symbol(order)
        data_syms[idx] = map_qam(bits_arr[offset : offset + n_bits], order)
        offset += n_bits

    n = cfg.block_size
    spectrum = np.zeros((n, n), dtype=np.complex128)
    spectrum[plan.pilot_u, plan.pilot_v] = plan.pilot_symbols
    spectrum[plan.pilot_conj_u, plan.pilot_conj_v] = np.conj(plan.pilot_symbols)
    spectrum[plan.data_u, plan.data_v] = data_syms
    spectrum[plan.data_conj_u, plan.data_conj_v] = np.conj(data_syms)

    spatial = np.fft.ifft2(spectrum, norm="ortho").real

    sigma = float(np.std(spatial)) + 1e-9
    scale = 0.5 / (cfg.dco_k_clip * sigma)
    x_lin = np.clip(0.5 + spatial * scale, 0.0, 1.0)

    if cfg.cp_len > 0:
        return np.pad(x_lin, cfg.cp_len, mode="wrap")
    return x_lin


def encode_block(bits: np.ndarray, cfg: OFDMConfig) -> np.ndarray:
    """Encode bits into a 2D DCO-OFDM spatial block with cyclic prefix in [0, 1]."""
    return _encode_channel_block(bits, cfg, None, None)


def encode_frame_blocks(bits: np.ndarray, cfg: OFDMConfig) -> np.ndarray:
    """Encode bits into a 2D luma block or 3D ``(Y, Cb, Cr)`` block stack."""
    bits_arr = np.asarray(bits, dtype=np.uint8)
    if bits_arr.ndim != 1:
        raise ValueError(f"bits must be 1D, got shape {bits_arr.shape}.")

    cap = total_capacity_bits(cfg)
    if bits_arr.size > cap:
        raise ValueError(f"bits length ({bits_arr.size}) exceeds frame capacity ({cap}).")

    if bits_arr.size < cap:
        padded = np.zeros(cap, dtype=np.uint8)
        padded[: bits_arr.size] = bits_arr
        bits_arr = padded

    if not cfg.use_chroma:
        return encode_block(bits_arr, cfg)

    y_cap = data_capacity_bits(cfg)
    c_cap = _chroma_capacity_bits(cfg)

    y_bits = bits_arr[:y_cap]
    cb_bits = bits_arr[y_cap : y_cap + c_cap]
    cr_bits = bits_arr[y_cap + c_cap : y_cap + 2 * c_cap]

    y_block = _encode_channel_block(y_bits, cfg, None, None)
    cb_block = _encode_channel_block(
        cb_bits, cfg, cfg.chroma_rho_max, cfg.chroma_qam_order
    )
    cr_block = _encode_channel_block(
        cr_bits, cfg, cfg.chroma_rho_max, cfg.chroma_qam_order
    )
    return np.stack([y_block, cb_block, cr_block], axis=-1).astype(np.float32)


def _interpolate_channel(
    plan: SubcarrierPlan,
    h_pilots: np.ndarray,
) -> np.ndarray:
    """Interpolate complex channel estimates from pilots to data subcarriers."""
    h_all_pilots = np.concatenate([h_pilots, np.conj(h_pilots)])
    return plan.interp_matrix @ h_all_pilots


def _decode_channel_block(
    rx_block: np.ndarray,
    cfg: OFDMConfig,
    rho_max: float | None = None,
    qam_order: int | None = None,
    noise_var: float = 0.02,
) -> tuple[np.ndarray, np.ndarray]:
    """Decode a single received 2D-OFDM block into ``(hard_bits, llrs)``."""
    rx = np.asarray(rx_block, dtype=np.float64)
    expected = (cfg.padded_size, cfg.padded_size)
    if rx.shape != expected:
        raise ValueError(f"rx_block must have shape {expected}, got {rx.shape}.")

    cp = cfg.cp_len
    rx_core = rx[cp:-cp, cp:-cp] if cp > 0 else rx
    rx_centered = rx_core - np.mean(rx_core)

    spectrum_rx = np.fft.fft2(rx_centered, norm="ortho")
    plan = build_subcarrier_plan(
        cfg, rho_max_override=rho_max, qam_order_override=qam_order
    )

    h_pilots = spectrum_rx[plan.pilot_u, plan.pilot_v] / plan.pilot_symbols
    h_data = _interpolate_channel(plan, h_pilots)

    y_data = spectrum_rx[plan.data_u, plan.data_v]
    n0 = max(float(noise_var), _MIN_NOISE_VAR)
    # Unbiased regularized equalization (prevents radial shrinkage on 16/64-QAM)
    s_hat = y_data * np.conj(h_data) / (np.abs(h_data) ** 2 + 1e-6)

    llrs = np.empty(plan.total_bits, dtype=np.float64)
    offset = 0
    for order, idx in zip(plan.tier_orders, plan.tier_indices):
        n_bits = idx.size * _bits_per_symbol(order)
        llrs[offset : offset + n_bits] = demap_llr(s_hat[idx], order, n0)
        offset += n_bits
    hard_bits = bits_from_llrs(llrs)
    return hard_bits, llrs


def decode_block(
    rx_block: np.ndarray,
    cfg: OFDMConfig,
    noise_var: float = 0.02,
) -> tuple[np.ndarray, np.ndarray]:
    """Decode a received 2D-OFDM block into ``(hard_bits, llrs)``."""
    return _decode_channel_block(
        rx_block, cfg, None, None, noise_var=noise_var
    )


def decode_frame_blocks(
    rx_blocks: np.ndarray,
    cfg: OFDMConfig,
    noise_var: float = 0.02,
) -> tuple[np.ndarray, np.ndarray]:
    """Decode a 2D luma block or 3D ``(Y, Cb, Cr)`` block stack."""
    rx = np.asarray(rx_blocks)
    if rx.ndim == 2:
        return decode_block(rx, cfg, noise_var=noise_var)

    expected_3d = (cfg.padded_size, cfg.padded_size, 3)
    if rx.ndim == 3 and rx.shape == expected_3d:
        if not cfg.use_chroma:
            return decode_block(rx[:, :, 0], cfg, noise_var=noise_var)

        y_bits, y_llrs = _decode_channel_block(
            rx[:, :, 0], cfg, None, None, noise_var=noise_var
        )
        cb_bits, cb_llrs = _decode_channel_block(
            rx[:, :, 1],
            cfg,
            cfg.chroma_rho_max,
            cfg.chroma_qam_order,
            noise_var=noise_var,
        )
        cr_bits, cr_llrs = _decode_channel_block(
            rx[:, :, 2],
            cfg,
            cfg.chroma_rho_max,
            cfg.chroma_qam_order,
            noise_var=noise_var,
        )
        return (
            np.concatenate([y_bits, cb_bits, cr_bits]),
            np.concatenate([y_llrs, cb_llrs, cr_llrs]),
        )

    raise ValueError(
        f"rx_blocks must have shape {(cfg.padded_size, cfg.padded_size)} or {expected_3d}, got {rx.shape}."
    )

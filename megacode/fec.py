"""Two-tier inner FEC: systematic LDPC codec and 2D bit interleaver.

Provides a fast, vectorized systematic LDPC codec (default ``n=1024, k=832``,
rate ``0.8125``) decoded via Normalized Min-Sum Belief Propagation, plus a 2D
block bit/LLR interleaver to spread burst spatial errors across LDPC codewords.

LLR sign convention matches :mod:`megacode.ofdm`:
``llr > 0`` favors bit ``0``; ``llr < 0`` favors bit ``1``.
"""

from __future__ import annotations

import numpy as np

DEFAULT_LDPC_N = 2048
DEFAULT_LDPC_K = 1664
_DEFAULT_ALPHA = 0.75
_DEFAULT_SEED = 42
_LARGE_LLR = np.float32(1e6)


def _build_peg_parity_check(n: int, k: int, seed: int = _DEFAULT_SEED) -> np.ndarray:
    """Construct a 4-cycle-free systematic parity-check matrix ``H = [H_i | H_p]``.

    ``H_p`` is an invertible ``(m, m)`` dual-diagonal matrix with a single
    weight-3 first column, and ``H_i`` is constructed via greedy Progressive
    Edge Growth (PEG) avoiding 4-cycles.
    """
    m = n - k
    if m < 4 or k <= 0:
        raise ValueError(f"Invalid LDPC dimensions (n={n}, k={k}); need 0 < k <= n - 4.")

    rng_state = seed & 0xFFFF_FFFF_FFFF_FFFF
    h = np.zeros((m, n), dtype=np.uint8)

    # Dual-diagonal invertible H_p (m x m)
    h[0, k] = 1
    h[m // 2, k] = 1
    h[m - 1, k] = 1
    for i in range(m - 1):
        h[i, k + 1 + i] = 1
        h[i + 1, k + 1 + i] = 1

    row_deg = h[:, k:].sum(axis=1).astype(np.int32)
    half_k = k // 2

    for v in range(k):
        dv = 4 if v < half_k else 3
        chosen: list[int] = []
        forbidden: set[int] = set()
        for _ in range(dv):
            cands = [c for c in range(m) if c not in chosen and c not in forbidden]
            if not cands:
                cands = [c for c in range(m) if c not in chosen]
            min_d = min(row_deg[c] for c in cands)
            best = [c for c in cands if row_deg[c] == min_d]
            rng_state = (rng_state + 0x9E37_79B9_7F4A_7C15) & 0xFFFF_FFFF_FFFF_FFFF
            z = rng_state
            z = ((z ^ (z >> 30)) * 0xBF58_476D_1CE4_E5B9) & 0xFFFF_FFFF_FFFF_FFFF
            z = ((z ^ (z >> 27)) * 0x94D0_49BB_1331_11EB) & 0xFFFF_FFFF_FFFF_FFFF
            z = z ^ (z >> 31)
            c_pick = best[z % len(best)]
            chosen.append(c_pick)
            row_deg[c_pick] += 1
            h[c_pick, v] = 1

            # Mark checks reachable in 2 hops to prevent 4-cycles
            for c_cur in chosen:
                vs = np.where(h[c_cur] == 1)[0]
                for v2 in vs:
                    if v2 != v:
                        for c2 in np.where(h[:, v2] == 1)[0]:
                            forbidden.add(int(c2))

    return h


def _compute_parity_generator(h: np.ndarray, k: int) -> np.ndarray:
    """Compute ``P_mat = H_p^{-1} H_i mod 2`` of shape ``(m, k)``."""
    m = h.shape[0]
    hp = h[:, k:].copy()
    hi = h[:, :k].copy()
    aug = np.hstack([hp, np.eye(m, dtype=np.uint8)])

    for col in range(m):
        pivots = np.where(aug[col:, col] == 1)[0]
        if pivots.size == 0:
            raise ValueError("Parity submatrix H_p is singular.")
        piv = int(pivots[0]) + col
        if piv != col:
            aug[[col, piv]] = aug[[piv, col]]
        rows = np.where(aug[:, col] == 1)[0]
        rows = rows[rows != col]
        aug[rows] ^= aug[col]

    hp_inv = aug[:, m:]
    return ((hp_inv.astype(np.int32) @ hi.astype(np.int32)) & 1).astype(np.uint8)


class LDPCCodec:
    """Vectorized systematic LDPC encoder and Normalized Min-Sum BP decoder.

    Args:
        n: Codeword length in bits.
        k: Information payload length in bits.
        alpha: Min-Sum normalization factor in ``(0, 1]``.
        seed: Deterministic seed for parity-check matrix construction.
    """

    def __init__(
        self,
        n: int = DEFAULT_LDPC_N,
        k: int = DEFAULT_LDPC_K,
        alpha: float = _DEFAULT_ALPHA,
        seed: int = _DEFAULT_SEED,
    ) -> None:
        self.n = n
        self.k = k
        self.m = n - k
        self.alpha = np.float32(alpha)

        self.h = _build_peg_parity_check(n, k, seed=seed)
        self.h_t_i32 = self.h.T.astype(np.int32)
        self.p_mat_t_i32 = _compute_parity_generator(self.h, k).T.astype(np.int32)

        # Precompute contiguous gather tables for vectorized BP
        self._max_dc = int(self.h.sum(axis=1).max())
        self._max_dv = int(self.h.sum(axis=0).max())

        c_to_v = np.full((self.m, self._max_dc), n, dtype=np.int32)
        edge_id_map: dict[tuple[int, int], int] = {}
        for r in range(self.m):
            vs = np.where(self.h[r] == 1)[0]
            c_to_v[r, : len(vs)] = vs
            for j, v in enumerate(vs):
                edge_id_map[(r, int(v))] = r * self._max_dc + j

        dummy_c_slot = self.m * self._max_dc
        v_to_cslot = np.full((n, self._max_dv), dummy_c_slot, dtype=np.int32)
        cslot_to_vslot = np.full(
            self.m * self._max_dc, n * self._max_dv, dtype=np.int32
        )
        for v in range(n):
            cs = np.where(self.h[:, v] == 1)[0]
            for d, r in enumerate(cs):
                cslot = edge_id_map[(int(r), v)]
                v_to_cslot[v, d] = cslot
                cslot_to_vslot[cslot] = v * self._max_dv + d

        self._c_to_v = c_to_v
        self._c_to_v_valid = c_to_v < n
        self._v_to_cslot = v_to_cslot
        self._cslot_to_vslot = cslot_to_vslot
        self._col_idx = np.arange(self._max_dc, dtype=np.int32)[None, None, :]

    @property
    def rate(self) -> float:
        """Code rate ``k / n``."""
        return self.k / self.n

    def encode(self, info_bits: np.ndarray) -> np.ndarray:
        """Systematically encode ``info_bits`` into LDPC codewords.

        Args:
            info_bits: 1D array of length ``B * k`` or 2D array of shape ``(B, k)``.

        Returns:
            ``uint8`` array of ``0/1`` bits with shape ``(B * n,)`` or ``(B, n)``
            matching the dimensionality of ``info_bits``.
        """
        arr = np.asarray(info_bits, dtype=np.uint8)
        was_1d = arr.ndim == 1
        if was_1d:
            if arr.size == 0 or arr.size % self.k != 0:
                raise ValueError(
                    f"info_bits length ({arr.size}) must be a positive multiple of k={self.k}."
                )
            batch = arr.reshape(-1, self.k)
        elif arr.ndim == 2 and arr.shape[1] == self.k:
            batch = arr
        else:
            raise ValueError(
                f"Expected 1D (multiple of {self.k}) or 2D (*, {self.k}), got {arr.shape}."
            )

        parity = ((batch.astype(np.int32) & 1) @ self.p_mat_t_i32) & 1
        cw = np.hstack([batch & 1, parity.astype(np.uint8)])
        return cw.ravel() if was_1d else cw

    def _syndrome_ok(self, hard: np.ndarray) -> np.ndarray:
        """Return boolean mask of shape ``(B,)`` where ``H @ c^T == 0 (mod 2)``."""
        syn = (hard.astype(np.int32) @ self.h_t_i32) & 1
        return ~np.any(syn, axis=1)

    def decode_llr(self, llrs: np.ndarray, max_iter: int = 20) -> np.ndarray:
        """Decode soft LLRs using vectorized Normalized Min-Sum BP.

        Args:
            llrs: 1D float array of length ``B * n`` or 2D array of shape ``(B, n)``.
                Positive values favor bit ``0``; negative values favor bit ``1``.
            max_iter: Maximum belief propagation iterations.

        Returns:
            Decoded ``uint8`` information bits of length ``B * k`` or shape ``(B, k)``.
        """
        arr = np.asarray(llrs, dtype=np.float32)
        was_1d = arr.ndim == 1
        if was_1d:
            if arr.size == 0 or arr.size % self.n != 0:
                raise ValueError(
                    f"llrs length ({arr.size}) must be a positive multiple of n={self.n}."
                )
            batch = arr.reshape(-1, self.n)
        elif arr.ndim == 2 and arr.shape[1] == self.n:
            batch = arr
        else:
            raise ValueError(
                f"Expected 1D (multiple of {self.n}) or 2D (*, {self.n}), got {arr.shape}."
            )

        bsz = batch.shape[0]
        hard_out = (batch < 0.0).astype(np.uint8)
        ok_mask = self._syndrome_ok(hard_out)
        if np.all(ok_mask) or max_iter <= 0:
            res = hard_out[:, : self.k]
            return res.ravel() if was_1d else res

        # Run BP only on codewords that failed the initial syndrome check
        active_idx = np.where(~ok_mask)[0]
        sub_llrs = batch[active_idx]
        sub_hard = self._decode_active_batch(sub_llrs, max_iter=max_iter)
        hard_out[active_idx, : self.k] = sub_hard

        res = hard_out[:, : self.k]
        return res.ravel() if was_1d else res

    def _decode_active_batch(self, llrs_batch: np.ndarray, max_iter: int) -> np.ndarray:
        """Run Normalized Min-Sum BP on a batch of unconverged codewords."""
        bsz = llrs_batch.shape[0]
        out_k = np.empty((bsz, self.k), dtype=np.uint8)
        active = np.arange(bsz)

        ch_llr = np.zeros((bsz, self.n + 1), dtype=np.float32)
        ch_llr[:, : self.n] = llrs_batch

        q = ch_llr[:, self._c_to_v]
        q[:, ~self._c_to_v_valid] = _LARGE_LLR

        m_dc = self.m * self._max_dc
        n_dv = self.n * self._max_dv
        r_flat = np.zeros((bsz, m_dc + 1), dtype=np.float32)
        q_by_v = np.empty((bsz, n_dv + 1), dtype=np.float32)
        q_by_v[:, -1] = _LARGE_LLR

        for _ in range(max_iter):
            cur_bsz = active.size
            abs_q = np.abs(q)
            sgn_q = np.where(q < 0.0, np.float32(-1.0), np.float32(1.0))
            tot_sgn = np.prod(sgn_q, axis=2, keepdims=True)

            part2 = np.partition(abs_q, 1, axis=2)
            min1 = part2[:, :, 0:1]
            min2 = part2[:, :, 1:2]
            mag = np.where(abs_q == min1, min2, min1) * self.alpha

            r = tot_sgn * sgn_q * mag
            r[:, ~self._c_to_v_valid] = 0.0
            r_flat[:cur_bsz, :m_dc] = r.reshape(cur_bsz, m_dc)

            r_by_v = r_flat[:cur_bsz, self._v_to_cslot]
            total = llrs_batch + r_by_v.sum(axis=2)
            hard = (total < 0.0).astype(np.uint8)

            ok = self._syndrome_ok(hard)
            if np.any(ok):
                out_k[active[ok]] = hard[ok, : self.k]
                if np.all(ok):
                    return out_k
                keep = ~ok
                active = active[keep]
                llrs_batch = llrs_batch[keep]
                hard = hard[keep]
                total = total[keep]
                r_by_v = r_by_v[keep]
                cur_bsz = active.size

            q_by_v[:cur_bsz, :n_dv] = (total[:, :, None] - r_by_v).reshape(cur_bsz, n_dv)
            q = q_by_v[:cur_bsz, self._cslot_to_vslot].reshape(cur_bsz, self.m, self._max_dc)

        out_k[active] = hard[:, : self.k]
        return out_k


_DEFAULT_CODEC = LDPCCodec(n=DEFAULT_LDPC_N, k=DEFAULT_LDPC_K)

LDPC_RATE_PARAMS: dict[str, tuple[int, int]] = {
    "high": (DEFAULT_LDPC_N, DEFAULT_LDPC_K),  # rate 0.8125
    "balanced": (2048, 1360),                  # rate ~0.664
    "rugged": (2048, 1024),                    # rate 0.50
}

_CODEC_CACHE: dict[str, LDPCCodec] = {
    "high": _DEFAULT_CODEC,
}


def get_ldpc_codec(rate: str = "high") -> LDPCCodec:
    """Return a cached :class:`LDPCCodec` for a named rate profile.

    Supported profiles: ``"high"`` (rate 0.8125), ``"balanced"`` (rate ~0.664),
    and ``"rugged"`` (rate 0.50).
    """
    if rate not in LDPC_RATE_PARAMS:
        raise ValueError(
            f"Unsupported ecc_rate={rate!r}; expected one of {tuple(LDPC_RATE_PARAMS)}."
        )
    codec = _CODEC_CACHE.get(rate)
    if codec is None:
        n, k = LDPC_RATE_PARAMS[rate]
        codec = LDPCCodec(n=n, k=k)
        _CODEC_CACHE[rate] = codec
    return codec


def ldpc_encode(info_bits: np.ndarray) -> np.ndarray:
    """Encode information bits using the default ``(2048, 1664)`` systematic LDPC codec."""
    return _DEFAULT_CODEC.encode(info_bits)


def ldpc_decode_llr(llrs: np.ndarray, max_iter: int = 20) -> np.ndarray:
    """Decode soft LLRs using the default ``(2048, 1664)`` Normalized Min-Sum LDPC codec."""
    return _DEFAULT_CODEC.decode_llr(llrs, max_iter=max_iter)


def _default_interleave_rows(length: int) -> int:
    """Choose a balanced row count for the 2D block interleaver."""
    if length <= 1:
        return 1
    if length >= 1024 and length % 32 == 0:
        return 32
    root = int(np.sqrt(length))
    for r in range(root, 1, -1):
        if length % r == 0:
            return r
    return min(32, length)


def interleave_bits(bits: np.ndarray, rows: int | None = None) -> np.ndarray:
    """Interleave a 1D bit or LLR array via a 2D block matrix (write rows, read columns).

    Works for arbitrary lengths ``N`` and preserves ``dtype``.
    """
    arr = np.asarray(bits)
    if arr.ndim != 1:
        raise ValueError(f"Expected 1D array, got shape {arr.shape}.")
    n = arr.size
    if n <= 1:
        return arr.copy()

    r = _default_interleave_rows(n) if rows is None else int(rows)
    if r <= 0:
        raise ValueError(f"rows must be positive, got {r}.")
    if r >= n:
        return arr.copy()

    if n % r == 0:
        return arr.reshape(r, n // r).T.ravel()

    cols = (n + r - 1) // r
    idx = np.arange(r * cols, dtype=np.intp).reshape(r, cols).T.ravel()
    return arr[idx[idx < n]]


def deinterleave_bits(arr: np.ndarray, rows: int | None = None) -> np.ndarray:
    """Invert :func:`interleave_bits` on a 1D bit or LLR array."""
    data = np.asarray(arr)
    if data.ndim != 1:
        raise ValueError(f"Expected 1D array, got shape {data.shape}.")
    n = data.size
    if n <= 1:
        return data.copy()

    r = _default_interleave_rows(n) if rows is None else int(rows)
    if r <= 0:
        raise ValueError(f"rows must be positive, got {r}.")
    if r >= n:
        return data.copy()

    if n % r == 0:
        return data.reshape(n // r, r).T.ravel()

    cols = (n + r - 1) // r
    perm = np.arange(r * cols, dtype=np.intp).reshape(r, cols).T.ravel()
    perm = perm[perm < n]
    out = np.empty_like(data)
    out[perm] = data
    return out

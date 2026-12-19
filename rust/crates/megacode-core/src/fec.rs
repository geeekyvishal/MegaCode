//! Two-tier inner FEC: systematic LDPC codec and 2D bit/LLR interleaver.
//!
//! LLR sign convention matches `ofdm`:
//! - `llr > 0.0` favors bit `0`
//! - `llr < 0.0` favors bit `1`

pub const DEFAULT_LDPC_N: usize = 2048;
pub const DEFAULT_LDPC_K: usize = 1664;
const DEFAULT_ALPHA: f32 = 0.75;
const DEFAULT_SEED: u64 = 42;

/// Deterministic SplitMix64 PRNG for PEG parity-check matrix construction.
struct SplitMix64(u64);

impl SplitMix64 {
    fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }

    fn gen_range(&mut self, bound: usize) -> usize {
        (self.next_u64() % (bound as u64)) as usize
    }
}

/// Systematic LDPC encoder and Normalized Min-Sum Belief Propagation decoder.
#[derive(Debug, Clone)]
pub struct LdpcCodec {
    pub n: usize,
    pub k: usize,
    pub m: usize,
    alpha: f32,
    /// Packed parity generator transpose: `k` rows, each `words_m` u64s.
    p_mat_t: Vec<u64>,
    words_m: usize,
    /// CSR representation of check-to-variable edges.
    check_offsets: Vec<usize>,
    edge_var: Vec<usize>,
    /// CSR representation of variable-to-edge indices.
    var_offsets: Vec<usize>,
    var_edges: Vec<usize>,
}

impl Default for LdpcCodec {
    fn default() -> Self {
        Self::new(DEFAULT_LDPC_N, DEFAULT_LDPC_K, DEFAULT_ALPHA, DEFAULT_SEED)
    }
}

/// Return `(n, k)` LDPC dimensions for a named error-correction rate profile.
pub fn ldpc_params_for_rate(rate: &str) -> Option<(usize, usize)> {
    match rate {
        "high" => Some((DEFAULT_LDPC_N, DEFAULT_LDPC_K)),
        "balanced" => Some((2048, 1360)),
        "rugged" => Some((2048, 1024)),
        _ => None,
    }
}

impl LdpcCodec {
    /// Construct an `LdpcCodec` for a named rate profile (`"high"`, `"balanced"`, `"rugged"`).
    pub fn for_rate(rate: &str) -> Self {
        let (n, k) = ldpc_params_for_rate(rate).unwrap_or((DEFAULT_LDPC_N, DEFAULT_LDPC_K));
        Self::new(n, k, DEFAULT_ALPHA, DEFAULT_SEED)
    }

    /// Construct a systematic PEG LDPC codec with Normalized Min-Sum BP.
    pub fn new(n: usize, k: usize, alpha: f32, seed: u64) -> Self {
        let m = n.checked_sub(k).expect("n must be >= k");
        assert!(m >= 4 && k > 0, "Invalid LDPC dimensions (n={n}, k={k})");

        let (row_vars, col_checks) = build_peg_parity_check(n, k, seed);
        let words_m = (m + 63) / 64;
        let p_mat_t = compute_parity_generator_t(&col_checks, k, m, words_m);

        let total_edges: usize = row_vars.iter().map(Vec::len).sum();
        let mut check_offsets = Vec::with_capacity(m + 1);
        let mut edge_var = Vec::with_capacity(total_edges);
        let mut var_edge_lists = vec![Vec::new(); n];

        let mut offset = 0usize;
        for vars in &row_vars {
            check_offsets.push(offset);
            for &v in vars {
                let eid = edge_var.len();
                edge_var.push(v);
                var_edge_lists[v].push(eid);
            }
            offset += vars.len();
        }
        check_offsets.push(offset);

        let mut var_offsets = Vec::with_capacity(n + 1);
        let mut var_edges = Vec::with_capacity(total_edges);
        let mut v_off = 0usize;
        for edges in &var_edge_lists {
            var_offsets.push(v_off);
            var_edges.extend_from_slice(edges);
            v_off += edges.len();
        }
        var_offsets.push(v_off);

        Self {
            n,
            k,
            m,
            alpha,
            p_mat_t,
            words_m,
            check_offsets,
            edge_var,
            var_offsets,
            var_edges,
        }
    }

    /// Code rate `k / n`.
    pub fn rate(&self) -> f64 {
        self.k as f64 / self.n as f64
    }

    /// Systematically encode `info_bits` (length must be a multiple of `self.k`) into `0/1` codewords.
    pub fn encode(&self, info_bits: &[u8]) -> Vec<u8> {
        if info_bits.is_empty() {
            return Vec::new();
        }
        assert_eq!(
            info_bits.len() % self.k,
            0,
            "info_bits length ({}) must be a multiple of k={}",
            info_bits.len(),
            self.k
        );

        let num_cw = info_bits.len() / self.k;
        let mut out = Vec::with_capacity(num_cw * self.n);
        let mut parity_words = vec![0u64; self.words_m];

        for cw_idx in 0..num_cw {
            let info = &info_bits[cw_idx * self.k..(cw_idx + 1) * self.k];
            parity_words.fill(0);

            for (v, &bit) in info.iter().enumerate() {
                let b = bit & 1;
                out.push(b);
                if b != 0 {
                    let row = &self.p_mat_t[v * self.words_m..(v + 1) * self.words_m];
                    for (pw, &rw) in parity_words.iter_mut().zip(row.iter()) {
                        *pw ^= rw;
                    }
                }
            }

            for p in 0..self.m {
                let word = parity_words[p / 64];
                out.push(((word >> (p % 64)) & 1) as u8);
            }
        }

        out
    }

    /// Decode soft LLRs (length must be a multiple of `self.n`) using Normalized Min-Sum BP.
    pub fn decode_llr(&self, llrs: &[f32], max_iter: usize) -> Vec<u8> {
        if llrs.is_empty() {
            return Vec::new();
        }
        assert_eq!(
            llrs.len() % self.n,
            0,
            "llrs length ({}) must be a multiple of n={}",
            llrs.len(),
            self.n
        );

        let num_cw = llrs.len() / self.n;
        let mut out = vec![0u8; num_cw * self.k];
        let mut active_indices = Vec::new();

        let mut hard = vec![0u8; self.n];
        for cw_idx in 0..num_cw {
            let ch = &llrs[cw_idx * self.n..(cw_idx + 1) * self.n];
            for (h, &l) in hard.iter_mut().zip(ch.iter()) {
                *h = u8::from(l < 0.0);
            }
            if self.syndrome_ok(&hard) || max_iter == 0 {
                out[cw_idx * self.k..(cw_idx + 1) * self.k].copy_from_slice(&hard[..self.k]);
            } else {
                active_indices.push(cw_idx);
            }
        }

        if active_indices.is_empty() {
            return out;
        }

        let num_edges = self.edge_var.len();
        struct BpState {
            cw_idx: usize,
            q: Vec<f32>,
            r_msg: Vec<f32>,
            total: Vec<f32>,
            hard: Vec<u8>,
        }

        let mut batch: Vec<BpState> = active_indices
            .into_iter()
            .map(|cw_idx| {
                let ch = &llrs[cw_idx * self.n..(cw_idx + 1) * self.n];
                let q = self.edge_var.iter().map(|&v| ch[v]).collect();
                BpState {
                    cw_idx,
                    q,
                    r_msg: vec![0.0; num_edges],
                    total: vec![0.0; self.n],
                    hard: vec![0; self.n],
                }
            })
            .collect();

        for _ in 0..max_iter {
            let mut idx = 0;
            while idx < batch.len() {
                let state = &mut batch[idx];
                let ch = &llrs[state.cw_idx * self.n..(state.cw_idx + 1) * self.n];

                // Check-node update (Normalized Min-Sum)
                for r in 0..self.m {
                    let start = self.check_offsets[r];
                    let end = self.check_offsets[r + 1];

                    let mut tot_sgn = 1.0f32;
                    let mut min1 = f32::INFINITY;
                    let mut min2 = f32::INFINITY;

                    for e in start..end {
                        let qv = state.q[e];
                        if qv < 0.0 {
                            tot_sgn = -tot_sgn;
                        }
                        let aq = qv.abs();
                        if aq < min1 {
                            min2 = min1;
                            min1 = aq;
                        } else if aq < min2 {
                            min2 = aq;
                        }
                    }

                    for e in start..end {
                        let qv = state.q[e];
                        let sgn = if qv < 0.0 { -1.0f32 } else { 1.0f32 };
                        let aq = qv.abs();
                        let mag = if aq == min1 { min2 } else { min1 } * self.alpha;
                        state.r_msg[e] = tot_sgn * sgn * mag;
                    }
                }

                // Variable-node update and hard decision
                for v in 0..self.n {
                    let start = self.var_offsets[v];
                    let end = self.var_offsets[v + 1];
                    let mut sum = ch[v];
                    for &e in &self.var_edges[start..end] {
                        sum += state.r_msg[e];
                    }
                    state.total[v] = sum;
                    state.hard[v] = u8::from(sum < 0.0);
                }

                if self.syndrome_ok(&state.hard) {
                    let cw_idx = state.cw_idx;
                    out[cw_idx * self.k..(cw_idx + 1) * self.k]
                        .copy_from_slice(&state.hard[..self.k]);
                    batch.swap_remove(idx);
                    continue;
                }

                // Extrinsic variable-to-check messages for next iteration
                for v in 0..self.n {
                    let start = self.var_offsets[v];
                    let end = self.var_offsets[v + 1];
                    let tot = state.total[v];
                    for &e in &self.var_edges[start..end] {
                        state.q[e] = tot - state.r_msg[e];
                    }
                }

                idx += 1;
            }

            if batch.is_empty() {
                return out;
            }
        }

        for state in batch {
            out[state.cw_idx * self.k..(state.cw_idx + 1) * self.k]
                .copy_from_slice(&state.hard[..self.k]);
        }

        out
    }

    fn syndrome_ok(&self, hard: &[u8]) -> bool {
        for r in 0..self.m {
            let start = self.check_offsets[r];
            let end = self.check_offsets[r + 1];
            let mut parity = 0u8;
            for &v in &self.edge_var[start..end] {
                parity ^= hard[v];
            }
            if parity != 0 {
                return false;
            }
        }
        true
    }
}

fn build_peg_parity_check(n: usize, k: usize, seed: u64) -> (Vec<Vec<usize>>, Vec<Vec<usize>>) {
    let m = n - k;
    let mut rng = SplitMix64(seed);
    let mut row_vars = vec![Vec::new(); m];
    let mut col_checks = vec![Vec::new(); n];
    let mut row_deg = vec![0usize; m];

    let mut add_edge = |r: usize, c: usize| {
        row_vars[r].push(c);
        col_checks[c].push(r);
        row_deg[r] += 1;
    };

    // Dual-diagonal invertible H_p (m x m)
    add_edge(0, k);
    add_edge(m / 2, k);
    add_edge(m - 1, k);
    for i in 0..(m - 1) {
        add_edge(i, k + 1 + i);
        add_edge(i + 1, k + 1 + i);
    }

    let half_k = k / 2;
    let mut forbidden_stamp = vec![0usize; m];
    let mut chosen_stamp = vec![0usize; m];
    let mut chosen = Vec::with_capacity(4);
    let mut best = Vec::with_capacity(m);

    for v in 0..k {
        let dv = if v < half_k { 4 } else { 3 };
        let stamp = v + 1;
        chosen.clear();

        for _ in 0..dv {
            let mut min_d = usize::MAX;
            for c in 0..m {
                if chosen_stamp[c] != stamp && forbidden_stamp[c] != stamp && row_deg[c] < min_d {
                    min_d = row_deg[c];
                }
            }

            best.clear();
            if min_d != usize::MAX {
                for c in 0..m {
                    if chosen_stamp[c] != stamp
                        && forbidden_stamp[c] != stamp
                        && row_deg[c] == min_d
                    {
                        best.push(c);
                    }
                }
            } else {
                for c in 0..m {
                    if chosen_stamp[c] != stamp && row_deg[c] < min_d {
                        min_d = row_deg[c];
                    }
                }
                for c in 0..m {
                    if chosen_stamp[c] != stamp && row_deg[c] == min_d {
                        best.push(c);
                    }
                }
            }

            let c_pick = best[rng.gen_range(best.len())];
            chosen.push(c_pick);
            chosen_stamp[c_pick] = stamp;
            row_vars[c_pick].push(v);
            col_checks[v].push(c_pick);
            row_deg[c_pick] += 1;

            // Mark checks reachable in 2 hops to avoid 4-cycles
            for &c_cur in &chosen {
                for &v2 in &row_vars[c_cur] {
                    if v2 != v {
                        for &c2 in &col_checks[v2] {
                            forbidden_stamp[c2] = stamp;
                        }
                    }
                }
            }
        }
    }

    (row_vars, col_checks)
}

fn compute_parity_generator_t(
    col_checks: &[Vec<usize>],
    k: usize,
    m: usize,
    words_m: usize,
) -> Vec<u64> {
    let mut hp = vec![0u64; m * words_m];
    let mut inv = vec![0u64; m * words_m];

    for r in 0..m {
        inv[r * words_m + r / 64] |= 1u64 << (r % 64);
    }
    for col in 0..m {
        for &r in &col_checks[k + col] {
            hp[r * words_m + col / 64] |= 1u64 << (col % 64);
        }
    }

    for col in 0..m {
        let w = col / 64;
        let mask = 1u64 << (col % 64);

        let piv = (col..m)
            .find(|&r| (hp[r * words_m + w] & mask) != 0)
            .expect("Parity submatrix H_p is singular");

        if piv != col {
            for idx in 0..words_m {
                hp.swap(col * words_m + idx, piv * words_m + idx);
                inv.swap(col * words_m + idx, piv * words_m + idx);
            }
        }

        for r in 0..m {
            if r != col && (hp[r * words_m + w] & mask) != 0 {
                for idx in 0..words_m {
                    let h_val = hp[col * words_m + idx];
                    hp[r * words_m + idx] ^= h_val;
                    let i_val = inv[col * words_m + idx];
                    inv[r * words_m + idx] ^= i_val;
                }
            }
        }
    }

    let mut p_mat_t = vec![0u64; k * words_m];
    for v in 0..k {
        let checks = &col_checks[v];
        for row in 0..m {
            let inv_row = &inv[row * words_m..(row + 1) * words_m];
            let mut parity = 0usize;
            for &r in checks {
                parity ^= ((inv_row[r / 64] >> (r % 64)) & 1) as usize;
            }
            if parity != 0 {
                p_mat_t[v * words_m + row / 64] |= 1u64 << (row % 64);
            }
        }
    }

    p_mat_t
}

fn default_interleave_rows(length: usize) -> usize {
    if length <= 1 {
        return 1;
    }
    if length >= 1024 && length % 32 == 0 {
        return 32;
    }
    let root = (length as f64).sqrt() as usize;
    for r in (2..=root).rev() {
        if length % r == 0 {
            return r;
        }
    }
    length.min(32)
}

/// Interleave a 1D slice via a 2D block matrix (write rows, read columns).
///
/// Matches Python `megacode.fec.interleave_bits` for arbitrary lengths.
pub fn interleave_bits<T: Copy>(data: &[T]) -> Vec<T> {
    let n = data.len();
    if n <= 1 {
        return data.to_vec();
    }
    let r = default_interleave_rows(n);
    if r >= n {
        return data.to_vec();
    }

    let mut out = Vec::with_capacity(n);
    if n % r == 0 {
        let cols = n / r;
        for c in 0..cols {
            for row in 0..r {
                out.push(data[row * cols + c]);
            }
        }
    } else {
        let cols = (n + r - 1) / r;
        for c in 0..cols {
            for row in 0..r {
                let idx = row * cols + c;
                if idx < n {
                    out.push(data[idx]);
                }
            }
        }
    }
    out
}

/// Invert `interleave_bits` on a 1D slice.
///
/// Matches Python `megacode.fec.deinterleave_bits` for arbitrary lengths.
pub fn deinterleave_bits<T: Copy>(data: &[T]) -> Vec<T> {
    let n = data.len();
    if n <= 1 {
        return data.to_vec();
    }
    let r = default_interleave_rows(n);
    if r >= n {
        return data.to_vec();
    }

    let mut out = data.to_vec();
    if n % r == 0 {
        let cols = n / r;
        for c in 0..cols {
            for row in 0..r {
                out[row * cols + c] = data[c * r + row];
            }
        }
    } else {
        let cols = (n + r - 1) / r;
        let mut pos = 0;
        for c in 0..cols {
            for row in 0..r {
                let idx = row * cols + c;
                if idx < n {
                    out[idx] = data[pos];
                    pos += 1;
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pseudo_random_bits(len: usize, seed: u64) -> Vec<u8> {
        let mut rng = SplitMix64(seed);
        (0..len).map(|_| (rng.next_u64() & 1) as u8).collect()
    }

    #[test]
    fn test_ldpc_encode_and_zero_noise() {
        let codec = LdpcCodec::default();
        let info = pseudo_random_bits(2 * codec.k, 123);
        let coded = codec.encode(&info);
        assert_eq!(coded.len(), 2 * codec.n);

        // Verify systematic property and zero syndrome
        assert_eq!(&coded[..codec.k], &info[..codec.k]);
        assert!(codec.syndrome_ok(&coded[..codec.n]));
        assert!(codec.syndrome_ok(&coded[codec.n..]));

        let llrs: Vec<f32> = coded
            .iter()
            .map(|&b| if b == 0 { 5.0 } else { -5.0 })
            .collect();
        let decoded = codec.decode_llr(&llrs, 20);
        assert_eq!(decoded, info);
    }

    #[test]
    fn test_ldpc_corrects_3pct_bit_errors() {
        let codec = LdpcCodec::default();
        let info = pseudo_random_bits(3 * codec.k, 999);
        let coded = codec.encode(&info);

        let mut llrs: Vec<f32> = coded
            .iter()
            .map(|&b| if b == 0 { 4.0 } else { -4.0 })
            .collect();

        // Flip 3% of bits in each codeword (61 bits out of 2048)
        let num_errors = (codec.n as f32 * 0.03) as usize;
        let mut rng = SplitMix64(777);
        for cw in 0..3 {
            let mut flipped = vec![false; codec.n];
            let mut count = 0;
            while count < num_errors {
                let pos = rng.gen_range(codec.n);
                if !flipped[pos] {
                    flipped[pos] = true;
                    // Soft-decision corruption: wrong sign with low confidence (near boundary)
                    llrs[cw * codec.n + pos] = -0.125 * llrs[cw * codec.n + pos];
                    count += 1;
                }
            }
        }

        let decoded = codec.decode_llr(&llrs, 20);
        assert_eq!(decoded, info);
    }

    #[test]
    fn test_ldpc_corrects_10pct_erasures() {
        let codec = LdpcCodec::default();
        let info = pseudo_random_bits(2 * codec.k, 555);
        let coded = codec.encode(&info);

        let mut llrs: Vec<f32> = coded
            .iter()
            .map(|&b| if b == 0 { 4.0 } else { -4.0 })
            .collect();

        // Erase 10% of bits (LLR = 0.0) in each codeword
        let num_erasures = (codec.n as f32 * 0.10) as usize;
        let mut rng = SplitMix64(888);
        for cw in 0..2 {
            let mut erased = vec![false; codec.n];
            let mut count = 0;
            while count < num_erasures {
                let pos = rng.gen_range(codec.n);
                if !erased[pos] {
                    erased[pos] = true;
                    llrs[cw * codec.n + pos] = 0.0;
                    count += 1;
                }
            }
        }

        let decoded = codec.decode_llr(&llrs, 20);
        assert_eq!(decoded, info);
    }

    #[test]
    fn test_interleave_roundtrip_arbitrary_lengths() {
        for &len in &[0, 1, 2, 7, 17, 100, 1024, 2048, 2053, 4096] {
            let data: Vec<usize> = (0..len).collect();
            let interleaved = interleave_bits(&data);
            assert_eq!(interleaved.len(), len);
            let recovered = deinterleave_bits(&interleaved);
            assert_eq!(recovered, data, "failed roundtrip for length {len}");
        }
    }

    #[test]
    fn test_interleave_burst_erasure_recovery() {
        let codec = LdpcCodec::default();
        let num_cw = 4;
        let info = pseudo_random_bits(num_cw * codec.k, 2026);
        let coded = codec.encode(&info);

        let tx_llrs: Vec<f32> = interleave_bits(&coded)
            .into_iter()
            .map(|b| if b == 0 { 4.0 } else { -4.0 })
            .collect();

        // Zero out a contiguous 600-bit burst erasure
        let mut rx_llrs = tx_llrs;
        for l in &mut rx_llrs[1500..2100] {
            *l = 0.0;
        }

        let deinterleaved = deinterleave_bits(&rx_llrs);
        let decoded = codec.decode_llr(&deinterleaved, 20);
        assert_eq!(decoded, info);
    }
}

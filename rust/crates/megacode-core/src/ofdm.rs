use num_complex::Complex64;
use rustfft::FftPlanner;

use crate::config::OfdmConfig;

const MIN_NOISE_VAR: f64 = 1e-6;
const PILOT_SEED: u64 = 0x4D45_4741; // "MEGA"

/// Hermitian-symmetric subcarrier allocation and precomputed interpolation plan
/// for a 2D-OFDM block.
#[derive(Debug, Clone)]
pub struct SubcarrierPlan {
    pub block_size: usize,
    pub pilot_coords: Vec<(usize, usize)>,
    pub pilot_conj_coords: Vec<(usize, usize)>,
    pub pilot_symbols: Vec<Complex64>,
    pub data_coords: Vec<(usize, usize)>,
    pub data_conj_coords: Vec<(usize, usize)>,
    /// For each data subcarrier, up to 4 (pilot_idx, normalized_weight) pairs.
    /// `pilot_idx` in `0..num_pilots` refers to `H_p`; `num_pilots..2*num_pilots` refers to `H_p.conj()`.
    pub interp_weights: Vec<[(usize, f64); 4]>,
    pub tier_orders: Vec<usize>,
    pub tier_indices: Vec<Vec<usize>>,
    pub total_bits: usize,
}

impl SubcarrierPlan {
    pub fn num_pilots(&self) -> usize {
        self.pilot_coords.len()
    }

    pub fn num_data(&self) -> usize {
        self.data_coords.len()
    }

    /// Build the Hermitian-symmetric subcarrier plan for `cfg`.
    pub fn build(cfg: &OfdmConfig) -> Self {
        let n = cfg.block_size;
        assert!(
            n > 0 && n % 2 == 0,
            "block_size must be a positive even integer, got {n}"
        );
        assert!(
            cfg.pilot_step > 0,
            "pilot_step must be positive, got {}",
            cfg.pilot_step
        );

        let use_adaptive = cfg.adaptive_bit_loading;
        let rho_max = if use_adaptive {
            cfg.rho_4qam
        } else {
            cfg.rho_max
        };
        let qam_order = cfg.qam_order;
        let _ = bits_per_symbol(qam_order);

        let half = (n / 2) as f64;
        let mut pilot_coords = Vec::new();
        let mut pilot_conj_coords = Vec::new();
        let mut data_coords = Vec::new();
        let mut data_conj_coords = Vec::new();
        let mut data_rho = Vec::new();

        for u in 0..n {
            let cu = (n - u) % n;
            let u_tilde = to_shifted(u, n) as f64;
            let u_norm_sq = (u_tilde / half) * (u_tilde / half);

            for v in 0..n {
                let cv = (n - v) % n;
                // Canonical half-plane: (u, v) < (cu, cv) lexicographically.
                if !(u < cu || (u == cu && v < cv)) {
                    continue;
                }

                let v_tilde = to_shifted(v, n) as f64;
                let rho = (u_norm_sq + (v_tilde / half) * (v_tilde / half)).sqrt();
                if rho < cfg.rho_min || rho > rho_max {
                    continue;
                }

                if (u % cfg.pilot_step == 0) && (v % cfg.pilot_step == 0) {
                    pilot_coords.push((u, v));
                    pilot_conj_coords.push((cu, cv));
                } else {
                    data_coords.push((u, v));
                    data_conj_coords.push((cu, cv));
                    data_rho.push(rho);
                }
            }
        }

        assert!(
            !pilot_coords.is_empty(),
            "Subcarrier plan contains 0 pilots; check rho_min, rho_max, and pilot_step"
        );
        assert!(
            !data_coords.is_empty(),
            "Subcarrier plan contains 0 data subcarriers; check rho_min, rho_max, and pilot_step"
        );

        // Deterministic QPSK pilot symbols seeded by PILOT_SEED + n.
        let pilot_bits = deterministic_pilot_bits(PILOT_SEED + n as u64, pilot_coords.len() * 2);
        let pilot_symbols = map_qam(&pilot_bits, 4);

        // Precompute 4-nearest-pilot IDW interpolation weights in shifted (u, v) space.
        let interp_weights =
            compute_idw_weights(n, cfg.pilot_step, &pilot_coords, &pilot_conj_coords, &data_coords);

        let (tier_orders, tier_indices, total_bits) = if use_adaptive {
            let mut idx_64 = Vec::new();
            let mut idx_16 = Vec::new();
            let mut idx_4 = Vec::new();
            for (i, &r) in data_rho.iter().enumerate() {
                if r < cfg.rho_64qam {
                    idx_64.push(i);
                } else if r < cfg.rho_16qam {
                    idx_16.push(i);
                } else {
                    idx_4.push(i);
                }
            }
            let mut orders = Vec::new();
            let mut indices = Vec::new();
            let mut total = 0usize;
            for (order, idx) in [(64, idx_64), (16, idx_16), (4, idx_4)] {
                if !idx.is_empty() {
                    total += idx.len() * bits_per_symbol(order);
                    orders.push(order);
                    indices.push(idx);
                }
            }
            (orders, indices, total)
        } else {
            let idx: Vec<usize> = (0..data_coords.len()).collect();
            let total = idx.len() * bits_per_symbol(qam_order);
            (vec![qam_order], vec![idx], total)
        };

        Self {
            block_size: n,
            pilot_coords,
            pilot_conj_coords,
            pilot_symbols,
            data_coords,
            data_conj_coords,
            interp_weights,
            tier_orders,
            tier_indices,
            total_bits,
        }
    }
}

/// Return the payload capacity of one 2D-OFDM block in bits.
pub fn data_capacity_bits(cfg: &OfdmConfig) -> usize {
    SubcarrierPlan::build(cfg).total_bits
}

#[inline]
fn to_shifted(coord: usize, n: usize) -> isize {
    let half = (n / 2) as isize;
    ((coord as isize + half) % (n as isize)) - half
}

#[inline]
pub fn bits_per_symbol(qam_order: usize) -> usize {
    match qam_order {
        4 => 2,
        16 => 4,
        64 => 6,
        _ => panic!("Unsupported qam_order={qam_order}; expected 4, 16, or 64."),
    }
}

fn deterministic_pilot_bits(seed: u64, len: usize) -> Vec<u8> {
    let mut state = seed;
    let mut bits = Vec::with_capacity(len);
    for _ in 0..len {
        state = state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^= z >> 31;
        bits.push((z & 1) as u8);
    }
    bits
}

/// Compute 4-nearest-pilot inverse-distance-weighted interpolation weights in shifted `(u, v)` space.
fn compute_idw_weights(
    n: usize,
    pilot_step: usize,
    pilot_coords: &[(usize, usize)],
    pilot_conj_coords: &[(usize, usize)],
    data_coords: &[(usize, usize)],
) -> Vec<[(usize, f64); 4]> {
    let num_p = pilot_coords.len();
    let mut all_p_shifted = Vec::with_capacity(num_p * 2);
    for &(u, v) in pilot_coords {
        all_p_shifted.push((to_shifted(u, n) as f64, to_shifted(v, n) as f64));
    }
    for &(u, v) in pilot_conj_coords {
        all_p_shifted.push((to_shifted(u, n) as f64, to_shifted(v, n) as f64));
    }

    // Spatial hash grid over shifted coordinates [-n/2, n/2) for fast k-NN lookup.
    let cell_size = pilot_step.max(4);
    let grid_dim = (n + cell_size - 1) / cell_size + 1;
    let half = (n / 2) as isize;
    let mut grid: Vec<Vec<usize>> = vec![Vec::new(); grid_dim * grid_dim];

    for (idx, &(pu, pv)) in all_p_shifted.iter().enumerate() {
        let gx = ((pu as isize + half).max(0) as usize / cell_size).min(grid_dim - 1);
        let gy = ((pv as isize + half).max(0) as usize / cell_size).min(grid_dim - 1);
        grid[gx * grid_dim + gy].push(idx);
    }

    let mut weights = Vec::with_capacity(data_coords.len());
    for &(du_raw, dv_raw) in data_coords {
        let du = to_shifted(du_raw, n) as f64;
        let dv = to_shifted(dv_raw, n) as f64;
        let gx = ((du as isize + half).max(0) as usize / cell_size).min(grid_dim - 1);
        let gy = ((dv as isize + half).max(0) as usize / cell_size).min(grid_dim - 1);

        let mut radius = 1isize;
        let max_radius = grid_dim as isize;

        let best = loop {
            let x_lo = (gx as isize - radius).max(0) as usize;
            let x_hi = (gx as isize + radius).min(grid_dim as isize - 1) as usize;
            let y_lo = (gy as isize - radius).max(0) as usize;
            let y_hi = (gy as isize + radius).min(grid_dim as isize - 1) as usize;

            let mut best = [(usize::MAX, f64::INFINITY); 4];
            for cx in x_lo..=x_hi {
                for cy in y_lo..=y_hi {
                    for &p_idx in &grid[cx * grid_dim + cy] {
                        let (pu, pv) = all_p_shifted[p_idx];
                        let d2 = (du - pu) * (du - pu) + (dv - pv) * (dv - pv);
                        if d2 < best[3].1 {
                            best[3] = (p_idx, d2);
                            // Insertion sort for 4 elements
                            let mut k = 3;
                            while k > 0 && best[k].1 < best[k - 1].1 {
                                best.swap(k, k - 1);
                                k -= 1;
                            }
                        }
                    }
                }
            }

            // Guarantee optimality: if 4th best distance <= min distance to outside of box.
            let min_box_dist = ((radius as f64 - 0.5) * cell_size as f64).max(0.0);
            if (best[3].0 != usize::MAX && best[3].1 <= min_box_dist * min_box_dist)
                || radius >= max_radius
            {
                break best;
            }
            radius *= 2;
        };

        let mut entry = [(0usize, 0.0f64); 4];
        let mut w_sum = 0.0f64;
        for (k, &(p_idx, d2)) in best.iter().enumerate() {
            if p_idx == usize::MAX {
                continue;
            }
            let w = 1.0 / (d2 + 1e-12);
            entry[k] = (p_idx, w);
            w_sum += w;
        }
        if w_sum > 0.0 {
            for item in &mut entry {
                item.1 /= w_sum;
            }
        }
        weights.push(entry);
    }

    weights
}

/// Return unit-average-power Gray-coded constellation points and their bit labels.
/// Each bit label is stored as a `u8` bitmask of length `bps` (MSB = bit 0).
pub fn constellation_and_bits(qam_order: usize) -> (Vec<Complex64>, Vec<Vec<u8>>) {
    match qam_order {
        4 => {
            // 2 bits: (b0 -> I, b1 -> Q), 0 -> +1, 1 -> -1
            let scale = 1.0 / 2.0f64.sqrt();
            let mut points = Vec::with_capacity(4);
            let mut bits = Vec::with_capacity(4);
            for idx in 0..4usize {
                let b0 = ((idx >> 1) & 1) as u8;
                let b1 = (idx & 1) as u8;
                let i_val = if b0 == 0 { 1.0 } else { -1.0 };
                let q_val = if b1 == 0 { 1.0 } else { -1.0 };
                points.push(Complex64::new(i_val * scale, q_val * scale));
                bits.push(vec![b0, b1]);
            }
            (points, bits)
        }
        16 => {
            // 4 bits: (b0, b1) -> I, (b2, b3) -> Q with Gray PAM-4:
            // 00 -> -3, 01 -> -1, 11 -> +1, 10 -> +3
            let scale = 1.0 / 10.0f64.sqrt();
            let pam4 = |a: u8, b: u8| -> f64 {
                match (a, b) {
                    (0, 0) => -3.0,
                    (0, 1) => -1.0,
                    (1, 1) => 1.0,
                    (1, 0) => 3.0,
                    _ => unreachable!(),
                }
            };
            let mut points = Vec::with_capacity(16);
            let mut bits = Vec::with_capacity(16);
            for idx in 0..16usize {
                let b: Vec<u8> = (0..4).map(|k| ((idx >> (3 - k)) & 1) as u8).collect();
                let i_val = pam4(b[0], b[1]);
                let q_val = pam4(b[2], b[3]);
                points.push(Complex64::new(i_val * scale, q_val * scale));
                bits.push(b);
            }
            (points, bits)
        }
        64 => {
            // 6 bits: (b0, b1, b2) -> I, (b3, b4, b5) -> Q with Gray PAM-8
            let scale = 1.0 / 42.0f64.sqrt();
            let pam8 = |a: u8, b: u8, c: u8| -> f64 {
                match (a, b, c) {
                    (0, 0, 0) => -7.0,
                    (0, 0, 1) => -5.0,
                    (0, 1, 1) => -3.0,
                    (0, 1, 0) => -1.0,
                    (1, 1, 0) => 1.0,
                    (1, 1, 1) => 3.0,
                    (1, 0, 1) => 5.0,
                    (1, 0, 0) => 7.0,
                    _ => unreachable!(),
                }
            };
            let mut points = Vec::with_capacity(64);
            let mut bits = Vec::with_capacity(64);
            for idx in 0..64usize {
                let b: Vec<u8> = (0..6).map(|k| ((idx >> (5 - k)) & 1) as u8).collect();
                let i_val = pam8(b[0], b[1], b[2]);
                let q_val = pam8(b[3], b[4], b[5]);
                points.push(Complex64::new(i_val * scale, q_val * scale));
                bits.push(b);
            }
            (points, bits)
        }
        _ => panic!("Unsupported qam_order={qam_order}; expected 4, 16, or 64."),
    }
}

/// Map a slice of bits (`0` or `1`) to unit-average-power Gray-coded QAM symbols.
pub fn map_qam(bits: &[u8], qam_order: usize) -> Vec<Complex64> {
    let bps = bits_per_symbol(qam_order);
    assert!(
        bits.len() % bps == 0,
        "bits length ({}) must be a multiple of {bps} for {qam_order}-QAM",
        bits.len()
    );
    let (points, _) = constellation_and_bits(qam_order);
    let mut syms = Vec::with_capacity(bits.len() / bps);
    for chunk in bits.chunks_exact(bps) {
        let mut idx = 0usize;
        for &b in chunk {
            idx = (idx << 1) | ((b & 1) as usize);
        }
        syms.push(points[idx]);
    }
    syms
}

/// Compute Max-Log-MAP LLRs (positive -> bit 0, negative -> bit 1).
pub fn demap_llr(symbols: &[Complex64], qam_order: usize, noise_var: f64) -> Vec<f64> {
    let (points, bit_table) = constellation_and_bits(qam_order);
    let bps = bits_per_symbol(qam_order);
    let n0 = noise_var.max(MIN_NOISE_VAR);

    // Precompute point indices where bit_k == 0 vs bit_k == 1.
    let mut idx_0 = vec![Vec::with_capacity(qam_order / 2); bps];
    let mut idx_1 = vec![Vec::with_capacity(qam_order / 2); bps];
    for (p_idx, bits) in bit_table.iter().enumerate() {
        for (bit_k, &b) in bits.iter().enumerate() {
            if b == 1 {
                idx_1[bit_k].push(p_idx);
            } else {
                idx_0[bit_k].push(p_idx);
            }
        }
    }

    let mut llrs = Vec::with_capacity(symbols.len() * bps);
    let mut d2 = vec![0.0f64; qam_order];

    for &sym in symbols {
        for (p_idx, &pt) in points.iter().enumerate() {
            d2[p_idx] = (sym - pt).norm_sqr();
        }
        for bit_k in 0..bps {
            let mut min_1 = f64::INFINITY;
            for &p_idx in &idx_1[bit_k] {
                if d2[p_idx] < min_1 {
                    min_1 = d2[p_idx];
                }
            }
            let mut min_0 = f64::INFINITY;
            for &p_idx in &idx_0[bit_k] {
                if d2[p_idx] < min_0 {
                    min_0 = d2[p_idx];
                }
            }
            llrs.push((min_1 - min_0) / n0);
        }
    }

    llrs
}

/// Make hard bit decisions from LLRs (positive -> 0, negative -> 1).
pub fn bits_from_llrs(llrs: &[f32]) -> Vec<u8> {
    llrs.iter().map(|&l| if l < 0.0 { 1 } else { 0 }).collect()
}

/// 2D FFT/IFFT on an `n x n` row-major buffer with `1.0 / (n as f64)` ortho normalization.
fn fft2_ortho(buf: &mut [Complex64], n: usize, inverse: bool) {
    assert_eq!(buf.len(), n * n);
    let mut planner = FftPlanner::<f64>::new();
    let fft = if inverse {
        planner.plan_fft_inverse(n)
    } else {
        planner.plan_fft_forward(n)
    };
    let mut scratch = vec![Complex64::default(); fft.get_inplace_scratch_len()];

    // Row transforms
    for row in buf.chunks_exact_mut(n) {
        fft.process_with_scratch(row, &mut scratch);
    }

    // Transpose into temporary buffer for cache-friendly column transforms
    let mut transposed = vec![Complex64::default(); n * n];
    for r in 0..n {
        for c in 0..n {
            transposed[c * n + r] = buf[r * n + c];
        }
    }

    for row in transposed.chunks_exact_mut(n) {
        fft.process_with_scratch(row, &mut scratch);
    }

    // Transpose back and apply ortho normalization (1 / n)
    let norm = 1.0 / (n as f64);
    for r in 0..n {
        for c in 0..n {
            buf[r * n + c] = transposed[c * n + r] * norm;
        }
    }
}

/// Encode bits into a 2D DCO-OFDM spatial block with 2D cyclic prefix in `[0, 1]`.
pub fn encode_block(bits: &[u8], cfg: &OfdmConfig) -> Vec<f32> {
    let plan = SubcarrierPlan::build(cfg);
    encode_block_with_plan(bits, cfg, &plan)
}

/// Encode bits using a prebuilt `SubcarrierPlan`.
pub fn encode_block_with_plan(bits: &[u8], cfg: &OfdmConfig, plan: &SubcarrierPlan) -> Vec<f32> {
    let cap = plan.total_bits;
    assert!(
        bits.len() <= cap,
        "bits length ({}) exceeds block capacity ({cap})",
        bits.len()
    );

    let padded_bits: Vec<u8>;
    let bits_slice = if bits.len() < cap {
        let mut p = vec![0u8; cap];
        p[..bits.len()].copy_from_slice(bits);
        padded_bits = p;
        &padded_bits[..]
    } else {
        bits
    };

    let mut data_syms = vec![Complex64::default(); plan.num_data()];
    let mut offset = 0usize;
    for (order, indices) in plan.tier_orders.iter().zip(plan.tier_indices.iter()) {
        let n_bits = indices.len() * bits_per_symbol(*order);
        let mapped = map_qam(&bits_slice[offset..offset + n_bits], *order);
        for (&idx, sym) in indices.iter().zip(mapped.into_iter()) {
            data_syms[idx] = sym;
        }
        offset += n_bits;
    }

    let n = cfg.block_size;
    let mut spectrum = vec![Complex64::default(); n * n];
    for (i, &(u, v)) in plan.pilot_coords.iter().enumerate() {
        let sym = plan.pilot_symbols[i];
        spectrum[u * n + v] = sym;
        let (cu, cv) = plan.pilot_conj_coords[i];
        spectrum[cu * n + cv] = sym.conj();
    }
    for (i, &(u, v)) in plan.data_coords.iter().enumerate() {
        let sym = data_syms[i];
        spectrum[u * n + v] = sym;
        let (cu, cv) = plan.data_conj_coords[i];
        spectrum[cu * n + cv] = sym.conj();
    }

    fft2_ortho(&mut spectrum, n, true);

    let total_cells = (n * n) as f64;
    let mut sum = 0.0f64;
    for z in &spectrum {
        sum += z.re;
    }
    let mean = sum / total_cells;
    let mut var_sum = 0.0f64;
    for z in &spectrum {
        let d = z.re - mean;
        var_sum += d * d;
    }
    let sigma = (var_sum / total_cells).sqrt() + 1e-9;
    let scale = 0.5 / (cfg.dco_k_clip * sigma);

    let x_lin: Vec<f32> = spectrum
        .iter()
        .map(|z| (0.5 + z.re * scale).clamp(0.0, 1.0) as f32)
        .collect();

    let cp = cfg.cp_len;
    if cp == 0 {
        return x_lin;
    }

    let padded_size = cfg.padded_size();
    let mut out = vec![0.0f32; padded_size * padded_size];
    let n_isize = n as isize;
    let cp_isize = cp as isize;
    for r in 0..padded_size {
        let src_r = (r as isize - cp_isize).rem_euclid(n_isize) as usize;
        for c in 0..padded_size {
            let src_c = (c as isize - cp_isize).rem_euclid(n_isize) as usize;
            out[r * padded_size + c] = x_lin[src_r * n + src_c];
        }
    }
    out
}

/// Decode a received 2D-OFDM block into `(hard_bits, llrs)`.
pub fn decode_block(rx_block: &[f32], cfg: &OfdmConfig, noise_var: f64) -> (Vec<u8>, Vec<f32>) {
    let plan = SubcarrierPlan::build(cfg);
    decode_block_with_plan(rx_block, cfg, &plan, noise_var)
}

/// Decode a received 2D-OFDM block using a prebuilt `SubcarrierPlan`.
pub fn decode_block_with_plan(
    rx_block: &[f32],
    cfg: &OfdmConfig,
    plan: &SubcarrierPlan,
    noise_var: f64,
) -> (Vec<u8>, Vec<f32>) {
    let padded_size = cfg.padded_size();
    assert_eq!(
        rx_block.len(),
        padded_size * padded_size,
        "rx_block length ({}) must equal padded_size^2 ({})",
        rx_block.len(),
        padded_size * padded_size
    );

    let n = cfg.block_size;
    let cp = cfg.cp_len;
    let mut core = Vec::with_capacity(n * n);
    let mut sum = 0.0f64;
    for r in 0..n {
        let src_r = r + cp;
        for c in 0..n {
            let val = rx_block[src_r * padded_size + (c + cp)] as f64;
            sum += val;
            core.push(val);
        }
    }
    let mean = sum / ((n * n) as f64);

    let mut spectrum_rx: Vec<Complex64> = core
        .into_iter()
        .map(|v| Complex64::new(v - mean, 0.0))
        .collect();
    fft2_ortho(&mut spectrum_rx, n, false);

    // Extract pilots H_p = Y_p / P_p
    let num_p = plan.num_pilots();
    let mut h_pilots = Vec::with_capacity(num_p);
    for (i, &(u, v)) in plan.pilot_coords.iter().enumerate() {
        h_pilots.push(spectrum_rx[u * n + v] / plan.pilot_symbols[i]);
    }

    // 2D IDW channel estimation H_data
    let mut h_data = Vec::with_capacity(plan.num_data());
    for weights in &plan.interp_weights {
        let mut h = Complex64::default();
        for &(p_idx, w) in weights {
            if w == 0.0 {
                continue;
            }
            let hp = if p_idx < num_p {
                h_pilots[p_idx]
            } else {
                h_pilots[p_idx - num_p].conj()
            };
            h += hp * w;
        }
        h_data.push(h);
    }

    // Unbiased regularized equalization
    let mut s_hat = Vec::with_capacity(plan.num_data());
    for (i, &(u, v)) in plan.data_coords.iter().enumerate() {
        let y = spectrum_rx[u * n + v];
        let h = h_data[i];
        s_hat.push(y * h.conj() / (h.norm_sqr() + 1e-6));
    }

    let n0 = noise_var.max(MIN_NOISE_VAR);
    let mut llrs = vec![0.0f32; plan.total_bits];
    let mut offset = 0usize;
    for (order, indices) in plan.tier_orders.iter().zip(plan.tier_indices.iter()) {
        let bps = bits_per_symbol(*order);
        let tier_syms: Vec<Complex64> = indices.iter().map(|&idx| s_hat[idx]).collect();
        let tier_llrs = demap_llr(&tier_syms, *order, n0);
        for (i, val) in tier_llrs.into_iter().enumerate() {
            llrs[offset + i] = val as f32;
        }
        offset += indices.len() * bps;
    }

    let hard_bits = bits_from_llrs(&llrs);
    (hard_bits, llrs)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn deterministic_bits(seed: u64, len: usize) -> Vec<u8> {
        deterministic_pilot_bits(seed, len)
    }

    #[test]
    fn test_qam_unit_power_and_llr_roundtrip() {
        for order in [4usize, 16, 64] {
            let (points, _) = constellation_and_bits(order);
            let avg_power =
                points.iter().map(|p| p.norm_sqr()).sum::<f64>() / (points.len() as f64);
            assert!(
                (avg_power - 1.0).abs() < 1e-12,
                "{order}-QAM average power {avg_power} != 1.0"
            );

            let bps = bits_per_symbol(order);
            let bits = deterministic_bits(12345 + order as u64, bps * 200);
            let syms = map_qam(&bits, order);
            let llrs_f64 = demap_llr(&syms, order, 0.01);
            let llrs_f32: Vec<f32> = llrs_f64.iter().map(|&x| x as f32).collect();
            let decoded = bits_from_llrs(&llrs_f32);
            assert_eq!(decoded, bits, "{order}-QAM LLR roundtrip failed");

            // Check sign convention: bit 0 -> positive LLR, bit 1 -> negative LLR
            for (&b, &l) in bits.iter().zip(llrs_f64.iter()) {
                if b == 0 {
                    assert!(l > 0.0, "expected positive LLR for bit 0, got {l}");
                } else {
                    assert!(l < 0.0, "expected negative LLR for bit 1, got {l}");
                }
            }
        }
    }

    #[test]
    fn test_encode_decode_noiseless_uniform_16qam() {
        let mut cfg = OfdmConfig::default();
        cfg.adaptive_bit_loading = false;
        cfg.qam_order = 16;

        let plan = SubcarrierPlan::build(&cfg);
        let bits = deterministic_bits(0xDEAD_BEEF, plan.total_bits);
        let tx = encode_block(&bits, &cfg);
        assert_eq!(tx.len(), cfg.padded_size() * cfg.padded_size());
        assert!(tx.iter().all(|&v| (0.0..=1.0).contains(&v)));

        let (rx_bits, llrs) = decode_block(&tx, &cfg, 0.02);
        assert_eq!(llrs.len(), plan.total_bits);
        assert_eq!(rx_bits, bits, "uniform 16-QAM noiseless roundtrip mismatch");
    }

    #[test]
    fn test_encode_decode_noiseless_adaptive() {
        let mut cfg = OfdmConfig::default();
        cfg.adaptive_bit_loading = true;

        let plan = SubcarrierPlan::build(&cfg);
        assert_eq!(plan.tier_orders, vec![64, 16, 4]);
        let bits = deterministic_bits(0xCAFE_BABE, plan.total_bits);
        let tx = encode_block(&bits, &cfg);
        assert_eq!(tx.len(), cfg.padded_size() * cfg.padded_size());
        assert!(tx.iter().all(|&v| (0.0..=1.0).contains(&v)));

        let (rx_bits, llrs) = decode_block(&tx, &cfg, 0.02);
        assert_eq!(llrs.len(), plan.total_bits);
        assert_eq!(rx_bits, bits, "adaptive bit-loading noiseless roundtrip mismatch");
    }
}

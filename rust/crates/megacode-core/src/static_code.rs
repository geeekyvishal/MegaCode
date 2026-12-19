//! Static CMYK MegaCode decoder (single-frame, self-contained 2-bit/cell CMYK grid).

use std::io::Read;

use serde::{Deserialize, Serialize};

use crate::fec::{deinterleave_bits, LdpcCodec};
use crate::framing::{
    apply_homography, binarize_adaptive, compute_homography, find_corner_finder_centers,
    rgba_to_gray, sample_bilinear_rgba,
};

#[cfg(test)]
use crate::fec::interleave_bits;
#[cfg(test)]
use crate::framing::{draw_finder_square, fill_rect_rgba};

/// Magic header for self-contained Static CMYK MegaCode packets.
const STATIC_MAGIC: &[u8; 4] = b"MGCS";

/// Canonical RGB colors for the 4 CMYK symbol states:
/// `0 = Black (00)`, `1 = Cyan (01)`, `2 = Magenta (10)`, `3 = Yellow (11)`.
pub const CMYK_PALETTE_RGBA: [[u8; 4]; 4] = [
    [0, 0, 0, 255],       // 00: Black
    [0, 255, 255, 255],   // 01: Cyan
    [255, 0, 255, 255],   // 10: Magenta
    [255, 255, 0, 255],   // 11: Yellow
];

/// Canonical RGB colors for the 8-Color RGB Cube symbol states:
/// `0 (000) = Black`, `1 (001) = Blue`, `2 (010) = Green`, `3 (011) = Cyan`,
/// `4 (100) = Red`, `5 (101) = Magenta`, `6 (110) = Yellow`, `7 (111) = White`.
pub const RGB8_PALETTE_RGBA: [[u8; 4]; 8] = [
    [0, 0, 0, 255],       // 000: Black
    [0, 0, 255, 255],     // 001: Blue
    [0, 255, 0, 255],     // 010: Green
    [0, 255, 255, 255],   // 011: Cyan
    [255, 0, 0, 255],     // 100: Red
    [255, 0, 255, 255],   // 101: Magenta
    [255, 255, 0, 255],   // 110: Yellow
    [255, 255, 255, 255], // 111: White
];

fn default_num_colors() -> usize {
    4
}

fn default_ecc_rate() -> String {
    "high".to_string()
}

/// Configuration for a Static CMYK / 8-Color MegaCode frame layout.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StaticConfig {
    pub grid_size: usize,
    pub cell_px: usize,
    pub anchor_px: usize,
    pub anchor_gap_px: usize,
    pub margin_px: usize,
    #[serde(default = "default_num_colors")]
    pub num_colors: usize,
    #[serde(default)]
    pub alignment_step: usize,
    #[serde(default = "default_ecc_rate")]
    pub ecc_rate: String,
}

impl Default for StaticConfig {
    fn default() -> Self {
        Self {
            grid_size: 128,
            cell_px: 4,
            anchor_px: 42,
            anchor_gap_px: 8,
            margin_px: 16,
            num_colors: 4,
            alignment_step: 0,
            ecc_rate: default_ecc_rate(),
        }
    }
}

impl StaticConfig {
    /// Bits encoded per grid cell (`2` for 4-color CMYK, `3` for 8-color RGB cube).
    pub fn bits_per_cell(&self) -> usize {
        if self.num_colors == 8 {
            3
        } else {
            2
        }
    }

    /// Width and height of the inner CMYK payload grid in pixels.
    pub fn payload_px(&self) -> usize {
        self.grid_size * self.cell_px
    }

    /// Total square frame dimension in pixels.
    pub fn frame_size(&self) -> usize {
        2 * self.margin_px + 2 * self.anchor_px + 2 * self.anchor_gap_px + self.payload_px()
    }
}

/// Decoded payload from a Static CMYK MegaCode frame.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct StaticDecodeResult {
    pub filename: String,
    pub data: Vec<u8>,
}

/// Decode diagnostics for `StaticDecoder`.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct StaticStats {
    pub frames_total: usize,
    pub frames_localized: usize,
    pub frames_decoded: usize,
    pub crc_failures: usize,
}

/// Pure-Rust decoder for Static CMYK MegaCode frames.
pub struct StaticDecoder {
    pub cfg: StaticConfig,
    pub ldpc: LdpcCodec,
    pub stats: StaticStats,
}

impl Default for StaticDecoder {
    fn default() -> Self {
        Self::new(StaticConfig::default())
    }
}

impl StaticDecoder {
    /// Construct a new `StaticDecoder` with the given layout configuration.
    pub fn new(cfg: StaticConfig) -> Self {
        let ldpc = LdpcCodec::for_rate(&cfg.ecc_rate);
        Self {
            cfg,
            ldpc,
            stats: StaticStats::default(),
        }
    }

    /// Localize, calibrate, demodulate, LDPC-decode, and parse a Static CMYK RGBA frame.
    pub fn decode_rgba(
        &mut self,
        rgba: &[u8],
        width: usize,
        height: usize,
    ) -> Option<StaticDecodeResult> {
        self.stats.frames_total += 1;
        if width < 16 || height < 16 || rgba.len() < width * height * 4 {
            return None;
        }

        let (gray, gw, gh, scale) = if width >= 800 && height >= 800 {
            let gw = width / 2;
            let gh = height / 2;
            let mut g = Vec::with_capacity(gw * gh);
            for y in 0..gh {
                let row_off = (y * 2) * width * 4;
                for x in 0..gw {
                    let p = row_off + (x * 2) * 4;
                    let lum =
                        (77 * rgba[p] as u32 + 150 * rgba[p + 1] as u32 + 29 * rgba[p + 2] as u32)
                            >> 8;
                    g.push(lum as u8);
                }
            }
            (g, gw, gh, 2.0f64)
        } else {
            (rgba_to_gray(rgba, width, height), width, height, 1.0f64)
        };

        let dark = binarize_adaptive(&gray, gw, gh);
        let mut detected_centers = find_corner_finder_centers(&dark, gw, gh)?;
        if scale != 1.0 {
            for c in &mut detected_centers {
                c.0 *= scale;
                c.1 *= scale;
            }
        }

        // Canonical finder center coordinates (pixel-index convention)
        let m = self.cfg.margin_px as f64;
        let a = self.cfg.anchor_px as f64;
        let far = (self.cfg.frame_size() - self.cfg.margin_px - self.cfg.anchor_px) as f64;
        let c_off = (a - 1.0) * 0.5;
        let canonical_centers = [
            (m + c_off, m + c_off),
            (far + c_off, m + c_off),
            (far + c_off, far + c_off),
            (m + c_off, far + c_off),
        ];

        let h_inv = compute_homography(canonical_centers, detected_centers)?;
        self.stats.frames_localized += 1;

        if self.cfg.num_colors != 4 && self.cfg.num_colors != 8 {
            return None;
        }
        let (side_centroids, mean_centroids, sigma2) =
            measure_calibration(rgba, width, height, &h_inv, &self.cfg)?;

        // Sample each data cell's center via homography + local alignment residual + bilinear RGB
        let p0 = (self.cfg.margin_px + self.cfg.anchor_px + self.cfg.anchor_gap_px) as f64;
        let cell = self.cfg.cell_px as f64;
        let cell_center_off = (cell - 1.0) * 0.5;
        let g = self.cfg.grid_size;
        let bpc = self.cfg.bits_per_cell();

        let (is_data, num_data_cells) = data_cell_mask(&self.cfg);
        let residual_grid = if self.cfg.alignment_step > 0 {
            Some(estimate_alignment_residuals(
                rgba,
                width,
                height,
                &h_inv,
                &self.cfg,
                &mean_centroids,
            ))
        } else {
            None
        };

        let mut grid_rgb = vec![[0.0f64; 3]; g * g];
        for row in 0..g {
            for col in 0..g {
                let (dx, dy) = match &residual_grid {
                    Some(grid) => grid.interpolate(row, col),
                    None => (0.0, 0.0),
                };
                let cx = p0 + (col as f64) * cell + cell_center_off + dx;
                let cy = p0 + (row as f64) * cell + cell_center_off + dy;
                let (sx, sy) = apply_homography(&h_inv, cx, cy)?;
                grid_rgb[row * g + col] = sample_bilinear_rgba(rgba, width, height, sx, sy);
            }
        }

        let inv_2s2 = 1.0 / (2.0 * sigma2);
        let decode_from_grid = |cells: &[[f64; 3]]| -> Option<StaticDecodeResult> {
            let mut llrs = Vec::with_capacity(num_data_cells * bpc);
            let denom = (g.saturating_sub(1)).max(1) as f64;
            let n = self.cfg.num_colors;
            let mut local_c = vec![[0.0f64; 3]; n];
            for row in 0..g {
                let v = (row as f64) / denom;
                for col in 0..g {
                    if !is_data[row * g + col] {
                        continue;
                    }
                    let u = (col as f64) / denom;
                    for k in 0..n {
                        for ch in 0..3 {
                            let gx = side_centroids[3][k][ch] - side_centroids[2][k][ch];
                            let gy = side_centroids[1][k][ch] - side_centroids[0][k][ch];
                            local_c[k][ch] =
                                (mean_centroids[k][ch] + (u - 0.5) * gx + (v - 0.5) * gy)
                                    .clamp(0.0, 255.0);
                        }
                    }
                    let rgb = cells[row * g + col];
                    // Positive LLR favors bit 0; negative LLR favors bit 1.
                    if n == 8 {
                        let mut d2 = [0.0f64; 8];
                        for k in 0..8 {
                            let dr = rgb[0] - local_c[k][0];
                            let dg = rgb[1] - local_c[k][1];
                            let db = rgb[2] - local_c[k][2];
                            d2[k] = dr * dr + dg * dg + db * db;
                        }
                        let b0 = (d2[4].min(d2[5]).min(d2[6]).min(d2[7])
                            - d2[0].min(d2[1]).min(d2[2]).min(d2[3]))
                            * inv_2s2;
                        let b1 = (d2[2].min(d2[3]).min(d2[6]).min(d2[7])
                            - d2[0].min(d2[1]).min(d2[4]).min(d2[5]))
                            * inv_2s2;
                        let b2 = (d2[1].min(d2[3]).min(d2[5]).min(d2[7])
                            - d2[0].min(d2[2]).min(d2[4]).min(d2[6]))
                            * inv_2s2;
                        llrs.push(b0 as f32);
                        llrs.push(b1 as f32);
                        llrs.push(b2 as f32);
                    } else {
                        let mut d2 = [0.0f64; 4];
                        for k in 0..4 {
                            let dr = rgb[0] - local_c[k][0];
                            let dg = rgb[1] - local_c[k][1];
                            let db = rgb[2] - local_c[k][2];
                            d2[k] = dr * dr + dg * dg + db * db;
                        }
                        // 0=Black(00), 1=Cyan(01), 2=Magenta(10), 3=Yellow(11)
                        let b0 = (d2[2].min(d2[3]) - d2[0].min(d2[1])) * inv_2s2;
                        let b1 = (d2[1].min(d2[3]) - d2[0].min(d2[2])) * inv_2s2;
                        llrs.push(b0 as f32);
                        llrs.push(b1 as f32);
                    }
                }
            }
            let num_cw = llrs.len() / self.ldpc.n;
            if num_cw == 0 {
                return None;
            }
            let rx_llrs = deinterleave_bits(&llrs[..num_cw * self.ldpc.n]);
            let decoded_bits = self.ldpc.decode_llr(&rx_llrs, 25);
            let bytes = pack_bits_msb(&decoded_bits);
            parse_static_packet(&bytes)
        };

        // Pass 1: direct decode; Pass 2 (fallback): 4-neighbor CMI deconvolution
        let parsed = decode_from_grid(&grid_rgb).or_else(|| {
            let deconv = deconvolve_cmi_grid(&grid_rgb, g, 0.25);
            decode_from_grid(&deconv)
        });
        match parsed {
            Some(res) => {
                self.stats.frames_decoded += 1;
                Some(res)
            }
            None => {
                self.stats.crc_failures += 1;
                None
            }
        }
    }
}

/// Return a boolean mask of data cells (`true` = data cell, `false` = 5x5 alignment marker)
/// and the total count of data cells.
fn data_cell_mask(cfg: &StaticConfig) -> (Vec<bool>, usize) {
    let g = cfg.grid_size;
    let mut is_data = vec![true; g * g];
    if cfg.alignment_step > 0 {
        for ar in (cfg.alignment_step..g).step_by(cfg.alignment_step) {
            for ac in (cfg.alignment_step..g).step_by(cfg.alignment_step) {
                let r0 = ar.saturating_sub(2);
                let r1 = (ar + 2).min(g - 1);
                let c0 = ac.saturating_sub(2);
                let c1 = (ac + 2).min(g - 1);
                for rr in r0..=r1 {
                    for cc in c0..=c1 {
                        is_data[rr * g + cc] = false;
                    }
                }
            }
        }
    }
    let count = is_data.iter().filter(|&&d| d).count();
    (is_data, count)
}

/// Bilinearly-interpolated `(dx, dy)` canonical coordinate residual grid
/// anchored at `(0, grid_size)` boundaries and internal alignment marker centers.
struct AlignmentResidualGrid {
    coords: Vec<f64>,
    residuals: Vec<(f64, f64)>,
    stride: usize,
}

impl AlignmentResidualGrid {
    fn interpolate(&self, row: usize, col: usize) -> (f64, f64) {
        if self.stride < 2 {
            return (0.0, 0.0);
        }
        let k = self.stride - 2;
        if k == 0 {
            return (0.0, 0.0);
        }
        let r_f = row as f64;
        let mut iy = 0usize;
        while iy < k && self.coords[iy + 1] <= r_f {
            iy += 1;
        }
        let ty = (r_f - self.coords[iy]) / (self.coords[iy + 1] - self.coords[iy]);

        let c_f = col as f64;
        let mut ix = 0usize;
        while ix < k && self.coords[ix + 1] <= c_f {
            ix += 1;
        }
        let tx = (c_f - self.coords[ix]) / (self.coords[ix + 1] - self.coords[ix]);

        let m = self.stride;
        let (dx00, dy00) = self.residuals[iy * m + ix];
        let (dx01, dy01) = self.residuals[iy * m + ix + 1];
        let (dx10, dy10) = self.residuals[(iy + 1) * m + ix];
        let (dx11, dy11) = self.residuals[(iy + 1) * m + ix + 1];

        let dx = (1.0 - ty) * ((1.0 - tx) * dx00 + tx * dx01)
            + ty * ((1.0 - tx) * dx10 + tx * dx11);
        let dy = (1.0 - ty) * ((1.0 - tx) * dy00 + tx * dy01)
            + ty * ((1.0 - tx) * dy10 + tx * dy11);
        (dx, dy)
    }
}

/// Estimate local `(dx, dy)` alignment residuals at each internal 5x5 alignment marker
/// by maximizing Yellow-ring vs Black-center/outer-ring contrast over `±1.5 * cell_px`
/// in `0.5 px` canonical steps.
fn estimate_alignment_residuals(
    rgba: &[u8],
    width: usize,
    height: usize,
    h_inv: &[f64; 9],
    cfg: &StaticConfig,
    centroids: &[[f64; 3]],
) -> AlignmentResidualGrid {
    let g = cfg.grid_size;
    let centers: Vec<usize> = (cfg.alignment_step..g).step_by(cfg.alignment_step).collect();
    let k = centers.len();
    let stride = k + 2;
    let mut coords = Vec::with_capacity(stride);
    coords.push(0.0);
    for &c in &centers {
        coords.push(c as f64);
    }
    coords.push(g as f64);

    let mut residuals = vec![(0.0f64, 0.0f64); stride * stride];
    if k == 0 {
        return AlignmentResidualGrid {
            coords,
            residuals,
            stride,
        };
    }

    let black = centroids[0];
    let yellow = if cfg.num_colors == 8 {
        centroids[6]
    } else {
        centroids[3]
    };
    let v = [
        yellow[0] - black[0],
        yellow[1] - black[1],
        yellow[2] - black[2],
    ];
    let v_norm2 = v[0] * v[0] + v[1] * v[1] + v[2] * v[2];
    let score_rgb = |rgb: [f64; 3]| -> f64 {
        if v_norm2 > 1.0 {
            (rgb[0] - black[0]) * v[0]
                + (rgb[1] - black[1]) * v[1]
                + (rgb[2] - black[2]) * v[2]
        } else {
            0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
        }
    };

    let p0 = (cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px) as f64;
    let cell = cfg.cell_px as f64;
    let cell_center_off = (cell - 1.0) * 0.5;
    let max_steps = (3.0 * cell).round() as i32;

    for (i, &ar) in centers.iter().enumerate() {
        let base_y = p0 + (ar as f64) * cell + cell_center_off;
        for (j, &ac) in centers.iter().enumerate() {
            let base_x = p0 + (ac as f64) * cell + cell_center_off;
            let mut best_score = f64::NEG_INFINITY;
            let mut best_dist2 = f64::INFINITY;
            let mut best_dx = 0.0f64;
            let mut best_dy = 0.0f64;

            for sy_i in -max_steps..=max_steps {
                let dy = sy_i as f64 * 0.5;
                for sx_i in -max_steps..=max_steps {
                    let dx = sx_i as f64 * 0.5;
                    let mut center_s = 0.0f64;
                    let mut yellow_sum = 0.0f64;
                    let mut outer_sum = 0.0f64;
                    let mut valid = true;

                    'cells: for dr in -2i32..=2 {
                        let cy = base_y + dy + (dr as f64) * cell;
                        for dc in -2i32..=2 {
                            let cx = base_x + dx + (dc as f64) * cell;
                            let Some((sx, sy)) = apply_homography(h_inv, cx, cy) else {
                                valid = false;
                                break 'cells;
                            };
                            let s = score_rgb(sample_bilinear_rgba(rgba, width, height, sx, sy));
                            let ring = dr.abs().max(dc.abs());
                            if ring == 0 {
                                center_s = s;
                            } else if ring == 1 {
                                yellow_sum += s;
                            } else {
                                outer_sum += s;
                            }
                        }
                    }

                    if !valid {
                        continue;
                    }
                    let score = (yellow_sum / 8.0) - (0.5 * center_s + 0.5 * (outer_sum / 16.0));
                    let dist2 = dx * dx + dy * dy;
                    if score > best_score + 1e-6
                        || ((score - best_score).abs() <= 1e-6 && dist2 < best_dist2)
                    {
                        best_score = score;
                        best_dist2 = dist2;
                        best_dx = dx;
                        best_dy = dy;
                    }
                }
            }

            residuals[(i + 1) * stride + (j + 1)] = (best_dx, best_dy);
        }
    }

    AlignmentResidualGrid {
        coords,
        residuals,
        stride,
    }
}

/// Fast 4-neighbor cross-module interference (CMI) subtraction on the sampled cell grid.
fn deconvolve_cmi_grid(grid: &[[f64; 3]], g: usize, k: f64) -> Vec<[f64; 3]> {
    let mut out = vec![[0.0f64; 3]; g * g];
    let inv = 1.0 / (1.0 - k);
    for r in 0..g {
        let ru = r.saturating_sub(1);
        let rd = (r + 1).min(g - 1);
        for c in 0..g {
            let cl = c.saturating_sub(1);
            let cr = (c + 1).min(g - 1);
            let cur = grid[r * g + c];
            let p0 = grid[ru * g + c];
            let p1 = grid[rd * g + c];
            let p2 = grid[r * g + cl];
            let p3 = grid[r * g + cr];
            for ch in 0..3 {
                let nb = 0.25 * (p0[ch] + p1[ch] + p2[ch] + p3[ch]);
                out[r * g + c][ch] = ((cur[ch] - k * nb) * inv).clamp(0.0, 255.0);
            }
        }
    }
    out
}

/// Measure per-side calibration patch centroids (top, bottom, left, right), their
/// 4-side mean, and the median within-patch RGB noise variance clamped to `[1250, 20000]`.
fn measure_calibration(
    rgba: &[u8],
    width: usize,
    height: usize,
    h_inv: &[f64; 9],
    cfg: &StaticConfig,
) -> Option<([Vec<[f64; 3]>; 4], Vec<[f64; 3]>, f64)> {
    let n = cfg.num_colors;
    let gap = if n == 8 { 4usize } else { 8usize };
    let p_start = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px;
    let span = cfg.payload_px();
    if span <= (n - 1) * gap {
        return None;
    }
    let avail = span - (n - 1) * gap;
    let patch_len = avail / n;
    if patch_len == 0 {
        return None;
    }
    let rem = avail - n * patch_len;
    let offset = p_start + rem / 2;

    let thick = 20usize.min(cfg.anchor_px);
    if thick == 0 {
        return None;
    }
    let near0 = cfg.margin_px + (cfg.anchor_px - thick) / 2;
    let near1 = near0 + thick;
    let far0 = cfg.frame_size() - cfg.margin_px - cfg.anchor_px + (cfg.anchor_px - thick) / 2;
    let far1 = far0 + thick;

    let mut side_centroids: [Vec<[f64; 3]>; 4] = [
        vec![[0.0f64; 3]; n],
        vec![[0.0f64; 3]; n],
        vec![[0.0f64; 3]; n],
        vec![[0.0f64; 3]; n],
    ];
    let mut patch_vars: Vec<f64> = Vec::with_capacity(4 * n);

    for side in 0..4usize {
        for p in 0..n {
            let cur = offset + p * (patch_len + gap);
            let (x0, x1, y0, y1) = match side {
                0 => (cur, cur + patch_len, near0, near1), // top
                1 => (cur, cur + patch_len, far0, far1),   // bottom
                2 => (near0, near1, cur, cur + patch_len), // left
                _ => (far0, far1, cur, cur + patch_len),   // right
            };
            let w_box = x1 - x0;
            let h_box = y1 - y0;
            let pad_x = (w_box / 4).min(8);
            let pad_y = (h_box / 4).min(8);
            let xs = x0 + pad_x;
            let xe = x1.saturating_sub(pad_x).max(xs + 1);
            let ys = y0 + pad_y;
            let ye = y1.saturating_sub(pad_y).max(ys + 1);
            let nx = (xe - xs).min(8).max(1);
            let ny = (ye - ys).min(4).max(1);

            let mut sum = [0.0f64; 3];
            let mut sum2 = [0.0f64; 3];
            let mut count = 0usize;
            for iy in 0..ny {
                let cy = ys as f64 + (iy as f64 + 0.5) * ((ye - ys) as f64) / (ny as f64) - 0.5;
                for ix in 0..nx {
                    let cx = xs as f64 + (ix as f64 + 0.5) * ((xe - xs) as f64) / (nx as f64) - 0.5;
                    let (sx, sy) = apply_homography(h_inv, cx, cy)?;
                    let rgb = sample_bilinear_rgba(rgba, width, height, sx, sy);
                    for ch in 0..3 {
                        sum[ch] += rgb[ch];
                        sum2[ch] += rgb[ch] * rgb[ch];
                    }
                    count += 1;
                }
            }
            if count == 0 {
                return None;
            }
            let inv = 1.0 / (count as f64);
            let mut var_tot = 0.0f64;
            for ch in 0..3 {
                let mean = sum[ch] * inv;
                side_centroids[side][p][ch] = mean;
                var_tot += (sum2[ch] * inv - mean * mean).max(0.0);
            }
            if count >= 4 {
                patch_vars.push(var_tot);
            }
        }
    }

    let mut mean_centroids = vec![[0.0f64; 3]; n];
    for p in 0..n {
        for ch in 0..3 {
            mean_centroids[p][ch] = 0.25
                * (side_centroids[0][p][ch]
                    + side_centroids[1][p][ch]
                    + side_centroids[2][p][ch]
                    + side_centroids[3][p][ch]);
        }
    }

    let sigma2 = if patch_vars.is_empty() {
        1250.0
    } else {
        patch_vars.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        patch_vars[patch_vars.len() / 2].clamp(1250.0, 20000.0)
    };

    Some((side_centroids, mean_centroids, sigma2))
}

/// Parse `b"MGCS" + flags(1B) + payload_len(4B BE) + raw_crc32(4B BE) + name_len(1B) + filename + payload`.
fn parse_static_packet(bytes: &[u8]) -> Option<StaticDecodeResult> {
    if bytes.len() < 14 || &bytes[0..4] != STATIC_MAGIC {
        return None;
    }

    let flags = bytes[4];
    let payload_len = u32::from_be_bytes([bytes[5], bytes[6], bytes[7], bytes[8]]) as usize;
    let raw_crc32 = u32::from_be_bytes([bytes[9], bytes[10], bytes[11], bytes[12]]);
    let name_len = bytes[13] as usize;

    let name_start = 14usize;
    let name_end = name_start.checked_add(name_len)?;
    let payload_end = name_end.checked_add(payload_len)?;
    if payload_end > bytes.len() {
        return None;
    }

    let filename = std::str::from_utf8(&bytes[name_start..name_end])
        .ok()?
        .to_string();
    let payload_slice = &bytes[name_end..payload_end];

    let data = if flags & 1 != 0 {
        let mut zstd = ruzstd::StreamingDecoder::new(payload_slice).ok()?;
        let mut out = Vec::new();
        zstd.read_to_end(&mut out).ok()?;
        out
    } else {
        payload_slice.to_vec()
    };

    if crc32fast::hash(&data) != raw_crc32 {
        return None;
    }

    Some(StaticDecodeResult { filename, data })
}

fn pack_bits_msb(bits: &[u8]) -> Vec<u8> {
    bits.chunks_exact(8)
        .map(|chunk| {
            ((chunk[0] & 1) << 7)
                | ((chunk[1] & 1) << 6)
                | ((chunk[2] & 1) << 5)
                | ((chunk[3] & 1) << 4)
                | ((chunk[4] & 1) << 3)
                | ((chunk[5] & 1) << 2)
                | ((chunk[6] & 1) << 1)
                | (chunk[7] & 1)
        })
        .collect()
}

#[cfg(test)]
fn unpack_bytes_msb(bytes: &[u8]) -> Vec<u8> {
    let mut bits = Vec::with_capacity(bytes.len() * 8);
    for &b in bytes {
        for shift in (0..8).rev() {
            bits.push((b >> shift) & 1);
        }
    }
    bits
}

/// Encode a self-contained Static CMYK MegaCode frame for testing.
#[cfg(test)]
fn encode_static_rgba_for_test(
    filename: &str,
    raw_data: &[u8],
    payload_bytes: &[u8],
    flags: u8,
    cfg: &StaticConfig,
) -> Option<Vec<u8>> {
    let ldpc = LdpcCodec::default();
    let bpc = cfg.bits_per_cell();
    let (is_data, num_data_cells) = data_cell_mask(cfg);
    let total_bits = num_data_cells * bpc;
    let num_cw = total_bits / ldpc.n;
    let capacity_bytes = (num_cw * ldpc.k) / 8;

    let name_bytes = filename.as_bytes();
    if name_bytes.len() > 255 {
        return None;
    }
    let pkt_len = 14 + name_bytes.len() + payload_bytes.len();
    if pkt_len > capacity_bytes {
        return None;
    }

    let mut pkt = vec![0u8; capacity_bytes];
    pkt[0..4].copy_from_slice(STATIC_MAGIC);
    pkt[4] = flags;
    pkt[5..9].copy_from_slice(&(payload_bytes.len() as u32).to_be_bytes());
    pkt[9..13].copy_from_slice(&crc32fast::hash(raw_data).to_be_bytes());
    pkt[13] = name_bytes.len() as u8;
    pkt[14..14 + name_bytes.len()].copy_from_slice(name_bytes);
    pkt[14 + name_bytes.len()..pkt_len].copy_from_slice(payload_bytes);

    let info_bits = unpack_bytes_msb(&pkt);
    let coded_bits = ldpc.encode(&info_bits);
    let interleaved = interleave_bits(&coded_bits);

    let size = cfg.frame_size();
    let mut canvas = vec![255u8; size * size * 4];
    let m = cfg.margin_px;
    let a = cfg.anchor_px;
    let far = size - m - a;

    // Corner finder squares
    draw_finder_square(&mut canvas, size, m, m, a);
    draw_finder_square(&mut canvas, size, far, m, a);
    draw_finder_square(&mut canvas, size, far, far, a);
    draw_finder_square(&mut canvas, size, m, far, a);

    // Top calibration patches (4 CMYK or 8 RGB-cube)
    let palette: &[[u8; 4]] = if cfg.num_colors == 8 {
        &RGB8_PALETTE_RGBA
    } else {
        &CMYK_PALETTE_RGBA
    };
    let n = palette.len();
    let p0 = m + a + cfg.anchor_gap_px;
    let gap = if n == 8 { 4usize } else { 8usize };
    let avail_w = cfg.payload_px() - (n - 1) * gap;
    let patch_w = avail_w / n;
    let rem = avail_w - n * patch_w;
    let x_cur_start = p0 + rem / 2;
    let bar_h = 20usize.min(a);
    let y_top = m + (a - bar_h) / 2;
    let y_bot = far + (a - bar_h) / 2;
    for (p, &color) in palette.iter().enumerate() {
        let cur = x_cur_start + p * (patch_w + gap);
        fill_rect_rgba(&mut canvas, size, cur, y_top, patch_w, bar_h, color); // top
        fill_rect_rgba(&mut canvas, size, cur, y_bot, patch_w, bar_h, color); // bottom
        fill_rect_rgba(&mut canvas, size, y_top, cur, bar_h, patch_w, color); // left
        fill_rect_rgba(&mut canvas, size, y_bot, cur, bar_h, patch_w, color); // right
    }

    // Payload cells
    let c = cfg.cell_px;
    let g = cfg.grid_size;
    let mut data_idx = 0usize;
    for row in 0..g {
        let y0 = p0 + row * c;
        for col in 0..g {
            if !is_data[row * g + col] {
                continue;
            }
            let bit_idx = data_idx * bpc;
            data_idx += 1;
            let mut sym = 0usize;
            for b in 0..bpc {
                let bit = if bit_idx + b < interleaved.len() {
                    (interleaved[bit_idx + b] & 1) as usize
                } else {
                    0
                };
                sym = (sym << 1) | bit;
            }
            let x0 = p0 + col * c;
            fill_rect_rgba(&mut canvas, size, x0, y0, c, c, palette[sym]);
        }
    }

    // Internal 5x5 alignment markers (Black outer ring, Yellow inner ring, Black center)
    if cfg.alignment_step > 0 {
        let black = [0u8, 0, 0, 255];
        let yellow = [255u8, 255, 0, 255];
        for ar in (cfg.alignment_step..g).step_by(cfg.alignment_step) {
            for ac in (cfg.alignment_step..g).step_by(cfg.alignment_step) {
                let r0 = ar.saturating_sub(2);
                let r1 = (ar + 2).min(g - 1);
                let c0 = ac.saturating_sub(2);
                let c1 = (ac + 2).min(g - 1);
                for rr in r0..=r1 {
                    let y0 = p0 + rr * c;
                    let dr = (rr as isize - ar as isize).abs();
                    for cc in c0..=c1 {
                        let x0 = p0 + cc * c;
                        let dc = (cc as isize - ac as isize).abs();
                        let color = if dr.max(dc) == 1 { yellow } else { black };
                        fill_rect_rgba(&mut canvas, size, x0, y0, c, c, color);
                    }
                }
            }
        }
    }

    Some(canvas)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_static_config_defaults() {
        let cfg = StaticConfig::default();
        assert_eq!(cfg.payload_px(), 512);
        assert_eq!(cfg.frame_size(), 2 * 16 + 2 * 42 + 2 * 8 + 512);
        assert_eq!(cfg.frame_size(), 644);
    }

    #[test]
    fn test_static_clean_roundtrip_uncompressed() {
        let cfg = StaticConfig::default();
        let data = b"Hello Static CMYK MegaCode! 0123456789".repeat(20);
        let rgba = encode_static_rgba_for_test("hello.txt", &data, &data, 0, &cfg).unwrap();
        let size = cfg.frame_size();

        let mut decoder = StaticDecoder::new(cfg);
        let res = decoder
            .decode_rgba(&rgba, size, size)
            .expect("clean static decode failed");
        assert_eq!(res.filename, "hello.txt");
        assert_eq!(res.data, data);
        assert_eq!(decoder.stats.frames_decoded, 1);
    }

    #[test]
    fn test_static_roundtrip_zstd_compressed() {
        let cfg = StaticConfig::default();
        let raw = b"Zstd compressed payload test!".to_vec();
        // Build a minimal valid zstd frame with one uncompressed (raw) block:
        // Magic (4B LE): 0xFD2FB528
        // FHD (1B): 0x20 (Single_Segment_Flag=1, FCS=1B)
        // FCS (1B): raw.len() as u8
        // Block Header (3B LE): (raw.len() << 3) | 1 (Last_Block=1, Block_Type=0 Raw)
        let mut zstd_frame = Vec::new();
        zstd_frame.extend_from_slice(&0xFD2F_B528u32.to_le_bytes());
        zstd_frame.push(0x20);
        zstd_frame.push(raw.len() as u8);
        let bh = ((raw.len() as u32) << 3) | 1;
        zstd_frame.extend_from_slice(&bh.to_le_bytes()[0..3]);
        zstd_frame.extend_from_slice(&raw);

        let rgba = encode_static_rgba_for_test("note.md", &raw, &zstd_frame, 1, &cfg).unwrap();
        let size = cfg.frame_size();

        let mut decoder = StaticDecoder::new(cfg);
        let res = decoder
            .decode_rgba(&rgba, size, size)
            .expect("zstd static decode failed");
        assert_eq!(res.filename, "note.md");
        assert_eq!(res.data, raw);
    }

    #[test]
    fn test_static_scaled_shifted_and_color_cast() {
        let cfg = StaticConfig::default();
        let data = b"Perspective + color cast resilience check!".repeat(10);
        let rgba = encode_static_rgba_for_test("cast.bin", &data, &data, 0, &cfg).unwrap();
        let s = cfg.frame_size();

        // Embed in a larger canvas with 1.25x scaling, shift, and warm color cast
        let cw = 900usize;
        let ch = 880usize;
        let mut canvas = vec![235u8; cw * ch * 4];
        for i in (3..canvas.len()).step_by(4) {
            canvas[i] = 255;
        }
        let scale = 1.25f64;
        let ox = 45.0f64;
        let oy = 32.0f64;
        for y in 0..ch {
            for x in 0..cw {
                let sx = (x as f64 - ox) / scale;
                let sy = (y as f64 - oy) / scale;
                if sx >= 0.0 && sx < (s - 1) as f64 && sy >= 0.0 && sy < (s - 1) as f64 {
                    let rgb = sample_bilinear_rgba(&rgba, s, s, sx, sy);
                    let dst = (y * cw + x) * 4;
                    // Apply mild contrast compression + warm cast
                    canvas[dst] = (rgb[0] * 0.82 + 25.0).clamp(0.0, 255.0) as u8;
                    canvas[dst + 1] = (rgb[1] * 0.80 + 18.0).clamp(0.0, 255.0) as u8;
                    canvas[dst + 2] = (rgb[2] * 0.75 + 10.0).clamp(0.0, 255.0) as u8;
                    canvas[dst + 3] = 255;
                }
            }
        }

        let mut decoder = StaticDecoder::new(cfg);
        let res = decoder
            .decode_rgba(&canvas, cw, ch)
            .expect("scaled+cast static decode failed");
        assert_eq!(res.filename, "cast.bin");
        assert_eq!(res.data, data);
    }

    #[test]
    fn test_static_8color_roundtrip() {
        let mut cfg = StaticConfig::default();
        cfg.num_colors = 8;
        assert_eq!(cfg.bits_per_cell(), 3);

        let data = b"Hello 8-Color RGB Cube MegaCode! 0123456789".repeat(30);
        let rgba = encode_static_rgba_for_test("rgb8.bin", &data, &data, 0, &cfg).unwrap();
        let size = cfg.frame_size();

        let mut decoder = StaticDecoder::new(cfg);
        let res = decoder
            .decode_rgba(&rgba, size, size)
            .expect("8-color static decode failed");
        assert_eq!(res.filename, "rgb8.bin");
        assert_eq!(res.data, data);
        assert_eq!(decoder.stats.frames_decoded, 1);
    }

    #[test]
    fn test_static_alignment_markers_256_roundtrip() {
        let cfg = StaticConfig {
            grid_size: 256,
            cell_px: 3,
            num_colors: 4,
            alignment_step: 64,
            ..StaticConfig::default()
        };
        let data = b"Internal alignment markers 256x256 roundtrip!".repeat(40);
        let rgba = encode_static_rgba_for_test("align256.bin", &data, &data, 0, &cfg).unwrap();
        let size = cfg.frame_size();

        let mut decoder = StaticDecoder::new(cfg);
        let res = decoder
            .decode_rgba(&rgba, size, size)
            .expect("256x256 alignment-marker static decode failed");
        assert_eq!(res.filename, "align256.bin");
        assert_eq!(res.data, data);
        assert_eq!(decoder.stats.frames_decoded, 1);
    }
}

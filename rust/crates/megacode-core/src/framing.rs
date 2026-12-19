use crate::config::OfdmConfig;

/// Maximally separated saturated RGBA colors for `frame_idx % 3` parity bars:
/// 0 -> Blue, 1 -> Green, 2 -> Red (matches Python `_PARITY_BGR`).
const PARITY_RGBA: [[u8; 4]; 3] = [
    [0, 0, 255, 255],
    [0, 255, 0, 255],
    [255, 0, 0, 255],
];

/// Convert linear-light value in `[0, 1]` to sRGB (IEC 61966-2-1).
#[inline]
pub fn linear_to_srgb(x: f32) -> f32 {
    let lin = (x as f64).clamp(0.0, 1.0);
    let srgb = if lin <= 0.0031308 {
        12.92 * lin
    } else {
        1.055 * lin.powf(1.0 / 2.4) - 0.055
    };
    (srgb as f32).clamp(0.0, 1.0)
}

/// Convert sRGB value in `[0, 1]` to linear light (exact IEC 61966-2-1 inverse).
#[inline]
pub fn srgb_to_linear(y: f32) -> f32 {
    let srgb = (y as f64).clamp(0.0, 1.0);
    let lin = if srgb <= 0.04045 {
        srgb / 12.92
    } else {
        ((srgb + 0.055) / 1.055).powf(2.4)
    };
    (lin as f32).clamp(0.0, 1.0)
}

#[inline]
pub(crate) fn fill_rect_rgba(
    canvas: &mut [u8],
    stride: usize,
    x0: usize,
    y0: usize,
    w: usize,
    h: usize,
    color: [u8; 4],
) {
    for y in y0..y0 + h {
        let row_start = y * stride * 4;
        for x in x0..x0 + w {
            let idx = row_start + x * 4;
            canvas[idx..idx + 4].copy_from_slice(&color);
        }
    }
}

pub(crate) fn draw_finder_square(canvas: &mut [u8], stride: usize, x0: usize, y0: usize, size: usize) {
    fill_rect_rgba(canvas, stride, x0, y0, size, size, [0, 0, 0, 255]);
    let m1 = ((size as f64 / 7.0).round() as usize).max(2);
    if 2 * m1 < size {
        fill_rect_rgba(
            canvas,
            stride,
            x0 + m1,
            y0 + m1,
            size - 2 * m1,
            size - 2 * m1,
            [255, 255, 255, 255],
        );
    }
    let m2 = ((2.0 * size as f64 / 7.0).round() as usize).max(m1 + 2);
    if 2 * m2 < size {
        fill_rect_rgba(
            canvas,
            stride,
            x0 + m2,
            y0 + m2,
            size - 2 * m2,
            size - 2 * m2,
            [0, 0, 0, 255],
        );
    }
}

/// Returns `(x_start, x_end, y_top_start, y_bot_start, bar_h)` for parity bars.
fn parity_bar_bounds(cfg: &OfdmConfig) -> (usize, usize, usize, usize, usize) {
    let p0 = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px;
    let p1 = p0 + cfg.payload_px();
    let bar_h = cfg.border_px.min(cfg.anchor_px);
    let y_top = cfg.margin_px + (cfg.anchor_px - bar_h) / 2;
    let y_bot = cfg.frame_size() - cfg.margin_px - cfg.anchor_px + (cfg.anchor_px - bar_h) / 2;
    (p0, p1, y_top, y_bot, bar_h)
}

/// Render a 2D-OFDM block into an RGBA `uint8` canvas of shape `(frame_size, frame_size, 4)`.
pub fn render_frame_rgba(ofdm_block: &[f32], frame_idx: usize, cfg: &OfdmConfig) -> Vec<u8> {
    let n = cfg.padded_size();
    assert_eq!(
        ofdm_block.len(),
        n * n,
        "Expected ofdm_block len {}, got {}",
        n * n,
        ofdm_block.len()
    );

    let size = cfg.frame_size();
    let mut canvas = vec![255u8; size * size * 4];

    let m = cfg.margin_px;
    let a = cfg.anchor_px;
    let far = size - m - a;

    // Four corner 1:1:3:1:1 finder patterns
    draw_finder_square(&mut canvas, size, m, m, a);
    draw_finder_square(&mut canvas, size, far, m, a);
    draw_finder_square(&mut canvas, size, far, far, a);
    draw_finder_square(&mut canvas, size, m, far, a);

    // Top and bottom F_n mod 3 color parity bars
    let parity_color = PARITY_RGBA[frame_idx % 3];
    let (x_start, x_end, y_top, y_bot, bar_h) = parity_bar_bounds(cfg);
    if x_end > x_start && bar_h > 0 {
        let bar_w = x_end - x_start;
        fill_rect_rgba(&mut canvas, size, x_start, y_top, bar_w, bar_h, parity_color);
        fill_rect_rgba(&mut canvas, size, x_start, y_bot, bar_w, bar_h, parity_color);
    }

    // Convert linear OFDM block -> sRGB uint8 -> nearest-neighbor upsampled payload
    let p0 = m + a + cfg.anchor_gap_px;
    let c = cfg.cell_px;
    for row in 0..n {
        let y0 = p0 + row * c;
        for col in 0..n {
            let srgb = linear_to_srgb(ofdm_block[row * n + col]);
            let v = (srgb * 255.0).round().clamp(0.0, 255.0) as u8;
            let x0 = p0 + col * c;
            fill_rect_rgba(&mut canvas, size, x0, y0, c, c, [v, v, v, 255]);
        }
    }

    canvas
}

pub(crate) fn rgba_to_gray(rgba: &[u8], width: usize, height: usize) -> Vec<u8> {
    let n = width * height;
    let mut gray = Vec::with_capacity(n);
    for i in 0..n {
        let base = i * 4;
        let r = rgba[base] as u32;
        let g = rgba[base + 1] as u32;
        let b = rgba[base + 2] as u32;
        gray.push(((77 * r + 150 * g + 29 * b + 128) >> 8) as u8);
    }
    gray
}

/// Binarize grayscale image (`true` = dark pixel) using a local mean from an integral image.
pub(crate) fn binarize_adaptive(gray: &[u8], width: usize, height: usize) -> Vec<bool> {
    let stride = width + 1;
    let mut integ = vec![0u64; stride * (height + 1)];
    for y in 0..height {
        let mut row_sum = 0u64;
        let g_row = y * width;
        let i_prev = y * stride;
        let i_curr = (y + 1) * stride;
        for x in 0..width {
            row_sum += gray[g_row + x] as u64;
            integ[i_curr + x + 1] = integ[i_prev + x + 1] + row_sum;
        }
    }

    let r = (width.min(height) / 48).clamp(6, 18) as isize;
    let mut dark = vec![false; width * height];
    for y in 0..height {
        let y0 = (y as isize - r).max(0) as usize;
        let y1 = (y as isize + r + 1).min(height as isize) as usize;
        let row_off = y * width;
        for x in 0..width {
            let x0 = (x as isize - r).max(0) as usize;
            let x1 = (x as isize + r + 1).min(width as isize) as usize;
            let area = ((y1 - y0) * (x1 - x0)) as u64;
            let sum = integ[y1 * stride + x1] + integ[y0 * stride + x0]
                - integ[y1 * stride + x0]
                - integ[y0 * stride + x1];
            let g = gray[row_off + x] as u64;
            // Pixel is dark if below local mean (small C=2 preserves outer finder edges near dark bezels)
            dark[row_off + x] = (g + 2) * area < sum;
        }
    }
    dark
}

#[inline]
fn is_11311_ratio(runs: [usize; 5]) -> bool {
    let total: usize = runs.iter().sum();
    if total < 10 {
        return false;
    }
    let u = total as f64 / 7.0;
    let tol = 0.55 * u;
    let tol_center = 1.35 * u;
    (runs[0] as f64 - u).abs() <= tol
        && (runs[1] as f64 - u).abs() <= tol
        && (runs[2] as f64 - 3.0 * u).abs() <= tol_center
        && (runs[3] as f64 - u).abs() <= tol
        && (runs[4] as f64 - u).abs() <= tol
}

fn check_vertical_11311(
    dark: &[bool],
    width: usize,
    height: usize,
    cx: usize,
    cy: usize,
    h_total: usize,
) -> Option<(f64, usize)> {
    if !dark[cy * width + cx] {
        return None;
    }

    // Center dark run [y_c0, y_c1)
    let mut y_c0 = cy;
    while y_c0 > 0 && dark[(y_c0 - 1) * width + cx] {
        y_c0 -= 1;
    }
    let mut y_c1 = cy + 1;
    while y_c1 < height && dark[y_c1 * width + cx] {
        y_c1 += 1;
    }
    let b2 = y_c1 - y_c0;

    // White run above
    let mut y_w1 = y_c0;
    while y_w1 > 0 && !dark[(y_w1 - 1) * width + cx] {
        y_w1 -= 1;
    }
    let w1 = y_c0 - y_w1;
    if w1 == 0 {
        return None;
    }

    // Outer black run above
    let mut y_b0 = y_w1;
    while y_b0 > 0 && dark[(y_b0 - 1) * width + cx] {
        y_b0 -= 1;
    }
    let b0 = y_w1 - y_b0;
    if b0 == 0 {
        return None;
    }

    // White run below
    let mut y_w3 = y_c1;
    while y_w3 < height && !dark[y_w3 * width + cx] {
        y_w3 += 1;
    }
    let w3 = y_w3 - y_c1;
    if w3 == 0 {
        return None;
    }

    // Outer black run below
    let mut y_b4 = y_w3;
    while y_b4 < height && dark[y_b4 * width + cx] {
        y_b4 += 1;
    }
    let b4 = y_b4 - y_w3;
    if b4 == 0 {
        return None;
    }

    let v_total = b0 + w1 + b2 + w3 + b4;
    if !is_11311_ratio([b0, w1, b2, w3, b4]) {
        return None;
    }
    if (v_total as f64) < 0.5 * (h_total as f64) || (v_total as f64) > 1.9 * (h_total as f64) {
        return None;
    }

    let center_y = y_c0 as f64 + (b2 as f64 - 1.0) * 0.5;
    Some((center_y, v_total))
}

#[derive(Clone, Debug)]
struct FinderCluster {
    sum_x: f64,
    sum_y: f64,
    sum_size: f64,
    count: usize,
}

impl FinderCluster {
    fn center(&self) -> (f64, f64) {
        let c = self.count as f64;
        (self.sum_x / c, self.sum_y / c)
    }

    fn avg_size(&self) -> f64 {
        self.sum_size / (self.count as f64)
    }
}

pub(crate) fn find_corner_finder_centers(
    dark: &[bool],
    width: usize,
    height: usize,
) -> Option<[(f64, f64); 4]> {
    let mut clusters: Vec<FinderCluster> = Vec::new();
    let row_step = if height > 600 { 2 } else { 1 };

    for y in (0..height).step_by(row_step) {
        let row = &dark[y * width..(y + 1) * width];
        // Collect run lengths of alternating dark/light segments
        let mut runs: Vec<(bool, usize, usize)> = Vec::new();
        let mut x = 0;
        while x < width {
            let val = row[x];
            let start = x;
            while x < width && row[x] == val {
                x += 1;
            }
            runs.push((val, start, x - start));
        }

        if runs.len() < 5 {
            continue;
        }

        for i in 0..=runs.len() - 5 {
            if !runs[i].0 || runs[i + 1].0 || !runs[i + 2].0 || runs[i + 3].0 || !runs[i + 4].0 {
                continue;
            }
            let r_lens = [
                runs[i].2,
                runs[i + 1].2,
                runs[i + 2].2,
                runs[i + 3].2,
                runs[i + 4].2,
            ];
            if !is_11311_ratio(r_lens) {
                continue;
            }

            let h_total: usize = r_lens.iter().sum();
            let cx = runs[i + 2].1 as f64 + (runs[i + 2].2 as f64 - 1.0) * 0.5;
            let cx_int = (cx.round() as usize).min(width - 1);

            if let Some((cy, v_total)) = check_vertical_11311(dark, width, height, cx_int, y, h_total)
            {
                let size_est = 0.5 * (h_total as f64 + v_total as f64);
                let mut merged = false;
                for cl in &mut clusters {
                    let (mx, my) = cl.center();
                    let dist = ((cx - mx).powi(2) + (cy - my).powi(2)).sqrt();
                    if dist < 0.6 * cl.avg_size().max(size_est) {
                        cl.sum_x += cx;
                        cl.sum_y += cy;
                        cl.sum_size += size_est;
                        cl.count += 1;
                        merged = true;
                        break;
                    }
                }
                if !merged {
                    clusters.push(FinderCluster {
                        sum_x: cx,
                        sum_y: cy,
                        sum_size: size_est,
                        count: 1,
                    });
                }
            }
        }
    }

    let min_dim = width.min(height) as f64;
    let min_finder_px = (min_dim * 0.025).max(10.0);
    clusters.retain(|c| c.avg_size() >= min_finder_px && c.count >= 2);
    if clusters.len() < 4 {
        return None;
    }

    // Keep clusters with strongest vote counts * size
    clusters.sort_by(|a, b| {
        let sa = (a.count as f64) * a.avg_size();
        let sb = (b.count as f64) * b.avg_size();
        sb.partial_cmp(&sa).unwrap_or(std::cmp::Ordering::Equal)
    });
    let top4: Vec<(f64, f64)> = clusters.iter().take(4).map(|c| c.center()).collect();
    let quad = order_quad_points(&top4)?;

    // Reject degenerate/false quads where opposite edges are wildly mismatched or tiny
    let dist = |a: (f64, f64), b: (f64, f64)| ((a.0 - b.0).powi(2) + (a.1 - b.1).powi(2)).sqrt();
    let top_l = dist(quad[0], quad[1]);
    let right_l = dist(quad[1], quad[2]);
    let bot_l = dist(quad[3], quad[2]);
    let left_l = dist(quad[0], quad[3]);
    let min_side = min_dim * 0.20;
    if top_l < min_side || bot_l < min_side || left_l < min_side || right_l < min_side {
        return None;
    }
    let h_ratio = top_l / bot_l.max(1.0);
    let v_ratio = left_l / right_l.max(1.0);
    if !(0.60..=1.65).contains(&h_ratio) || !(0.60..=1.65).contains(&v_ratio) {
        return None;
    }
    Some(quad)
}

/// Order 4 points as `[TL, TR, BR, BL]`.
fn order_quad_points(pts: &[(f64, f64)]) -> Option<[(f64, f64); 4]> {
    if pts.len() != 4 {
        return None;
    }
    let mut tl_idx = 0;
    let mut br_idx = 0;
    let mut tr_idx = 0;
    let mut bl_idx = 0;
    let mut min_s = f64::INFINITY;
    let mut max_s = f64::NEG_INFINITY;
    let mut min_d = f64::INFINITY;
    let mut max_d = f64::NEG_INFINITY;

    for (i, &(x, y)) in pts.iter().enumerate() {
        let s = x + y;
        let d = y - x;
        if s < min_s {
            min_s = s;
            tl_idx = i;
        }
        if s > max_s {
            max_s = s;
            br_idx = i;
        }
        if d < min_d {
            min_d = d;
            tr_idx = i;
        }
        if d > max_d {
            max_d = d;
            bl_idx = i;
        }
    }

    // Ensure all 4 indices are distinct
    let mut seen = [false; 4];
    for idx in [tl_idx, tr_idx, br_idx, bl_idx] {
        if seen[idx] {
            return None;
        }
        seen[idx] = true;
    }

    Some([pts[tl_idx], pts[tr_idx], pts[br_idx], pts[bl_idx]])
}

/// Solve 8x8 linear system `A * x = b` via Gaussian elimination with partial pivoting.
fn solve_8x8(mut a: [[f64; 8]; 8], mut b: [f64; 8]) -> Option<[f64; 8]> {
    for col in 0..8 {
        let mut pivot_row = col;
        let mut max_val = a[col][col].abs();
        for row in (col + 1)..8 {
            let v = a[row][col].abs();
            if v > max_val {
                max_val = v;
                pivot_row = row;
            }
        }
        if max_val < 1e-12 {
            return None;
        }
        if pivot_row != col {
            a.swap(col, pivot_row);
            b.swap(col, pivot_row);
        }

        let inv_diag = 1.0 / a[col][col];
        for j in col..8 {
            a[col][j] *= inv_diag;
        }
        b[col] *= inv_diag;

        for row in 0..8 {
            if row == col {
                continue;
            }
            let factor = a[row][col];
            if factor.abs() < 1e-15 {
                continue;
            }
            for j in col..8 {
                a[row][j] -= factor * a[col][j];
            }
            b[row] -= factor * b[col];
        }
    }
    Some(b)
}

/// Compute 3x3 homography mapping `src[i] -> dst[i]` for 4 point pairs.
pub(crate) fn compute_homography(src: [(f64, f64); 4], dst: [(f64, f64); 4]) -> Option<[f64; 9]> {
    let mut a = [[0.0f64; 8]; 8];
    let mut b = [0.0f64; 8];

    for i in 0..4 {
        let (u, v) = src[i];
        let (x, y) = dst[i];
        let r0 = 2 * i;
        let r1 = r0 + 1;

        a[r0][0] = u;
        a[r0][1] = v;
        a[r0][2] = 1.0;
        a[r0][6] = -u * x;
        a[r0][7] = -v * x;
        b[r0] = x;

        a[r1][3] = u;
        a[r1][4] = v;
        a[r1][5] = 1.0;
        a[r1][6] = -u * y;
        a[r1][7] = -v * y;
        b[r1] = y;
    }

    let h = solve_8x8(a, b)?;
    Some([h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7], 1.0])
}

#[inline]
pub(crate) fn apply_homography(h: &[f64; 9], u: f64, v: f64) -> Option<(f64, f64)> {
    let w = h[6] * u + h[7] * v + h[8];
    if w.abs() < 1e-12 {
        return None;
    }
    let x = (h[0] * u + h[1] * v + h[2]) / w;
    let y = (h[3] * u + h[4] * v + h[5]) / w;
    Some((x, y))
}

#[inline]
pub(crate) fn sample_bilinear_rgba(rgba: &[u8], width: usize, height: usize, x: f64, y: f64) -> [f64; 3] {
    let x = x.clamp(0.0, (width - 1) as f64);
    let y = y.clamp(0.0, (height - 1) as f64);
    let x0 = x.floor() as usize;
    let y0 = y.floor() as usize;
    let x1 = (x0 + 1).min(width - 1);
    let y1 = (y0 + 1).min(height - 1);
    let fx = x - x0 as f64;
    let fy = y - y0 as f64;

    let w00 = (1.0 - fx) * (1.0 - fy);
    let w10 = fx * (1.0 - fy);
    let w01 = (1.0 - fx) * fy;
    let w11 = fx * fy;

    let i00 = (y0 * width + x0) * 4;
    let i10 = (y0 * width + x1) * 4;
    let i01 = (y1 * width + x0) * 4;
    let i11 = (y1 * width + x1) * 4;

    let mut out = [0.0f64; 3];
    for c in 0..3 {
        out[c] = w00 * rgba[i00 + c] as f64
            + w10 * rgba[i10 + c] as f64
            + w01 * rgba[i01 + c] as f64
            + w11 * rgba[i11 + c] as f64;
    }
    out
}

fn classify_parity_bar(
    rgba: &[u8],
    width: usize,
    height: usize,
    h_inv: &[f64; 9],
    x_start: usize,
    x_end: usize,
    y_start: usize,
    bar_h: usize,
) -> u8 {
    let w = x_end.saturating_sub(x_start);
    let pad_y = (bar_h.saturating_sub(1) / 4).min(2);
    let pad_x = (w.saturating_sub(1) / 8).min(4);

    let ys = y_start + pad_y;
    let ye = (y_start + bar_h).saturating_sub(pad_y).max(ys + 1);
    let xs = x_start + pad_x;
    let xe = x_end.saturating_sub(pad_x).max(xs + 1);

    let nx = 24usize.min(xe - xs).max(1);
    let ny = 4usize.min(ye - ys).max(1);

    let mut sum_rgb = [0.0f64; 3];
    for iy in 0..ny {
        let cy = ys as f64 + (iy as f64 + 0.5) * ((ye - ys) as f64) / (ny as f64) - 0.5;
        for ix in 0..nx {
            let cx = xs as f64 + (ix as f64 + 0.5) * ((xe - xs) as f64) / (nx as f64) - 0.5;
            if let Some((sx, sy)) = apply_homography(h_inv, cx, cy) {
                let rgb = sample_bilinear_rgba(rgba, width, height, sx, sy);
                sum_rgb[0] += rgb[0];
                sum_rgb[1] += rgb[1];
                sum_rgb[2] += rgb[2];
            }
        }
    }

    // 0 -> Blue (B), 1 -> Green (G), 2 -> Red (R)
    if sum_rgb[2] >= sum_rgb[1] && sum_rgb[2] >= sum_rgb[0] {
        0
    } else if sum_rgb[1] >= sum_rgb[0] {
        1
    } else {
        2
    }
}

/// Localize, perspective-rectify, and decode a captured MegaCode RGBA frame.
///
/// Returns `Some((ofdm_block_linear, parity, is_torn))` where:
/// - `ofdm_block_linear` has length `cfg.padded_size() * cfg.padded_size()` in `[0, 1]`
/// - `parity` is the top parity bar index in `{0, 1, 2}`
/// - `is_torn` is `true` if top and bottom parity bars disagree
pub fn decode_frame(
    rgba: &[u8],
    width: usize,
    height: usize,
    cfg: &OfdmConfig,
) -> Option<(Vec<f32>, u8, bool)> {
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
                let lum = (77 * rgba[p] as u32 + 150 * rgba[p + 1] as u32 + 29 * rgba[p + 2] as u32) >> 8;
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
    let m = cfg.margin_px as f64;
    let a = cfg.anchor_px as f64;
    let far = (cfg.frame_size() - cfg.margin_px - cfg.anchor_px) as f64;
    let c_off = (a - 1.0) * 0.5;
    let canonical_centers = [
        (m + c_off, m + c_off),
        (far + c_off, m + c_off),
        (far + c_off, far + c_off),
        (m + c_off, far + c_off),
    ];

    // Homography mapping canonical frame -> captured image
    let h_inv = compute_homography(canonical_centers, detected_centers)?;

    let (x_start, x_end, y_top, y_bot, bar_h) = parity_bar_bounds(cfg);
    let top_parity = classify_parity_bar(rgba, width, height, &h_inv, x_start, x_end, y_top, bar_h);
    let bot_parity = classify_parity_bar(rgba, width, height, &h_inv, x_start, x_end, y_bot, bar_h);
    let is_torn = top_parity != bot_parity;

    let p0 = (cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px) as f64;
    let c = cfg.cell_px;
    let n = cfg.padded_size();

    let (lo, hi) = if c >= 4 {
        let lo = c / 4;
        (lo, c - lo)
    } else if c == 3 {
        (1, 2)
    } else {
        (0, c)
    };
    let core_area = ((hi - lo) * (hi - lo)) as f64;

    let mut out = Vec::with_capacity(n * n);
    for row in 0..n {
        let base_y = p0 + (row * c) as f64;
        for col in 0..n {
            let base_x = p0 + (col * c) as f64;
            let mut sum_gray = 0.0f64;
            for dy in lo..hi {
                let cy = base_y + dy as f64;
                for dx in lo..hi {
                    let cx = base_x + dx as f64;
                    let (sx, sy) = apply_homography(&h_inv, cx, cy)?;
                    let rgb = sample_bilinear_rgba(rgba, width, height, sx, sy);
                    sum_gray += (rgb[0] + rgb[1] + rgb[2]) / 3.0;
                }
            }
            let srgb = (sum_gray / (core_area * 255.0)) as f32;
            out.push(srgb_to_linear(srgb));
        }
    }

    Some((out, top_parity, is_torn))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_srgb_roundtrip() {
        for i in 0..=100 {
            let x = i as f32 / 100.0;
            let y = linear_to_srgb(x);
            let x2 = srgb_to_linear(y);
            assert!(
                (x - x2).abs() < 1e-5,
                "roundtrip mismatch at {x}: got {x2}"
            );
        }
    }

    #[test]
    fn test_render_and_decode_clean_roundtrip() {
        let cfg = OfdmConfig::default();
        let n = cfg.padded_size();
        let mut block = vec![0.0f32; n * n];
        for (i, v) in block.iter_mut().enumerate() {
            *v = ((i * 37) % 256) as f32 / 255.0;
        }

        for frame_idx in 0..3 {
            let rgba = render_frame_rgba(&block, frame_idx, &cfg);
            let size = cfg.frame_size();
            assert_eq!(rgba.len(), size * size * 4);

            let (decoded, parity, is_torn) =
                decode_frame(&rgba, size, size, &cfg).expect("decode_frame should succeed");
            assert_eq!(parity, (frame_idx % 3) as u8);
            assert!(!is_torn);
            assert_eq!(decoded.len(), n * n);

            let max_err = block
                .iter()
                .zip(decoded.iter())
                .map(|(a, b)| (a - b).abs())
                .fold(0.0f32, f32::max);
            assert!(max_err < 0.02, "max quantization error too high: {max_err}");
        }
    }

    #[test]
    fn test_torn_frame_detection() {
        let cfg = OfdmConfig::default();
        let n = cfg.padded_size();
        let block = vec![0.5f32; n * n];

        let mut rgba_top = render_frame_rgba(&block, 0, &cfg); // Blue
        let rgba_bot = render_frame_rgba(&block, 2, &cfg); // Red
        let size = cfg.frame_size();
        let half = (size / 2) * size * 4;
        rgba_top[half..].copy_from_slice(&rgba_bot[half..]);

        let (_decoded, parity, is_torn) =
            decode_frame(&rgba_top, size, size, &cfg).expect("decode_frame should succeed");
        assert_eq!(parity, 0);
        assert!(is_torn, "expected torn frame to be detected");
    }

    #[test]
    fn test_scaled_and_shifted_frame_decode() {
        let cfg = OfdmConfig::default();
        let n = cfg.padded_size();
        let mut block = vec![0.0f32; n * n];
        for (i, v) in block.iter_mut().enumerate() {
            *v = ((i * 53) % 256) as f32 / 255.0;
        }
        let rgba = render_frame_rgba(&block, 1, &cfg);
        let src_sz = cfg.frame_size();

        // Embed into a slightly larger canvas with a shift and 1.15x scale
        let dst_w = (src_sz as f64 * 1.15) as usize + 40;
        let dst_h = (src_sz as f64 * 1.15) as usize + 30;
        let mut canvas = vec![200u8; dst_w * dst_h * 4];
        for y in 0..dst_h {
            for x in 0..dst_w {
                let sx = (x as f64 - 20.0) / 1.15;
                let sy = (y as f64 - 15.0) / 1.15;
                if sx >= 0.0 && sy >= 0.0 && sx < (src_sz - 1) as f64 && sy < (src_sz - 1) as f64 {
                    let rgb = sample_bilinear_rgba(&rgba, src_sz, src_sz, sx, sy);
                    let idx = (y * dst_w + x) * 4;
                    canvas[idx] = rgb[0].round() as u8;
                    canvas[idx + 1] = rgb[1].round() as u8;
                    canvas[idx + 2] = rgb[2].round() as u8;
                    canvas[idx + 3] = 255;
                }
            }
        }

        let (decoded, parity, is_torn) =
            decode_frame(&canvas, dst_w, dst_h, &cfg).expect("scaled decode_frame should succeed");
        assert_eq!(parity, 1);
        assert!(!is_torn);
        assert_eq!(decoded.len(), n * n);

        let mean_err: f32 = block
            .iter()
            .zip(decoded.iter())
            .map(|(a, b)| (a - b).abs())
            .sum::<f32>()
            / (n * n) as f32;
        assert!(mean_err < 0.08, "mean error too high on scaled frame: {mean_err}");
    }
}

use serde::{Deserialize, Serialize};

/// Configuration for 2D Spatial OFDM block and frame layout.
/// Matches Python `megacode.config.OFDMConfig`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OfdmConfig {
    pub block_size: usize,
    pub cp_len: usize,
    pub rho_min: f64,
    pub rho_max: f64,
    pub pilot_step: usize,
    pub qam_order: usize,
    pub dco_k_clip: f64,
    pub cell_px: usize,
    pub anchor_px: usize,
    pub anchor_gap_px: usize,
    pub border_px: usize,
    pub margin_px: usize,
    pub adaptive_bit_loading: bool,
    pub rho_64qam: f64,
    pub rho_16qam: f64,
    pub rho_4qam: f64,
}

impl Default for OfdmConfig {
    fn default() -> Self {
        Self {
            block_size: 256,
            cp_len: 8,
            rho_min: 0.06,
            rho_max: 0.72,
            pilot_step: 4,
            qam_order: 16,
            dco_k_clip: 3.1,
            cell_px: 3,
            anchor_px: 48,
            anchor_gap_px: 8,
            border_px: 12,
            margin_px: 16,
            adaptive_bit_loading: true,
            rho_64qam: 0.38,
            rho_16qam: 0.65,
            rho_4qam: 0.82,
        }
    }
}

impl OfdmConfig {
    pub fn padded_size(&self) -> usize {
        self.block_size + 2 * self.cp_len
    }

    pub fn payload_px(&self) -> usize {
        self.padded_size() * self.cell_px
    }

    pub fn frame_size(&self) -> usize {
        2 * self.margin_px + 2 * self.anchor_px + 2 * self.anchor_gap_px + self.payload_px()
    }
}

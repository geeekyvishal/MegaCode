use megacode_core::config::OfdmConfig;
use megacode_core::static_code::{StaticConfig, StaticDecoder};
use megacode_core::stream::StreamDecoder;
use wasm_bindgen::prelude::*;

/// WebAssembly wrapper around `megacode_core::stream::StreamDecoder`.
#[wasm_bindgen]
pub struct MegaCodeWasmDecoder {
    inner: StreamDecoder,
    cfg: OfdmConfig,
}

#[wasm_bindgen]
impl MegaCodeWasmDecoder {
    /// Construct a new streaming MegaCode decoder from transfer parameters and JSON `OfdmConfig`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        transfer_length: usize,
        mtu: u16,
        compressed: bool,
        cfg_json: &str,
    ) -> Result<MegaCodeWasmDecoder, JsValue> {
        let cfg: OfdmConfig = if cfg_json.trim().is_empty() {
            OfdmConfig::default()
        } else {
            serde_json::from_str(cfg_json)
                .map_err(|e| JsValue::from_str(&format!("Invalid OfdmConfig JSON: {e}")))?
        };
        let inner = StreamDecoder::new(cfg.clone(), transfer_length, mtu as usize, compressed);
        Ok(Self { inner, cfg })
    }

    /// Push a captured RGBA frame `(width x height x 4)` into the decoder.
    ///
    /// Returns `Some(payload)` as soon as RaptorQ fountain recovery (and optional
    /// zstd decompression) completes, or `None` if more frames are needed.
    pub fn push_rgba_frame(&mut self, rgba: &[u8], width: usize, height: usize) -> Option<Vec<u8>> {
        self.inner.push_frame_rgba(rgba, width, height)
    }

    /// Return the canonical square frame dimension in pixels (`cfg.frame_size()`).
    pub fn frame_size(&self) -> usize {
        self.cfg.frame_size()
    }

    /// Return JSON-serialized decode diagnostics (`frames_total`, `frames_localized`, etc.).
    pub fn get_stats_json(&self) -> String {
        serde_json::to_string(&self.inner.stats).unwrap_or_else(|_| "{}".to_string())
    }
}

/// WebAssembly wrapper around `megacode_core::static_code::StaticDecoder`.
#[wasm_bindgen]
pub struct StaticWasmDecoder {
    inner: StaticDecoder,
    last_filename: String,
}

#[wasm_bindgen]
impl StaticWasmDecoder {
    /// Construct a new Static MegaCode decoder with the given `grid_size`, `cell_px`, `num_colors` (`4` or `8`), `alignment_step` (`0` to disable), and optional `ecc_rate` (`"high"`, `"balanced"`, `"rugged"`).
    #[wasm_bindgen(constructor)]
    pub fn new(
        grid_size: usize,
        cell_px: usize,
        num_colors: usize,
        alignment_step: usize,
        ecc_rate: Option<String>,
    ) -> StaticWasmDecoder {
        let mut cfg = StaticConfig::default();
        if grid_size > 0 {
            cfg.grid_size = grid_size;
        }
        if cell_px > 0 {
            cfg.cell_px = cell_px;
        }
        if num_colors == 4 || num_colors == 8 {
            cfg.num_colors = num_colors;
        }
        cfg.alignment_step = alignment_step;
        if let Some(rate) = ecc_rate {
            if matches!(rate.as_str(), "high" | "balanced" | "rugged") {
                cfg.ecc_rate = rate;
            }
        }
        Self {
            inner: StaticDecoder::new(cfg),
            last_filename: String::new(),
        }
    }

    /// Decode a single captured RGBA frame `(width x height x 4)`.
    ///
    /// Returns `Some(data)` on success and records `filename()`, or `None` if decoding failed.
    pub fn push_rgba(&mut self, rgba: &[u8], width: usize, height: usize) -> Option<Vec<u8>> {
        if let Some(res) = self.inner.decode_rgba(rgba, width, height) {
            self.last_filename = res.filename;
            Some(res.data)
        } else {
            None
        }
    }

    /// Return the filename from the most recently decoded static frame.
    pub fn filename(&self) -> String {
        self.last_filename.clone()
    }

    /// Return the canonical square frame dimension in pixels (`cfg.frame_size()`).
    pub fn frame_size(&self) -> usize {
        self.inner.cfg.frame_size()
    }

    /// Return JSON-serialized decode diagnostics (`frames_total`, `frames_localized`, `frames_decoded`, `crc_failures`).
    pub fn stats_json(&self) -> String {
        serde_json::to_string(&self.inner.stats).unwrap_or_else(|_| "{}".to_string())
    }
}

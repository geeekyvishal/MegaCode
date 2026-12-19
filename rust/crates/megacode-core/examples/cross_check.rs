use std::fs;
use megacode_core::config::OfdmConfig;
use megacode_core::stream::StreamDecoder;
fn main() {
    let rgba = fs::read("/tmp/debug_phone_frame.rgba").unwrap();
    let cfg = OfdmConfig { block_size: 128, cell_px: 4, qam_order: 4, adaptive_bit_loading: false, ..OfdmConfig::default() };
    let mut dec = StreamDecoder::new(cfg, 1393, 616, true);
    let out = dec.push_frame_rgba(&rgba, 960, 960);
    println!("rust stats: {:?}, decoded_some={}", dec.stats, out.is_some());
}

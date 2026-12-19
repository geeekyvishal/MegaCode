//! End-to-end MegaCode v2 stream decoder: framing + OFDM + LDPC + CRC32 + RaptorQ + zstd.

use std::io::Read;

use serde::Serialize;

use crate::config::OfdmConfig;
use crate::fec::{self, LdpcCodec};
use crate::{framing, ofdm};

#[derive(Debug, Default, Clone, Copy, Serialize)]
pub struct StreamStats {
    pub frames_total: usize,
    pub frames_localized: usize,
    pub frames_torn: usize,
    pub packets_crc_ok: usize,
    pub packets_crc_fail: usize,
}

/// Streaming receiver for MegaCode v2 RGBA frames.
pub struct StreamDecoder {
    cfg: OfdmConfig,
    decoder: raptorq::Decoder,
    ldpc: LdpcCodec,
    compressed: bool,
    coded_bits: usize,
    rq_pkt_len: usize,
    slot_bytes: usize,
    packets_per_frame: usize,
    pub stats: StreamStats,
}

impl StreamDecoder {
    /// Create a new `StreamDecoder` for a stream with the given `transfer_length`, `mtu`, and compression flag.
    pub fn new(
        cfg: OfdmConfig,
        transfer_length: usize,
        mtu: usize,
        compressed: bool,
    ) -> Self {
        let cap_bits = ofdm::data_capacity_bits(&cfg);
        let ldpc = LdpcCodec::default();
        let num_cw = cap_bits / ldpc.n;
        assert!(
            num_cw > 0,
            "OFDM capacity ({cap_bits} bits) is smaller than one LDPC codeword ({} bits).",
            ldpc.n
        );
        let coded_bits = num_cw * ldpc.n;
        let frame_payload_bytes = (num_cw * ldpc.k) / 8;

        let rq_pkt_len = raptorq_packet_len(mtu as u16);
        let slot_bytes = rq_pkt_len + 4;
        let packets_per_frame = frame_payload_bytes / slot_bytes;
        assert!(
            packets_per_frame > 0,
            "Packet slot ({slot_bytes} B) exceeds frame LDPC payload ({frame_payload_bytes} B)."
        );

        let oti = raptorq::ObjectTransmissionInformation::with_defaults(
            transfer_length as u64,
            mtu as u16,
        );
        let decoder = raptorq::Decoder::new(oti);

        Self {
            cfg,
            decoder,
            ldpc,
            compressed,
            coded_bits,
            rq_pkt_len,
            slot_bytes,
            packets_per_frame,
            stats: StreamStats::default(),
        }
    }

    /// Process a single captured RGBA frame.
    ///
    /// Returns `Some(payload)` as soon as RaptorQ has collected enough valid packets
    /// to reconstruct the full transfer (decompressed with zstd if `compressed` is true).
    pub fn push_frame_rgba(
        &mut self,
        rgba: &[u8],
        width: usize,
        height: usize,
    ) -> Option<Vec<u8>> {
        self.stats.frames_total += 1;
        let (block, _parity, is_torn) = framing::decode_frame(rgba, width, height, &self.cfg)?;
        self.stats.frames_localized += 1;
        if is_torn {
            self.stats.frames_torn += 1;
            return None;
        }

        let (_hard_bits, llrs) = ofdm::decode_block(&block, &self.cfg, 0.02);
        if llrs.len() < self.coded_bits {
            return None;
        }

        let rx_llrs = fec::deinterleave_bits(&llrs[..self.coded_bits]);
        let info_bits = self.ldpc.decode_llr(&rx_llrs, 20);
        let frame_bytes = pack_bits_msb(&info_bits);

        for p_idx in 0..self.packets_per_frame {
            let base = p_idx * self.slot_bytes;
            let pkt = &frame_bytes[base..base + self.rq_pkt_len];
            let expected_crc = u32::from_be_bytes([
                frame_bytes[base + self.rq_pkt_len],
                frame_bytes[base + self.rq_pkt_len + 1],
                frame_bytes[base + self.rq_pkt_len + 2],
                frame_bytes[base + self.rq_pkt_len + 3],
            ]);
            if crc32fast::hash(pkt) != expected_crc {
                self.stats.packets_crc_fail += 1;
                continue;
            }
            self.stats.packets_crc_ok += 1;

            let enc_pkt = raptorq::EncodingPacket::deserialize(pkt);
            if let Some(raw) = self.decoder.decode(enc_pkt) {
                if self.compressed {
                    let mut zstd = ruzstd::StreamingDecoder::new(raw.as_slice()).ok()?;
                    let mut out = Vec::new();
                    zstd.read_to_end(&mut out).ok()?;
                    return Some(out);
                }
                return Some(raw);
            }
        }

        None
    }
}

fn raptorq_packet_len(mtu: u16) -> usize {
    let enc = raptorq::Encoder::with_defaults(&[0u8; 16], mtu);
    let pkts = enc.get_encoded_packets(0);
    pkts[0].serialize().len()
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

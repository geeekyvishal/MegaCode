"""End-to-end MegaCode v2 stream pipeline: zstd + RaptorQ + LDPC + OFDM."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import struct
from typing import Iterable, Iterator
import zlib

import numpy as np
import raptorq
import zstandard

from megacode import fec, framing, ofdm
from megacode.config import OFDMConfig

_CRC_STRUCT = struct.Struct(">I")


@dataclass(frozen=True)
class StreamHeader:
    """Metadata required by the receiver to decode a MegaCode stream.

    Attributes:
        transfer_length: Byte length of the (possibly compressed) RaptorQ payload.
        mtu: RaptorQ maximum transmission unit in bytes.
        compressed: Whether the RaptorQ payload is zstd-compressed.
        raw_sha256: Hex SHA-256 digest of the original uncompressed input bytes.
        num_frames: Total number of frames yielded by :func:`encode_payload`.
        num_packets: Total number of RaptorQ packets (source + repair).
        packets_per_frame: Number of CRC-protected packet slots per frame.
    """

    transfer_length: int
    mtu: int
    compressed: bool
    raw_sha256: str
    num_frames: int
    num_packets: int
    packets_per_frame: int


def _frame_ldpc_geometry(cfg: OFDMConfig) -> tuple[int, int, int]:
    """Return ``(num_cw, coded_bits, frame_payload_bytes)`` for ``cfg``."""
    if getattr(cfg, "use_chroma", False) and hasattr(ofdm, "total_capacity_bits"):
        cap_bits = int(ofdm.total_capacity_bits(cfg))
    else:
        cap_bits = ofdm.data_capacity_bits(cfg)

    num_cw = cap_bits // fec.DEFAULT_LDPC_N
    if num_cw <= 0:
        raise ValueError(
            f"OFDM capacity ({cap_bits} bits) is smaller than one LDPC codeword ({fec.DEFAULT_LDPC_N} bits)."
        )
    coded_bits = num_cw * fec.DEFAULT_LDPC_N
    frame_payload_bytes = (num_cw * fec.DEFAULT_LDPC_K) // 8
    return num_cw, coded_bits, frame_payload_bytes


def _choose_mtu_and_packing(frame_payload_bytes: int) -> tuple[int, int, int]:
    """Pick ``(mtu, packets_per_frame, slot_bytes)`` fitting ``frame_payload_bytes``."""
    # Target ~300-624 bytes per packet slot, preferring exact 8-byte alignment
    # so RaptorQ's 4-byte Payload ID + 4-byte CRC32 fills the frame cleanly.
    min_pkts = max(1, frame_payload_bytes // 624)
    for n_pkts in range(min_pkts, frame_payload_bytes // 32 + 1):
        slot_bytes = frame_payload_bytes // n_pkts
        if slot_bytes >= 32 and slot_bytes % 8 == 0:
            mtu = slot_bytes - 8
            rq_len = _raptorq_packet_len(mtu)
            if rq_len + 4 <= slot_bytes:
                return mtu, n_pkts, rq_len + 4

    # Fallback for unusual frame_payload_bytes
    n_pkts = max(1, frame_payload_bytes // 512)
    slot_bytes = frame_payload_bytes // n_pkts
    mtu = max(16, ((slot_bytes - 8) // 8) * 8)
    rq_len = _raptorq_packet_len(mtu)
    return mtu, n_pkts, rq_len + 4


def _raptorq_packet_len(mtu: int) -> int:
    """Return the exact wire byte length of a RaptorQ packet for ``mtu``."""
    sample = raptorq.Encoder.with_defaults(b"\x00" * 16, mtu).get_encoded_packets(0)
    return len(sample[0])


def encode_payload(
    data: bytes,
    cfg: OFDMConfig,
    compress: bool = True,
    repair_ratio: float = 0.35,
) -> tuple[StreamHeader, Iterator[tuple[int, np.ndarray]]]:
    """Encode ``data`` into a stream of ``(frame_idx, frame_bgr)`` pairs.

    Pipeline: ``optional zstd -> RaptorQ fountain -> CRC32 -> LDPC -> 2D interleave -> OFDM -> BGR``.

    Args:
        data: Raw input payload bytes.
        cfg: OFDM and frame layout configuration.
        compress: Whether to compress ``data`` with zstd (skipped if not smaller).
        repair_ratio: Fraction of extra RaptorQ repair packets relative to source packets.

    Returns:
        Tuple ``(header, frames_iter)`` where ``header`` is a :class:`StreamHeader`
        and ``frames_iter`` lazily yields ``(frame_idx, frame_bgr)``.
    """
    if not data:
        raise ValueError("data must be non-empty.")

    raw_sha256 = hashlib.sha256(data).hexdigest()
    payload = data
    is_compressed = False
    if compress:
        comp = zstandard.ZstdCompressor(level=3).compress(data)
        if len(comp) < len(data):
            payload = comp
            is_compressed = True

    _, _, frame_payload_bytes = _frame_ldpc_geometry(cfg)
    mtu, packets_per_frame, _slot_bytes = _choose_mtu_and_packing(frame_payload_bytes)

    enc = raptorq.Encoder.with_defaults(payload, mtu)
    src_pkts = enc.get_encoded_packets(0)
    n_src = len(src_pkts)
    if repair_ratio > 0.0:
        n_blocks = max(1, len(enc.get_encoded_packets(1)) - n_src)
        rep_per_block = max(1, int(math.ceil(repair_ratio * n_src / n_blocks)))
        packets = enc.get_encoded_packets(rep_per_block)
    else:
        packets = src_pkts

    num_packets = len(packets)
    num_frames = math.ceil(num_packets / packets_per_frame)
    header = StreamHeader(
        transfer_length=len(payload),
        mtu=mtu,
        compressed=is_compressed,
        raw_sha256=raw_sha256,
        num_frames=num_frames,
        num_packets=num_packets,
        packets_per_frame=packets_per_frame,
    )

    use_chroma = getattr(cfg, "use_chroma", False) and hasattr(
        ofdm, "encode_frame_blocks"
    )

    def _generate_frames() -> Iterator[tuple[int, np.ndarray]]:
        for frame_idx in range(num_frames):
            start = frame_idx * packets_per_frame
            chunk = packets[start : start + packets_per_frame]

            buf = bytearray(frame_payload_bytes)
            offset = 0
            for pkt in chunk:
                crc = zlib.crc32(pkt) & 0xFFFFFFFF
                end = offset + len(pkt)
                buf[offset:end] = pkt
                _CRC_STRUCT.pack_into(buf, end, crc)
                offset = end + 4

            info_bits = np.unpackbits(np.frombuffer(buf, dtype=np.uint8))
            coded_bits = fec.ldpc_encode(info_bits)
            tx_bits = fec.interleave_bits(coded_bits)

            if use_chroma:
                block = ofdm.encode_frame_blocks(tx_bits, cfg)
            else:
                block = ofdm.encode_block(tx_bits, cfg)

            frame_bgr = framing.render_frame(block, frame_idx, cfg)
            yield frame_idx, frame_bgr

    return header, _generate_frames()


def decode_stream(
    frames_bgr: Iterable[np.ndarray],
    cfg: OFDMConfig,
    transfer_length: int,
    mtu: int,
    compressed: bool = True,
) -> bytes | None:
    """Decode a sequence of captured BGR frames back into the original payload.

    Skips unlocalizable or torn frames, runs soft-decision OFDM demapping,
    deinterleaving, Normalized Min-Sum LDPC decoding, per-packet CRC-32
    verification, and RaptorQ fountain recovery.

    Returns:
        Recovered payload bytes as soon as RaptorQ completes, or ``None`` if the
        stream ends before enough valid packets are collected.
    """
    _, coded_bits, frame_payload_bytes = _frame_ldpc_geometry(cfg)
    rq_pkt_len = _raptorq_packet_len(mtu)
    slot_bytes = rq_pkt_len + 4
    packets_per_frame = frame_payload_bytes // slot_bytes
    if packets_per_frame <= 0:
        raise ValueError(
            f"Packet slot ({slot_bytes} B) exceeds frame LDPC payload ({frame_payload_bytes} B)."
        )

    decoder = raptorq.Decoder.with_defaults(transfer_length, mtu)
    use_chroma = getattr(cfg, "use_chroma", False) and hasattr(
        ofdm, "decode_frame_blocks"
    )

    for img in frames_bgr:
        rx_block, _parity, is_torn = framing.decode_frame(img, cfg)
        if rx_block is None or is_torn:
            continue

        if use_chroma:
            _, llrs = ofdm.decode_frame_blocks(rx_block, cfg)
        else:
            _, llrs = ofdm.decode_block(rx_block, cfg)

        rx_llrs = fec.deinterleave_bits(llrs[:coded_bits])
        info_bits = fec.ldpc_decode_llr(rx_llrs)
        frame_bytes = np.packbits(info_bits).tobytes()

        for p_idx in range(packets_per_frame):
            base = p_idx * slot_bytes
            pkt = frame_bytes[base : base + rq_pkt_len]
            expected_crc = _CRC_STRUCT.unpack_from(frame_bytes, base + rq_pkt_len)[0]
            if (zlib.crc32(pkt) & 0xFFFFFFFF) != expected_crc:
                continue

            recovered = decoder.decode(pkt)
            if recovered is not None:
                if compressed:
                    return zstandard.ZstdDecompressor().decompress(recovered)
                return recovered

    return None

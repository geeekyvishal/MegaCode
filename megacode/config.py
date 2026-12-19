"""Configuration dataclasses for MegaCode v2."""

from dataclasses import dataclass


@dataclass(frozen=True)
class OFDMConfig:
    """Configuration for 2D Spatial OFDM block and frame layout.

    Attributes:
        block_size: Square 2D-IFFT size N (e.g., 128 or 256). Must be even.
        cp_len: 2D cyclic prefix padding on each side (total block = N + 2*cp_len).
        rho_min: Normalized radial frequency floor (DC/low-freq nulling).
        rho_max: Normalized radial frequency ceiling (MTF/anti-aliasing guard).
        pilot_step: Grid spacing for scattered pilot subcarriers.
        qam_order: QAM constellation size (4 for QPSK, 16 for 16-QAM).
        dco_k_clip: Clipping factor in standard deviations for DCO-OFDM.
        cell_px: Display pixels per OFDM cell when rendering to screen.
        anchor_px: Width/height of each corner finder square in display pixels.
        border_px: Thickness of the top/bottom F_n mod 3 parity bars in pixels.
        margin_px: Quiet zone margin around the frame in pixels.
        use_chroma: Whether to encode additional data on Cb/Cr chroma channels.
        chroma_rho_max: Normalized radial frequency ceiling for chroma subcarriers.
        chroma_qam_order: QAM constellation size for chroma subcarriers (4 or 16).
    """

    block_size: int = 128
    cp_len: int = 8
    rho_min: float = 0.06
    rho_max: float = 0.72
    pilot_step: int = 4
    qam_order: int = 4
    dco_k_clip: float = 3.1
    cell_px: int = 4
    anchor_px: int = 48
    anchor_gap_px: int = 8
    border_px: int = 12
    margin_px: int = 16
    use_chroma: bool = False
    chroma_rho_max: float = 0.38
    chroma_qam_order: int = 4
    adaptive_bit_loading: bool = False
    rho_64qam: float = 0.38
    rho_16qam: float = 0.65
    rho_4qam: float = 0.82

    @property
    def padded_size(self) -> int:
        """Side length of the 2D-OFDM block including cyclic prefix."""
        return self.block_size + 2 * self.cp_len

    @property
    def bits_per_symbol(self) -> int:
        """Bits carried per QAM subcarrier."""
        if self.qam_order == 4:
            return 2
        if self.qam_order == 16:
            return 4
        raise ValueError(f"Unsupported qam_order={self.qam_order}; expected 4 or 16.")

    @property
    def payload_px(self) -> int:
        """Side length of the rendered OFDM payload region in display pixels."""
        return self.padded_size * self.cell_px

    @property
    def frame_size(self) -> int:
        """Total square display frame width/height in pixels."""
        return (
            2 * self.margin_px
            + 2 * self.anchor_px
            + 2 * self.anchor_gap_px
            + self.payload_px
        )

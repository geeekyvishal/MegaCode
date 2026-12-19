"""End-to-end CLI tests for MegaCode encode (HTML5/MP4) and video decode."""

from pathlib import Path

import numpy as np

from megacode.cli import main as cli_main


def test_cli_encode_and_decode_mp4_and_html(tmp_path: Path) -> None:
    rng = np.random.default_rng(123)
    raw = rng.integers(0, 256, size=12_000, dtype=np.uint8).tobytes()
    in_file = tmp_path / "payload.bin"
    in_file.write_bytes(raw)

    out_dir = tmp_path / "tx_out"
    rc = cli_main(
        [
            "encode",
            str(in_file),
            "--out",
            str(out_dir),
            "--block-size",
            "128",
            "--qam-order",
            "4",
            "--mp4",
            "--no-compress",
        ]
    )
    assert rc == 0
    assert (out_dir / "player.html").exists()
    assert (out_dir / "meta.json").exists()
    assert (out_dir / "megacode.mp4").exists()

    recovered = tmp_path / "recovered.bin"
    rc_dec = cli_main(
        [
            "decode",
            str(out_dir / "megacode.mp4"),
            "--meta",
            str(out_dir / "meta.json"),
            "--out",
            str(recovered),
        ]
    )
    assert rc_dec == 0
    assert recovered.read_bytes() == raw

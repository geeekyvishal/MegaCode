"""Local HTTP server for MegaCode web/ with POST /api/encode for live file uploads."""

from __future__ import annotations

import base64
from dataclasses import asdict
import http.server
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cv2

from megacode.config import OFDMConfig
from megacode.static_code import StaticConfig, encode_static
from megacode.stream import encode_payload

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class MegaCodeHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        super().end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if urlparse(self.path).path == "/":
            self.send_response(302)
            self.send_header("Location", "/player.html")
            self.end_headers()
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/debug_frame":
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                Path("/tmp/debug_phone_frame.png").write_bytes(self.rfile.read(length))
                print("Saved /tmp/debug_phone_frame.png", flush=True)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            return
        if parsed.path == "/api/encode_static":
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                self.send_error(400, "Empty request body")
                return
            raw_bytes = self.rfile.read(length)
            qs = parse_qs(parsed.query)
            grid_size = int(qs.get("grid_size", ["128"])[0])
            cell_px = int(qs.get("cell_px", ["4"])[0])
            num_colors = int(qs.get("num_colors", ["4"])[0])
            alignment_step = int(qs.get("alignment_step", ["0"])[0])
            ecc_rate = qs.get("ecc_rate", ["high"])[0]
            filename = Path(qs.get("filename", ["payload.bin"])[0]).name or "payload.bin"
            try:
                cfg = StaticConfig(
                    grid_size=grid_size,
                    cell_px=cell_px,
                    num_colors=num_colors,
                    alignment_step=alignment_step,
                    ecc_rate=ecc_rate,
                )
                bgr = encode_static(raw_bytes, filename=filename, cfg=cfg)
            except ValueError as exc:
                err = str(exc).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
                return
            ok, png_buf = cv2.imencode(".png", bgr)
            if not ok:
                self.send_error(500, "PNG encode failed")
                return
            png_bytes = png_buf.tobytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png_bytes)))
            self.end_headers()
            self.wfile.write(png_bytes)
            return
        if parsed.path != "/api/encode":
            self.send_error(404, "Not Found")
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            self.send_error(400, "Empty request body")
            return

        raw_bytes = self.rfile.read(length)
        qs = parse_qs(parsed.query)
        fps = int(qs.get("fps", ["25"])[0])
        block_size = int(qs.get("block_size", ["128"])[0])
        cell_px = int(qs.get("cell_px", ["4"])[0])
        qam_order = int(qs.get("qam_order", ["4"])[0])
        adaptive = qs.get("adaptive", ["0"])[0] == "1"
        repair_ratio = float(qs.get("repair_ratio", ["0.35"])[0])
        filename = Path(qs.get("filename", ["recovered.bin"])[0]).name or "recovered.bin"

        cfg = OFDMConfig(
            block_size=block_size,
            qam_order=qam_order,
            cell_px=cell_px,
            adaptive_bit_loading=adaptive,
        )
        hdr, frames_iter = encode_payload(raw_bytes, cfg, compress=True, repair_ratio=repair_ratio)

        frames_b64: list[str] = []
        for _, frame_bgr in frames_iter:
            ok, png_buf = cv2.imencode(".png", frame_bgr)
            if not ok:
                self.send_error(500, "PNG encode failed")
                return
            frames_b64.append(base64.b64encode(png_buf.tobytes()).decode("ascii"))

        meta = {
            "filename": filename,
            "config": asdict(cfg),
            "header": asdict(hdr),
            "fps": fps,
        }
        (WEB_DIR / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        resp = json.dumps({"meta": meta, "frames": frames_b64}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)


def main() -> None:
    import ssl
    import sys

    if "--https" in sys.argv:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", 8443), MegaCodeHandler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain("/tmp/megacode_cert.pem", "/tmp/megacode_key.pem")
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        print("MegaCode HTTPS Server listening on https://192.168.29.223:8443", flush=True)
        server.serve_forever()
    else:
        port = int(os.environ.get("PORT", "8080"))
        server = http.server.ThreadingHTTPServer(("0.0.0.0", port), MegaCodeHandler)
        print(f"MegaCode Web Server listening on http://0.0.0.0:{port} (serving {WEB_DIR})", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()

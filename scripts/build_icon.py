"""使用纯标准库生成多尺寸高清 Windows 应用图标 assets/app.ico（蓝底圆角卡片 + 白色闪电折线标志）。"""
import math
import struct
import zlib
from pathlib import Path


def _make_png(size):
    rows = []
    cx = cy = (size - 1) / 2.0
    r_card = size * 0.44
    corner = size * 0.22

    # 白色闪电几何点（归一化到 0..1）
    bolt_poly = [
        (0.56, 0.16),
        (0.27, 0.54),
        (0.47, 0.54),
        (0.41, 0.84),
        (0.73, 0.45),
        (0.53, 0.45),
    ]

    def in_poly(nx, ny, poly):
        inside = False
        j = len(poly) - 1
        for i in range(len(poly)):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > ny) != (yj > ny)) and (nx < (xj - xi) * (ny - yi) / (yj - yi + 1e-9) + xi):
                inside = not inside
            j = i
        return inside

    def rounded_sdf(x, y):
        dx = max(abs(x - cx) - (r_card - corner), 0.0)
        dy = max(abs(y - cy) - (r_card - corner), 0.0)
        return math.hypot(dx, dy) - corner

    for y in range(size):
        row = bytearray([0])  # filter type 0
        ny = y / max(size - 1, 1)
        for x in range(size):
            nx = x / max(size - 1, 1)
            dist = rounded_sdf(x, y)
            if dist > 0.8:
                row.extend((0, 0, 0, 0))
                continue
            alpha = 1.0 if dist < -0.5 else max(0.0, min(1.0, 0.5 - dist / 1.3))
            # 蓝色对角渐变 (#2563eb -> #1e40af)
            t = (nx * 0.55 + ny * 0.45)
            br = int(48 * (1 - t) + 26 * t)
            bg = int(112 * (1 - t) + 64 * t)
            bb = int(245 * (1 - t) + 195 * t)

            # 顶部微高光
            if ny < 0.35:
                glow = (0.35 - ny) * 0.22
                br = min(255, int(br + 255 * glow))
                bg = min(255, int(bg + 255 * glow))
                bb = min(255, int(bb + 255 * glow))

            if in_poly(nx, ny, bolt_poly):
                r, g, b = 255, 255, 255
            else:
                r, g, b = br, bg, bb
            row.extend((r, g, b, int(alpha * 255)))
        rows.append(bytes(row))

    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def build_ico(out_path):
    sizes = [16, 32, 48, 64, 128, 256]
    pngs = [_make_png(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = []
    for s, data in zip(sizes, pngs):
        w = 0 if s == 256 else s
        entries.append(struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(header + b"".join(entries) + b"".join(pngs))
    return out


if __name__ == "__main__":
    p = build_ico(Path(__file__).resolve().parent.parent / "assets" / "app.ico")
    print(f"Generated icon: {p} ({p.stat().st_size} bytes)")

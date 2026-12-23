"""Zero-dependency pure-Python PNG renderer for annotated Stage 2 setup charts."""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from collections.abc import Sequence

from backend.core.schemas import (
    FuturesRootSymbol,
    MultiTimeframeContext,
    OHLCVBar,
    TradeDirection,
)

# Minimal 5x7 uppercase bitmap font covering digits, uppercase ASCII, and punctuation.
_FONT_5X7: dict[str, tuple[str, ...]] = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}

RGB = tuple[int, int, int]


class _PixelCanvas:
    """Minimal flat RGB canvas supporting rectangles, alpha blends, lines, and bitmap text."""

    def __init__(self, width: int, height: int, bg: RGB = (12, 18, 30)) -> None:
        self.width = width
        self.height = height
        self.rgb = bytearray(bg) * (width * height)

    def set_pixel(self, x: int, y: int, color: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            offset = (y * self.width + x) * 3
            self.rgb[offset] = color[0]
            self.rgb[offset + 1] = color[1]
            self.rgb[offset + 2] = color[2]

    def blend_pixel(self, x: int, y: int, color: RGB, alpha: float) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            inv = 1.0 - alpha
            offset = (y * self.width + x) * 3
            self.rgb[offset] = int(self.rgb[offset] * inv + color[0] * alpha)
            self.rgb[offset + 1] = int(self.rgb[offset + 1] * inv + color[1] * alpha)
            self.rgb[offset + 2] = int(self.rgb[offset + 2] * inv + color[2] * alpha)

    def fill_rect(self, x0: int, y0: int, x1: int, y1: int, color: RGB) -> None:
        cx0 = max(0, min(x0, x1))
        cx1 = min(self.width - 1, max(x0, x1))
        cy0 = max(0, min(y0, y1))
        cy1 = min(self.height - 1, max(y0, y1))
        for y in range(cy0, cy1 + 1):
            row_start = (y * self.width + cx0) * 3
            for x in range(cx0, cx1 + 1):
                offset = row_start + (x - cx0) * 3
                self.rgb[offset] = color[0]
                self.rgb[offset + 1] = color[1]
                self.rgb[offset + 2] = color[2]

    def blend_rect(self, x0: int, y0: int, x1: int, y1: int, color: RGB, alpha: float) -> None:
        cx0 = max(0, min(x0, x1))
        cx1 = min(self.width - 1, max(x0, x1))
        cy0 = max(0, min(y0, y1))
        cy1 = min(self.height - 1, max(y0, y1))
        for y in range(cy0, cy1 + 1):
            for x in range(cx0, cx1 + 1):
                self.blend_pixel(x, y, color, alpha)

    def draw_line(self, x0: int, y0: int, x1: int, y1: int, color: RGB) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        cx, cy = x0, y0
        while True:
            self.set_pixel(cx, cy, color)
            if cx == x1 and cy == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                cx += sx
            if e2 <= dx:
                err += dx
                cy += sy

    def draw_dashed_hline(
        self,
        x0: int,
        x1: int,
        y: int,
        color: RGB,
        *,
        dash: int = 5,
        gap: int = 4,
    ) -> None:
        period = max(1, dash + gap)
        for x in range(max(0, x0), min(self.width, x1 + 1)):
            if (x - x0) % period < dash:
                self.set_pixel(x, y, color)

    def draw_text(self, x: int, y: int, text: str, color: RGB) -> None:
        cursor_x = x
        for raw_ch in text.upper():
            glyph = _FONT_5X7.get(raw_ch, _FONT_5X7[" "])
            for row_idx, row_bits in enumerate(glyph):
                for col_idx, bit in enumerate(row_bits):
                    if bit == "1":
                        self.set_pixel(cursor_x + col_idx, y + row_idx, color)
            cursor_x += 6


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _encode_png(width: int, height: int, rgb: bytearray) -> bytes:
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # Filter type 0 (None)
        start = y * stride
        raw.extend(rgb[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    compressed = zlib.compress(bytes(raw), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def png_bytes_to_data_url(png_bytes: bytes) -> str:
    """Encode raw PNG bytes into a base64 data URL safe for multimodal image_url payloads."""
    encoded = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def render_annotated_setup_png(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: str,
    pattern_id: str,
    direction: TradeDirection,
    entry_price: float,
    stop_loss_price: float,
    take_profit_price: float,
    htf_context: MultiTimeframeContext | None = None,
    width: int = 640,
    height: int = 320,
) -> tuple[bytes, str]:
    """Render an annotated candlestick PNG and return (png_bytes, sha256_hex)."""
    canvas = _PixelCanvas(width=width, height=height, bg=(10, 15, 26))

    pad_left = 18
    pad_right = 156
    pad_top = 34
    pad_bottom = 24
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    # Header bar
    header_bg: RGB = (16, 24, 40)
    canvas.fill_rect(0, 0, width - 1, 24, header_bg)
    canvas.draw_text(
        14,
        9,
        f"{symbol} {timeframe} {pattern_id} {direction}",
        (226, 232, 240),
    )

    prices: list[float] = [entry_price, stop_loss_price, take_profit_price]
    for bar in bars:
        prices.extend([bar.high, bar.low])
    if htf_context is not None:
        for opt in (
            htf_context.orb_15m_high,
            htf_context.orb_15m_low,
            htf_context.fair_price_anchor,
            htf_context.consolidation_box_high,
            htf_context.consolidation_box_low,
            htf_context.bos_pivot_price,
        ):
            if opt is not None:
                prices.append(opt)

    min_p = min(prices)
    max_p = max(prices)
    pad_p = max((max_p - min_p) * 0.08, 1.0)
    min_p -= pad_p
    max_p += pad_p
    span_p = max(max_p - min_p, 1.0)

    def y_of(price: float) -> int:
        ratio = (max_p - price) / span_p
        return int(pad_top + ratio * plot_h)

    # Subtle horizontal grid lines
    grid_color: RGB = (24, 34, 52)
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gy = int(pad_top + frac * plot_h)
        canvas.draw_line(pad_left, gy, width - pad_right, gy, grid_color)

    n_bars = max(1, len(bars))
    step = plot_w / n_bars

    # ORB box overlay
    if (
        htf_context is not None
        and htf_context.orb_15m_high is not None
        and htf_context.orb_15m_low is not None
    ):
        orb_x1 = pad_left + int(step * min(3, n_bars)) - 2
        canvas.blend_rect(
            pad_left,
            y_of(htf_context.orb_15m_high),
            orb_x1,
            y_of(htf_context.orb_15m_low),
            (59, 130, 246),
            0.14,
        )

    # Consolidation-box relocated Fair Price overlay
    if (
        htf_context is not None
        and htf_context.fair_price_relocated
        and htf_context.consolidation_box_high is not None
        and htf_context.consolidation_box_low is not None
    ):
        canvas.blend_rect(
            pad_left,
            y_of(htf_context.consolidation_box_high),
            width - pad_right,
            y_of(htf_context.consolidation_box_low),
            (245, 158, 11),
            0.18,
        )

    # VWAP polyline
    if bars:
        vwap_num = 0.0
        vwap_den = 0.0
        prev_pt: tuple[int, int] | None = None
        for idx, bar in enumerate(bars):
            vwap_num += ((bar.high + bar.low + bar.close) / 3.0) * bar.volume
            vwap_den += bar.volume
            vwap_val = vwap_num / vwap_den if vwap_den > 0.0 else bar.close
            cx = int(pad_left + idx * step + step * 0.5)
            cy = y_of(vwap_val)
            if prev_pt is not None:
                canvas.draw_line(prev_pt[0], prev_pt[1], cx, cy, (56, 189, 248))
            prev_pt = (cx, cy)

    # Candlesticks
    bar_w = max(4, min(22, int(step * 0.55)))
    for idx, bar in enumerate(bars):
        cx = int(pad_left + idx * step + step * 0.5)
        is_bull = bar.close >= bar.open
        color: RGB = (16, 185, 129) if is_bull else (244, 63, 94)
        if idx == len(bars) - 1:
            color = (52, 211, 153) if is_bull else (251, 113, 133)
        y_hi = y_of(bar.high)
        y_lo = y_of(bar.low)
        y_op = y_of(bar.open)
        y_cl = y_of(bar.close)
        canvas.draw_line(cx, y_hi, cx, y_lo, color)
        top = min(y_op, y_cl)
        bot = max(y_op, y_cl)
        if bot - top < 2:
            bot = top + 2
        canvas.fill_rect(cx - bar_w // 2, top, cx + bar_w // 2, bot, color)

    # Annotated structural & bracket lines with right-margin labels
    right_x = width - pad_right
    annotations: list[tuple[float, str, RGB]] = [
        (take_profit_price, f"TP {take_profit_price:.2f}", (16, 185, 129)),
        (entry_price, f"EN {entry_price:.2f}", (96, 165, 250)),
        (stop_loss_price, f"SL {stop_loss_price:.2f}", (244, 63, 94)),
    ]
    if htf_context is not None and htf_context.fair_price_anchor is not None:
        annotations.append(
            (
                htf_context.fair_price_anchor,
                f"FP {htf_context.fair_price_anchor:.2f}",
                (245, 158, 11),
            )
        )
    if htf_context is not None and htf_context.bos_pivot_price is not None:
        annotations.append(
            (htf_context.bos_pivot_price, f"BOS {htf_context.bos_pivot_price:.2f}", (192, 132, 252))
        )

    for price, label, color in annotations:
        ly = max(pad_top, min(height - pad_bottom - 4, y_of(price)))
        canvas.draw_dashed_hline(pad_left, right_x, ly, color)
        canvas.draw_text(right_x + 6, max(28, ly - 3), label, color)

    # Footer caption
    footer_label = f"BARS:{len(bars)}"
    if htf_context is not None and htf_context.fair_price_relocated:
        footer_label += " FP:RELOCATED"
    if htf_context is not None and htf_context.volatility_bracket_tier is not None:
        footer_label += f" {htf_context.volatility_bracket_tier}"
    canvas.draw_text(14, height - 14, footer_label, (148, 163, 184))

    png_bytes = _encode_png(width, height, canvas.rgb)
    return png_bytes, hashlib.sha256(png_bytes).hexdigest()


def fallback_chart_bytes(
    *,
    symbol: FuturesRootSymbol,
    timeframe: str,
    pattern_id: str,
    direction: TradeDirection,
    entry_price: float,
    stop_loss_price: float,
    take_profit_price: float,
) -> tuple[bytes, str]:
    """Render a minimal deterministic PNG when no OHLCV bar sequence is provided."""
    canvas = _PixelCanvas(width=640, height=320, bg=(10, 15, 26))
    canvas.draw_text(
        14,
        14,
        f"{symbol} {timeframe} {pattern_id} {direction}",
        (226, 232, 240),
    )
    canvas.draw_text(14, 34, f"EN {entry_price:.2f} SL {stop_loss_price:.2f}", (148, 163, 184))
    canvas.draw_text(14, 52, f"TP {take_profit_price:.2f}", (16, 185, 129))
    png_bytes = _encode_png(640, 320, canvas.rgb)
    return png_bytes, hashlib.sha256(png_bytes).hexdigest()

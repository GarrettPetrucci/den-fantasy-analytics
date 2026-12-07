"""Safe-area text and panel layout used by the AFC West renderer."""
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
ROOT = Path(__file__).resolve().parent.parent
WIDTH, HEIGHT = 1920, 1080
BG, PANEL, WHITE, MUTED = "#111318", "#1D2027", "#FFFFFF", "#BCC2CD"
RED, RED_LIGHT, LINE = "#E31837", "#FF768B", "#373C47"

def presentation_text(value):
    return str(value)

def font(size, bold=False):
    return _system_font(size, bold)

@lru_cache(maxsize=100)
def _system_font(size, bold=False):
    candidates = (["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
                  if bold else ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"])
    for name in candidates:
        if Path(name).exists():
            return ImageFont.truetype(name, size)
    raise RuntimeError("Install Arial or DejaVu Sans to render readable slides.")


def wrap(draw, value, face, width, *, break_words=False):
    """Wrap at words while preserving intentional paragraph breaks."""
    def measured_width(text):
        bounds = draw.textbbox((0, 0), text, font=face, anchor='la')
        # Advance width can be smaller than visible ink (e.g. Arial's final f).
        return max(draw.textlength(text, font=face), bounds[2] - bounds[0])
    lines = []
    for paragraph in str(value).split("\n"):
        line = ""
        words = []
        for word in paragraph.split():
            if break_words:
                part = ""
                for char in word:
                    if part and measured_width(part + char) > width:
                        words.append(part)
                        part = ""
                    part += char
                words.append(part)
            else:
                words.append(word)
        for word in words:
            if measured_width(word) > width:
                raise ValueError(f"Word cannot fit: {word!r}")
            candidate = f"{line} {word}".strip()
            if line and measured_width(candidate) > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    return "\n".join(lines)


class Slide:
    def __init__(self, name, project=ROOT, *, continuation=False):
        self.project = Path(project)
        self.name = name
        self.image = Image.new("RGBA", (WIDTH, HEIGHT), BG)
        self.draw = ImageDraw.Draw(self.image)
        self.text_checks = []
        self.missing_assets = []
        self.continuation = continuation
        self.overflow = []
        self.text_context = name
        self.photo_overrides = []
        self.image_checks = []

    def panel(self, box, fill=PANEL, border=None, radius=16):
        self.draw.rounded_rectangle(box, radius=radius, fill=fill, outline=border, width=2)

    def text(self, key, value, box, size=32, minimum=None, bold=False, color=WHITE, center=False):
        """Fit within a reserved box; fail loudly instead of silently clipping."""
        if value is None or value == "":
            return
        value = presentation_text(value)
        if value == 'POSSIBLE OPPORTUNITY / ANALYSIS':
            color = WHITE
        left, top, right, bottom = box
        minimum = size if minimum is None else minimum
        for candidate in range(size, minimum - 1, -1):
            face = font(candidate, bold)
            spacing = max(5, round(candidate * 0.23))
            try:
                content = wrap(self.draw, value, face, right - left)
            except ValueError:
                continue
            bounds = self.draw.multiline_textbbox((0, 0), content, font=face, spacing=spacing, anchor="la")
            w, h = bounds[2] - bounds[0], bounds[3] - bounds[1]
            if w <= right - left and h <= bottom - top:
                x = (left + (right - left - w) // 2 if center else left) - bounds[0]
                y = (top + (bottom - top - h) // 2 if center else top) - bounds[1]
                actual = self.draw.multiline_textbbox((x, y), content, font=face, spacing=spacing, anchor="la")
                if not (left <= actual[0] <= actual[2] <= right and top <= actual[1] <= actual[3] <= bottom):
                    raise ValueError(f"Text escaped its box: {key}")
                if not (48 <= actual[0] and actual[2] <= WIDTH - 48 and 24 <= actual[1] and actual[3] <= HEIGHT - 24):
                    raise ValueError(f"Text outside video safe area: {key}")
                self.draw.multiline_text((x, y), content, font=face, fill=color, spacing=spacing, anchor="la")
                self.text_checks.append({"key": key, "size": candidate, "bounds": list(actual),
                                         "reserved_box": list(box), "text": value, "color": color})
                return
        if self.continuation:
            marker = f"[{len(self.overflow) + 1}]"
            self.overflow.append({"key": key, "text": value, "minimum": minimum,
                                  "bold": bold, "color": color})
            # The visible marker leads to full text on an adjacent detail slide.
            # Keep the strict bounds checks for the marker and the detail text.
            self.continuation = False
            try:
                self.text(key, marker, box, size, minimum, bold, color, center)
            finally:
                self.continuation = True
            return
        raise ValueError(f"{self.text_context} / {key} does not fit at readable size {minimum} "
                         f"in {right-left}x{bottom-top}px ({len(value)} characters); "
                         "adjust presentation wording or continuation pagination.")

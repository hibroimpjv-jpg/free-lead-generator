"""Generate the LeadForge app icon (dark tile + orange map pin)."""

from PIL import Image, ImageDraw

S = 1024          # draw big, downsample for smooth edges
BG = (23, 26, 33, 255)
ACCENT = (242, 153, 74, 255)
DARK = (15, 17, 21, 255)


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

rounded(d, (0, 0, S, S), S // 5, BG)

# map pin: circle head + tapering tail
cx, cy, r = S // 2, int(S * 0.38), int(S * 0.20)
d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ACCENT)
d.polygon(
    [(cx - int(r * 0.78), cy + int(r * 0.62)),
     (cx + int(r * 0.78), cy + int(r * 0.62)),
     (cx, int(S * 0.71))],
    fill=ACCENT,
)

# hollow centre so it reads as a pin, not a blob
hr = int(r * 0.42)
d.ellipse((cx - hr, cy - hr, cx + hr, cy + hr), fill=DARK)

# three "signal" bars = the leads coming out of it
bar_w, gap = int(S * 0.062), int(S * 0.042)
base_y = int(S * 0.885)
x = cx - (bar_w * 3 + gap * 2) // 2
for i, h in enumerate((int(S * 0.07), int(S * 0.12), int(S * 0.095))):
    d.rounded_rectangle((x, base_y - h, x + bar_w, base_y), radius=bar_w // 3, fill=ACCENT)
    x += bar_w + gap

sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
img.resize((256, 256), Image.LANCZOS).save("leadforge.ico", format="ICO", sizes=sizes)
img.resize((256, 256), Image.LANCZOS).save("leadforge.png")
print("wrote leadforge.ico + leadforge.png")

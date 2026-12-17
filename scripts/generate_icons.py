#!/usr/bin/env python3
"""Gera o conjunto de ícones SVG da workbench Fcam.

Estilo próprio inspirado nos ícones da faixa do Fusion: fundo transparente,
peças em perspectiva isométrica cinza-azulada, trajetória em azul, ferramenta
em laranja e cores por família. O ícone da workbench mantém um quadro escuro
arredondado, como ícone de aplicativo. Nenhum arquivo de terceiros é usado.

    python3 scripts/generate_icons.py
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "resources" / "icons"

OUTLINE = "#22374F"
PART_TOP = "#7093BA"
PART_TOP_LIGHT = "#8FB2D6"
PART_LEFT = "#42648B"
PART_RIGHT = "#2E4A6B"
PART_DARK = "#1D334C"
PATH = "#1E8FFF"
CYAN = "#22B8F0"
TOOL = "#FF8A1F"
TOOL_LIGHT = "#FFB45E"
STEEL = "#DCE7F3"
GREEN = "#2BB673"
TEAL = "#18A999"
RED = "#E5484D"
AMBER = "#F2A900"
PURPLE = "#8B6FE8"
WHITE = "#FFFFFF"

GLYPHS: dict[str, str] = {}


def add(name: str, glyph: str) -> None:
    GLYPHS[name] = glyph


def doc(glyph: str, tile: bool = False) -> str:
    if tile:
        return f'''<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#3B5678"/>
      <stop offset="0.55" stop-color="#21344C"/>
      <stop offset="1" stop-color="#111C2B"/>
    </linearGradient>
    <linearGradient id="acc" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#8FE0FF"/>
      <stop offset="1" stop-color="{PATH}"/>
    </linearGradient>
    <linearGradient id="org" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{TOOL_LIGHT}"/>
      <stop offset="1" stop-color="{TOOL}"/>
    </linearGradient>
  </defs>
  <rect x="2.5" y="2.5" width="59" height="59" rx="13" fill="url(#bg)" stroke="#6B8DB5" stroke-width="1.5"/>
  <rect x="5" y="5" width="54" height="24" rx="10" fill="#FFFFFF" opacity="0.08"/>
  <g fill="none" stroke-linecap="round" stroke-linejoin="round">
{glyph}
  </g>
</svg>
'''
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="pt" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{PART_TOP_LIGHT}"/>
      <stop offset="1" stop-color="{PART_TOP}"/>
    </linearGradient>
    <linearGradient id="pl" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#547AA3"/>
      <stop offset="1" stop-color="{PART_LEFT}"/>
    </linearGradient>
    <linearGradient id="pr" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{PART_RIGHT}"/>
      <stop offset="1" stop-color="{PART_DARK}"/>
    </linearGradient>
    <linearGradient id="org" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{TOOL_LIGHT}"/>
      <stop offset="1" stop-color="{TOOL}"/>
    </linearGradient>
    <linearGradient id="stl" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#B9CBE0"/>
      <stop offset="0.5" stop-color="#F0F6FC"/>
      <stop offset="1" stop-color="#9BB2CB"/>
    </linearGradient>
    <linearGradient id="blu" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#63B8FF"/>
      <stop offset="1" stop-color="#1677E8"/>
    </linearGradient>
  </defs>
  <g fill="none" stroke-linecap="round" stroke-linejoin="round">
{glyph}
  </g>
</svg>
'''


# ------------------------------------------------------------------ blocos
def block(cx: float = 32, y0: float = 18, hw: float = 20, dy: float = 8, t: float = 13,
          clip_right: bool = False) -> str:
    """Bloco isométrico: face superior (A,B,C,D), esquerda e direita."""
    ax, ay = cx - hw, y0 + dy
    bx, by = cx, y0
    cxr, cy = cx + hw, y0 + dy
    dx, dy2 = cx, y0 + 2 * dy
    t2 = t
    if clip_right:
        # Canto superior direito chanfrado
        cut = 7.0
        top = (f'<path d="M{ax},{ay} L{bx},{by} L{cxr - cut},{cy - cut * 0.42} L{cxr - cut * 1.5},{cy} L{dx},{dy2} Z" '
               f'fill="url(#pt)" stroke="{OUTLINE}" stroke-width="2.2"/>')
    else:
        top = (f'<path d="M{ax},{ay} L{bx},{by} L{cxr},{cy} L{dx},{dy2} Z" '
               f'fill="url(#pt)" stroke="{OUTLINE}" stroke-width="2.2"/>')
    left = (f'<path d="M{ax},{ay} L{dx},{dy2} L{dx},{dy2 + t2} L{ax},{ay + t2} Z" '
            f'fill="url(#pl)" stroke="{OUTLINE}" stroke-width="2.2"/>')
    right = (f'<path d="M{dx},{dy2} L{cxr},{cy} L{cxr},{cy + t2} L{dx},{dy2 + t2} Z" '
             f'fill="url(#pr)" stroke="{OUTLINE}" stroke-width="2.2"/>')
    return top + left + right


def endmill(cx: float, top: float, bottom: float, width: float = 8.0, shank: bool = True) -> str:
    r = width / 2.0
    parts = []
    if shank:
        parts.append(
            f'<rect x="{cx - r * 0.72:.1f}" y="{top - 7:.1f}" width="{width * 0.72:.1f}" height="9" rx="1.5" '
            f'fill="url(#stl)" stroke="{OUTLINE}" stroke-width="2"/>'
        )
    parts.append(
        f'<rect x="{cx - r:.1f}" y="{top:.1f}" width="{width:.1f}" height="{bottom - top:.1f}" rx="1.8" '
        f'fill="url(#org)" stroke="{OUTLINE}" stroke-width="2.1"/>'
    )
    steps = 3
    for i in range(steps):
        y = top + 4.0 + i * max(3.0, (bottom - top - 6.0) / steps)
        if y < bottom - 2.0:
            parts.append(
                f'<path d="M{cx - r + 1.2:.1f},{y:.1f} L{cx + r - 1.2:.1f},{y + 2.6:.1f}" '
                f'stroke="{WHITE}" stroke-width="1.3" opacity="0.8"/>'
            )
    parts.append(f'<path d="M{cx - r + 1.6:.1f},{top + 2.2:.1f} V{bottom - 2.4:.1f}" stroke="{WHITE}" stroke-width="1.1" opacity="0.45"/>')
    return "".join(parts)


def contour_loop(cx: float = 32, cy: float = 26.0, hw: float = 11.0, dy: float = 4.8, color: str = PATH,
                 width: float = 3.2) -> str:
    """Contorno fechado desenhado sobre a face superior do bloco."""
    return (f'<path d="M{cx - hw:.1f},{cy:.1f} L{cx:.1f},{cy - dy:.1f} L{cx + hw:.1f},{cy:.1f} '
            f'L{cx:.1f},{cy + dy:.1f} Z" stroke="{color}" stroke-width="{width}" fill="none"/>')


# ---------------------------------------------------------------- workbench
add("fcam_workbench", f'''
  <path d="M12 46 H35 A11 11 0 0 0 46 35 V22" stroke="#39C6FF" stroke-width="5.4"/>
  <path d="M12 37 H21" stroke="#2F8CFF" stroke-width="5.4"/>
  {endmill(31, 13, 43, 11, shank=True)}
  <circle cx="47" cy="19" r="3.4" fill="#39C6FF" stroke="none"/>
''')

# ------------------------------------------------------------------ trabalho
add("fcam_job", f'''
  <rect x="15" y="12" width="34" height="43" rx="5" fill="#F2F7FC" stroke="{OUTLINE}" stroke-width="2.6"/>
  <rect x="24" y="8" width="16" height="9" rx="3" fill="url(#org)" stroke="{OUTLINE}" stroke-width="2.2"/>
  <path d="M22 26 H42 M22 35 H42 M22 44 H35" stroke="#8CA6C2" stroke-width="3.2"/>
  <path d="M37 47 l4 4 l8 -9" stroke="{PATH}" stroke-width="3.8"/>
''')

add("fcam_setup", f'''
  {block(cx=34, y0=19, hw=19, dy=8, t=12)}
  <path d="M13 49 L26 55" stroke="#F06A3A" stroke-width="3.4"/>
  <path d="M13 49 L25 40" stroke="{GREEN}" stroke-width="3.4"/>
  <path d="M13 49 V31" stroke="{PATH}" stroke-width="3.4"/>
  <circle cx="13" cy="49" r="3.2" fill="{WHITE}" stroke="{OUTLINE}" stroke-width="2"/>
''')

add("fcam_operation", f'''
  {block()}
  {contour_loop(cx=29, cy=25.5, hw=10, dy=4.5)}
  {endmill(43, 6, 25, 8)}
''')

add("fcam_tool", f'''
  <rect x="25" y="10" width="14" height="18" rx="2.5" fill="url(#stl)" stroke="{OUTLINE}" stroke-width="2.4"/>
  <rect x="21" y="25" width="22" height="31" rx="3.5" fill="url(#org)" stroke="{OUTLINE}" stroke-width="2.6"/>
  <path d="M24 34 L40 39 M24 42 L40 47 M24 50 L36 54" stroke="{WHITE}" stroke-width="2.4" opacity="0.85"/>
  <path d="M25 29 V52" stroke="{WHITE}" stroke-width="1.8" opacity="0.45"/>
''')

add("fcam_tool_manager", f'''
  <rect x="8" y="13" width="25" height="12" rx="3" fill="url(#blu)" stroke="{OUTLINE}" stroke-width="2.2"/>
  <rect x="8" y="29" width="25" height="12" rx="3" fill="#C5D5E7" stroke="{OUTLINE}" stroke-width="2.2"/>
  <rect x="8" y="45" width="25" height="12" rx="3" fill="#C5D5E7" stroke="{OUTLINE}" stroke-width="2.2"/>
  <path d="M14 19 H27 M14 35 H23 M14 51 H25" stroke="{WHITE}" stroke-width="2.4"/>
  {endmill(47, 20, 54, 13)}
''')

add("fcam_tools_folder", f'''
  <path d="M6 17 H24 L30 24 H58 V51 H6 Z" fill="#DCE9F7" stroke="{OUTLINE}" stroke-width="2.4"/>
  <path d="M6 27 H58" stroke="{OUTLINE}" stroke-width="2" opacity="0.5"/>
  {endmill(42, 22, 51, 12)}
''')

# ------------------------------------------------------------------- ações
add("tools_new", f'''
  <circle cx="32" cy="32" r="22" fill="#E3F2FF" stroke="{PATH}" stroke-width="3.2"/>
  <path d="M32 21 V43 M21 32 H43" stroke="{PATH}" stroke-width="5.4"/>
''')

add("tools_duplicate", f'''
  <rect x="10" y="20" width="26" height="32" rx="4" fill="#C9D9EA" stroke="{OUTLINE}" stroke-width="2.6"/>
  <rect x="27" y="12" width="27" height="34" rx="4" fill="#F2F7FC" stroke="{PATH}" stroke-width="3"/>
  <path d="M35 24 H46 M35 32 H46 M35 40 H42" stroke="#7FA3C9" stroke-width="3"/>
''')

add("tools_delete", f'''
  <path d="M17 21 H47" stroke="{OUTLINE}" stroke-width="3.4"/>
  <path d="M26 21 V15 H38 V21" stroke="{OUTLINE}" stroke-width="3"/>
  <path d="M20 24 L23 53 H41 L44 24 Z" fill="#FFE7EA" stroke="{RED}" stroke-width="3"/>
  <path d="M28 31 V46 M36 31 V46" stroke="{RED}" stroke-width="3.2"/>
''')

add("tools_import", f'''
  <path d="M11 38 V51 H53 V38" stroke="{OUTLINE}" stroke-width="3.4"/>
  <path d="M32 10 V36 M21 26 L32 37 L43 26" stroke="{GREEN}" stroke-width="5"/>
''')

add("tools_export", f'''
  <path d="M11 38 V51 H53 V38" stroke="{OUTLINE}" stroke-width="3.4"/>
  <path d="M32 37 V11 M21 21 L32 10 L43 21" stroke="{PATH}" stroke-width="5"/>
''')

add("tools_favorite", f'''
  <path d="M32 8 L39.8 24.2 L57.5 26.7 L44.7 39.1 L47.8 56.7 L32 48.2 L16.2 56.7 L19.3 39.1 L6.5 26.7 L24.2 24.2 Z"
        fill="url(#org)" stroke="{OUTLINE}" stroke-width="2.2"/>
''')

# --------------------------------------------------------------- fresamento
add("mill_face", f'''
  {block(y0=23, hw=20, dy=7, t=11)}
  <path d="M18 36 L24 33 L30 36 L36 33 L42 36 L46 34" stroke="{PATH}" stroke-width="2.8"/>
  <ellipse cx="32" cy="13" rx="13" ry="4.6" fill="#4B6A8E" stroke="{OUTLINE}" stroke-width="2.2"/>
  <path d="M24 15 V22 M32 16 V23 M40 15 V22" stroke="{TOOL}" stroke-width="3.2"/>
''')

add("mill_contour", f'''
  {block()}
  {contour_loop(cx=30, cy=25.5, hw=10.5, dy=4.6)}
  {endmill(43, 5, 25, 8.5)}
''')

add("mill_pocket", f'''
  {block()}
  <path d="M21 25.5 L32 21 L43 25.5 L32 30 Z" fill="{PART_DARK}" stroke="{PATH}" stroke-width="3"/>
  <path d="M25.5 25.2 L32 22.6 L38.5 25.2" stroke="#5AA8FF" stroke-width="1.8"/>
  {endmill(43, 5, 23, 8)}
''')

add("mill_drill", f'''
  {block(y0=26, hw=21, dy=7, t=10)}
  <ellipse cx="31" cy="31.5" rx="10" ry="4.2" fill="{PART_DARK}" stroke="{PATH}" stroke-width="2.8"/>
  <rect x="27" y="5" width="8" height="19" rx="1.5" fill="url(#stl)" stroke="{OUTLINE}" stroke-width="2"/>
  <path d="M27 24 H35 L31 33 Z" fill="{TEAL}" stroke="{OUTLINE}" stroke-width="2"/>
  <path d="M27.5 10 L34.5 14 M27.5 16 L34.5 20" stroke="{TEAL}" stroke-width="2"/>
''')

add("mill_slot", f'''
  {block()}
  <rect x="18" y="22" width="24" height="8" rx="4" fill="{PART_DARK}" stroke="{PATH}" stroke-width="3"/>
  {endmill(27, 4, 25, 8)}
''')

add("mill_chamfer", f'''
  {block(hw=20, dy=8, t=13, clip_right=True)}
  <path d="M42.5 32.5 L47.5 23" stroke="{TOOL}" stroke-width="3.6"/>
  {endmill(43, 4, 22, 8)}
''')

# -------------------------------------------------------------------- torno
add("lathe_face", f'''
  <path d="M10 24 H36 A9 9 0 0 1 36 42 H10 Z" fill="url(#pl)" stroke="{OUTLINE}" stroke-width="2.4"/>
  <path d="M36 24 V42" stroke="{TOOL}" stroke-width="3.4"/>
  <path d="M47 16 L57 12 V54 L47 50 L51 33 Z" fill="url(#org)" stroke="{OUTLINE}" stroke-width="2.2"/>
''')

add("lathe_profile", f'''
  <path d="M8 24 H25 V19 H37 V29 H54 V43 H8 Z" fill="url(#pl)" stroke="{OUTLINE}" stroke-width="2.4"/>
  <path d="M10 21 H24 L26 16 H36 L38 26 H53" stroke="{TOOL}" stroke-width="3.2"/>
  <path d="M56 18 L62 15 V51 L56 48 L59 33 Z" fill="url(#org)" stroke="{OUTLINE}" stroke-width="2"/>
''')

add("lathe_groove", f'''
  <path d="M8 23 H25 V31 H36 V23 H56 V44 H8 Z" fill="url(#pl)" stroke="{OUTLINE}" stroke-width="2.4"/>
  <path d="M30.5 4 V30 M25 22 L30.5 31 L36 22" stroke="{TOOL}" stroke-width="3.6"/>
''')

add("lathe_thread", f'''
  <rect x="12" y="29" width="40" height="14" fill="url(#pl)" stroke="{OUTLINE}" stroke-width="2.4"/>
  <path d="M15 25 L20 19 V31 M23 25 L28 19 V31 M31 25 L36 19 V31 M39 25 L44 19 V31 M47 25 L52 19 V31"
        stroke="{TOOL}" stroke-width="3"/>
  <path d="M8 13 H56" stroke="{OUTLINE}" stroke-width="2.2" stroke-dasharray="4 4"/>
''')

# ---------------------------------------------------------------------- fio
add("wire_contour", f'''
  {block()}
  {contour_loop(cx=30, cy=25.5, hw=10.5, dy=4.6, color=GREEN)}
  <path d="M31 2 V20" stroke="{OUTLINE}" stroke-width="3.2"/>
  <circle cx="31" cy="21" r="3" fill="{GREEN}" stroke="{OUTLINE}" stroke-width="1.6"/>
  <path d="M37 17 l4 -4 M39 23 l5 1 M25 15 l-4 -1" stroke="{AMBER}" stroke-width="2.4"/>
''')

# -------------------------------------------------------------- verificação
add("simulate", f'''
  <rect x="9" y="13" width="46" height="38" rx="7" fill="#E3F2FF" stroke="{OUTLINE}" stroke-width="2.8"/>
  <path d="M26 21 L44 32 L26 43 Z" fill="url(#blu)" stroke="{OUTLINE}" stroke-width="2"/>
''')

add("verify", f'''
  <path d="M32 6 L53 14 V31 C53 43 44 51 32 57 C20 51 11 43 11 31 V14 Z"
        fill="#E4F8EF" stroke="{GREEN}" stroke-width="3"/>
  <path d="M22 32 L30 40 L43 24" stroke="{GREEN}" stroke-width="4.8"/>
''')

add("status_ok", f'''
  <circle cx="32" cy="32" r="22" fill="{GREEN}" stroke="#1B7D50" stroke-width="2.6"/>
  <path d="M21 33 L29 41 L44 24" stroke="{WHITE}" stroke-width="5.2"/>
''')

add("status_stale", f'''
  <circle cx="32" cy="32" r="22" fill="{AMBER}" stroke="#A56F00" stroke-width="2.6"/>
  <path d="M32 20 V34 M32 20 A12 12 0 0 1 44 32" stroke="{WHITE}" stroke-width="4.2"/>
  <path d="M40 32 L44 36 L48 32" stroke="{WHITE}" stroke-width="4.2"/>
  <path d="M32 44 A12 12 0 0 1 20 32" stroke="{WHITE}" stroke-width="4.2" opacity="0.9"/>
''')

add("status_warning", f'''
  <path d="M32 8 L57 52 H7 Z" fill="{AMBER}" stroke="#A56F00" stroke-width="2.8"/>
  <path d="M32 24 V38" stroke="{WHITE}" stroke-width="5"/>
  <circle cx="32" cy="45" r="3" fill="{WHITE}" stroke="none"/>
''')

add("status_error", f'''
  <circle cx="32" cy="32" r="22" fill="{RED}" stroke="#A42A2F" stroke-width="2.6"/>
  <path d="M23 23 L41 41 M41 23 L23 41" stroke="{WHITE}" stroke-width="5.2"/>
''')


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, glyph in GLYPHS.items():
        (OUT / f"{name}.svg").write_text(doc(glyph, tile=(name == "fcam_workbench")), encoding="utf-8")
    print(f"{len(GLYPHS)} ícones gerados em {OUT}")


if __name__ == "__main__":
    main()

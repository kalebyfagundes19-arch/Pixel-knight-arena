# -*- coding: utf-8 -*-
"""
=============================================================================
  PIXEL KNIGHT ARENA  -  Edição Polida
  Python + Pygame  |  Android (Pydroid 3) e PC
=============================================================================
  TECLADO
    A/D ou setas ... mover          W / ESPAÇO / ↑ ... pular
    J ... ataque rápido (combo de 3 golpes: aperte J, J, J)
    K ... ataque pesado (quebra a guarda)
    L ou S/↓ ... defender (segure)  -> defender NA HORA do golpe = PARRY!
    I ... esquiva (dash com invulnerabilidade)
    U ... golpe ESPECIAL (quando a barra dourada estiver cheia)
    P ... pausar        ESC ... menu
  TOQUE (Android): botões na tela, com multitoque.
  ONLINE: no menu, ONLINE -> MESMA REDE (Wi-Fi/hotspot) ou INTERNET.
  SERVIDOR DE SALAS (para a opção INTERNET), num PC ou VPS:
      python3 pixel_knight_arena.py servidor [porta]   (padrão: 7800)
  Na internet, ponha o endereço do servidor em RELAY_ADDR (em ONLINE, abaixo).
=============================================================================
"""

# ============================================================================
#  SERVIDOR DE SALAS  -  python3 pixel_knight_arena.py servidor [porta]
#  Roda sem pygame (só a biblioteca padrão). Use num PC ligado ou numa VPS
#  com a porta TCP aberta, e ponha esse endereço em RELAY_ADDR.
# ============================================================================
import json as _json
import random as _random
import sys as _sys
try:
    import select as _select
    import socket as _socket
    import threading as _threading
except ImportError:
    _select = _socket = _threading = None

_SRV_MAX_ROOMS = 50
_srv_rooms = {}      # id -> {"name": str, "conn": socket de quem criou a sala}
_srv_lock = _threading.Lock() if _threading else None


def _srv_send(conn, msg):
    conn.sendall((_json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8"))


def _srv_host_alive(conn):
    """A sala só aparece enquanto quem a criou continua conectado."""
    try:
        readable, _, _ = _select.select([conn], [], [], 0)
        if readable:
            return conn.recv(1, _socket.MSG_PEEK) != b""
        return True
    except OSError:
        return False


def _srv_read_first_line(conn):
    buf = b""
    while b"\n" not in buf:
        data = conn.recv(4096)
        if not data or len(buf) > 8192:
            return None
        buf += data
    return _json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))


def _srv_pipe_pair(a, b):
    """Repassa os bytes nos dois sentidos até alguém desconectar."""
    def forward(src, dst):
        try:
            while True:
                data = src.recv(4096)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(_socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

    _threading.Thread(target=forward, args=(a, b), daemon=True).start()
    _threading.Thread(target=forward, args=(b, a), daemon=True).start()


def _srv_handle(conn):
    try:
        conn.settimeout(10.0)
        msg = _srv_read_first_line(conn)
        if not isinstance(msg, dict):
            conn.close()
            return
        kind = msg.get("t")
        if kind == "list":
            with _srv_lock:
                items = [{"id": rid, "name": r["name"]}
                         for rid, r in _srv_rooms.items() if _srv_host_alive(r["conn"])]
            _srv_send(conn, {"t": "rooms", "rooms": items})
            conn.close()
        elif kind == "host":
            with _srv_lock:
                if len(_srv_rooms) >= _SRV_MAX_ROOMS:
                    _srv_send(conn, {"t": "error"})
                    conn.close()
                    return
                rid = "%04d" % _random.randrange(10000)
                while rid in _srv_rooms:
                    rid = "%04d" % _random.randrange(10000)
                _srv_rooms[rid] = {"name": str(msg.get("name", "SALA"))[:14], "conn": conn}
            conn.settimeout(None)
            _srv_send(conn, {"t": "room", "id": rid})
        elif kind == "join":
            with _srv_lock:
                room = _srv_rooms.pop(str(msg.get("id")), None)
            if room is None or not _srv_host_alive(room["conn"]):
                _srv_send(conn, {"t": "error"})
                conn.close()
                return
            conn.settimeout(None)
            host = room["conn"]
            _srv_send(host, {"t": "paired"})
            _srv_send(conn, {"t": "paired"})
            _srv_pipe_pair(host, conn)
        else:
            conn.close()
    except (OSError, ValueError, KeyError, TypeError):
        try:
            conn.close()
        except OSError:
            pass


def _srv_serve(port):
    srv = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    srv.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
    srv.bind(("", port))
    srv.listen(64)
    while True:
        conn, _ = srv.accept()
        conn.setsockopt(_socket.IPPROTO_TCP, _socket.TCP_NODELAY, 1)
        _threading.Thread(target=_srv_handle, args=(conn,), daemon=True).start()


if __name__ == "__main__" and _sys.argv[1:2] == ["servidor"]:
    _porta = int(_sys.argv[2]) if len(_sys.argv) > 2 else 7800
    print("Servidor de salas do Pixel Knight Arena na porta %d "
          "(Ctrl+C para parar)" % _porta, flush=True)
    try:
        _srv_serve(_porta)
    except KeyboardInterrupt:
        pass
    _sys.exit(0)


import os
import sys
import math
import random
import array
import json
import queue
import time
import zlib
try:
    import socket
except ImportError:  # navegador sem sockets: só o modo online fica desativado
    socket = None
try:
    import threading
except ImportError:
    threading = None

IS_ANDROID = ("ANDROID_ARGUMENT" in os.environ) or (
    "ANDROID_ROOT" in os.environ and "ANDROID_DATA" in os.environ)

IS_WEB = (sys.platform == "emscripten") or hasattr(sys, "_emscripten_info")

import pygame

try:
    pygame.mixer.pre_init(22050, -16, 1, 512)
except Exception:
    pass
pygame.init()
pygame.display.set_caption("PIXEL KNIGHT ARENA")

# Resolução lógica pequena, ampliada sem suavização (visual pixel art + leve).
LOG_W, LOG_H = 480, 270
FLOOR_Y = 191
ARENA_L, ARENA_R = 26, LOG_W - 26

# Mostrar contador de FPS no canto (útil para testar o desempenho no celular).
SHOW_FPS = False

if IS_ANDROID:
    screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
else:
    screen = pygame.display.set_mode((1152, 648), pygame.RESIZABLE)

canvas = pygame.Surface((LOG_W, LOG_H)).convert()
world = pygame.Surface((LOG_W, LOG_H)).convert()
clock = pygame.time.Clock()

SCREEN_W = SCREEN_H = VIEW_W = VIEW_H = VIEW_X = VIEW_Y = 0
VIEW_SCALE = 1.0
scaled_buf = None


def calc_view():
    global screen, SCREEN_W, SCREEN_H, VIEW_SCALE, VIEW_W, VIEW_H
    global VIEW_X, VIEW_Y, scaled_buf
    screen = pygame.display.get_surface()
    SCREEN_W, SCREEN_H = screen.get_size()
    VIEW_SCALE = min(SCREEN_W / LOG_W, SCREEN_H / LOG_H)
    VIEW_W = max(1, int(LOG_W * VIEW_SCALE))
    VIEW_H = max(1, int(LOG_H * VIEW_SCALE))
    VIEW_X, VIEW_Y = (SCREEN_W - VIEW_W) // 2, (SCREEN_H - VIEW_H) // 2
    try:
        scaled_buf = pygame.Surface((VIEW_W, VIEW_H)).convert()
    except Exception:
        scaled_buf = None


calc_view()


def present():
    screen.fill((6, 7, 12))
    try:
        if scaled_buf is None:
            raise ValueError("sem buffer")
        pygame.transform.scale(canvas, (VIEW_W, VIEW_H), scaled_buf)
        screen.blit(scaled_buf, (VIEW_X, VIEW_Y))
    except Exception:
        screen.blit(pygame.transform.scale(canvas, (VIEW_W, VIEW_H)),
                    (VIEW_X, VIEW_Y))
    pygame.display.flip()


# ------------------------------------------------------------------ utilitários
def clamp(v, a, b):
    return a if v < a else (b if v > b else v)


def lerp(a, b, t):
    return a + (b - a) * t


def smooth(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def mix(c1, c2, t):
    t = clamp(t, 0.0, 1.0)
    return (int(c1[0] + (c2[0] - c1[0]) * t),
            int(c1[1] + (c2[1] - c1[1]) * t),
            int(c1[2] + (c2[2] - c1[2]) * t))


def scol(c, k):
    return (int(clamp(c[0] * k, 0, 255)), int(clamp(c[1] * k, 0, 255)),
            int(clamp(c[2] * k, 0, 255)))


def approach(v, t, d):
    if v < t:
        return min(t, v + d)
    return max(t, v - d)


WHITE = (238, 239, 226)
INK = (20, 22, 30)
GOLD = (226, 168, 64)
GOLD_L = (252, 212, 120)
RED = (186, 58, 72)
GREEN = (96, 192, 120)
CYAN = (150, 220, 255)
STEEL = (168, 180, 184)

PAL_P = dict(armor=(78, 118, 164), dark=(44, 68, 104), light=(150, 184, 208),
             trim=(226, 168, 64), trim2=(252, 212, 120), cloth=(176, 50, 66),
             cloth_d=(104, 30, 48), plume=(214, 64, 76), plume_d=(120, 34, 50),
             eye=(160, 230, 255), steel=(168, 180, 184),
             steel_l=(226, 230, 220), boot=(70, 60, 66), shield=(58, 92, 138))
PAL_B = dict(armor=(112, 76, 134), dark=(56, 38, 72), light=(182, 150, 206),
             trim=(236, 126, 60), trim2=(255, 178, 96), cloth=(44, 38, 60),
             cloth_d=(24, 20, 34), plume=(240, 120, 52), plume_d=(150, 64, 34),
             eye=(255, 92, 72), steel=(150, 150, 164),
             steel_l=(214, 214, 226), boot=(52, 44, 60), shield=(84, 56, 104))
FLASH_PAL = dict((k, (255, 255, 255)) for k in PAL_P)

FONT_S = pygame.font.Font(None, 14)
FONT_M = pygame.font.Font(None, 18)
FONT_L = pygame.font.Font(None, 28)
FONT_XL = pygame.font.Font(None, 54)

_text_cache = {}


def render_text(s, font, color, outline=INK):
    key = (s, id(font), color, outline)
    img = _text_cache.get(key)
    if img is None:
        base = font.render(s, False, color)
        if outline:
            w, h = base.get_size()
            img = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
            o = font.render(s, False, outline)
            for dx, dy in ((0, 0), (1, 0), (2, 0), (0, 1), (2, 1), (0, 2),
                           (1, 2), (2, 2)):
                img.blit(o, (dx, dy))
            img.blit(base, (1, 1))
        else:
            img = base
        if len(_text_cache) > 500:
            _text_cache.clear()
        _text_cache[key] = img
    return img


def text(surf, s, x, y, font=FONT_M, color=WHITE, align="c", outline=INK):
    img = render_text(str(s), font, color, outline)
    r = img.get_rect()
    if align == "c":
        r.center = (int(x), int(y))
    elif align == "l":
        r.midleft = (int(x), int(y))
    else:
        r.midright = (int(x), int(y))
    surf.blit(img, r)


def big_text(surf, s, x, y, scale, color=WHITE, font=FONT_XL, outline=INK):
    img = render_text(str(s), font, color, outline)
    w, h = img.get_size()
    w2, h2 = max(1, int(w * scale)), max(1, int(h * scale))
    if abs(scale - 1.0) > 0.02:
        img = pygame.transform.scale(img, (w2, h2))
    r = img.get_rect()
    r.center = (int(x), int(y))
    surf.blit(img, r)


def box(surf, color, x, y, w, h, border=None):
    pygame.draw.rect(surf, color, (int(x), int(y), int(w), int(h)))
    if border:
        pygame.draw.rect(surf, border, (int(x), int(y), int(w), int(h)), 1)


def vgrad(surf, y0, y1, c0, c1):
    w = surf.get_width()
    n = max(1, y1 - y0 - 1)
    for y in range(y0, y1):
        pygame.draw.line(surf, mix(c0, c1, (y - y0) / n), (0, y), (w, y))


# ------------------------------------------------------------- brilho aditivo
_glow_cache = {}


def fill_alpha(dst, overlay, col, a):
    """Tinge a tela inteira com cor e alfa constantes.
    Usa o alfa da superfície (set_alpha) em vez de SRCALPHA por pixel:
    mesmo resultado visual, bem mais leve a cada quadro."""
    a = int(clamp(a, 0, 255))
    if a <= 0:
        return
    overlay.fill(col)
    overlay.set_alpha(a)
    dst.blit(overlay, (0, 0))


_static = {}


def static_asset(key, make):
    """Gera recursos que nunca mudam (cenário, vinheta, sombras) só uma vez,
    para começar uma partida nova não travar refazendo tudo."""
    if key not in _static:
        _static[key] = make()
    return _static[key]


def glow_surf(r, color):
    key = (r, color)
    g = _glow_cache.get(key)
    if g is None:
        g = pygame.Surface((r * 2, r * 2))
        g.fill((0, 0, 0))
        for i in range(r, 0, -1):
            k = (1 - i / r) ** 2
            pygame.draw.circle(g, scol(color, k), (r, r), i)
        g = g.convert()
        _glow_cache[key] = g
    return g


def add_glow(surf, x, y, r, color, k=1.0):
    k = round(clamp(k, 0.0, 1.0) * 8) / 8.0
    if k <= 0:
        return
    r = int(r)
    g = glow_surf(r, scol(color, k))
    surf.blit(g, (int(x) - r, int(y) - r), special_flags=pygame.BLEND_RGB_ADD)


# ======================================================================= SOM
RATE = 22050


def _noise(dur, f0, f1, power=1.5, gain=1.0):
    n = int(RATE * dur)
    out = []
    y = 0.0
    for i in range(n):
        u = i / n
        a = min(0.95, (f0 + (f1 - f0) * u) / RATE * 6.0)
        y += a * ((random.random() * 2 - 1) - y)
        out.append(y * gain * (math.sin(math.pi * u) ** power) * 2.4)
    return out


def _sweep(dur, f0, f1, decay=4.0, noise=0.0, square=False):
    n = int(RATE * dur)
    out = []
    ph = 0.0
    for i in range(n):
        u = i / n
        ph += 2 * math.pi * (f0 + (f1 - f0) * u) / RATE
        s = math.sin(ph)
        if square:
            s = 0.55 if s > 0 else -0.55
        if noise:
            s = s * (1 - noise) + (random.random() * 2 - 1) * noise
        out.append(s * math.exp(-decay * u) * min(1.0, i / 50.0))
    return out


def _clang(dur, base, decay=6.0):
    n = int(RATE * dur)
    out = []
    for i in range(n):
        t = i / RATE
        u = i / n
        s = (math.sin(2 * math.pi * base * t) +
             0.7 * math.sin(2 * math.pi * base * 1.51 * t) +
             0.5 * math.sin(2 * math.pi * base * 2.37 * t) +
             0.3 * math.sin(2 * math.pi * base * 3.9 * t))
        s += (random.random() * 2 - 1) * 1.2 * math.exp(-60 * u)
        out.append(s * 0.4 * math.exp(-decay * u))
    return out


def _mix(*tracks):
    n = max(len(t) for t in tracks)
    out = [0.0] * n
    for t in tracks:
        for i, v in enumerate(t):
            out[i] += v
    return out


class Sfx:
    def __init__(self):
        self.on = True
        self.ok = pygame.mixer.get_init() is not None
        self.snd = {}
        if self.ok:
            try:
                self._build()
            except Exception:
                self.ok = False

    def _make(self, samples, vol=0.6):
        ch = pygame.mixer.get_init()[2]
        a = array.array("h")
        for s in samples:
            v = int(clamp(s, -1, 1) * 32767 * vol)
            a.append(v)
            if ch == 2:
                a.append(v)
        return pygame.mixer.Sound(buffer=a.tobytes())

    def _build(self):
        m = self._make
        self.snd["light"] = m(_noise(.16, 900, 3500, 1.2), .45)
        self.snd["heavy"] = m(_noise(.34, 500, 2200, 1.0, 1.3), .55)
        self.snd["hit"] = m(_mix(_sweep(.16, 170, 55, 5, .4),
                                 _noise(.08, 3000, 900, .5, 1.0)), .75)
        self.snd["bighit"] = m(_mix(_sweep(.32, 130, 34, 3.5, .45),
                                    _noise(.16, 3200, 600, .5, 1.2)), .9)
        self.snd["block"] = m(_clang(.28, 760, 8), .55)
        self.snd["parry"] = m(_mix(_clang(.5, 1250, 4.5),
                                   _sweep(.25, 700, 1900, 4)), .6)
        self.snd["jump"] = m(_sweep(.13, 220, 560, 3, 0.05), .35)
        self.snd["land"] = m(_sweep(.09, 95, 50, 3, .5), .45)
        self.snd["dash"] = m(_noise(.22, 3200, 800, 1.0, 1.1), .45)
        self.snd["ko"] = m(_mix(_sweep(.8, 220, 38, 2.2, .35),
                                _clang(.6, 300, 4)), .9)
        self.snd["bell"] = m(_clang(.9, 520, 3.2), .6)
        self.snd["ui"] = m(_sweep(.06, 660, 990, 3, 0, True), .3)
        self.snd["special"] = m(_mix(_sweep(.55, 180, 1100, 1.6, .15),
                                     _noise(.5, 600, 4000, 1.0, 1.0)), .6)
        self.snd["gbreak"] = m(_mix(_clang(.4, 420, 5),
                                    _sweep(.3, 150, 60, 4, .5)), .8)
        self.snd["gore"] = m(_mix(_noise(.22, 2200, 500, .6, 1.4),
                                  _sweep(.18, 220, 55, 5, .6)), .9)
        self.snd["fatal"] = m(_mix(_sweep(1.0, 110, 38, 1.8, .25),
                                   _clang(.9, 180, 2.6)), .9)
        self.snd["ready"] = m(_sweep(.22, 500, 1400, 2.5, 0, True), .3)

    def play(self, name, vol=1.0):
        if self.on and self.ok:
            s = self.snd.get(name)
            if s:
                try:
                    s.set_volume(vol)
                    s.play()
                except Exception:
                    pass


SFX = Sfx()


# =================================================================== CENÁRIO
def _cloud(w, h, col):
    c = pygame.Surface((w, h), pygame.SRCALPHA)
    rnd = random.Random(w * 7 + h)
    for _ in range(9):
        cw = rnd.randint(w // 4, w // 2)
        ch = rnd.randint(h // 3, h // 2 + 4)
        cx = rnd.randint(0, w - cw)
        cy = rnd.randint(h // 3, h - ch)
        pygame.draw.ellipse(c, col + (70,), (cx, cy, cw, ch))
    return c


class Background:
    M = 44

    def __init__(self):
        rnd = random.Random(11)
        M = self.M
        W = LOG_W + M * 2

        # ---- céu em degradê (crepúsculo) com lua
        self.sky = pygame.Surface((W, 170)).convert()
        vgrad(self.sky, 0, 80, (10, 12, 34), (52, 40, 92))
        vgrad(self.sky, 80, 170, (52, 40, 92), (222, 132, 104))
        self.stars = [(rnd.randint(0, LOG_W), rnd.randint(2, 78),
                       rnd.random() * 6.28) for _ in range(46)]
        mx, my = M + 372, 46
        self.sky.blit(glow_surf(46, (50, 54, 90)), (mx - 46, my - 46),
                      special_flags=pygame.BLEND_RGB_ADD)
        pygame.draw.circle(self.sky, (236, 232, 206), (mx, my), 15)
        pygame.draw.circle(self.sky, (206, 204, 184), (mx + 5, my - 3), 4)
        pygame.draw.circle(self.sky, (206, 204, 184), (mx - 5, my + 5), 3)
        pygame.draw.circle(self.sky, (196, 196, 178), (mx + 3, my + 7), 2)
        self.clouds = [[_cloud(150, 26, (92, 66, 120)), rnd.random() * 700, 4.0, 52],
                       [_cloud(110, 20, (120, 78, 112)), rnd.random() * 700, 7.0, 84],
                       [_cloud(190, 30, (80, 58, 110)), rnd.random() * 700, 2.5, 30]]

        # ---- silhueta distante: montanhas + castelo
        self.far = pygame.Surface((W, LOG_H))
        self.far.fill((255, 0, 255))
        self.far.set_colorkey((255, 0, 255))
        pts = [(0, 170)]
        x = 0
        while x < W:
            pts.append((x, 120 + rnd.randint(-20, 14)))
            x += rnd.randint(26, 50)
        pts += [(W, 170)]
        pygame.draw.polygon(self.far, (74, 52, 100), pts)
        pts = [(0, 170)]
        x = 0
        while x < W:
            pts.append((x, 134 + rnd.randint(-12, 8)))
            x += rnd.randint(20, 36)
        pts += [(W, 170)]
        pygame.draw.polygon(self.far, (52, 40, 80), pts)
        for cx in (M + 90, M + 292):
            pygame.draw.rect(self.far, (36, 30, 62), (cx, 96, 62, 60))
            for tx, th in ((cx - 6, 52), (cx + 22, 70), (cx + 50, 48)):
                pygame.draw.rect(self.far, (36, 30, 62), (tx, 150 - th, 16, th))
                pygame.draw.polygon(self.far, (28, 22, 50),
                                    [(tx - 3, 150 - th), (tx + 8, 130 - th),
                                     (tx + 19, 150 - th)])
                pygame.draw.rect(self.far, (255, 196, 108), (tx + 6, 160 - th, 3, 6))
            pygame.draw.rect(self.far, (255, 196, 108), (cx + 28, 120, 3, 5))
            pygame.draw.rect(self.far, (255, 196, 108), (cx + 14, 132, 3, 5))

        # ---- paredão da arena: pedra, arquibancada, arcos, estandartes
        self.mid = pygame.Surface((W, LOG_H))
        self.mid.fill((255, 0, 255))
        self.mid.set_colorkey((255, 0, 255))
        mid = self.mid
        pygame.draw.rect(mid, (60, 54, 76), (0, 112, W, 80))
        for row in range(10):
            yy = 112 + row * 8
            pygame.draw.line(mid, (48, 43, 62), (0, yy), (W, yy))
            off = (row % 2) * 12
            for bx in range(-off, W, 24):
                pygame.draw.line(mid, (48, 43, 62), (bx, yy), (bx, yy + 8))
        pygame.draw.rect(mid, (40, 35, 54), (0, 116, W, 36))     # bancadas
        for ty in (126, 136, 146):
            pygame.draw.line(mid, (74, 66, 92), (0, ty), (W, ty))
            pygame.draw.line(mid, (30, 26, 42), (0, ty + 1), (W, ty + 1))
        pygame.draw.rect(mid, (96, 88, 110), (0, 110, W, 5))      # cornija
        pygame.draw.line(mid, (130, 120, 140), (0, 110), (W, 110))
        pygame.draw.rect(mid, (30, 26, 42), (0, 115, W, 2))
        for ax in range(-10, W, 52):                                # arcos
            pygame.draw.rect(mid, (22, 18, 32), (ax, 160, 34, 32))
            pygame.draw.circle(mid, (22, 18, 32), (ax + 17, 160), 17)
            for bx in range(ax + 3, ax + 33, 6):
                pygame.draw.line(mid, (58, 54, 70), (bx, 150), (bx, 192))
            pygame.draw.line(mid, (58, 54, 70), (ax, 172), (ax + 34, 172))
            pygame.draw.arc(mid, (110, 102, 122), (ax - 2, 142, 38, 36), 0, math.pi, 2)
        for bxx in (M + 120, M + 240, M + 360):                     # estandartes
            pygame.draw.rect(mid, (40, 24, 36), (bxx - 1, 111, 22, 2))
            pygame.draw.polygon(mid, (128, 36, 58),
                                [(bxx, 113), (bxx + 20, 113), (bxx + 20, 150),
                                 (bxx + 10, 142), (bxx, 150)])
            pygame.draw.polygon(mid, (70, 18, 36),
                                [(bxx, 113), (bxx + 20, 113), (bxx + 20, 150),
                                 (bxx + 10, 142), (bxx, 150)], 1)
            pygame.draw.polygon(mid, GOLD, [(bxx + 4, 120), (bxx + 16, 120),
                                            (bxx + 10, 134)])
        self.torch_x = (M + 64, M + 416)                            # pilares/tochas
        for tx in self.torch_x:
            pygame.draw.rect(mid, (86, 78, 98), (tx - 9, 108, 18, 86))
            pygame.draw.rect(mid, (112, 104, 124), (tx - 9, 108, 3, 86))
            pygame.draw.rect(mid, (46, 40, 58), (tx + 5, 108, 4, 86))
            pygame.draw.rect(mid, (128, 118, 140), (tx - 11, 104, 22, 6))
            pygame.draw.rect(mid, (60, 44, 40), (tx - 2, 140, 4, 12))
            pygame.draw.rect(mid, (40, 32, 34), (tx - 5, 136, 10, 5))

        # ---- chão: pedra com perspectiva e emblema
        self.floor = pygame.Surface((LOG_W, 80)).convert()
        vgrad(self.floor, 0, 80, (136, 112, 112), (66, 56, 74))
        for ly in (6, 15, 27, 43, 64):
            pygame.draw.line(self.floor, (58, 48, 62), (0, ly), (LOG_W, ly))
        for i in range(-14, 15):
            pygame.draw.line(self.floor, (58, 48, 62),
                             (240 + i * 36, 0), (240 + i * 66, 80))
        pygame.draw.ellipse(self.floor, (176, 138, 84), (96, 12, 288, 52), 2)
        pygame.draw.ellipse(self.floor, (150, 118, 74), (122, 20, 236, 36), 1)
        pygame.draw.line(self.floor, (150, 118, 74), (240, 12), (240, 64))
        pygame.draw.line(self.floor, (150, 118, 74), (96, 38), (384, 38))
        pygame.draw.rect(self.floor, (196, 156, 120), (0, 0, LOG_W, 2))
        pygame.draw.rect(self.floor, (46, 38, 54), (0, 2, LOG_W, 2))

        # ---- raios de luz da lua
        self.rays = pygame.Surface((LOG_W, LOG_H), pygame.SRCALPHA)
        for k, (x0, w0) in enumerate(((300, 18), (350, 26), (410, 16))):
            pygame.draw.polygon(self.rays, (170, 190, 255, 16),
                                [(x0, 0), (x0 + w0, 0), (x0 - 150 + w0, 190),
                                 (x0 - 150 - 20, 190)])
        self.rays_rect = self.rays.get_bounding_rect()

        # ---- névoa baixa
        self.fog = _cloud(300, 30, (190, 150, 140))
        self.fog_b = _cloud(240, 24, (170, 130, 130))
        self.embers = [[rnd.random() * LOG_W, rnd.random() * 100 + 70,
                        rnd.uniform(10, 26), rnd.random() * 6.28]
                       for _ in range(14)]

        # ---- pilares em primeiro plano
        self.fg = pygame.Surface((46, LOG_H))
        self.fg.fill((255, 0, 255))
        self.fg.set_colorkey((255, 0, 255))
        pygame.draw.rect(self.fg, (24, 20, 34), (0, 0, 28, LOG_H))
        pygame.draw.rect(self.fg, (38, 32, 50), (0, 0, 6, LOG_H))
        pygame.draw.rect(self.fg, (16, 14, 24), (22, 0, 6, LOG_H))
        pygame.draw.rect(self.fg, (44, 38, 58), (0, 60, 32, 8))
        pygame.draw.rect(self.fg, (44, 38, 58), (0, 236, 32, 10))
        for yy in range(20, LOG_H, 40):
            pygame.draw.line(self.fg, (16, 14, 24), (0, yy), (28, yy))
        self.fg_flip = pygame.transform.flip(self.fg, True, False)

        # ---- torcida
        self.crowd = []
        pal = [(70, 52, 52), (48, 56, 84), (84, 66, 44), (60, 40, 70),
               (44, 70, 62), (90, 52, 70)]
        for row, yy in enumerate((119, 129, 139)):
            for cx in range(-6 + (row % 2) * 4, LOG_W + 12, 9):
                self.crowd.append((cx, yy, rnd.choice(pal), rnd.random() * 6.28,
                                   rnd.choice(((108, 80, 78), (126, 94, 84),
                                               (90, 66, 70)))))

    def draw(self, surf, camx, t, cheer):
        M = self.M
        surf.blit(self.sky, (-M - int(camx * .02), 0))
        for sx, sy, ph in self.stars:
            b = int(150 + 100 * math.sin(t * 2.2 + ph))
            x = sx - int(camx * .02)
            if 0 <= x < LOG_W:
                surf.set_at((x, sy), (b, b, min(255, b + 20)))
        for c in self.clouds:
            x = (c[1] + t * c[2]) % (LOG_W + 400) - 200 - int(camx * .03)
            surf.blit(c[0], (int(x), c[3]))
        surf.blit(self.far, (-M - int(camx * .06), 0))
        px = -M - int(camx * .12)
        surf.blit(self.mid, (px, 0))
        # torcida (acena quando há muito barulho)
        sh = -int(camx * .12)
        for cx, cy, col, ph, skin in self.crowd:
            bob = int(math.sin(t * (9 if cheer > 0 else 2.4) + ph) *
                      (2 if cheer > 0 else 1))
            x = cx + sh
            y = cy + bob
            pygame.draw.rect(surf, col, (x, y + 4, 7, 5))
            pygame.draw.rect(surf, skin, (x + 1, y, 5, 5))
            if cheer > 0 and int(t * 8 + ph) % 2 == 0:
                pygame.draw.rect(surf, skin, (x - 1, y - 4, 2, 5))
                pygame.draw.rect(surf, skin, (x + 6, y - 4, 2, 5))
        surf.blit(self.floor, (0, 190))
        # tochas: chama animada + luz quente
        for tx in self.torch_x:
            x = tx + px
            fl = math.sin(t * 11 + tx) * .5 + math.sin(t * 17 + tx * .3) * .5
            fy = 134 + int(fl)
            pygame.draw.circle(surf, (236, 108, 40), (x, fy), 5)
            pygame.draw.circle(surf, (255, 176, 70), (x, fy - 1), 3)
            pygame.draw.circle(surf, (255, 240, 170), (x, fy - 2), 1)
            k = .55 + .12 * fl
            add_glow(surf, x, fy, 46, (120, 66, 20), k)
            add_glow(surf, x, 204, 70, (56, 30, 10), k * .8)
        surf.blit(self.rays, self.rays_rect.topleft, self.rays_rect)
        # névoa
        fx = (t * 7) % (LOG_W + 300) - 300
        surf.blit(self.fog, (int(fx), 176))
        fx = (t * -5 + 700) % (LOG_W + 240) - 240
        surf.blit(self.fog_b, (int(fx), 184))
        # brasas subindo
        for e in self.embers:
            e[1] -= e[2] * 0.016
            if e[1] < 60:
                e[1] = 150 + random.random() * 40
                e[0] = random.choice(self.torch_x) + px + random.uniform(-10, 10)
            ex = e[0] + math.sin(t * 2 + e[3]) * 4
            a = clamp((e[1] - 60) / 90.0, 0, 1)
            surf.set_at((int(clamp(ex, 0, LOG_W - 1)), int(e[1])),
                        mix((90, 40, 20), (255, 190, 80), a))

    def draw_fg(self, surf, camx):
        o = int(camx * .30)
        surf.blit(self.fg, (-14 - o, 0))
        surf.blit(self.fg_flip, (LOG_W - 32 - o, 0))


def make_vignette():
    sm = pygame.Surface((48, 27), pygame.SRCALPHA)
    for y in range(27):
        for x in range(48):
            dx = (x - 23.5) / 24.0
            dy = (y - 13) / 13.5
            d = math.sqrt(dx * dx * .7 + dy * dy * 1.1)
            a = int(clamp((d - .55) * 190, 0, 150))
            sm.set_at((x, y), (6, 4, 14, a))
    return pygame.transform.smoothscale(sm, (LOG_W, LOG_H))


def make_shadows():
    out = []
    for w in (40, 34, 28, 22, 16):
        s = pygame.Surface((w, 9), pygame.SRCALPHA)
        pygame.draw.ellipse(s, (8, 6, 16, 120), (0, 0, w, 9))
        pygame.draw.ellipse(s, (8, 6, 16, 70), (3, 1, w - 6, 7))
        out.append(s)
    return out


# ============================================================ CAVALEIRO (RIG)
# Sistema de coordenadas LOCAL do cavaleiro: origem nos pés, +x para frente,
# +y para cima. Os membros usam cinemática inversa (IK) de 2 ossos.
HIP = 20.5
LEG_A = 11.0
ARM_A = 9.0
BLADE = 27.0
POSE_N = 14  # hip, lean, hdx, hdy, hx, hy, ang, shx, shy, shup, ffx, ffy, bfx, bfy


def ik2(p0, p1, l1, l2, mode):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    d = math.hypot(dx, dy)
    if d < 1e-3:
        d = 1e-3
    maxd = l1 + l2 - 0.05
    if d > maxd:
        dx *= maxd / d
        dy *= maxd / d
        d = maxd
        p1 = (p0[0] + dx, p0[1] + dy)
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = dx / d, dy / d
    mx, my = p0[0] + ux * a, p0[1] + uy * a
    nx, ny = -uy, ux
    if mode == "x+":
        sg = 1 if nx >= 0 else -1
    else:  # cotovelo para baixo
        sg = -1 if ny > 0 else 1
    return (mx + nx * h * sg, my + ny * h * sg), p1


def limb2(surf, a, j, b, col, w1, w2, outline=INK):
    for p, q, w in ((a, j, w1), (j, b, w2)):
        pygame.draw.line(surf, outline, p, q, w + 2)
        pygame.draw.circle(surf, outline, q, (w + 2) // 2)
    pygame.draw.circle(surf, outline, a, (w1 + 2) // 2)
    for p, q, w in ((a, j, w1), (j, b, w2)):
        pygame.draw.line(surf, col, p, q, w)
        pygame.draw.circle(surf, col, q, w // 2)
    pygame.draw.circle(surf, col, a, w1 // 2)


def draw_ribbon(surf, pts, widths, dark, light):
    n = len(pts)
    if n < 2:
        return
    L, R = [], []
    for i in range(n):
        a = pts[max(0, i - 1)]
        b = pts[min(n - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / d, dx / d
        w = widths[min(i, len(widths) - 1)]
        L.append((pts[i][0] + nx * w, pts[i][1] + ny * w))
        R.append((pts[i][0] - nx * w, pts[i][1] - ny * w))
    poly = L + R[::-1]
    pygame.draw.polygon(surf, dark, poly)
    L2, R2 = [], []
    for i in range(n):
        w = widths[min(i, len(widths) - 1)] * .5
        a = pts[max(0, i - 1)]
        b = pts[min(n - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / d, dx / d
        L2.append((pts[i][0] + nx * w, pts[i][1] + ny * w))
        R2.append((pts[i][0] - nx * w, pts[i][1] - ny * w))
    pygame.draw.polygon(surf, light, L2 + R2[::-1])
    pygame.draw.polygon(surf, INK, poly, 1)


def render_knight(surf, R, offx=0, offy=0):
    """Desenha o cavaleiro a partir de um 'snapshot' R. Devolve (mão, ponta)."""
    (hip, lean, hdx, hdy, hx, hy, ang, shx, shy, shup,
     ffx, ffy, bfx, bfy) = R["pc"]
    face = R["face"]
    pal = FLASH_PAL if R["flash"] else R["pal"]
    c = math.cos(R["rot"])
    sn = math.sin(R["rot"])
    SX, SY = R["sx"], R["sy"]
    ox, oy = R["ox"] + offx, R["oy"] + offy

    def T(lx, ly):
        x, y = lx * SX, ly * SY
        rx = x * c - y * sn
        ry = x * sn + y * c
        return (int(round(ox + face * rx)), int(round(oy - ry)))

    def poly(pts, col, outline=True):
        p = [T(*q) for q in pts]
        pygame.draw.polygon(surf, col, p)
        if outline:
            pygame.draw.polygon(surf, INK, p, 1)

    # ---- capa (cadeia física em coordenadas de mundo)
    cape = [(p[0] + offx, p[1] + offy) for p in R["cape"]]
    draw_ribbon(surf, cape, (3, 5, 6.5, 7, 6), pal["cloth_d"], pal["cloth"])

    hipP = (0.0, hip)

    # ---- pernas (a de trás é mais escura)
    def leg(fx, fy, body):
        ankle = (fx, fy + 5)
        knee, ankle = ik2(hipP, ankle, LEG_A, LEG_A, "x+")
        a, k, an = T(*hipP), T(*knee), T(*ankle)
        limb2(surf, a, k, an, body, 6, 5)
        pygame.draw.circle(surf, pal["trim"], k, 2)
        ax, ay = ankle
        poly([(ax - 3, ay + 2.5), (ax + 2, ay + 2.5), (ax + 3, ay - 1),
              (ax + 8, ay - 2.5), (ax + 8, ay - 5), (ax - 3, ay - 5)],
             pal["boot"])
        poly([(ax + 3, ay - 3.5), (ax + 8, ay - 3.5), (ax + 8, ay - 5),
              (ax + 3, ay - 5)], pal["steel"], False)

    leg(bfx, bfy, pal["dark"])
    leg(ffx, ffy, pal["armor"])

    # ---- tronco
    S = (lean, hip + 18)
    poly([(-5.5, hip + 1), (lean - 7.5, hip + 16), (lean - 3, hip + 20),
          (lean + 5.5, hip + 19), (lean + 7, hip + 13), (5.5, hip + 1)],
         pal["dark"])
    poly([(-3.5, hip + 3), (lean - 5, hip + 15), (lean + 4, hip + 17),
          (lean + 5, hip + 12), (3.5, hip + 3)], pal["armor"], False)
    pygame.draw.line(surf, pal["light"], T(lean - 3.5, hip + 15.5),
                     T(-2, hip + 5), 2)
    pygame.draw.line(surf, pal["trim"], T(lean + 4.5, hip + 12.5),
                     T(3.5, hip + 4), 1)
    poly([(-5.8, hip + 1), (6, hip + 1), (6, hip + 4.5), (-5.8, hip + 4.5)],
         pal["trim"])
    poly([(-3, hip + 1), (-3, hip - 7), (0.5, hip - 9), (4.5, hip - 7),
          (4.5, hip + 1)], pal["cloth"])
    pygame.draw.line(surf, pal["trim2"], T(-3, hip - 7), T(4.5, hip - 7), 1)
    poly([(lean - 1.5, hip + 18), (lean + 3, hip + 18), (lean + 3, hip + 22),
          (lean - 1.5, hip + 22)], pal["dark"], False)

    # ---- braço do escudo
    shB = (lean - 2, hip + 15.5)
    el, hand_s = ik2(shB, (shx, shy), ARM_A, ARM_A, "y-")
    limb2(surf, T(*shB), T(*el), T(*hand_s), pal["dark"], 5, 4)
    k = 1.0 + .35 * shup
    cx, cy = hand_s[0] + 2.5, hand_s[1]
    sp = [(-4.5 * k, 8 * k), (5 * k, 8 * k), (5 * k, 1 * k), (0.5, -8.5 * k),
          (-4.5 * k, 1 * k)]
    poly([(cx + a, cy + b) for a, b in sp], pal["shield"])
    pygame.draw.line(surf, pal["trim"], T(cx + .5, cy + 6.5 * k),
                     T(cx + .5, cy - 6 * k), 1)
    pygame.draw.line(surf, pal["trim"], T(cx - 3, cy + 3 * k),
                     T(cx + 4, cy + 3 * k), 1)
    pygame.draw.polygon(surf, pal["trim2"],
                        [T(cx - 4.5 * k, cy + 8 * k), T(cx + 5 * k, cy + 8 * k),
                         T(cx + 5 * k, cy + 1 * k), T(cx + .5, cy - 8.5 * k),
                         T(cx - 4.5 * k, cy + 1 * k)], 1)

    # ---- pluma (atrás do elmo)
    plume = [(p[0] + offx, p[1] + offy) for p in R["plume"]]
    draw_ribbon(surf, plume, (2.8, 2.6, 2.0, 1.4), pal["plume_d"], pal["plume"])

    # ---- cabeça / elmo
    C = (lean + 1 + hdx, hip + 18 + 7 + hdy)
    hc = T(*C)
    pygame.draw.circle(surf, INK, hc, 7)
    pygame.draw.circle(surf, pal["armor"], hc, 6)
    poly([(C[0] - 6, C[1] - 1), (C[0] + 6, C[1] - 1), (C[0] + 5, C[1] - 6),
          (C[0] - 3, C[1] - 6.5), (C[0] - 6, C[1] - 4)], pal["dark"], False)
    pygame.draw.circle(surf, pal["light"], T(C[0] - 2, C[1] + 3), 2)
    poly([(C[0] + .5, C[1] + 1.8), (C[0] + 7.2, C[1] + 1.8),
          (C[0] + 7.2, C[1] - 1.2), (C[0] + .5, C[1] - 1.2)], INK, False)
    pygame.draw.line(surf, pal["eye"], T(C[0] + 2.2, C[1] + .3),
                     T(C[0] + 6.2, C[1] + .3), 1)
    pygame.draw.line(surf, pal["steel"], T(C[0] + 4.5, C[1] + 5),
                     T(C[0] + 4.5, C[1] - 4), 1)
    poly([(C[0] - 5, C[1] + 3), (C[0] - 1, C[1] + 7), (C[0] + 4, C[1] + 6),
          (C[0] + 4, C[1] + 4), (C[0], C[1] + 5), (C[0] - 4, C[1] + 1)],
         pal["trim"], False)
    pygame.draw.circle(surf, INK, hc, 7, 1)

    # ---- braço da espada
    shA = (lean + 1, hip + 16.5)
    el, hand = ik2(shA, (hx, hy), ARM_A, ARM_A, "y-")
    limb2(surf, T(*shA), T(*el), T(*hand), pal["armor"], 5, 4)
    pygame.draw.circle(surf, INK, T(*shA), 6)
    pygame.draw.circle(surf, pal["dark"], T(*shA), 5)
    pygame.draw.circle(surf, pal["trim"], T(*shA), 5, 1)
    pygame.draw.circle(surf, pal["light"], T(shA[0] - 1, shA[1] + 1.5), 1)
    pygame.draw.circle(surf, INK, T(*hand), 3)
    pygame.draw.circle(surf, pal["steel"], T(*hand), 2)

    # ---- espada
    dx, dy = math.cos(ang), math.sin(ang)
    nx, ny = -dy, dx
    hxl, hyl = hand
    pom = (hxl - dx * 4, hyl - dy * 4)
    pygame.draw.line(surf, INK, T(*pom), T(hxl + dx * 3, hyl + dy * 3), 4)
    pygame.draw.line(surf, pal["boot"], T(*pom), T(hxl + dx * 3, hyl + dy * 3), 2)
    pygame.draw.circle(surf, pal["trim2"], T(*pom), 2)
    g = (hxl + dx * 3.5, hyl + dy * 3.5)
    pygame.draw.line(surf, INK, T(g[0] - nx * 4.5, g[1] - ny * 4.5),
                     T(g[0] + nx * 4.5, g[1] + ny * 4.5), 4)
    pygame.draw.line(surf, pal["trim"], T(g[0] - nx * 4, g[1] - ny * 4),
                     T(g[0] + nx * 4, g[1] + ny * 4), 2)
    b0 = (hxl + dx * 4.5, hyl + dy * 4.5)
    tip = (hxl + dx * (4.5 + BLADE), hyl + dy * (4.5 + BLADE))
    m = (b0[0] + dx * BLADE * .62, b0[1] + dy * BLADE * .62)
    bl = [T(b0[0] + nx * 2, b0[1] + ny * 2), T(m[0] + nx * 1.6, m[1] + ny * 1.6),
          T(*tip), T(m[0] - nx * 1.6, m[1] - ny * 1.6),
          T(b0[0] - nx * 2, b0[1] - ny * 2)]
    pygame.draw.polygon(surf, pal["steel_l"], bl)
    pygame.draw.line(surf, pal["steel"], T(b0[0] - nx * .8, b0[1] - ny * .8),
                     T(tip[0] - dx * 3 - nx * .5, tip[1] - dy * 3 - ny * .5), 1)
    if R.get("bloody", 0) > 0:
        q = (b0[0] + dx * BLADE * .35, b0[1] + dy * BLADE * .35)
        pygame.draw.polygon(surf, (150, 18, 30), [
            T(q[0] + nx * 1.9, q[1] + ny * 1.9), T(m[0] + nx * 1.6, m[1] + ny * 1.6),
            T(*tip), T(m[0] - nx * 1.6, m[1] - ny * 1.6),
            T(q[0] - nx * 1.9, q[1] - ny * 1.9)])
    pygame.draw.polygon(surf, INK, bl, 1)
    tipP = T(*tip)
    handP = T(*hand)
    if R["glow"] > 0:
        add_glow(surf, tipP[0], tipP[1], 22, (150, 110, 30), R["glow"])
        mid = T(*m)
        add_glow(surf, mid[0], mid[1], 18, (130, 90, 20), R["glow"])
    return (handP[0] - offx, handP[1] - offy), (tipP[0] - offx, tipP[1] - offy)


# ================================================================== ATAQUES
def _K(*rows):
    return [(r[0], r[1], r[2], math.radians(r[3]), r[4], r[5], r[6], r[7])
            for r in rows]


# (t, mão x, mão y, ângulo da lâmina, inclinação, pé frente, pé trás, agachar)
K_L1 = _K((0.00, 8, 34, 60, 1, 8, -8, 0), (0.30, -6, 50, 150, -2, 6, -10, 1),
          (0.46, 8, 44, 95, 3, 12, -9, 2), (0.62, 16, 28, -25, 5, 16, -8, 3),
          (0.78, 15, 22, -55, 4, 15, -8, 3), (1.00, 9, 30, 25, 1, 9, -8, 1))
K_L2 = _K((0.00, 10, 28, -20, 1, 8, -8, 0), (0.28, -4, 22, -70, -1, 5, -10, 2),
          (0.45, 10, 26, -30, 3, 12, -9, 3), (0.62, 15, 42, 70, 5, 16, -8, 3),
          (0.78, 10, 52, 120, 3, 14, -8, 2), (1.00, 9, 34, 60, 1, 9, -8, 1))
K_L3 = _K((0.00, 8, 32, 50, 0, 8, -8, 0), (0.38, -6, 36, 10, -3, 5, -12, 2),
          (0.54, -5, 36, 2, -3, 5, -12, 2), (0.68, 17, 37, 0, 6, 18, -10, 3),
          (0.84, 18, 37, 0, 6, 18, -10, 3), (1.00, 9, 32, 45, 1, 10, -8, 1))
K_HV = _K((0.00, 8, 34, 60, 1, 8, -8, 0), (0.40, -5, 53, 172, -4, 5, -10, 0),
          (0.60, -6, 55, 178, -5, 5, -12, 1), (0.72, 16, 30, -30, 6, 17, -8, 4),
          (0.82, 17, 20, -78, 7, 18, -8, 5), (1.00, 10, 28, 30, 2, 10, -8, 1))
K_SP = _K((0.00, 8, 34, 60, 0, 8, -8, 0), (0.18, -8, 44, 160, -5, 4, -12, 2),
          (0.36, 12, 44, 100, 3, 16, -8, 3), (0.52, 17, 36, 0, 6, 18, -8, 3),
          (0.70, 14, 26, -100, 5, 16, -8, 3), (0.86, -2, 32, -190, 2, 8, -10, 1),
          (1.00, 9, 32, 50, 1, 9, -8, 1))
K_AIR = _K((0.00, 8, 36, 70, 1, 8, -6, 0), (0.35, -4, 48, 140, -1, 5, -4, 0),
           (0.60, 15, 26, -40, 5, 12, -2, 0), (1.00, 12, 24, -30, 4, 10, -2, 0))

ATK = {
    "l1": dict(dur=.26, hit=(.46, .70), rng=46, dmg=8, kb=80, stun=.30,
               hs=.045, shake=.14, gd=14, lunge=95, lp=.34, nxt="l2",
               keys=K_L1, sfx="light"),
    "l2": dict(dur=.26, hit=(.46, .70), rng=48, dmg=9, kb=90, stun=.30,
               hs=.05, shake=.16, gd=15, lunge=100, lp=.34, nxt="l3",
               keys=K_L2, sfx="light"),
    "l3": dict(dur=.38, hit=(.60, .84), rng=54, dmg=13, kb=230, stun=.55,
               hs=.085, shake=.32, gd=26, lunge=130, lp=.44, nxt="l1",
               launch=120, keys=K_L3, sfx="light", big=True),
    "hv": dict(dur=.68, hit=(.66, .88), rng=58, dmg=26, kb=270, stun=.70,
               hs=.12, shake=.60, gd=48, lunge=100, lp=.56, nxt="l1",
               launch=150, keys=K_HV, sfx="heavy", big=True, slam=True),
    "sp": dict(dur=.66, hit=(.32, .80), rng=74, dmg=34, kb=340, stun=.90,
               hs=.17, shake=.85, gd=100, lunge=520, lp=.10, nxt="l1",
               launch=170, keys=K_SP, sfx="heavy", big=True, unblock=True,
               slam=True),
    "air": dict(dur=.34, hit=(.40, .82), rng=44, dmg=10, kb=100, stun=.30,
                hs=.05, shake=.14, gd=14, lunge=40, lp=.30, nxt="l1",
                keys=K_AIR, sfx="light"),
}

GRAV = 640.0
MAXSPD = 120.0
JUMP_V = 255.0
PARRY_WIN = .15


def sample_keys(keys, p):
    if p <= keys[0][0]:
        return keys[0][1:]
    for i in range(len(keys) - 1):
        a, b = keys[i], keys[i + 1]
        if p <= b[0]:
            u = smooth((p - a[0]) / max(1e-6, b[0] - a[0]))
            return tuple(a[j] + (b[j] - a[j]) * u for j in range(1, 8))
    return keys[-1][1:]


_atk_counter = [0]


class Fighter:
    def __init__(self, x, facing, pal, bot=False, rng=None):
        self.x = float(x)
        self.y = float(FLOOR_Y)
        self.z = 0.0
        self.vz = 0.0
        self.vx = 0.0
        self.speed = 0.0
        self.facing = facing
        self.pal = pal
        self.bot = bot
        self.hp = 100.0
        self.hp_lag = 100.0
        self.guard = 100.0
        self.special = 0.0
        self.state = "free"
        self.st = 0.0
        self.sd = 1.0
        self.atk = None
        self.atk_key = ""
        self.atk_id = 0
        self.hit_done = False
        self.lunged = False
        self.nxt = "l1"
        self.chain_t = 0.0
        self.buf = None
        self.buf_t = 0.0
        self.blocking = False
        self.block_want = False
        self.block_t = 9.0
        self.move = 0.0
        self.invuln = 0.0
        self.dash_cd = 0.0
        self.flash = 0.0
        self.shield_t = 0.0
        self.combo = 0
        self.combo_t = 0.0
        self.max_combo = 0
        self.dmg_dealt = 0.0
        self.hits = 0
        self.parries = 0
        self.walk_ph = 0.0
        self.step_side = False
        self.rot = 0.0
        self.sq = 0.0
        self.bounced = False
        self.locked = False
        self.anim = (rng or random).random() * 6
        self.ghost_t = 0.0
        self.ready_ping = False
        self.cape = [(x, self.y - 34 + i * 6.5) for i in range(5)]
        self.plume = [(x, self.y - 52) for _ in range(4)]
        self.pc = self.target_pose()
        self.trail = []
        self.guard_broken = False
        self.air_dash_ok = True
        self.hidden = False
        self.scripted = False
        self.limp = False
        self.fat_keys = None
        self.fat_p = 0.0
        self.blood_blade = 0.0
        self.tip = None

    # ------------------------------------------------------------- ações
    def free(self):
        return self.state == "free" and not self.locked

    def start_attack(self, key, arena=None):
        at = ATK[key]
        self.atk = at
        self.atk_key = key
        self.state = "attack"
        self.st = 0.0
        self.sd = at["dur"]
        self.hit_done = False
        self.lunged = False
        self.blocking = False
        self.buf = None
        _atk_counter[0] += 1
        self.atk_id = _atk_counter[0]
        self.trail = []
        self.nxt = at["nxt"]
        if arena:
            arena.snd(at["sfx"], .8)

    def try_light(self, arena=None):
        if self.locked or self.state in ("hit", "ko", "stun", "dash", "win", "lose"):
            return False
        if self.state == "free":
            if self.z > 4:
                self.start_attack("air", arena)
            else:
                key = self.nxt if self.chain_t > 0 else "l1"
                self.start_attack(key, arena)
            return True
        if self.state == "attack" and self.atk_key in ("l1", "l2", "l3", "air"):
            if self.st / self.sd > .3:
                self.buf, self.buf_t = "light", .35
        return False

    def try_heavy(self, arena=None):
        if self.locked or self.state in ("hit", "ko", "stun", "dash", "win", "lose"):
            return False
        if self.z > 4:
            return self.try_light(arena)
        if self.state == "free" or (
                self.state == "attack" and self.atk_key in ("l1", "l2", "l3")
                and self.st / self.sd > .5):
            self.start_attack("hv", arena)
            return True
        return False

    def try_special(self, arena=None):
        if self.locked or self.special < 100 or self.state in (
                "hit", "ko", "stun", "dash", "win", "lose"):
            return False
        if self.state == "attack" and self.st / self.sd < .5:
            return False
        self.special = 0.0
        self.start_attack("sp", arena)
        self.invuln = .38
        if arena:
            arena.special_fx(self)
        return True

    def try_jump(self, arena=None):
        if self.locked or self.state != "free" or self.z > 1.5:
            return False
        self.vz = JUMP_V
        self.sq = -.16
        if arena:
            arena.dust(self.x, self.y, 5)
            arena.snd("jump", .8)
        return True

    def try_dash(self, direction, arena=None):
        if self.locked or self.dash_cd > 0:
            return False
        air = self.z > 8
        if air and not self.air_dash_ok:
            return False
        if self.state == "attack" and self.st / self.sd < .55:
            return False
        if self.state not in ("free", "attack"):
            return False
        if direction == 0:
            direction = -self.facing
        self.state = "dash"
        self.st = 0.0
        self.sd = .25
        self.invuln = max(self.invuln, .21)
        self.dash_cd = .55
        self.vx = direction * 470.0
        self.blocking = False
        self.buf = None
        self.ghost_t = 0.0
        if air:
            self.air_dash_ok = False
            self.vz = 0.0
        if arena:
            if air:
                arena.ring(self.x, self.y - self.z - 22, 28, CYAN, 1.0, .28, 3)
                arena.sparks(self.x, self.y - self.z - 22, 6, (200, 230, 255), 90)
            else:
                arena.dust(self.x, self.y, 6)
            arena.snd("dash", .8)
        return True

    def hurt(self, at, direction):
        self.state = "hit"
        self.st = 0.0
        self.sd = at["stun"]
        self.vx = direction * at["kb"]
        self.blocking = False
        self.buf = None
        self.flash = .08
        self.atk = None
        if at.get("launch"):
            self.vz = at["launch"]
        elif self.z > 0:
            self.vz = max(self.vz, 60)
        self.sq = 0

    def stun(self, dur):
        self.state = "stun"
        self.st = 0.0
        self.sd = dur
        self.blocking = False
        self.buf = None
        self.atk = None

    # ------------------------------------------------------------ animação
    def target_pose(self):
        t = self.anim
        hip = HIP
        lean = hdx = hdy = 0.0
        hx, hy, ang = 8.0, 31.0, math.radians(62)
        shx, shy, shup = 8.0, 28.0, 0.0
        ffx, ffy, bfx, bfy = 7.0, 0.0, -7.0, 0.0
        st = self.state
        self.rate = 20.0
        air = self.z > 2
        spd = abs(self.speed)
        if st == "free":
            if self.blocking:
                hip = HIP - 3
                lean = -1
                hx, hy, ang = 0.0, 27.0, math.radians(18)
                shx, shy, shup = 11.0, 31.0, 1.0
                ffx, bfx = 9.0, -9.0
                self.rate = 32
            elif air:
                if self.vz > 0:
                    hip = HIP + 1
                    ffx, ffy, bfx, bfy = 10.0, 11.0, -4.0, 6.0
                    hx, hy, ang = 6.0, 36.0, math.radians(75)
                    shy = 33
                else:
                    ffx, ffy, bfx, bfy = 9.0, 4.0, -9.0, 2.0
                    hx, hy, ang = 9.0, 30.0, math.radians(40)
                lean = 1
            elif spd > 6:
                k = min(1.0, spd / 120.0)
                stride = 5 + 5.5 * k
                lift = 3 + 3 * k
                sw = math.sin(self.walk_ph)
                cs = math.cos(self.walk_ph)
                ffx = 7 + stride * sw
                ffy = max(0.0, cs) * lift
                bfx = -7 - stride * sw
                bfy = max(0.0, -cs) * lift
                hip = HIP - abs(sw) * 1.2 - k * 1.5
                lean = 2.2 * k
                hx = 8 + math.sin(self.walk_ph * 2) * 1.2
                hy = 30 + math.cos(self.walk_ph * 2) * 1.2
                shy = 27 + math.sin(self.walk_ph * 2) * 0.8
            else:
                br = math.sin(t * 3.2)
                hip = HIP + br * 0.5
                hy = 31 + br * 0.7
                hx = 8 + br * 0.4
                shy = 28 + br * 0.5
                lean = br * 0.2
        elif st == "attack":
            p = clamp(self.st / self.sd, 0.0, 1.0)
            hx, hy, ang, lean, ffx, bfx, cr = sample_keys(self.atk["keys"], p)
            hip = HIP - cr
            shx, shy, shup = 6.0, 27.0, 0.25
            hdx = lean * .3
            if air:
                ffy, bfy = 8.0, 4.0
            self.rate = 70
        elif st == "hit":
            lean, hdx = -6.0, -3.0
            hip = HIP - 2
            hx, hy, ang = -3.0, 27.0, -0.4
            shx, shy = 4.0, 24.0
            ffx, bfx = 6.0, -11.0
            if air:
                ffy, bfy = 8.0, 5.0
            self.rate = 50
        elif st == "dash":
            fwd = 1 if self.vx * self.facing >= 0 else -1
            lean = 6.0 if fwd > 0 else -4.0
            hip = HIP - 4
            hx, hy, ang = -3.0, 30.0, math.radians(15)
            ffx, bfx = 14.0, -13.0
            self.rate = 45
        elif st == "stun":
            lean = math.sin(t * 9) * 3
            hdy = -3.0
            hip = HIP - 1.5
            hx, hy, ang = 4.0, 22.0, -0.7
            shx, shy = 5.0, 21.0
            self.rate = 25
        elif st == "ko":
            lean = -3.0
            hx, hy, ang = -8.0, 40.0, math.radians(100)
            shx, shy = -6.0, 36.0
            ffx, ffy, bfx, bfy = 10.0, 6.0, -8.0, 12.0
            self.rate = 25
        elif st == "fatal":
            if self.limp:
                lean = -3.0
                hx, hy, ang = -8.0, 40.0, math.radians(100)
                shx, shy = -6.0, 36.0
                ffx, ffy, bfx, bfy = 8.0, 4 + math.sin(t * 3), -6.0, 6 + math.sin(t * 3 + 1)
                self.rate = 20
            elif self.fat_keys:
                hx, hy, ang, lean, ffx, bfx, cr = sample_keys(self.fat_keys, self.fat_p)
                hip = HIP - cr
                shx, shy, shup = 6.0, 27.0, 0.25
                hdx = lean * .3
                self.rate = 60
        elif st == "win":
            hip = HIP + abs(math.sin(t * 5)) * 1.5
            hx, hy, ang = 4.0, 56.0, math.radians(84 + math.sin(t * 6) * 6)
            shx, shy, shup = -1.0, 49.0, 0.6
            lean = 1.0
            self.rate = 14
        elif st == "lose":
            hip = HIP - 4
            lean, hdx, hdy = 5.0, 3.0, -4.0
            hx, hy, ang = 6.0, 20.0, -1.2
            shx, shy = 4.0, 18.0
            self.rate = 12
        return [hip, lean, hdx, hdy, hx, hy, ang, shx, shy, shup,
                ffx, ffy, bfx, bfy]

    def snapshot(self, glow=0.0, copy=False):
        lift = math.sin(self.rot) * 7
        pc, cape, plume = self.pc, self.cape, self.plume
        if copy:
            pc, cape, plume = list(pc), list(cape), list(plume)
        return {"ox": self.x, "oy": self.y - self.z - lift, "face": self.facing,
                "rot": self.rot, "sx": 1 + self.sq, "sy": 1 - self.sq * .8,
                "pc": pc, "pal": self.pal, "flash": self.flash > 0,
                "cape": cape, "plume": plume, "glow": glow,
                "bloody": min(1.0, self.blood_blade)}

    def sword_glow(self):
        if self.state == "attack" and self.atk_key == "sp":
            return .9
        if self.state == "attack" and self.atk_key == "hv":
            p = self.st / self.sd
            return .5 if .45 < p < .9 else 0.0
        return 0.0

    # ----------------------------------------------------------- atualização
    def update(self, dt, A):
        self.anim += dt
        self.st += dt
        self.invuln = max(0.0, self.invuln - dt)
        self.dash_cd = max(0.0, self.dash_cd - dt)
        self.flash = max(0.0, self.flash - dt)
        self.shield_t = max(0.0, self.shield_t - dt)
        self.blood_blade = max(0.0, self.blood_blade - dt)
        self.chain_t = max(0.0, self.chain_t - dt)
        self.buf_t = max(0.0, self.buf_t - dt)
        self.combo_t = max(0.0, self.combo_t - dt)
        if self.combo_t <= 0:
            self.combo = 0
        self.sq = approach(self.sq, 0.0, dt * 1.4)
        st = self.state

        # guarda recupera sozinha
        if st != "stun":
            reg = 10 if self.blocking else 24
            self.guard = min(100.0, self.guard + reg * dt)
        if self.special >= 100 and not self.ready_ping:
            self.ready_ping = True
            if not self.bot:
                A.snd("ready", .6)
        if self.special < 100:
            self.ready_ping = False
        self.hp_lag = approach(self.hp_lag, self.hp, 26 * dt if self.hp_lag > self.hp else 60 * dt)

        # controle / movimento
        if st == "free":
            if self.block_want and self.z <= 1.5 and not self.locked:
                if not self.blocking:
                    self.blocking = True
                    self.block_t = 0.0
                self.block_t += dt
            else:
                self.blocking = False
                self.block_t = 9.0
            tgt = 0.0 if self.locked else self.move * MAXSPD
            if self.blocking:
                tgt *= .45
            if self.z > 1.5:
                tgt *= .85
            acc = 1700 if abs(tgt) > abs(self.speed) else 2100
            self.speed = approach(self.speed, tgt, acc * dt)
        else:
            self.blocking = False
            self.block_t = 9.0
            self.speed = approach(self.speed, 0.0, 3000 * dt)

        if st == "attack":
            p = self.st / self.sd
            if not self.lunged and p >= self.atk["lp"]:
                self.lunged = True
                self.vx += self.facing * self.atk["lunge"]
                if self.atk_key in ("sp",):
                    A.dust(self.x, self.y, 8)
                if self.atk.get("slam") and self.atk_key == "hv":
                    pass
            if self.atk_key == "hv" and not getattr(self, "slammed", False) and p >= .72:
                self.slammed = True
                A.slam(self)
            if self.st >= self.sd:
                self.end_attack(A)
        elif st in ("hit", "stun", "dash"):
            if st == "dash":
                self.ghost_t -= dt
                if self.ghost_t <= 0:
                    self.ghost_t = .035
                    A.add_ghost(self)
            if self.st >= self.sd:
                self.state = "free"
                self.invuln = max(self.invuln, .10 if st == "hit" else 0)
                if st == "stun":
                    self.guard = 45.0
                self.vx *= .3
        if st != "attack":
            self.slammed = False

        # integração horizontal / vertical (pulada quando há script de fatality)
        if not self.scripted:
            self.x += (self.speed + self.vx) * dt
            if self.state in ("attack", "dash", "hit", "ko", "stun"):
                fr = 7.0 if self.state == "dash" else 8.0
            else:
                fr = 12.0
            if self.z > 0 and self.state != "dash":
                fr = min(fr, 3.0)
            self.vx *= math.exp(-fr * dt)
            if abs(self.vx) < 2:
                self.vx = 0.0
            if self.x < ARENA_L:
                if self.vx < -140:
                    A.wall_hit(self, -1)
                self.x, self.vx = ARENA_L, max(0.0, self.vx)
            elif self.x > ARENA_R:
                if self.vx > 140:
                    A.wall_hit(self, 1)
                self.x, self.vx = ARENA_R, min(0.0, self.vx)

            if self.z > 0 or self.vz > 0:
                if self.state == "dash" and self.z > 0:
                    self.vz = 0.0            # paira durante o dash aéreo
                else:
                    self.z += self.vz * dt
                    self.vz -= GRAV * dt
                    if self.z <= 0:
                        imp = abs(self.vz)
                        self.z = 0.0
                        if self.state == "ko" and not self.bounced and imp > 100:
                            self.vz = imp * .32
                            self.bounced = True
                            A.dust(self.x, self.y, 8)
                            A.shake_add(.3)
                            A.snd("land", 1.0)
                        else:
                            self.vz = 0.0
                            if imp > 150:
                                self.sq = .16
                                A.dust(self.x, self.y, 5)
                                A.snd("land", .7)
            if self.z <= 0:
                self.air_dash_ok = True

        # fase da caminhada (só no chão, livre)
        if self.state == "free" and self.z <= 1.5 and abs(self.speed) > 6:
            self.walk_ph += self.speed * self.facing * dt * 0.19
            side = math.sin(self.walk_ph) > 0
            if side != self.step_side:
                self.step_side = side
                if abs(self.speed) > 80:
                    A.dust(self.x - self.facing * 6, self.y, 1)

        # rotação do KO
        if self.state == "ko":
            self.rot = lerp(0.0, 1.5, smooth(self.st / .45))
        elif self.state not in ("ko", "fatal"):
            self.rot = approach(self.rot, 0.0, 6 * dt)

        # pose (suavizada)
        tgt = self.target_pose()
        k = 1 - math.exp(-self.rate * dt)
        self.pc = [c + (t_ - c) * k for c, t_ in zip(self.pc, tgt)]
        self.update_cloth(dt)

    def end_attack(self, A):
        key = self.atk_key
        self.state = "free"
        self.atk = None
        if key in ("l1", "l2"):
            self.chain_t = .42
        else:
            self.chain_t = 0.0
            self.nxt = "l1"
        if self.buf and self.buf_t > 0:
            kind = self.buf
            self.buf = None
            if kind == "light":
                self.try_light(A)

    def update_cloth(self, dt):
        lean = self.pc[1]
        ay = self.y - self.z - 34 * (1 - abs(math.sin(self.rot)) * .6)
        ax = self.x - self.facing * (4 - lean * .5)
        cape = self.cape
        cape[0] = (ax, ay)
        kk = 1 - math.exp(-13 * dt)
        for i in range(1, len(cape)):
            px, py = cape[i - 1]
            cx, cy = cape[i]
            tx = px - self.facing * 2.4 + math.sin(self.anim * 5 + i) * .9
            ty = py + 6.4
            cx += (tx - cx) * kk
            cy += (ty - cy) * kk
            vx, vy = cx - px, cy - py
            d = math.hypot(vx, vy)
            if d > 7.4:
                cx, cy = px + vx / d * 7.4, py + vy / d * 7.4
            cape[i] = (cx, cy)
        pl = self.plume
        hx = self.x + self.facing * (self.pc[1] + 1 + self.pc[2] - 2)
        hy = self.y - self.z - (self.pc[0] + 18 + 7 + self.pc[3] + 5.5)
        pl[0] = (hx, hy)
        k2 = 1 - math.exp(-16 * dt)
        for i in range(1, len(pl)):
            px, py = pl[i - 1]
            cx, cy = pl[i]
            tx = px - self.facing * 3.0 + math.sin(self.anim * 6 + i) * .5
            ty = py - 2.2 + i * 1.7
            cx += (tx - cx) * k2
            cy += (ty - cy) * k2
            vx, vy = cx - px, cy - py
            d = math.hypot(vx, vy)
            if d > 4.6:
                cx, cy = px + vx / d * 4.6, py + vy / d * 4.6
            pl[i] = (cx, cy)


# ================================================================== EFEITOS
class FX:
    __slots__ = ("k", "x", "y", "vx", "vy", "life", "max", "col", "size",
                 "txt", "g", "r2", "sq")

    def __init__(self, k, x, y, vx=0.0, vy=0.0, life=.4, col=WHITE, size=2,
                 txt="", g=0.0, r2=0.0, sq=1.0):
        self.k, self.x, self.y, self.vx, self.vy = k, x, y, vx, vy
        self.life = self.max = life
        self.col, self.size, self.txt, self.g, self.r2, self.sq = (
            col, size, txt, g, r2, sq)

    def update(self, dt):
        self.life -= dt
        if self.k == "text":
            self.y += self.vy * dt
            self.vy *= math.exp(-3 * dt)
            return
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.vy += self.g * dt
        if self.k in ("dust", "ring", "star", "glow"):
            self.vx *= math.exp(-3 * dt)
            self.vy *= math.exp(-3 * dt)

    def draw(self, surf, off):
        u = 1 - self.life / self.max
        x, y = int(self.x + off[0]), int(self.y + off[1])
        k = self.k
        if k == "sq":
            s = max(1, int(self.size * (1 - u)))
            pygame.draw.rect(surf, self.col, (x, y, s, s))
        elif k == "spark":
            l = 0.045
            c = mix(self.col, (60, 40, 40), u * .8)
            pygame.draw.line(surf, c, (x, y),
                             (int(x - self.vx * l), int(y - self.vy * l)), 1)
        elif k == "dust":
            r = self.size + (self.r2 - self.size) * smooth(u)
            c = mix(self.col, (96, 84, 94), u)
            if u < .85:
                pygame.draw.circle(surf, c, (x, y), max(1, int(r)))
        elif k == "ring":
            r = max(2, int(self.size + (self.r2 - self.size) * (1 - (1 - u) ** 3)))
            c = mix(self.col, (40, 34, 52), u * .85)
            rect = (x - r, int(y - r * self.sq), r * 2, max(2, int(r * 2 * self.sq)))
            pygame.draw.ellipse(surf, c, rect, 2 if u < .55 else 1)
        elif k == "star":
            n = 8
            L = self.size * (1 - u * .6)
            c = mix((255, 255, 255), self.col, u)
            for i in range(n):
                a = i * math.pi / 4 + self.g
                l2 = L if i % 2 == 0 else L * .55
                pygame.draw.line(surf, c, (x, y),
                                 (int(x + math.cos(a) * l2), int(y + math.sin(a) * l2)), 2 if u < .5 else 1)
            add_glow(surf, x, y, int(self.size * 1.4), self.col, 1 - u)
        elif k == "glow":
            add_glow(surf, x, y, int(self.size * (1 + u * .4)), self.col, 1 - u)
        elif k == "blood":
            pygame.draw.rect(surf, self.col, (x, y, self.size, self.size))
        elif k == "ember":
            pygame.draw.rect(surf, mix(self.col, (80, 30, 20), u), (x, y, 2, 2))

    def draw_text(self, surf, off):
        u = 1 - self.life / self.max
        x, y = int(self.x + off[0]), int(self.y + off[1])
        sc = 1.0 + max(0.0, .5 - u * 3)
        col = self.col if u < .7 else mix(self.col, (60, 50, 70), (u - .7) / .3)
        if self.size >= 3:
            big_text(surf, self.txt, x, y, sc * .55, col, FONT_XL)
        else:
            big_text(surf, self.txt, x, y, sc * .8, col, FONT_M)


# ===================================================================== IA
class AI:
    LV = {
        "FÁCIL": dict(react=.50, aggr=.45, blk=.30, par=.03, dge=.10, spd=.80,
                      combo=.25, think=.60, sp=.25),
        "NORMAL": dict(react=.30, aggr=.75, blk=.48, par=.15, dge=.22, spd=.95,
                       combo=.50, think=.34, sp=.60),
        "DIFÍCIL": dict(react=.16, aggr=1.0, blk=.66, par=.34, dge=.34, spd=1.05,
                        combo=.80, think=.20, sp=.90),
    }

    def __init__(self, f, o, diff):
        self.f, self.o = f, o
        self.P = self.LV.get(diff, self.LV["NORMAL"])
        self.cool = random.uniform(.5, 1.0)
        self.hold = 0.0
        self.retreat = 0.0
        self.strafe = random.choice((-1, 1))
        self.strafe_t = 0.0
        self.seen = 0
        self.react_t = 0.0
        self.react_pending = False
        self.parry_wait = False
        self.queue = []

    def step(self, dt):
        f, o, P = self.f, self.o, self.P
        if f.locked or f.state in ("ko", "win", "lose"):
            f.move = 0.0
            f.block_want = False
            return
        dx = o.x - f.x
        dist = abs(dx)
        tw = 1 if dx > 0 else -1
        self.cool -= dt
        self.hold -= dt
        self.retreat -= dt
        self.strafe_t -= dt
        if self.strafe_t <= 0:
            self.strafe_t = random.uniform(.5, 1.2)
            self.strafe = random.choice((-1, 0, 0, 1))

        if f.state in ("hit", "stun"):
            self.queue = []
            self.react_pending = False
            self.parry_wait = False
            if random.random() < .02:
                self.retreat = .35

        # reação ao ataque do oponente
        threat = (o.state == "attack" and o.atk is not None and not o.hit_done
                  and dist < o.atk["rng"] + 34)
        if threat and self.seen != o.atk_id:
            self.seen = o.atk_id
            self.react_pending = True
            self.react_t = P["react"] * random.uniform(.55, 1.4)
        if self.react_pending:
            self.react_t -= dt
            if self.react_t <= 0:
                self.react_pending = False
                if o.state == "attack" and not o.hit_done and f.state in ("free", "attack"):
                    r = random.random()
                    if r < P["blk"] and f.state == "free":
                        if random.random() < P["par"] * 2.2:
                            self.parry_wait = True
                        else:
                            self.hold = random.uniform(.35, .7)
                    elif r < P["blk"] + P["dge"] and f.dash_cd <= 0:
                        f.try_dash(-tw if random.random() < .65 else tw)
                        self.queue = []
        if self.parry_wait:
            if o.state == "attack" and o.atk is not None and not o.hit_done:
                if o.st / o.sd >= o.atk["hit"][0] - .075:
                    self.parry_wait = False
                    self.hold = .5
            else:
                self.parry_wait = False
        f.block_want = self.hold > 0

        # fila de ataques (combo)
        if self.queue and not f.block_want:
            ready = f.state == "free" or (f.state == "attack" and f.st / f.sd > .38)
            if ready:
                nxt = self.queue.pop(0)
                if nxt == "light":
                    f.try_light()
                elif nxt == "heavy":
                    f.try_heavy()
                elif nxt == "special":
                    f.try_special()

        # decisão tática
        if f.state == "free" and not self.queue and self.cool <= 0 and self.hold <= 0:
            if dist <= 56:
                self.cool = P["think"] * random.uniform(.7, 1.4)
                r = random.random()
                if f.special >= 100 and dist < 78 and random.random() < P["sp"]:
                    self.queue = ["special"]
                elif r < .10:
                    self.retreat = random.uniform(.25, .5)
                elif r < .10 + .5 * P["aggr"]:
                    n = 1 + (random.random() < P["combo"]) + (random.random() < P["combo"] * .6)
                    self.queue = ["light"] * n
                    if o.blocking and random.random() < .5:
                        self.queue = ["heavy"]
                elif r < .10 + .5 * P["aggr"] + .17:
                    self.queue = ["heavy"]
                else:
                    self.hold = random.uniform(.25, .6)
            else:
                self.cool = .08
                if dist > 70 and random.random() < .012:
                    f.try_jump()

        # movimento
        mv = 0.0
        if f.state == "free":
            if self.retreat > 0:
                mv = -tw * .9
            elif self.hold > 0:
                mv = 0.0
            elif dist > 50:
                mv = tw * P["spd"]
            elif dist < 30:
                mv = -tw * .6
            elif not self.queue:
                mv = self.strafe * .25
        f.move = mv



# ============================================================== FATALITIES
MAG = (255, 0, 255)
FAT_NAMES = {"decap": "DECAPITAÇÃO", "dismember": "DESMEMBRAMENTO",
             "impale": "EMPALAMENTO", "cut_h": "CORTE HORIZONTAL",
             "cut_v": "CORTE VERTICAL", "cut_d": "CORTE DIAGONAL",
             "explode": "EXPLOSÃO", "trophy": "TROFÉU"}
FAT_KINDS = tuple(FAT_NAMES.keys())
K_LIFT = _K((0.0, 17, 37, 0, 6, 18, -10, 3), (1.0, 8, 54, 70, 0, 10, -8, 1))
# tipo: (animação da espada, duração do golpe, ponto (0-1) em que o corte acontece)
FAT_PLAN = {
    "decap": (K_SP, .62, .60), "cut_h": (K_SP, .62, .60),
    "dismember": (K_SP, .62, .60), "trophy": (K_SP, .62, .60),
    "cut_v": (K_HV, .80, .76), "explode": (K_HV, .80, .78),
    "cut_d": (K_L1, .50, .64), "impale": (K_L3, .60, .70),
}
BLOOD_COLS = ((150, 12, 24), (190, 24, 34), (112, 8, 20), (214, 40, 40))


class Piece:
    """Pedaço do corpo (recorte do sprite) com física própria."""

    def __init__(self, img, cx, cy):
        self.img = img
        self._rc = {}
        self.w, self.h = img.get_size()
        self.x, self.y = float(cx), float(cy)
        self.prx = self.pry = 0.0
        self.ang = self.av = 0.0
        self.vx = self.vy = 0.0
        self.mode = "fly"
        self.delay = 0.0
        self.settled = False
        self.bleed = 0.0
        self.bp = (0.0, 0.0)
        self.bn = (0.0, -1.0)
        self.bt = 0.0
        self.floor = FLOOR_Y + random.uniform(2, 9)
        self.sign = 1
        self.av_t = 0.0
        self.attach = None
        self.pooled = False
        self.rest = 0.0

    def center(self):
        a = math.radians(self.ang)
        ca, sa = math.cos(a), math.sin(a)
        vx, vy = -self.prx, -self.pry
        return (self.x + vx * ca + vy * sa, self.y - vx * sa + vy * ca)

    def world(self, rx, ry):
        a = math.radians(self.ang)
        ca, sa = math.cos(a), math.sin(a)
        cx, cy = self.center()
        return (cx + rx * ca + ry * sa, cy - rx * sa + ry * ca)

    def pool(self, A):
        if not self.pooled:
            self.pooled = True
            cx, _ = self.center()
            A.pools.append([cx, self.floor - 1, 3.0, random.uniform(11, 19)])

    def update(self, dt, A):
        if self.bleed > 0:
            self.bleed -= dt
            self.bt -= dt
            if self.bt <= 0:
                self.bt = .06
                px, py = self.world(*self.bp)
                a = math.radians(self.ang)
                ca, sa = math.cos(a), math.sin(a)
                nx = self.bn[0] * ca + self.bn[1] * sa
                ny = -self.bn[0] * sa + self.bn[1] * ca
                k = clamp(self.bleed / 1.2, 0.0, 1.0)
                A.spurt(px, py, nx, ny, 2 + int(3 * k), 60 + 120 * k)
        if self.delay > 0:
            self.delay -= dt
            return
        if self.attach:
            self.x, self.y = self.attach()
            self.ang = math.sin(A.t * 4) * 6
            return
        if self.mode == "topple":
            if not self.settled:
                self.av_t += 420 * dt
                self.ang += self.sign * self.av_t * dt
                if abs(self.ang) >= 90:
                    self.ang = 90.0 * self.sign
                    self.settled = True
                    A.dust(self.x, self.y, 6)
                    A.shake_add(.2)
                    A.snd("land", .9)
                    self.pool(A)
            return
        a = math.radians(self.ang)
        hr = (abs(math.sin(a)) * self.w + abs(math.cos(a)) * self.h) / 2
        if self.settled:
            self.x += self.vx * dt
            self.vx *= math.exp(-8 * dt)
            self.ang = approach(self.ang, self.rest, 360 * dt)
            a = math.radians(self.ang)
            hr = (abs(math.sin(a)) * self.w + abs(math.cos(a)) * self.h) / 2
            cx, cy = self.center()
            self.y += self.floor - (cy + hr)
            return
        self.vy += 620 * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.ang += self.av * dt
        if self.x < 10:
            self.x, self.vx = 10.0, abs(self.vx) * .4
        elif self.x > LOG_W - 10:
            self.x, self.vx = LOG_W - 10.0, -abs(self.vx) * .4
        a = math.radians(self.ang)
        hr = (abs(math.sin(a)) * self.w + abs(math.cos(a)) * self.h) / 2
        cx, cy = self.center()
        if cy + hr > self.floor:
            self.y -= cy + hr - self.floor
            if self.vy > 80:
                self.vy = -self.vy * .30
                self.vx *= .6
                self.av *= .5
                A.blood(cx, self.floor, 6, 0.0, 1.0, 60, 40)
                A.dust(cx, self.floor, 2)
                A.snd("land", .6)
            else:
                self.vy = 0.0
                self.settled = True
                self.rest = round(self.ang / 90.0) * 90.0
                self.pool(A)

    def draw(self, surf):
        img = self.img
        if abs(self.ang) > .5:
            key = int(round(self.ang)) % 360
            img = self._rc.get(key)
            if img is None:
                if len(self._rc) > 90:
                    self._rc.clear()
                img = self._rc[key] = pygame.transform.rotate(self.img, key)
        cx, cy = self.center()
        surf.blit(img, (int(cx - img.get_width() / 2), int(cy - img.get_height() / 2)))


class Fatality:
    def __init__(self, A, kind, vic, win):
        self.A, self.kind, self.v, self.w = A, kind, vic, win
        self.keys, self.D, self.hp_ = FAT_PLAN[kind]
        self.t = 0.0
        self.ts = .30
        self.cut_t = self.ts + self.D * self.hp_
        self.cut = False
        self.done = False
        self.gt = 0.0
        self.end_t = 99.0
        self.win_t = self.cut_t + self.D * (1 - self.hp_) + .6
        self.lifter = kind in ("impale", "trophy")
        self.head = None
        self.thrown = False
        self.bt = 0.0
        dist = 34 if kind == "impale" else 38
        self.x0 = win.x
        self.xt = clamp(vic.x - win.facing * dist, ARENA_L, ARENA_R)
        win.state, win.st = "fatal", 0.0
        win.scripted = True
        win.locked = True
        win.fat_keys = self.keys
        win.fat_p = 0.0
        win.speed = win.vx = 0.0
        win.blocking = False
        vic.facing = -win.facing
        A.snd("fatal", 1.0)
        A.fat_dim = 1.0

    # --------------------------------------------------------------- ajudantes
    def snap_sprite(self):
        v = self.v
        snap = v.snapshot(0.0, True)
        snap["flash"] = False
        tmp = pygame.Surface((120, 100))
        tmp.fill(MAG)
        tmp.set_colorkey(MAG)
        render_knight(tmp, snap, 60 - snap["ox"], 82 - snap["oy"])
        self.src, self.snap = tmp, snap
        self.hip = snap["pc"][0]

    def mk(self, r, erase=None):
        img = pygame.Surface((r[2], r[3]))
        img.fill(MAG)
        img.blit(self.src, (0, 0), pygame.Rect(r[0], r[1], r[2], r[3]))
        if erase and isinstance(erase[0][0], (int, float)):
            erase = [erase]          # um único polígono
        for poly in erase or ():
            pygame.draw.polygon(img, MAG, poly)
        img.set_colorkey(MAG)
        cx = self.snap["ox"] + r[0] + r[2] / 2.0 - 60
        cy = self.snap["oy"] + r[1] + r[3] / 2.0 - 82
        pc = Piece(img, cx, cy)
        self.A.pieces.append(pc)
        return pc

    def pivot(self, pc, relx, rely, wx, wy):
        pc.prx, pc.pry, pc.x, pc.y = relx, rely, wx, wy

    def feet_pivot(self, pc, r):
        self.pivot(pc, 60 - r[0] - r[2] / 2.0, 82 - r[1] - r[3] / 2.0,
                   self.snap["ox"], self.snap["oy"])

    def fly(self, pc, vx, vy, av, bleed=0.0, bp=(0, 0), bn=(0, -1)):
        pc.vx, pc.vy, pc.av = vx, vy, av
        pc.bleed, pc.bp, pc.bn = bleed, bp, bn

    def impact(self, big=1.0):
        A, v, w = self.A, self.v, self.w
        A.hitstop = .15
        A.slow, A.slow_t = .25, 1.0
        A.flash, A.flash_col = .22, (255, 255, 255)
        A.shake_add(.9)
        A.punch = .7
        A.snd("gore", 1.0)
        A.snd("bighit", .8)
        cx, cy = v.x, v.y - 30
        A.blood(cx, cy, int(46 * big), w.facing, 1.4, 240, 120)
        A.sparks(cx, cy, 14, (255, 200, 170), 230)
        A.star(cx, cy, 26, (255, 120, 100))
        w.blood_blade = 6.0

    # ------------------------------------------------------------- os cortes
    def do_decap(self, trophy=False):
        self.snap_sprite()
        d = self.w.facing
        yn = int(82 - self.hip - 18)
        hr = (36, 4, 48, yn - 4)
        br = (24, yn, 76, 88 - yn)
        head = self.mk(hr)
        if trophy:
            self.fly(head, d * 40, -260, -d * 220, 3.0, (0, hr[3] / 2.0), (0, 1))
            head.delay = 0.0
        else:
            self.fly(head, d * random.uniform(40, 110), -random.uniform(230, 290),
                     -d * random.uniform(200, 420), 1.2, (0, hr[3] / 2.0), (0, 1))
        self.head = head
        body = self.mk(br)
        self.feet_pivot(body, br)
        body.mode = "topple"
        body.sign = -d
        body.delay = .6
        body.bleed = 2.4
        body.bp, body.bn = (0, -br[3] / 2.0), (0, -1)
        self.v.hidden = True
        self.impact()

    def do_trophy(self):
        self.do_decap(True)

    def do_cut_h(self):
        self.snap_sprite()
        d = self.w.facing
        yw = int(82 - self.hip - 9)              # altura da cintura no sprite
        ru = (24, 4, 76, yw)                      # metade de cima (recorte justo)
        up = self.mk(ru, [(0, yw), (76, yw - 8), (76, yw + 1), (0, yw + 1)])
        self.fly(up, d * 75, -80, -d * 150, 1.5, (0, yw / 2.0), (0, 1))
        rl = (24, yw - 4, 76, 88 - (yw - 4))      # metade de baixo
        lo = self.mk(rl, [(0, 0), (76, 0), (0, 8)])
        self.feet_pivot(lo, rl)
        lo.mode = "topple"
        lo.sign = -d
        lo.delay = .7
        lo.bleed = 2.4
        lo.bp, lo.bn = (0, -rl[3] / 2.0 + 4), (0, -1)
        self.v.hidden = True
        self.impact()

    def do_cut_v(self):
        self.snap_sprite()
        sn = self.snap
        rl = (24, 4, 36, 84)
        rr = (60, 4, 40, 84)
        left = self.mk(rl)
        self.pivot(left, -rl[2] / 2.0, rl[3] / 2.0, sn["ox"] + rl[0] - 60 - 1, sn["oy"] + 6)
        left.mode, left.sign, left.delay = "topple", 1, .05
        left.bleed, left.bp, left.bn = 2.2, (rl[2] / 2.0, 0), (1, 0)
        right = self.mk(rr)
        self.pivot(right, rr[2] / 2.0, rr[3] / 2.0, sn["ox"] + rr[0] + rr[2] - 60 + 1, sn["oy"] + 6)
        right.mode, right.sign, right.delay = "topple", -1, .18
        right.bleed, right.bp, right.bn = 2.2, (-rr[2] / 2.0, 0), (-1, 0)
        self.v.hidden = True
        self.impact()
        self.A.blood(sn["ox"], sn["oy"] - 30, 20, 0.0, .3, 120, 220)

    def do_cut_d(self):
        self.snap_sprite()
        d = self.w.facing
        w_, h_ = 76, 84
        R = (24, 4, w_, h_)
        if d > 0:
            e_front = [(0, 0), (0, h_), (w_, h_)]
            e_back = [(0, 0), (w_, 0), (w_, h_)]
        else:
            e_front = [(w_, 0), (w_, h_), (0, h_)]
            e_back = [(w_, 0), (0, 0), (0, h_)]
        front = self.mk(R, e_front)
        self.fly(front, d * 95, -85, -d * 170, 1.6, (0, 0), (0, 1))
        back = self.mk(R, e_back)
        self.fly(back, -d * 10, -25, d * 45, 1.6, (0, 0), (0, -1))
        self.v.hidden = True
        self.impact()

    def do_dismember(self, explode=False):
        self.snap_sprite()
        d = self.w.facing
        f = self.v.facing
        hip = self.hip
        yn = int(82 - hip - 18)
        yh = int(82 - hip + 2)

        def side(fwd, a, b):
            if (f > 0) == fwd:
                return 60 + a, b - a
            return 60 - b, b - a
        sp = 1.9 if explode else 1.0
        head = self.mk((36, 4, 48, yn - 4))
        self.fly(head, d * random.uniform(40, 110) * sp, -random.uniform(240, 300),
                 random.uniform(-400, 400), 1.0, (0, (yn - 4) / 2.0), (0, 1))
        torso = self.mk((51, yn, 18, yh - yn))
        self.fly(torso, d * 30 * sp, -90 * sp, random.uniform(-120, 120), 1.6,
                 (0, -(yh - yn) / 2.0), (0, -1))
        x, w_ = side(True, 9, 40)
        armf = self.mk((x, yn, w_, yh - yn))
        self.fly(armf, d * 140 * sp, -130 * sp, d * -330 * sp, .9, (0, 0), (-f, 0))
        x, w_ = side(False, 9, 26)
        armb = self.mk((x, yn, w_, yh - yn))
        self.fly(armb, -d * 70 * sp, -110 * sp, d * 290 * sp, .9, (0, 0), (f, 0))
        x, w_ = side(True, 0, 34)
        legf = self.mk((x, yh, w_, 88 - yh))
        self.fly(legf, d * 80 * sp, -100 * sp, -d * 200 * sp, .9, (0, -(88 - yh) / 2.0), (0, -1))
        x, w_ = side(False, 0, 26)
        legb = self.mk((x, yh, w_, 88 - yh))
        self.fly(legb, -d * 60 * sp, -80 * sp, d * 160 * sp, .9, (0, -(88 - yh) / 2.0), (0, -1))
        self.v.hidden = True
        self.impact(1.3 if explode else 1.0)
        if explode:
            A = self.A
            cx, cy = self.snap["ox"], self.snap["oy"] - 28
            A.blood(cx, cy, 70, 0.0, 3.0, 300, 260)
            for _ in range(26):
                a = random.random() * math.tau
                sp2 = random.uniform(60, 300)
                A.fx.append(FX("sq", cx, cy, math.cos(a) * sp2, math.sin(a) * sp2 - 60,
                               random.uniform(.5, 1.1), random.choice(BLOOD_COLS),
                               random.choice((2, 3, 4)), 0, 420))
            A.ring(cx, cy, 80, (255, 120, 100), 1.0, .5, 6)
            A.flash, A.flash_col = .3, (255, 200, 180)

    def do_explode(self):
        self.do_dismember(True)

    def do_impale(self):
        v, w, A = self.v, self.w, self.A
        v.state, v.st, v.sd = "fatal", 0.0, 999.0
        v.limp = True
        v.scripted = True
        v.vx = 0.0
        v.vz = 0.0
        A.hitstop = .15
        A.slow, A.slow_t = .3, .8
        A.punch = .6
        A.flash, A.flash_col = .2, (255, 255, 255)
        A.shake_add(.8)
        A.snd("gore", 1.0)
        A.blood(v.x, v.y - 26, 40, w.facing, 1.0, 200, 100)
        A.star(v.x, v.y - 26, 22, (255, 120, 100))
        w.blood_blade = 6.0
        self.lift_start = self.cut_t + .15
        self.throw_t = self.cut_t + 1.9
        self.end_t = self.throw_t + 1.4

    # ------------------------------------------------------------------ câmera
    FOCUS_H = {"decap": 44, "trophy": 44, "cut_h": 27, "cut_v": 32, "cut_d": 32,
               "dismember": 32, "explode": 30, "impale": 28}

    def _pieces_center(self):
        ps = self.A.pieces
        if not ps:
            return (self.v.x, FLOOR_Y - 30)
        cs = [p.center() for p in ps]
        return (sum(c[0] for c in cs) / len(cs), sum(c[1] for c in cs) / len(cs))

    def cam_target(self):
        """(zoom, foco x, foco y) da cena de fatality em cada momento."""
        t, k, w, v = self.t, self.kind, self.w, self.v
        mid = (w.x + v.x) / 2.0
        fh = FLOOR_Y - self.FOCUS_H[k]
        vx = self.snap["ox"] if self.cut and hasattr(self, "snap") else v.x
        neutral = (1.0, LOG_W / 2.0, LOG_H / 2.0)
        if t >= self.end_t:
            return neutral
        if not self.cut:
            if t < self.ts:                       # aproximação
                u = smooth(t / self.ts)
                return (lerp(1.0, 1.7, u), mid, FLOOR_Y - 38)
            u = smooth((t - self.ts) / max(.01, self.cut_t - self.ts))
            return (lerp(1.7, 2.7, u), lerp(mid, vx, u), fh)
        tt = t - self.cut_t
        if k in ("decap", "trophy"):
            hd = self.head
            if k == "trophy" and hd is not None and hd.attach is not None:
                tip = self._tip(w) or (w.x, w.y - 50)
                tgt = (2.4, tip[0], tip[1] + 6)
            elif hd is not None and not hd.settled and tt < 1.3:
                c = hd.center()
                tgt = (2.2, c[0], c[1])
            elif k == "decap":
                tgt = (2.2, vx, FLOOR_Y - 20)
            else:
                tgt = (2.2, vx, FLOOR_Y - 40)
        elif k in ("cut_h", "cut_d"):
            c = self._pieces_center()
            tgt = (2.1, c[0], c[1])
        elif k == "cut_v":
            tgt = (2.0, vx, FLOOR_Y - 36)
        elif k == "dismember":
            c = self._pieces_center()
            tgt = (1.8, c[0], min(c[1], FLOOR_Y - 20))
        elif k == "explode":
            tgt = (1.5, vx, FLOOR_Y - 42)
        else:                                      # impale
            if self.thrown:
                tgt = (1.8, v.x, v.y - v.z - 30)
            else:
                tgt = (2.3, v.x, v.y - v.z - 30)
        # volta ao enquadramento normal no final
        fade = clamp((self.end_t - t) / .8, 0.0, 1.0)
        return (lerp(neutral[0], tgt[0], fade), lerp(neutral[1], tgt[1], fade),
                lerp(neutral[2], tgt[2], fade))

    # ------------------------------------------------------------- atualização
    def update(self, dt):
        A, w, v = self.A, self.w, self.v
        self.t += dt
        t = self.t
        if t < self.ts:
            w.x = lerp(self.x0, self.xt, smooth(t / self.ts))
            self.gt -= dt
            if self.gt <= 0:
                self.gt = .03
                A.add_ghost(w)
        if not self.cut or not self.lifter:
            w.fat_keys = self.keys
            w.fat_p = clamp((t - self.ts) / self.D, 0.0, 1.0)
        if not self.cut and w.fat_p >= self.hp_ and t >= self.ts:
            self.cut = True
            getattr(self, "do_" + self.kind)()
            if self.kind != "impale":
                self.end_t = self.cut_t + (3.4 if self.kind == "trophy" else 2.8)
        if self.cut:
            if self.kind == "trophy":
                tt = t - (self.cut_t + .5)
                if tt >= 0:
                    w.fat_keys = K_LIFT
                    w.fat_p = clamp(tt / .5, 0.0, 1.0)
                    if self.head and self.head.attach is None:
                        self.head.attach = self._head_pos
                        self.head.settled = False
                        self.head.bleed = 2.4
                        A.snd("land", .5)
            elif self.kind == "impale":
                self._impale_step(dt)
            if (not self.lifter and w.state == "fatal" and t >= self.win_t):
                w.state, w.st = "win", 0.0
                w.scripted = False
                w.fat_keys = None
        if t >= self.end_t and not self.done:
            self.done = True
            if w.state == "fatal":
                w.state, w.st = "win", 0.0
                w.scripted = False
                w.fat_keys = None

    def _tip(self, f):
        """Ponta da espada calculada pela pose da simulação (e não pela tela),
        para que os dois jogadores online façam o mesmo fatality."""
        snap = f.snapshot(0.0)
        return render_knight(self.A.tip_scratch, snap, 0, 0)[1]

    def _head_pos(self):
        tip = self._tip(self.w)
        if tip is None:
            return (self.w.x, self.w.y - 40)
        return (tip[0] + self.w.facing * 1, tip[1] - 5)

    def _impale_step(self, dt):
        A, w, v = self.A, self.w, self.v
        t = self.t
        if not self.thrown:
            if t >= self.lift_start:
                w.fat_keys = K_LIFT
                w.fat_p = clamp((t - self.lift_start) / .7, 0.0, 1.0)
            tip = self._tip(w)
            if tip:
                v.x = clamp(tip[0] - w.facing * 4, ARENA_L, ARENA_R)
                v.z = max(0.0, FLOOR_Y - (tip[1] + 25))
            self.bt -= dt
            if self.bt <= 0:
                self.bt = .05
                A.blood(v.x, v.y - v.z - 22, 2, 0.0, .4, 35, 10)
            if t >= self.throw_t:
                self.thrown = True
                v.scripted = False
                v.limp = False
                v.state, v.st, v.sd = "ko", 0.0, 999.0
                v.vx = w.facing * 310
                v.vz = 150
                v.bounced = False
                A.blood(v.x, v.y - v.z - 22, 36, w.facing, 1.2, 220, 120)
                A.snd("bighit", 1.0)
                A.shake_add(.5)
                w.state, w.st = "win", 0.0
                w.scripted = False
                w.fat_keys = None


# =================================================================== ARENA
class Arena:
    def __init__(self, diff="NORMAL", demo=False, seed=None, online=False):
        self.diff = diff
        self.demo = demo
        self.bg = static_asset("bg", Background)
        self.vig = static_asset("vig", make_vignette)
        self.shadows = static_asset("shadows", make_shadows)
        self.ghost_tmp = pygame.Surface((120, 110), pygame.SRCALPHA)
        self.ov = pygame.Surface((LOG_W, LOG_H)).convert()
        self.zoom_buf = pygame.Surface((LOG_W, LOG_H)).convert()
        self.online = online
        self.rng = random.Random(seed) if seed is not None else None
        self.tip_scratch = pygame.Surface((LOG_W, LOG_H))
        self.t = 0.0
        self.shake = 0.0
        self.hitstop = 0.0
        self.slow = 1.0
        self.slow_t = 0.0
        self.flash = 0.0
        self.flash_col = (255, 255, 255)
        self.cheer = 0.0
        self.camx = 0.0
        self.demo_t = 0.0
        self.stain = pygame.Surface((LOG_W, 82), pygame.SRCALPHA)
        self.pools = []
        self.pieces = []
        self.decisive = [False, False]
        self.finish = None
        self.fat = None
        self.fat_dim = 0.0
        self.cam_z, self.cam_x, self.cam_y = 1.0, LOG_W / 2.0, LOG_H / 2.0
        self.punch = 0.0
        self.bars = 0.0
        self.reset_round()

    def reset_round(self):
        self.p = Fighter(150, 1, PAL_P, rng=self.rng)
        self.b = Fighter(330, -1, PAL_B, bot=not self.online, rng=self.rng)
        self.ai_b = None if self.online else AI(self.b, self.p, self.diff)
        self.ai_p = AI(self.p, self.b, self.diff) if self.demo else None
        self.fx = []
        self.ghosts = []
        self.shake = 0.0
        self.hitstop = 0.0
        self.slow = 1.0
        self.slow_t = 0.0
        self.demo_t = 0.0
        self.pieces = []
        self.finish = None
        self.fat = None
        self.fat_dim = 0.0
        self.punch = 0.0
        self.decisive = [False, False]
        if self.demo:
            self.stain.fill((0, 0, 0, 0))
            self.pools = []

    # --------------------------------------------------------------- helpers
    def snd(self, name, vol=1.0):
        if not self.demo:
            SFX.play(name, vol)

    def shake_add(self, v):
        self.shake = min(1.0, self.shake + v)

    def dust(self, x, y, n=4):
        for _ in range(n):
            self.fx.append(FX("dust", x + random.uniform(-6, 6), y + random.uniform(-1, 2),
                              random.uniform(-40, 40), random.uniform(-22, -4),
                              random.uniform(.3, .55), (170, 152, 146),
                              random.uniform(2, 3), 0, random.uniform(5, 8)))

    def sparks(self, x, y, n, col, speed=150, g=260):
        for _ in range(n):
            a = random.random() * math.tau
            sp = random.uniform(speed * .3, speed)
            self.fx.append(FX("spark", x, y, math.cos(a) * sp, math.sin(a) * sp - 30,
                              random.uniform(.2, .45), col, 1, 0, g))
        for _ in range(max(1, n // 3)):
            a = random.random() * math.tau
            sp = random.uniform(20, speed * .6)
            self.fx.append(FX("sq", x, y, math.cos(a) * sp, math.sin(a) * sp - 20,
                              random.uniform(.25, .5), col, random.choice((2, 3)), 0, 200))

    def ring(self, x, y, r2, col, sq=1.0, life=.35, r1=3):
        self.fx.append(FX("ring", x, y, 0, 0, life, col, r1, 0, r2, sq))

    def star(self, x, y, size, col):
        self.fx.append(FX("star", x, y, 0, 0, .16, col, size, random.random() * 1.5))

    def popup(self, x, y, txt, col, big=False):
        self.fx.append(FX("text", x, y, 0, -60 if not big else -34, .9 if not big else 1.1,
                          col, 3 if big else 1, txt))

    def add_ghost(self, f):
        self.ghosts.append([f.snapshot(0.0, True), .26, .26])
        if len(self.ghosts) > 6:
            self.ghosts.pop(0)

    def blood(self, x, y, n, dirx=0.0, spread=1.0, speed=150.0, up=80.0):
        if len(self.fx) > 620:
            return
        for _ in range(n):
            vx = dirx * speed * random.uniform(.25, 1.0) + random.uniform(-70, 70) * spread
            vy = -random.uniform(0, up) - random.uniform(0, speed * .35)
            self.fx.append(FX("blood", x + random.uniform(-3, 3), y + random.uniform(-3, 3),
                              vx, vy, 2.5, random.choice(BLOOD_COLS),
                              random.choice((1, 1, 2, 2, 3)), 430,
                              max(y + 2, FLOOR_Y + random.uniform(-2, 28))))

    def spurt(self, x, y, nx, ny, n, speed):
        if len(self.fx) > 620:
            return
        for _ in range(n):
            vx = nx * speed * random.uniform(.5, 1.1) + random.uniform(-35, 35)
            vy = ny * speed * random.uniform(.5, 1.1) + random.uniform(-35, 15)
            self.fx.append(FX("blood", x, y, vx, vy, 2.5, random.choice(BLOOD_COLS),
                              random.choice((1, 2, 2, 3)), 430,
                              max(y + 2, FLOOR_Y + random.uniform(-2, 28))))

    def add_stain(self, x, y, size):
        w = int(size * 2 + random.randint(1, 3))
        h = max(1, w // 3)
        col = random.choice(((120, 10, 22, 215), (150, 14, 26, 200), (96, 8, 18, 220)))
        pygame.draw.ellipse(self.stain, col, (int(x - w / 2), int(y - 190 - h / 2), w, h))

    def fin_start(self, b, a):
        self.finish = (b, a)
        b.state, b.st, b.sd = "stun", 0.0, 999.0
        b.invuln = 999.0
        b.locked = True
        b.blocking = False
        b.hp = 0.0
        b.vx = a.facing * 140
        if a.bot:
            a.locked = True
        self.hitstop = .22
        self.punch = .25
        self.slow, self.slow_t = .3, .7
        self.flash, self.flash_col = .2, (255, 120, 100)
        self.shake_add(.6)
        self.snd("bighit", 1.0)
        self.blood(b.x, b.y - 30, 30, a.facing, 1.2, 200, 100)

    def fin_cancel(self):
        if self.finish:
            b, a = self.finish
            self.finish = None
            b.invuln = 0.0
            self.ko(b, a)

    def fat_start(self, kind=None):
        if not self.finish:
            return
        b, a = self.finish
        self.finish = None
        self.fat = Fatality(self, kind or (self.rng or random).choice(FAT_KINDS), b, a)

    def special_fx(self, f):
        self.snd("special", 1.0)
        self.flash = max(self.flash, .18)
        self.flash_col = (255, 220, 140)
        self.ring(f.x, f.y - 30, 60, GOLD_L, .6, .5, 6)
        self.sparks(f.x, f.y - 30, 18, GOLD_L, 170)
        self.shake_add(.25)

    def slam(self, f):
        x = f.x + f.facing * 46
        self.ring(x, f.y, 52, (210, 190, 160), .22, .4, 4)
        self.dust(x, f.y, 9)
        self.sparks(x, f.y - 2, 8, GOLD_L, 120)
        self.shake_add(.25)
        self.snd("land", 1.0)

    def wall_hit(self, f, side):
        self.dust(f.x, f.y - 6, 6)
        self.shake_add(.2)
        self.snd("land", .8)

    # ------------------------------------------------------------- combate
    def resolve(self):
        for a, b in ((self.p, self.b), (self.b, self.p)):
            if a.state != "attack" or a.hit_done or a.atk is None:
                continue
            at = a.atk
            p = a.st / a.sd
            if not (at["hit"][0] <= p <= at["hit"][1]):
                continue
            dxf = (b.x - a.x) * a.facing
            if dxf < -14 or dxf > at["rng"]:
                continue
            dz = abs(a.z - b.z)
            if dz > (66 if a.atk_key == "air" else 36):
                continue
            if b.invuln > 0 or b.state == "ko":
                continue
            self.apply_hit(a, b, at)

    def apply_hit(self, a, b, at):
        a.hit_done = True
        face = a.facing
        cx = b.x - face * 6
        cy = b.y - b.z - 30 + random.uniform(-8, 8)
        guarded = (b.state == "free" and b.blocking and not at.get("unblock")
                   and b.facing == -face)
        if guarded and b.block_t <= PARRY_WIN:
            self.parry(a, b, cx, cy)
        elif guarded:
            self.block(a, b, at, cx, cy)
        else:
            self.hurt(a, b, at, cx, cy)

    def parry(self, a, b, cx, cy):
        a.stun(.75)
        a.vx = -a.facing * 160
        a.hit_done = True
        b.parries += 1
        b.special = min(100.0, b.special + 20)
        b.guard = min(100.0, b.guard + 30)
        b.invuln = .3
        b.shield_t = .3
        self.hitstop = .17
        self.slow, self.slow_t = .35, .3
        self.flash, self.flash_col = .16, (200, 235, 255)
        self.ring(cx, cy, 44, CYAN, 1.0, .4, 4)
        self.ring(cx, cy, 26, WHITE, 1.0, .3, 2)
        self.star(cx, cy, 24, CYAN)
        self.sparks(cx, cy, 20, (210, 240, 255), 190)
        self.popup(b.x, b.y - 92, "PARRY!", CYAN, True)
        self.snd("parry", 1.0)
        self.shake_add(.2)
        self.cheer = 1.2

    def block(self, a, b, at, cx, cy):
        b.hp = max(1.0, b.hp - at["dmg"] * .08)
        b.guard -= at["gd"]
        b.vx += a.facing * at["kb"] * .45
        a.vx -= a.facing * 70
        b.shield_t = .14
        b.special = min(100.0, b.special + 4)
        a.special = min(100.0, a.special + 2)
        self.hitstop = .05
        self.sparks(cx + a.facing * 6, cy, 12, GOLD_L, 150)
        self.star(cx + a.facing * 4, cy, 13, GOLD_L)
        self.ring(cx, cy, 16, GOLD_L, 1.0, .2, 2)
        self.snd("block", .9)
        self.shake_add(.12)
        if b.guard <= 0:
            b.guard = 0
            b.stun(1.1)
            b.vx = a.facing * 120
            self.popup(b.x, b.y - 92, "GUARD BREAK!", (255, 140, 90), True)
            self.sparks(b.x, b.y - 32, 24, (255, 170, 110), 200)
            self.ring(b.x, b.y - 32, 40, (255, 150, 90), 1.0, .4, 4)
            self.snd("gbreak", 1.0)
            self.hitstop = .12
            self.shake_add(.35)
            self.flash, self.flash_col = .1, (255, 190, 140)

    def hurt(self, a, b, at, cx, cy):
        dmg = at["dmg"]
        b.hp = max(0.0, b.hp - dmg)
        a.dmg_dealt += dmg
        a.hits += 1
        a.combo += 1
        a.combo_t = 1.6
        a.max_combo = max(a.max_combo, a.combo)
        a.special = min(100.0, a.special + dmg * 1.1)
        b.special = min(100.0, b.special + dmg * .55)
        b.combo = 0
        b.hurt(at, a.facing)
        big = at.get("big", False)
        self.sparks(cx, cy, 16 if big else 10, (255, 240, 200), 210 if big else 150)
        self.sparks(cx, cy, 8 if big else 4, (255, 120, 90), 140)
        self.star(cx, cy, 20 if big else 13, GOLD_L)
        if big:
            self.ring(cx, cy, 34, (255, 230, 190), 1.0, .3, 3)
        self.popup(b.x + random.uniform(-6, 6), b.y - 78, str(int(dmg)),
                   (255, 236, 170) if big else WHITE)
        self.snd("bighit" if big else "hit", 1.0)
        self.blood(cx, cy, 9 + int(dmg * .9), a.facing, 1.0, 150 + dmg * 4, 70)
        a.blood_blade = 4.0
        self.hitstop = at["hs"]
        self.shake_add(at["shake"])
        if a.combo >= 3:
            self.cheer = max(self.cheer, 1.0)
        if b.hp <= 0:
            idx = 0 if a is self.p else 1
            if self.decisive[idx] and not self.demo:
                self.fin_start(b, a)
            else:
                self.ko(b, a)

    def ko(self, b, a):
        b.state = "ko"
        b.st = 0.0
        b.sd = 99.0
        b.vx = a.facing * 280
        b.vz = 220
        b.bounced = False
        b.atk = None
        self.hitstop = .30
        self.slow, self.slow_t = .28, 1.5
        self.flash, self.flash_col = .3, (255, 255, 255)
        self.shake_add(1.0)
        self.snd("ko", 1.0)
        self.cheer = 3.0
        self.ring(b.x, b.y - 30, 90, (255, 240, 200), 1.0, .5, 6)
        self.sparks(b.x, b.y - 30, 40, (255, 230, 170), 280)
        self.blood(b.x, b.y - 30, 40, a.facing, 1.4, 240, 120)

    # ------------------------------------------------------------ atualização
    def update(self, dt):
        self.t += dt
        real = dt
        if self.slow_t > 0:
            self.slow_t -= real
            dt = dt * self.slow
        else:
            self.slow = 1.0
        self.shake = max(0.0, self.shake - real * 2.4)
        self.flash = max(0.0, self.flash - real)
        self.cheer = max(0.0, self.cheer - real)
        p, b = self.p, self.b

        # câmera cinematográfica (fatality) / aproximação no "finish him"
        tz, tx, ty, tb = 1.0, LOG_W / 2.0, LOG_H / 2.0, 0.0
        if self.fat is not None:
            tz, tx, ty = self.fat.cam_target()
            tb = 0.0 if self.fat.done else 1.0
        elif self.finish and not self.demo:
            fb, fa = self.finish
            tz, tx, ty = 1.35, (fa.x + fb.x) / 2.0, FLOOR_Y - 36
        k = 1 - math.exp(-8 * real)
        self.cam_z += (tz - self.cam_z) * k
        self.cam_x += (tx - self.cam_x) * k
        self.cam_y += (ty - self.cam_y) * k
        self.bars += (tb - self.bars) * min(1.0, 4 * real)
        self.punch = max(0.0, self.punch - real * 2.4)

        if self.hitstop > 0:
            self.hitstop -= real
            for f in self.fx:
                f.update(dt * .25)
            self.fx = [f for f in self.fx if f.life > 0]
            return

        if self.demo:
            self.ai_p.step(dt)
            self.ai_b.step(dt)
            if p.state == "ko" or b.state == "ko":
                self.demo_t += real
                if self.demo_t > 2.4:
                    self.reset_round()
                    return
        elif self.ai_b is not None:
            self.ai_b.step(dt)

        for f, o in ((p, b), (b, p)):
            if f.state in ("free", "hit", "stun", "win", "lose") and not (
                    f.state == "free" and f.z > 30):
                f.facing = 1 if o.x > f.x else -1
            f.update(dt, self)

        # separação dos corpos
        if (p.state != "ko" and b.state != "ko" and p.state != "dash"
                and b.state != "dash" and abs(p.z - b.z) < 22):
            d = b.x - p.x
            if abs(d) < 24:
                push = (24 - abs(d)) / 2.0
                s = 1 if d >= 0 else -1
                p.x -= s * push
                b.x += s * push
                p.x = clamp(p.x, ARENA_L, ARENA_R)
                b.x = clamp(b.x, ARENA_L, ARENA_R)
        self.resolve()
        if self.fat:
            self.fat.update(dt)
        for pc in self.pieces:
            pc.update(dt, self)
        # lâmina ensanguentada pinga durante o golpe
        for f in (p, b):
            if (f.blood_blade > 0 and f.tip and f.state == "attack"
                    and random.random() < .6):
                self.blood(f.tip[0], f.tip[1], 1, f.facing, .6, 70, 10)
        for pl in self.pools:
            if pl[2] < pl[3]:
                pl[2] += dt * 7
                r = int(pl[2])
                pygame.draw.ellipse(self.stain, (110, 10, 22, 175),
                                    (int(pl[0] - r), int(pl[1] - 190 - r * .28),
                                     2 * r, max(2, int(r * .56))))

        # trilhas das espadas / ghosts
        for g in self.ghosts:
            g[1] -= dt
        self.ghosts = [g for g in self.ghosts if g[1] > 0]
        for f in self.fx:
            f.update(dt)
            if f.k == "blood" and f.y >= f.r2 and f.life > 0:
                self.add_stain(f.x, f.y, f.size)
                f.life = 0
        self.fx = [f for f in self.fx if f.life > 0]
        self.fat_dim = max(0.0, self.fat_dim - real * .25) if not self.fat else 1.0
        target = ((p.x + b.x) / 2 - LOG_W / 2) * .9
        self.camx += (target - self.camx) * min(1.0, 5 * real)

    # ---------------------------------------------------------------- desenho
    def draw(self, dest):
        off = (0, 0)
        if self.shake > 0:
            a = self.shake * self.shake * 6.0
            off = (int(random.uniform(-a, a)), int(random.uniform(-a, a)))
        surf = world
        t = self.t
        self.bg.draw(surf, self.camx, t, self.cheer)
        surf.blit(self.stain, (0, 190))
        fighters = sorted((self.p, self.b),
                          key=lambda f: 1 if (f.state == "attack" or (
                              f.state == "fatal" and not f.limp)) else 0)
        fighters = [f for f in fighters if not f.hidden]
        # sombras
        for f in [f for f in (self.p, self.b) if not f.hidden]:
            idx = min(4, int(f.z / 14))
            sh = self.shadows[idx]
            lying = 1.35 if f.state == "ko" else 1.0
            surf.blit(sh, (int(f.x - sh.get_width() / 2 * lying), int(f.y - 2)))
        # ghosts (esquiva / especial)
        for snap, life, mx in self.ghosts:
            tmp = self.ghost_tmp
            tmp.fill((0, 0, 0, 0))
            render_knight(tmp, snap, 60 - snap["ox"], 90 - snap["oy"])
            tmp.fill((30, 60, 100, 0), special_flags=pygame.BLEND_RGB_ADD)
            tmp.set_alpha(int(150 * life / mx))
            surf.blit(tmp, (int(snap["ox"]) - 60, int(snap["oy"]) - 90))
        # aura do especial pronto
        for f in (self.p, self.b):
            if f.special >= 100 and f.state not in ("ko",):
                k = .45 + .2 * math.sin(t * 8)
                add_glow(surf, f.x, f.y - f.z - 28, 30, (90, 64, 14), k)
        for f in fighters:
            hx = 0
            if self.hitstop > 0 and f.state in ("hit", "stun"):
                hx = random.choice((-1, 1))
            snap = f.snapshot(f.sword_glow())
            hand, tip = render_knight(surf, snap, hx, 0)
            f.tip = tip
            # rastro da espada
            swinging = False
            if f.state == "attack" and f.atk:
                p = f.st / f.sd
                swinging = f.atk["hit"][0] - .2 < p < f.atk["hit"][1] + .12
            if swinging:
                if not f.trail or abs(f.trail[-1][1][0] - tip[0]) + abs(f.trail[-1][1][1] - tip[1]) > 1:
                    f.trail.append((hand, tip))
                    f.trail = f.trail[-9:]
            elif f.trail:
                f.trail.pop(0)
            if len(f.trail) > 1:
                n = len(f.trail)
                sp = f.atk_key == "sp"
                cold = (255, 190, 90) if sp else (90, 130, 190)
                hot = (255, 240, 190) if sp else (240, 248, 255)
                for i in range(n - 1):
                    h0, t0 = f.trail[i]
                    h1, t1 = f.trail[i + 1]
                    fr = (i + 1) / n
                    s0 = (h0[0] + (t0[0] - h0[0]) * .45, h0[1] + (t0[1] - h0[1]) * .45)
                    s1 = (h1[0] + (t1[0] - h1[0]) * .45, h1[1] + (t1[1] - h1[1]) * .45)
                    pygame.draw.polygon(surf, mix(cold, hot, fr),
                                        [s0, t0, t1, s1])
            # brilho do escudo ao bloquear
            if f.shield_t > 0:
                sx = f.x + f.facing * 12
                add_glow(surf, sx, f.y - 30, 24, (120, 100, 40), f.shield_t / .14)
            # estrelinhas de atordoamento
            if f.state == "stun":
                for i in range(3):
                    a = self.t * 7 + i * 2.1
                    sx = f.x + math.cos(a) * 11
                    sy = f.y - f.z - 62 + math.sin(a) * 3
                    pygame.draw.rect(surf, GOLD_L, (int(sx), int(sy), 3, 3))
                    pygame.draw.rect(surf, WHITE, (int(sx) + 1, int(sy) + 1, 1, 1))
        for pc in self.pieces:
            pc.draw(surf)
        for fx in self.fx:
            if fx.k != "text":
                fx.draw(surf, (0, 0))
        self.bg.draw_fg(surf, self.camx)
        for fx in self.fx:
            if fx.k == "text":
                fx.draw_text(surf, (0, 0))
        surf.blit(self.vig, (0, 0))
        # pulso vermelho quando a vida está baixa
        low = min(self.p.hp, 100) if not self.demo else 100
        if 0 < low < 28:
            k = (.5 + .5 * math.sin(self.t * 7)) * (1 - low / 28.0)
            self.low_overlay(surf, k)
        if self.fat_dim > 0:
            fill_alpha(surf, self.ov, (60, 0, 8), 70 * self.fat_dim)
        if self.flash > 0:
            self.flash_overlay(surf)
        z = self.cam_z + self.punch
        if z > 1.02:
            w_ = max(40, int(round(LOG_W / z)))
            h_ = max(23, int(round(LOG_H / z)))
            x_ = int(clamp(self.cam_x - w_ / 2.0, 0, LOG_W - w_))
            y_ = int(clamp(self.cam_y - h_ / 2.0, 0, LOG_H - h_))
            sub = surf.subsurface(pygame.Rect(x_, y_, w_, h_))
            dest.fill((10, 8, 16))
            pygame.transform.scale(sub, (LOG_W, LOG_H), self.zoom_buf)
            dest.blit(self.zoom_buf, off)
        else:
            dest.fill((10, 8, 16))
            dest.blit(surf, off)
        if self.bars > .01:                     # barras de cinema
            bh = int(26 * self.bars)
            pygame.draw.rect(dest, (0, 0, 0), (0, 0, LOG_W, bh))
            pygame.draw.rect(dest, (0, 0, 0), (0, LOG_H - bh, LOG_W, bh))

    def low_overlay(self, surf, k):
        fill_alpha(surf, self.ov, (200, 20, 40), 46 * k)

    def flash_overlay(self, surf):
        fill_alpha(surf, self.ov, self.flash_col, clamp(self.flash * 480, 0, 190))


# ================================================================ CONTROLES
TOUCH = {
    "left": (32, 236, 21), "right": (84, 236, 21), "jump": (58, 192, 16),
    "light": (438, 234, 21), "heavy": (394, 240, 17), "block": (396, 198, 16),
    "dash": (350, 232, 14), "special": (438, 192, 15),
}
TOUCH_COL = {
    "left": (90, 112, 148), "right": (90, 112, 148), "jump": (84, 140, 112),
    "light": (186, 100, 72), "heavy": (206, 126, 58), "block": (70, 132, 172),
    "dash": (112, 122, 154), "special": (226, 172, 60),
}
TOUCH_LABEL = {"light": "ATK", "heavy": "HVY", "block": "DEF",
               "dash": "DASH", "special": "SP"}
HOLD = ("left", "right", "block")
PAUSE_RECT = pygame.Rect(446, 36, 26, 20)

_btn_cache = {}


def touch_surf(name, pressed, ready):
    key = (name, pressed, ready)
    s = _btn_cache.get(key)
    if s is not None:
        return s
    cx, cy, r = TOUCH[name]
    s = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
    col = TOUCH_COL[name]
    c = (r + 1, r + 1)
    a = 170 if pressed else 84
    if name == "special" and ready:
        a = 200
        col = GOLD_L
    pygame.draw.circle(s, (12, 10, 20, 150), c, r)
    pygame.draw.circle(s, col + (a,), c, r - 2)
    pygame.draw.circle(s, (255, 255, 255, 170 if pressed else 95), c, r, 2)
    ink = (255, 255, 255, 235)
    if name in ("left", "right", "jump"):
        k = r * .42
        if name == "left":
            pts = [(c[0] - k, c[1]), (c[0] + k * .6, c[1] - k), (c[0] + k * .6, c[1] + k)]
        elif name == "right":
            pts = [(c[0] + k, c[1]), (c[0] - k * .6, c[1] - k), (c[0] - k * .6, c[1] + k)]
        else:
            pts = [(c[0], c[1] - k), (c[0] - k, c[1] + k * .6), (c[0] + k, c[1] + k * .6)]
        pygame.draw.polygon(s, ink, pts)
    else:
        img = FONT_S.render(TOUCH_LABEL[name], False, (255, 255, 255))
        s.blit(img, img.get_rect(center=c))
    _btn_cache[key] = s
    return s


# ================================================================== ONLINE
NET_PORT = 7788               # TCP da sala na mesma rede
NET_DISCOVERY_PORT = 7789     # UDP que anuncia as salas na mesma rede
NET_BROADCAST = "255.255.255.255"
RELAY_ADDR = None             # ex.: ("meu-servidor.com", 7800) para jogar pela internet
LAN_AHEAD = 3                 # quadros de antecedência das entradas (mesma rede)
NET_AHEAD = 8                 # idem pela internet (cobre o atraso do servidor)
NET_DT = 1.0 / 60.0           # passo fixo da simulação online
NET_CHECK_EVERY = 30          # a cada 30 tiques compara um resumo do estado
NET_WAIT_LIMIT = 300          # ~5 s sem dados do oponente = conexão perdida
NET_HANDSHAKE_TIMEOUT = 20.0


class NetLink:
    """Conexão TCP com mensagens JSON (uma por linha), lidas em segundo plano."""

    def __init__(self, sock):
        self.sock = sock
        self.inbox = []
        self.lock = threading.Lock()
        self.alive = True
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        buf = b""
        try:
            while True:
                data = self.sock.recv(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        with self.lock:
                            self.inbox.append(msg)
        except OSError:
            pass
        self.alive = False
        with self.lock:
            self.inbox.append({"t": "closed"})

    def send(self, msg):
        if not self.alive:
            return False
        try:
            self.sock.sendall((json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8"))
            return True
        except OSError:
            self.alive = False
            return False

    def poll(self):
        with self.lock:
            out, self.inbox = self.inbox, []
        return out

    def close(self):
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class LanHost:
    """Cria uma sala na mesma rede: escuta TCP e anuncia por UDP."""

    def __init__(self, name):
        self.name = name
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("", NET_PORT))
        self.srv.listen(1)
        self.srv.setblocking(False)
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.next_t = 0.0

    def announce(self, now):
        if now < self.next_t:
            return
        self.next_t = now + 1.0
        try:
            data = json.dumps({"app": "pka", "name": self.name, "port": NET_PORT})
            self.udp.sendto(data.encode("utf-8"), (NET_BROADCAST, NET_DISCOVERY_PORT))
        except OSError:
            pass

    def accept(self):
        try:
            conn, _ = self.srv.accept()
        except OSError:
            return None
        conn.setblocking(True)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return conn

    def close(self):
        for s in (self.srv, self.udp):
            try:
                s.close()
            except OSError:
                pass


class LanBrowser:
    """Escuta os anúncios UDP e lista as salas da mesma rede."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("", NET_DISCOVERY_PORT))
        self.sock.setblocking(False)
        self.found = {}

    def poll(self, now):
        while True:
            try:
                data, (ip, _) = self.sock.recvfrom(1024)
            except OSError:
                break
            try:
                m = json.loads(data.decode("utf-8"))
                if m.get("app") == "pka":
                    key = (ip, int(m.get("port", NET_PORT)))
                    self.found[key] = (str(m.get("name", "SALA"))[:14], now)
            except (ValueError, TypeError, AttributeError):
                pass
        for key in [k for k, v in self.found.items() if now - v[1] > 3.0]:
            del self.found[key]
        return [{"kind": "lan", "label": v[0], "addr": k}
                for k, v in sorted(self.found.items())]

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def net_connect(addr, timeout=4.0):
    s = socket.create_connection(addr, timeout=timeout)
    s.settimeout(None)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s


def relay_list():
    s = net_connect(RELAY_ADDR)
    try:
        s.settimeout(5.0)
        s.sendall(b'{"t":"list"}\n')
        buf = b""
        while b"\n" not in buf:
            data = s.recv(4096)
            if not data:
                break
            buf += data
        msg = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        return [{"kind": "net", "id": str(r["id"]), "label": str(r["name"])[:14]}
                for r in msg.get("rooms", [])]
    finally:
        s.close()


def job_relay_host():
    link = NetLink(net_connect(RELAY_ADDR))
    link.send({"t": "host", "name": "SALA %03d" % random.randrange(1000)})
    return {"link": link, "role": "host", "seed": random.randrange(1, 1 << 30),
            "ahead": NET_AHEAD, "t_hs": None, "room": None}


def job_join_lan(addr):
    link = NetLink(net_connect(addr))
    return {"link": link, "role": "join", "seed": None, "ahead": LAN_AHEAD,
            "t_hs": time.monotonic(), "room": None}


def job_join_net(room_id):
    link = NetLink(net_connect(RELAY_ADDR))
    link.send({"t": "join", "id": room_id})
    return {"link": link, "role": "join", "seed": None, "ahead": NET_AHEAD,
            "t_hs": time.monotonic(), "room": room_id}


class NetMatch:
    """Estado de uma partida online: entradas por tique e checagem de estado."""

    def __init__(self, link, role, seed, ahead):
        self.link = link
        self.role = role
        self.seed = seed
        self.ahead = ahead
        self.sample_i = 0      # próxima amostra local (uma por quadro)
        self.sim_tick = 0      # próximo tique da simulação
        self.local = {}
        self.remote = {}
        self.pending = []      # ações apertadas desde a última amostra
        self.local_hash = {}
        self.remote_hash = {}
        self.backlog = []      # mensagens que chegaram junto com o início
        self.waiting = 0
        self.error = ""

    def close(self):
        self.link.send({"t": "bye"})
        self.link.close()


# ==================================================================== JOGO
class Game:
    DIFFS = ("FÁCIL", "NORMAL", "DIFÍCIL")
    FOES = {"FÁCIL": "ESCUDEIRO", "NORMAL": "CAVALEIRO NEGRO",
            "DIFÍCIL": "LORDE SOMBRIO"}

    def __init__(self):
        self.state = "menu"
        self.diff = "NORMAL"
        self.t = 0.0
        self.st = 0.0
        self.demo = Arena(self.diff, demo=True)
        self.arena = None
        self.buttons = {}
        self.owner_btn = {}
        self.touch_seen = False
        self.touch_ui = IS_ANDROID
        self.menu_idx = 0
        self.help = False
        self.wins = [0, 0]
        self.round = 1
        self.time_left = 60.0
        self.fight_t = 0.0
        self.round_msg = ""
        self.round_winner = ""
        self.win_set = False
        self.result = ""
        self.hint_t = 0.0
        self.finish_t = 0.0
        self.fatal_round = False
        self.dim = pygame.Surface((LOG_W, LOG_H)).convert()
        self.band = pygame.Surface((LOG_W, 46), pygame.SRCALPHA)
        self.band.fill((8, 6, 18, 175))
        self.net = None
        self.hs = None
        self.lan_host = None
        self.lobby_browser = None
        self.lobby_mode = "rede"
        self.lobby_rooms = []
        self.lobby_status = ""
        self.lobby_busy = False
        self.lobby_next_refresh = 0.0
        self.net_msg = ""
        self.job_gen = 0
        self.jobq = queue.Queue()

    # ---------------------------------------------------------- fluxo de jogo
    def start_match(self):
        self.net_msg = ""
        self.arena = Arena(self.diff, seed=self.net.seed if self.net else None,
                           online=self.net is not None)
        self.wins = [0, 0]
        self.round = 1
        self.begin_round()
        SFX.play("ui")

    def begin_round(self):
        A = self.arena
        A.reset_round()
        A.p.locked = A.b.locked = True
        self.time_left = 60.0
        self.state = "intro"
        self.st = 0.0
        self.fight_t = 0.0
        self.win_set = False
        self.hint_t = 0.0
        self.fatal_round = False
        A.decisive = [self.wins[0] >= 1, self.wins[1] >= 1]

    def start_fatality(self):
        self.arena.fat_start()
        self.state = "fatality"
        self.st = 0.0

    def end_round(self, kind):
        A = self.arena
        p, b = A.p, A.b
        if kind == "ko":
            if p.hp <= 0 and b.hp > 0:
                w = "b"
            elif b.hp <= 0 and p.hp > 0:
                w = "p"
            else:
                w = "d"
            self.round_msg = "K.O.!"
        else:
            w = "p" if p.hp > b.hp else ("b" if b.hp > p.hp else "d")
            self.round_msg = "TEMPO!"
            A.snd("bell")
            A.slow, A.slow_t = .4, .6
            A.flash, A.flash_col = .15, (255, 255, 255)
            for f, mine in ((p, "p"), (b, "b")):
                if w == "d":
                    f.state, f.st = "lose", 0.0
                elif w == mine:
                    f.state, f.st = "win", 0.0
                else:
                    f.state, f.st = "lose", 0.0
        if w == "d":
            self.round_msg = "EMPATE!" if kind != "ko" else "K.O. DUPLO!"
        elif w == "p":
            self.wins[0] += 1
        else:
            self.wins[1] += 1
        self.round_winner = w
        p.locked = b.locked = True
        p.block_want = b.block_want = False
        p.move = b.move = 0.0
        self.state = "roundend"
        self.st = 0.0
        self.win_set = kind != "ko"

    def finish_match(self):
        A = self.arena
        if self.wins[0] > self.wins[1]:
            self.result = "VITÓRIA!"
        elif self.wins[1] > self.wins[0]:
            self.result = "DERROTA"
        else:
            self.result = "EMPATE"
        self.state = "result"
        self.st = 0.0
        SFX.play("bell")

    def to_menu(self):
        self.close_lobby()
        if self.hs is not None:
            self.hs["link"].close()
            self.hs = None
        if self.net is not None:
            self.net.close()
            self.net = None
        self.state = "menu"
        self.help = False
        self.owner_btn.clear()
        self.demo.reset_round()

    def toggle_pause(self):
        if self.state == "fight":
            self.state = "pause"
            self.owner_btn.clear()
        elif self.state == "pause":
            self.state = "fight"

    # ----------------------------------------------------------------- entrada
    # ------------------------------------------------------------ online
    def sample_controls(self):
        keys = pygame.key.get_pressed()
        h = self.held()
        left = keys[pygame.K_a] or keys[pygame.K_LEFT] or "left" in h
        right = keys[pygame.K_d] or keys[pygame.K_RIGHT] or "right" in h
        move = (1.0 if right else 0.0) - (1.0 if left else 0.0)
        block = bool(keys[pygame.K_l] or keys[pygame.K_s] or
                     keys[pygame.K_DOWN] or "block" in h)
        return move, block

    def _apply_rec(self, f, rec):
        live = self.state in ("fight", "finish")
        f.move = float(rec["m"]) if live else 0.0
        f.block_want = bool(rec["b"]) and live
        for name, d in rec["e"]:
            self._do_action(f, name, d)

    def net_hash(self):
        A = self.arena
        parts = [self.state, round(self.st, 4), round(self.time_left, 3),
                 self.round, tuple(self.wins), round(A.hitstop, 4)]
        for f in (A.p, A.b):
            parts.append((round(f.x, 4), round(f.y, 4), round(f.z, 4),
                          round(f.vx, 4), round(f.speed, 4),
                          round(f.hp, 3), round(f.special, 3), f.state,
                          round(f.st, 4), f.facing, round(f.rot, 4)))
        return zlib.crc32(repr(parts).encode("utf-8"))

    def _net_check(self, k, h, remote):
        N = self.net
        if remote:
            if k in N.local_hash:
                if N.local_hash.pop(k) != h:
                    N.error = "DESSINCRONIZOU"
            else:
                N.remote_hash[k] = h
        else:
            if k in N.remote_hash:
                if N.remote_hash.pop(k) != h:
                    N.error = "DESSINCRONIZOU"
            else:
                N.local_hash[k] = h

    def _net_step(self):
        N = self.net
        k = N.sim_tick
        loc = N.local.pop(k)
        rem = N.remote.pop(k)
        if N.role == "host":
            rp, rb = loc, rem
        else:
            rp, rb = rem, loc
        A = self.arena
        self._apply_rec(A.p, rp)
        self._apply_rec(A.b, rb)
        self.update(NET_DT)
        N.sim_tick += 1
        if N.sim_tick % NET_CHECK_EVERY == 0:
            h = self.net_hash()
            N.link.send({"t": "c", "k": N.sim_tick, "h": h})
            self._net_check(N.sim_tick, h, False)

    def net_frame(self):
        N = self.net
        msgs = N.backlog + N.link.poll()
        N.backlog = []
        for msg in msgs:
            t = msg.get("t")
            if t == "i":
                N.remote[msg["k"]] = msg
            elif t == "c":
                self._net_check(msg["k"], msg["h"], True)
            elif t in ("bye", "closed"):
                N.error = N.error or "O OUTRO JOGADOR SAIU"
        if N.error:
            self.net_abort(N.error)
            return
        if N.sample_i < N.sim_tick + N.ahead:
            move, block = self.sample_controls()
            edges = N.pending
            N.pending = []
            N.link.send({"t": "i", "k": N.sample_i, "m": move, "b": block, "e": edges})
            N.local[N.sample_i] = {"m": move, "b": block, "e": edges}
            N.sample_i += 1
        steps = 0
        while steps < 2 and not N.error and N.sim_tick in N.local and N.sim_tick in N.remote:
            self._net_step()
            steps += 1
        if N.error:
            self.net_abort(N.error)
        elif steps:
            N.waiting = 0
        else:
            N.waiting += 1
            if N.waiting > NET_WAIT_LIMIT:
                self.net_abort("CONEXÃO PERDIDA")

    def net_abort(self, msg):
        self.net_msg = msg
        self.to_menu()

    def begin_online(self, hs, role, backlog):
        self.hs = None
        self.net = NetMatch(hs["link"], role, hs["seed"], hs["ahead"])
        self.net.backlog = backlog
        self.close_lobby()
        self.diff = "NORMAL"
        self.start_match()

    # ------------------------------------------------------------- lobby
    def to_lobby(self):
        if IS_WEB:
            self.net_msg = "ONLINE SÓ NO APP (NÃO FUNCIONA NO NAVEGADOR)"
            return
        self.close_lobby()
        self.state = "lobby"
        self.net_msg = ""
        self.lobby_mode = "rede"
        self.lobby_rooms = []
        self.lobby_status = ""
        self.buttons = {}
        try:
            self.lobby_browser = LanBrowser()
        except OSError:
            self.lobby_browser = None
            self.lobby_status = "REDE INDISPONÍVEL"

    def close_lobby(self):
        self.job_gen += 1
        self.lobby_busy = False
        if self.lobby_browser is not None:
            self.lobby_browser.close()
            self.lobby_browser = None
        if self.lan_host is not None:
            self.lan_host.close()
            self.lan_host = None

    def run_job(self, tag, fn):
        gen = self.job_gen

        def work():
            try:
                self.jobq.put((tag, gen, fn(), None))
            except Exception:
                self.jobq.put((tag, gen, None, True))

        threading.Thread(target=work, daemon=True).start()

    def poll_jobs(self):
        while True:
            try:
                tag, gen, val, err = self.jobq.get_nowait()
            except queue.Empty:
                return
            self.lobby_busy = False
            if gen != self.job_gen:
                if isinstance(val, dict):
                    val["link"].close()
                continue
            if tag == "rooms":
                if err:
                    self.lobby_status = "SERVIDOR INDISPONÍVEL"
                elif self.lobby_mode == "net":
                    self.lobby_rooms = val
                continue
            if err:
                self.lobby_status = "NÃO FOI POSSÍVEL CONECTAR"
                continue
            if self.hs is not None:
                val["link"].close()
            else:
                self.hs = val
                self.lobby_status = "CONECTANDO..."

    def hs_fail(self, msg):
        if self.hs is not None:
            self.hs["link"].close()
            self.hs = None
        self.lobby_status = msg

    def poll_hs(self, now):
        hs = self.hs
        msgs = hs["link"].poll()
        for i, msg in enumerate(msgs):
            t = msg.get("t")
            if t == "room":
                hs["room"] = str(msg.get("id"))
                self.lobby_status = "SALA %s: AGUARDANDO OPONENTE" % hs["room"]
            elif t == "paired":
                if hs["role"] == "host":
                    hs["t_hs"] = now
                    hs["link"].send({"t": "hello", "seed": hs["seed"]})
                    self.lobby_status = "OPONENTE ENCONTRADO"
            elif t == "hello" and hs["role"] == "join":
                hs["seed"] = msg["seed"]
                hs["link"].send({"t": "ready"})
                self.begin_online(hs, "join", msgs[i + 1:])
                return
            elif t == "ready" and hs["role"] == "host":
                self.begin_online(hs, "host", msgs[i + 1:])
                return
            elif t == "error":
                self.hs_fail("SALA NÃO ESTÁ MAIS DISPONÍVEL")
                return
            elif t in ("closed", "bye"):
                self.hs_fail("A CONEXÃO FOI FECHADA")
                return
        if hs["t_hs"] is not None and now - hs["t_hs"] > NET_HANDSHAKE_TIMEOUT:
            self.hs_fail("TEMPO ESGOTADO")

    def lobby_tick(self, now):
        if self.lobby_browser is not None and self.lobby_mode == "rede":
            self.lobby_rooms = self.lobby_browser.poll(now)
        if self.lan_host is not None:
            self.lan_host.announce(now)
            if self.hs is None:
                conn = self.lan_host.accept()
                if conn is not None:
                    seed = random.randrange(1, 1 << 30)
                    link = NetLink(conn)
                    link.send({"t": "hello", "seed": seed})
                    self.lan_host.close()
                    self.lan_host = None
                    self.hs = {"link": link, "role": "host", "seed": seed,
                               "ahead": LAN_AHEAD, "t_hs": now, "room": None}
                    self.lobby_status = "OPONENTE ENCONTRADO"
        if (self.lobby_mode == "net" and RELAY_ADDR is not None and not self.lobby_busy
                and self.hs is None and self.lan_host is None
                and now >= self.lobby_next_refresh):
            self.lobby_next_refresh = now + 2.0
            self.lobby_busy = True
            self.run_job("rooms", relay_list)

    def lobby_action(self, name):
        if name == "back":
            self.to_menu()
            SFX.play("ui")
        elif name in ("mode_lan", "mode_net"):
            self.lobby_mode = "rede" if name == "mode_lan" else "net"
            self.lobby_rooms = []
            self.lobby_status = ""
            self.lobby_next_refresh = 0.0
            if self.lobby_mode == "net" and RELAY_ADDR is None:
                self.lobby_status = "SERVIDOR NÃO CONFIGURADO"
            SFX.play("ui", .5)
        elif name == "host":
            if self.lobby_busy or self.lan_host is not None or self.hs is not None:
                return
            if self.lobby_mode == "rede":
                try:
                    self.lan_host = LanHost("SALA %03d" % random.randrange(1000))
                except OSError:
                    self.lobby_status = "NÃO FOI POSSÍVEL ABRIR A REDE"
                    return
                self.lobby_status = "AGUARDANDO OPONENTE NA REDE..."
            else:
                if RELAY_ADDR is None:
                    self.lobby_status = "SERVIDOR NÃO CONFIGURADO"
                    return
                self.lobby_busy = True
                self.lobby_status = "CRIANDO SALA NO SERVIDOR..."
                self.run_job("hs", job_relay_host)
            SFX.play("ui")
        elif name == "cancel":
            self.job_gen += 1
            self.lobby_busy = False
            if self.lan_host is not None:
                self.lan_host.close()
                self.lan_host = None
            if self.hs is not None:
                self.hs["link"].close()
                self.hs = None
            self.lobby_status = ""
            SFX.play("ui", .5)
        elif name.startswith("room"):
            if self.lobby_busy or self.lan_host is not None or self.hs is not None:
                return
            i = int(name[4:])
            if i >= len(self.lobby_rooms):
                return
            room = self.lobby_rooms[i]
            self.lobby_busy = True
            self.lobby_status = "CONECTANDO..."
            if room["kind"] == "lan":
                self.run_job("hs", lambda a=room["addr"]: job_join_lan(a))
            else:
                self.run_job("hs", lambda r=room["id"]: job_join_net(r))
            SFX.play("ui")

    def draw_lobby(self):
        c = canvas
        self.demo.draw(c)
        self.dim_screen(c, 150)
        self.buttons = {}
        pygame.draw.rect(c, INK, (58, 20, 364, 218))
        pygame.draw.rect(c, (26, 22, 40), (60, 22, 360, 214))
        pygame.draw.rect(c, GOLD, (60, 22, 360, 214), 1)
        text(c, "ONLINE", 240, 34, FONT_L, GOLD_L)
        sel, off = (60, 110, 100), (52, 56, 78)
        self.ui_button(c, "mode_lan", "MESMA REDE", (96, 50, 140, 20),
                       sel if self.lobby_mode == "rede" else off, False, FONT_S)
        self.ui_button(c, "mode_net", "INTERNET", (244, 50, 140, 20),
                       sel if self.lobby_mode == "net" else off, False, FONT_S)
        hosting = self.lan_host is not None or (
            self.hs is not None and self.hs["role"] == "host")
        if hosting:
            self.ui_button(c, "cancel", "CANCELAR SALA", (140, 78, 200, 22),
                           (110, 54, 60), False, FONT_S)
        else:
            self.ui_button(c, "host", "CRIAR SALA", (140, 78, 200, 22),
                           (150, 90, 40), False, FONT_S)
        if not hosting and self.hs is None:
            if not self.lobby_rooms:
                text(c, "NENHUMA SALA ENCONTRADA", 240, 130, FONT_S, (150, 156, 170))
            for i, r in enumerate(self.lobby_rooms[:4]):
                self.ui_button(c, "room%d" % i, r["label"],
                               (110, 108 + i * 22, 260, 18), off, False, FONT_S)
        hint = ("MESMA REDE WI-FI OU HOTSPOT" if self.lobby_mode == "rede"
                else "PELA INTERNET (SERVIDOR)")
        if self.lobby_status:
            text(c, self.lobby_status, 240, 206, FONT_S, (220, 200, 150))
        else:
            text(c, hint, 240, 206, FONT_S, (150, 156, 170))
        self.ui_button(c, "back", "VOLTAR", (190, 216, 100, 16), (58, 64, 90), False, FONT_S)

    def frame(self, dt):
        now = time.monotonic()
        self.poll_jobs()
        if self.state == "lobby":
            self.lobby_tick(now)
        if self.hs is not None:
            self.poll_hs(now)
        if self.net is not None:
            self.net_frame()
        else:
            self.update(dt)
        self.draw()

    def held(self):
        return set(self.owner_btn.values())

    def apply_input(self):
        move, block = self.sample_controls()
        self.arena.p.move = move
        self.arena.p.block_want = block

    def _dash_dir(self):
        h = self.held()
        keys = pygame.key.get_pressed()
        if keys[pygame.K_a] or keys[pygame.K_LEFT] or "left" in h:
            return -1
        if keys[pygame.K_d] or keys[pygame.K_RIGHT] or "right" in h:
            return 1
        return 0

    def fight_action(self, name):
        if self.net is not None:
            # online: a ação entra na amostra do quadro e só vale no tique combinado
            if name != "pause":
                d = self._dash_dir() if name == "dash" else 0
                self.net.pending.append([name, d])
            return
        if self.state not in ("fight", "finish"):
            return
        if name == "pause":
            self.toggle_pause()
            return
        d = self._dash_dir() if name == "dash" else 0
        self._do_action(self.arena.p, name, d)

    def _do_action(self, f, name, d=0):
        if self.state not in ("fight", "finish"):
            return
        A = self.arena
        if self.state == "finish" and name in ("light", "heavy", "special"):
            if A.finish and A.finish[1] is f:
                self.start_fatality()
            return
        if name == "light":
            f.try_light(A)
        elif name == "heavy":
            f.try_heavy(A)
        elif name == "jump":
            f.try_jump(A)
        elif name == "dash":
            f.try_dash(d, A)
        elif name == "special":
            f.try_special(A)

    def hit_touch(self, lx, ly):
        if PAUSE_RECT.inflate(10, 10).collidepoint(lx, ly):
            return "pause"
        best, bd = None, 9999
        for name, (cx, cy, r) in TOUCH.items():
            d = math.hypot(lx - cx, ly - cy)
            if d <= r + 5 and d < bd:
                best, bd = name, d
        return best

    def to_logical(self, px, py):
        return (px - VIEW_X) / VIEW_SCALE, (py - VIEW_Y) / VIEW_SCALE

    def pointer_down(self, px, py, owner):
        lx, ly = self.to_logical(px, py)
        if self.state in ("fight", "finish"):
            name = self.hit_touch(lx, ly)
            if name:
                self.owner_btn[owner] = name
                self.fight_action(name)
            return
        if self.state == "pause" and PAUSE_RECT.inflate(10, 10).collidepoint(lx, ly):
            self.toggle_pause()
            return
        for name, r in list(self.buttons.items()):
            if r.collidepoint(lx, ly):
                self.ui_action(name)
                return
        if self.help:
            self.help = False

    def pointer_move(self, px, py, owner):
        if owner not in self.owner_btn or self.state not in ("fight", "finish"):
            return
        lx, ly = self.to_logical(px, py)
        new = self.hit_touch(lx, ly)
        if new in HOLD and new != self.owner_btn.get(owner):
            self.owner_btn[owner] = new

    def pointer_up(self, owner):
        self.owner_btn.pop(owner, None)

    def ui_action(self, name):
        if self.state == "menu":
            if self.help:
                self.help = False
                return
            if name == "start":
                self.start_match()
                return
            if name in ("FÁCIL", "NORMAL", "DIFÍCIL"):
                self.diff = name
                self.demo.diff = name
            elif name == "sound":
                SFX.on = not SFX.on
            elif name == "online":
                self.to_lobby()
                return
            elif name == "help":
                self.help = True
            SFX.play("ui")
        elif self.state == "lobby":
            self.lobby_action(name)
        elif self.state == "pause":
            if name == "resume":
                self.state = "fight"
            elif name == "sound":
                SFX.on = not SFX.on
            elif name == "quit":
                self.to_menu()
            SFX.play("ui")
        elif self.state == "result":
            if name == "again":
                self.start_match()
            elif name == "menu":
                self.to_menu()
                SFX.play("ui")

    KEYMAP = {}

    def key_down(self, k):
        st = self.state
        if k == pygame.K_ESCAPE and (st == "lobby" or self.net is not None):
            self.to_menu()
            return True
        if k == pygame.K_ESCAPE:
            if st == "fight":
                self.toggle_pause()
            elif st == "pause":
                self.state = "fight"
            elif st in ("intro", "roundend", "result", "finish", "fatality"):
                self.to_menu()
            elif st == "menu":
                if self.help:
                    self.help = False
                else:
                    return False
            return True
        if st in ("fight", "finish"):
            if k == pygame.K_j or k == pygame.K_z:
                self.fight_action("light")
            elif k == pygame.K_k or k == pygame.K_x:
                self.fight_action("heavy")
            elif k in (pygame.K_w, pygame.K_UP, pygame.K_SPACE):
                self.fight_action("jump")
            elif k in (pygame.K_i, pygame.K_LSHIFT, pygame.K_c):
                self.fight_action("dash")
            elif k in (pygame.K_u, pygame.K_o, pygame.K_v):
                self.fight_action("special")
            elif k == pygame.K_p and self.net is None:
                self.toggle_pause()
        elif st == "pause":
            if k in (pygame.K_p, pygame.K_RETURN):
                self.state = "fight"
        elif st == "menu":
            if self.help:
                self.help = False
                return True
            if k in (pygame.K_UP, pygame.K_w):
                self.menu_idx = (self.menu_idx - 1) % 5
                SFX.play("ui", .5)
            elif k in (pygame.K_DOWN, pygame.K_s):
                self.menu_idx = (self.menu_idx + 1) % 5
                SFX.play("ui", .5)
            elif k in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_a, pygame.K_d):
                i = self.DIFFS.index(self.diff)
                i = (i + (1 if k in (pygame.K_RIGHT, pygame.K_d) else -1)) % 3
                self.diff = self.DIFFS[i]
                self.demo.diff = self.diff
                SFX.play("ui", .5)
            elif k in (pygame.K_RETURN, pygame.K_SPACE):
                if self.menu_idx == 0:
                    self.start_match()
                elif self.menu_idx == 1:
                    i = (self.DIFFS.index(self.diff) + 1) % 3
                    self.diff = self.DIFFS[i]
                    self.demo.diff = self.diff
                    SFX.play("ui")
                elif self.menu_idx == 2:
                    SFX.on = not SFX.on
                    SFX.play("ui")
                elif self.menu_idx == 3:
                    self.to_lobby()
                else:
                    self.help = True
        elif st == "result":
            if k in (pygame.K_RETURN, pygame.K_SPACE):
                if self.net is not None:
                    self.to_menu()
                else:
                    self.start_match()
        return True

    def handle(self, e):
        T = e.type
        if T == pygame.QUIT:
            return False
        if T in (pygame.VIDEORESIZE, getattr(pygame, "WINDOWRESIZED", -1),
                 getattr(pygame, "WINDOWSIZECHANGED", -1)):
            calc_view()
        elif T == pygame.KEYDOWN:
            return self.key_down(e.key)
        elif T == pygame.FINGERDOWN:
            self.touch_seen = True
            self.touch_ui = True
            self.pointer_down(e.x * SCREEN_W, e.y * SCREEN_H, ("f", e.finger_id))
        elif T == pygame.FINGERMOTION:
            self.pointer_move(e.x * SCREEN_W, e.y * SCREEN_H, ("f", e.finger_id))
        elif T == pygame.FINGERUP:
            self.pointer_up(("f", e.finger_id))
        elif T == pygame.MOUSEBUTTONDOWN:
            if not (self.touch_seen or getattr(e, "touch", False)) and e.button == 1:
                self.pointer_down(e.pos[0], e.pos[1], "m")
        elif T == pygame.MOUSEMOTION:
            if not (self.touch_seen or getattr(e, "touch", False)):
                self.pointer_move(e.pos[0], e.pos[1], "m")
        elif T == pygame.MOUSEBUTTONUP:
            if not (self.touch_seen or getattr(e, "touch", False)):
                self.pointer_up("m")
        elif T == getattr(pygame, "APP_WILLENTERBACKGROUND", -1):
            if self.state == "fight":
                self.toggle_pause()
        return True

    # -------------------------------------------------------------- atualização
    def update(self, dt):
        self.t += dt
        self.st += dt
        st = self.state
        if st in ("menu", "lobby"):
            self.demo.update(dt)
            return
        if st == "pause":
            return
        A = self.arena
        if st in ("fight", "finish"):
            if self.net is None:
                self.apply_input()
        else:
            A.p.move = 0.0
            A.p.block_want = False
        A.update(dt)
        if st == "intro":
            if self.st >= 1.4:
                A.p.locked = A.b.locked = False
                A.snd("bell", .8)
                self.state = "fight"
                self.fight_t = .9
                self.hint_t = 0.0
        elif st == "fight":
            self.fight_t = max(0.0, self.fight_t - dt)
            self.hint_t += dt
            if A.hitstop <= 0:
                self.time_left = max(0.0, self.time_left - dt)
            if A.finish:
                self.state = "finish"
                self.finish_t = 7.0 if A.finish[1] is A.p else 1.8
            elif A.p.hp <= 0 or A.b.hp <= 0:
                self.end_round("ko")
            elif self.time_left <= 0:
                self.end_round("time")
        elif st == "finish":
            self.finish_t -= dt
            if self.finish_t <= 0:
                if A.finish and A.finish[1] is A.b:
                    self.start_fatality()
                else:
                    A.fin_cancel()
                    self.end_round("ko")
        elif st == "fatality":
            if A.fat and A.fat.done:
                self.fatal_round = True
                self.end_round("ko")
        elif st == "roundend":
            w = self.round_winner
            if not self.win_set and self.st > 1.5:
                self.win_set = True
                f = A.p if w == "p" else (A.b if w == "b" else None)
                if f is not None and f.state == "free":
                    f.state, f.st = "win", 0.0
                    A.snd("bell", .5)
            if self.st > (1.4 if self.fatal_round else 3.6):
                if (self.wins[0] >= 2 or self.wins[1] >= 2 or self.round >= 5):
                    self.finish_match()
                else:
                    self.round += 1
                    self.begin_round()

    # ------------------------------------------------------------------ desenho
    def ui_button(self, c, name, label, rect, color=(86, 60, 46), sel=False,
                  font=FONT_M):
        r = pygame.Rect(rect)
        self.buttons[name] = r
        pygame.draw.rect(c, INK, r.inflate(2, 2))
        pygame.draw.rect(c, scol(color, .72), r)
        pygame.draw.rect(c, color, (r.x, r.y, r.w, r.h // 2))
        pygame.draw.line(c, scol(color, 1.4), (r.x, r.y), (r.right - 1, r.y))
        pygame.draw.line(c, scol(color, .5), (r.x, r.bottom - 1), (r.right - 1, r.bottom - 1))
        if sel:
            k = .6 + .4 * math.sin(self.t * 8)
            pygame.draw.rect(c, mix(GOLD, GOLD_L, k), r.inflate(2, 2), 2)
        else:
            pygame.draw.rect(c, (150, 146, 140), r, 1)
        text(c, label, r.centerx, r.centery, font, WHITE)

    def draw_bar(self, c, x, y, w, h, frac, lag, col, right):
        pygame.draw.rect(c, INK, (x - 2, y - 2, w + 4, h + 4))
        pygame.draw.rect(c, (44, 34, 48), (x, y, w, h))
        wf, wl = int(w * clamp(frac, 0, 1)), int(w * clamp(lag, 0, 1))
        if right:
            if wl > wf:
                pygame.draw.rect(c, (255, 226, 150), (x + w - wl, y, wl - wf, h))
            if wf > 0:
                pygame.draw.rect(c, scol(col, .8), (x + w - wf, y, wf, h))
                pygame.draw.rect(c, mix(col, WHITE, .4), (x + w - wf, y, wf, max(1, h // 3)))
        else:
            if wl > wf:
                pygame.draw.rect(c, (255, 226, 150), (x + wf, y, wl - wf, h))
            if wf > 0:
                pygame.draw.rect(c, scol(col, .8), (x, y, wf, h))
                pygame.draw.rect(c, mix(col, WHITE, .4), (x, y, wf, max(1, h // 3)))
        if h >= 8:
            for tx in range(x + 16, x + w, 16):
                pygame.draw.line(c, (24, 18, 30), (tx, y), (tx, y + h - 1))

    def portrait(self, c, x, y, pal, hurt):
        pygame.draw.rect(c, INK, (x - 1, y - 1, 28, 28))
        pygame.draw.rect(c, (40, 32, 58), (x, y, 26, 26))
        pygame.draw.rect(c, GOLD, (x, y, 26, 26), 1)
        cx, cy = x + 13, y + 15
        pygame.draw.polygon(c, pal["plume"], [(cx - 1, cy - 10), (cx - 9, cy - 6), (cx - 3, cy - 7)])
        pygame.draw.circle(c, INK, (cx, cy), 9)
        pygame.draw.circle(c, pal["armor"], (cx, cy), 8)
        pygame.draw.rect(c, pal["dark"], (cx - 8, cy + 1, 16, 6))
        pygame.draw.rect(c, INK, (cx - 1, cy - 2, 9, 3))
        pygame.draw.line(c, pal["eye"], (cx + 1, cy - 1), (cx + 6, cy - 1))
        pygame.draw.rect(c, pal["trim"], (cx - 5, cy - 8, 4, 2))
        if hurt:
            pygame.draw.rect(c, (255, 80, 80), (x, y, 26, 26), 1)

    def draw_hud(self, c):
        A = self.arena
        p, b = A.p, A.b
        t = self.t
        for f, left in ((p, True), (b, False)):
            if left:
                x0, px = 38, 6
            else:
                x0, px = 284, 448
            name = "VOCÊ" if left else self.FOES[self.diff]
            hpf = f.hp / 100.0
            col = GREEN if hpf > .5 else (GOLD if hpf > .25 else RED)
            if hpf <= .25 and int(t * 6) % 2 == 0:
                col = (255, 110, 110)
            self.portrait(c, px, 6, f.pal, f.flash > 0 or hpf <= .25)
            text(c, name, x0 if left else x0 + 158, 6, FONT_S, GOLD_L, "l" if left else "r")
            self.draw_bar(c, x0, 12, 158, 10, hpf, f.hp_lag / 100.0, col, left)
            gcol = (96, 170, 230) if f.state != "stun" else (230, 90, 70)
            gx = x0 if left else x0 + 158 - 110
            self.draw_bar(c, gx, 25, 110, 4, f.guard / 100.0, f.guard / 100.0, gcol, False)
            sr = f.special >= 100
            scol_ = mix(GOLD, (255, 250, 200), .5 + .5 * math.sin(t * 9)) if sr else (210, 150, 50)
            self.draw_bar(c, gx, 32, 110, 4, f.special / 100.0, f.special / 100.0, scol_, False)
            if sr and int(t * 3) % 2 == 0 and not f.bot:
                text(c, "ESPECIAL!", gx + 116, 34, FONT_S, GOLD_L, "l")
            # vitórias
            wins = self.wins[0] if left else self.wins[1]
            for i in range(2):
                dx = (186 - i * 11) if left else (294 + i * 11)
                col2 = GOLD_L if i < wins else (50, 40, 64)
                pygame.draw.polygon(c, INK, [(dx, 40), (dx + 5, 45), (dx, 50), (dx - 5, 45)])
                pygame.draw.polygon(c, col2, [(dx, 42), (dx + 3, 45), (dx, 48), (dx - 3, 45)])
            # combo
            if f.combo >= 2:
                k = clamp(f.combo_t / .3, 0, 1)
                pop = 1 + max(0, (f.combo_t - 1.3)) * 2
                s = "%d HITS" % f.combo
                big_text(c, s, 12 + 28 if left else 468 - 28, 62, .6 * pop, GOLD_L if k >= 1 else (200, 160, 80),
                         FONT_XL)
        # relógio
        pygame.draw.rect(c, INK, (213, 3, 54, 31))
        pygame.draw.rect(c, (30, 22, 44), (214, 4, 52, 29))
        pygame.draw.rect(c, GOLD, (214, 4, 52, 29), 1)
        pygame.draw.rect(c, GOLD_L, (216, 6, 48, 25), 1)
        tl = int(math.ceil(self.time_left))
        tcol = WHITE if tl > 10 else ((255, 110, 110) if int(t * 4) % 2 == 0 else WHITE)
        text(c, "%02d" % tl, 240, 19, FONT_L, tcol)
        text(c, "ROUND %d" % self.round, 240, 43, FONT_S, GOLD_L)
        # pausar
        if self.state in ("fight", "pause"):
            r = PAUSE_RECT
            pygame.draw.rect(c, INK, r.inflate(2, 2))
            pygame.draw.rect(c, (50, 44, 70), r)
            pygame.draw.rect(c, (180, 176, 170), r, 1)
            pygame.draw.rect(c, WHITE, (r.x + 8, r.y + 5, 3, 10))
            pygame.draw.rect(c, WHITE, (r.x + 15, r.y + 5, 3, 10))

    def draw_touch(self, c):
        h = self.held()
        ready = self.arena.p.special >= 100
        for name, (cx, cy, r) in TOUCH.items():
            s = touch_surf(name, name in h, name == "special" and ready)
            c.blit(s, (cx - r - 1, cy - r - 1))

    def dim_screen(self, c, a, col=(6, 4, 14)):
        fill_alpha(c, self.dim, col, a)

    def draw_title(self, c, y):
        bob = math.sin(self.t * 2) * 2
        add_glow(c, 240, y + 12, 120, (74, 52, 10), .8 + .1 * math.sin(self.t * 3))
        big_text(c, "PIXEL KNIGHT", 240, y + bob + 2, 1.0, (120, 70, 20), FONT_XL, (0, 0, 0))
        big_text(c, "PIXEL KNIGHT", 240, y + bob, 1.0, GOLD_L, FONT_XL)
        big_text(c, "ARENA", 240, y + 31 + bob, .78, WHITE, FONT_XL)
        pygame.draw.line(c, GOLD, (130, y + 54), (350, y + 54))
        pygame.draw.polygon(c, GOLD_L, [(240, y + 50), (244, y + 54), (240, y + 58), (236, y + 54)])
        text(c, "DUELO NO CASTELO", 240, y + 66, FONT_S, (200, 206, 214))

    def draw_menu(self):
        c = canvas
        self.demo.draw(c)
        self.dim_screen(c, 110)
        self.buttons = {}
        self.draw_title(c, 40)
        self.ui_button(c, "start", "JOGAR", (170, 126, 140, 28), (150, 90, 40),
                       self.menu_idx == 0, FONT_L)
        for i, (n, x) in enumerate((("FÁCIL", 96), ("NORMAL", 196), ("DIFÍCIL", 296))):
            self.ui_button(c, n, n, (x, 164, 88, 22),
                           (60, 110, 100) if self.diff == n else (52, 56, 78),
                           self.diff == n and self.menu_idx == 1)
        self.ui_button(c, "sound", "SOM: " + ("LIGADO" if SFX.on else "MUDO"),
                       (96, 196, 88, 20), (58, 64, 90), self.menu_idx == 2, FONT_S)
        self.ui_button(c, "online", "ONLINE", (196, 196, 88, 20), (60, 96, 130),
                       self.menu_idx == 3, FONT_S)
        self.ui_button(c, "help", "COMO JOGAR", (296, 196, 88, 20), (58, 64, 90),
                       self.menu_idx == 4, FONT_S)
        if self.net_msg:
            text(c, self.net_msg, 240, 224, FONT_S, (240, 140, 110))
        text(c, "MELHOR DE 3 ROUNDS", 240, 236, FONT_S, (200, 206, 214))
        if not IS_ANDROID:
            text(c, "SETAS + ENTER, OU CLIQUE", 240, 252, FONT_S, (150, 156, 170))
        if self.help:
            self.draw_help(c)

    def draw_help(self, c):
        self.dim_screen(c, 205)
        pygame.draw.rect(c, INK, (58, 26, 364, 208))
        pygame.draw.rect(c, (26, 22, 40), (60, 28, 360, 204))
        pygame.draw.rect(c, GOLD, (60, 28, 360, 204), 1)
        text(c, "COMO JOGAR", 240, 42, FONT_L, GOLD_L)
        lines = [
            ("MOVER", "A/D ou SETAS", "◀ ▶"),
            ("PULAR", "W / ESPAÇO", "↑"),
            ("ATAQUE (J, J, J = combo)", "J", "ATK"),
            ("ATAQUE PESADO (quebra guarda)", "K", "HVY"),
            ("DEFENDER (segure)", "L ou S", "DEF"),
            ("PARRY: defenda NA HORA do golpe", "", ""),
            ("ESQUIVA / DASH (também no ar)", "I", "DASH"),
            ("ESPECIAL (barra dourada cheia)", "U", "SP"),
        ]
        y = 64
        text(c, "AÇÃO", 76, 56, FONT_S, (150, 160, 190), "l")
        text(c, "TECLADO", 330, 56, FONT_S, (150, 160, 190), "r")
        text(c, "TOQUE", 396, 56, FONT_S, (150, 160, 190), "r")
        for a, k, tch in lines:
            text(c, a, 76, y, FONT_S, WHITE, "l")
            text(c, k, 330, y, FONT_S, GOLD_L, "r")
            text(c, tch, 396, y, FONT_S, CYAN, "r")
            y += 17
        text(c, "FINISH HIM! ao vencer o round final: ataque e veja", 240, 206, FONT_S, (200, 206, 214))
        text(c, "um FATALITY aleatório. Parry carrega o especial!", 240, 218, FONT_S, (200, 206, 214))

    def draw_banners(self, c):
        st = self.state
        t = self.st
        if st == "intro":
            if t < 1.4:
                u = smooth(t / .35) if t < .35 else 1.0
                out = smooth((t - 1.15) / .25) if t > 1.15 else 0.0
                x = lerp(-170, 240, u) + out * 420
                c.blit(self.band, (0, 80))
                big_text(c, "ROUND %d" % self.round, x, 103, .9, GOLD_L)
                nm = self.FOES[self.diff]
                text(c, "VOCÊ  VS  " + nm, x, 124, FONT_S, WHITE)
        if self.fight_t > 0:
            k = self.fight_t / .9
            sc = 1.0 + max(0.0, k - .75) * 6
            a = clamp(k * 1.6, 0, 1)
            big_text(c, "LUTE!", 240, 100, sc * 1.2, mix((60, 40, 20), GOLD_L, a))
        if st == "finish":
            k = abs(math.sin(self.t * 5))
            col = mix((200, 30, 30), (255, 210, 90), k)
            big_text(c, "FINISH HIM!", 240, 96, 1.0 + .1 * k, col)
            if self.arena.finish and self.arena.finish[1] is self.arena.p:
                msg = "TOQUE ATK, HVY ou SP" if self.touch_ui else "APERTE J, K ou U"
                text(c, msg, 240, 124, FONT_M, WHITE)
                pygame.draw.rect(c, INK, (180, 136, 120, 6))
                pygame.draw.rect(c, (200, 40, 40), (181, 137, int(118 * clamp(self.finish_t / 7.0, 0, 1)), 4))
        F = self.arena.fat if self.arena else None
        if st == "fatality" and F and F.cut and F.t > F.cut_t + .3 and F.t < F.cut_t + 2.6:
            u = F.t - F.cut_t - .3
            sc = 1.0 + max(0.0, .25 - u) * 5
            big_text(c, "FATALITY", 240, 88, sc * 1.15, (230, 30, 40))
            text(c, FAT_NAMES[F.kind], 240, 112, FONT_M, (255, 200, 160))
        if st == "roundend" and not self.fatal_round:
            u = clamp(t / .18, 0, 1)
            sc = 2.2 - 1.2 * smooth(u)
            c.blit(self.band, (0, 80))
            col = (255, 120, 90) if self.round_msg.startswith("K") else GOLD_L
            big_text(c, self.round_msg, 240, 103, sc * 1.1, col)
            if t > 1.3:
                w = self.round_winner
                msg = ("ROUND PARA VOCÊ" if w == "p" else
                       ("ROUND PARA O ADVERSÁRIO" if w == "b" else "NINGUÉM PONTUA"))
                text(c, msg, 240, 126, FONT_M, WHITE)

    def draw_result(self, c):
        A = self.arena
        u = smooth(self.st / .5)
        y0 = int(lerp(-120, 24, u))
        self.dim_screen(c, int(90 * u))
        pygame.draw.rect(c, INK, (96, y0 - 2, 288, 108))
        pygame.draw.rect(c, (24, 20, 38), (98, y0, 284, 104))
        pygame.draw.rect(c, GOLD, (98, y0, 284, 104), 1)
        pygame.draw.rect(c, GOLD_L, (101, y0 + 3, 278, 98), 1)
        col = GOLD_L if self.result.startswith("V") else (
            (230, 100, 90) if self.result == "DERROTA" else WHITE)
        big_text(c, self.result, 240, y0 + 24, .85, col)
        p = A.p
        rows = (("ROUNDS", "%d x %d" % (self.wins[0], self.wins[1])),
                ("DANO CAUSADO", str(int(p.dmg_dealt))),
                ("MAIOR COMBO", str(p.max_combo)),
                ("PARRIES", str(p.parries)))
        for i, (a, v) in enumerate(rows):
            cx = 120 if i % 2 == 0 else 252
            yy = y0 + 54 + (i // 2) * 20
            text(c, a, cx, yy, FONT_S, (160, 170, 200), "l")
            text(c, v, cx + 108 if i % 2 == 0 else cx + 108, yy + 9, FONT_M, WHITE, "r")
        self.buttons = {}
        if self.st > .5:
            if self.net is None:
                self.ui_button(c, "again", "REVANCHE", (140, 196, 200, 24), (150, 90, 40), True, FONT_M)
            self.ui_button(c, "menu", "MENU", (190, 226, 100, 20), (58, 64, 90), False, FONT_S)

    def draw_pause(self, c):
        self.dim_screen(c, 170)
        self.buttons = {}
        pygame.draw.rect(c, INK, (140, 66, 200, 140))
        pygame.draw.rect(c, (26, 22, 40), (142, 68, 196, 136))
        pygame.draw.rect(c, GOLD, (142, 68, 196, 136), 1)
        text(c, "PAUSADO", 240, 88, FONT_L, GOLD_L)
        self.ui_button(c, "resume", "CONTINUAR", (170, 108, 140, 26), (150, 90, 40), True)
        self.ui_button(c, "sound", "SOM: " + ("LIGADO" if SFX.on else "MUDO"),
                       (170, 142, 140, 22), (58, 64, 90), False, FONT_S)
        self.ui_button(c, "quit", "SAIR PARA O MENU", (170, 170, 140, 22), (110, 54, 60),
                       False, FONT_S)

    def draw(self):
        st = self.state
        if st == "menu":
            self.draw_menu()
        elif st == "lobby":
            self.draw_lobby()
        else:
            c = canvas
            A = self.arena
            A.draw(c)
            if st != "fatality":
                self.draw_hud(c)
            if st in ("fight", "finish", "intro", "roundend") and self.touch_ui:
                self.draw_touch(c)
            if st in ("fight",) and not self.touch_ui and self.hint_t < 7:
                a = clamp((7 - self.hint_t) / 1.5, 0, 1)
                text(c, "A/D MOVER   W PULAR   J/K ATACAR   L DEFENDER   I ESQUIVA   U ESPECIAL",
                     240, 262, FONT_S, mix((40, 40, 60), WHITE, a))
            if self.net is not None and self.net.waiting > 12:
                text(c, "AGUARDANDO O OPONENTE...", 240, 60, FONT_S, GOLD_L)
            self.draw_banners(c)
            if st != "result":
                self.buttons = {}
            if st == "pause":
                self.draw_pause(c)
            elif st == "result":
                self.draw_result(c)
        if SHOW_FPS:
            text(canvas, "%d FPS" % clock.get_fps(), 4, 6, FONT_S, GOLD_L, "l")
        present()

    def run(self):
        running = True
        while running:
            dt = min(clock.tick(60) / 1000.0, 1.0 / 30.0)
            for e in pygame.event.get():
                if self.handle(e) is False:
                    running = False
            self.frame(dt)
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    Game().run()

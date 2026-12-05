#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Klavye Işığı Plus  (v3)
=======================
Bazı MSI dizüstü bilgisayarların bölgesel RGB klavye aydınlatması için bağımsız,
açık kaynaklı bir efekt uygulaması. Yalnızca Python standart kütüphanesi
(tkinter + ctypes). Windows'ta klavyeyle doğrudan HID üzerinden konuşur;
üreticinin yazılımına veya kütüphanelerine ihtiyaç duymaz ve hiçbirini içermez.

Bu proje Micro-Star International (MSI) ile bağlantılı değildir; MSI tarafından
onaylanmamış veya desteklenmemektedir. "MSI" adı yalnızca uyumlu donanımı belirtmek
için kullanılır ve sahibinin ticari markasıdır. Kullanım riski kullanıcıya aittir.

Protokol notları (birlikte çalışabilirlik için):
  * Cihaz: VID 0x1462, PID 0x1603 (24 bölge) veya 0x1601 (4 bölge)
  * 64 baytlık HID feature report, Report ID = 2
  * [2, 1, maske...]            -> bölge seç (bit maskesi)
  * [2, 2, efekt, periyot, ...] -> seçili bölgelere efekt uygula (en fazla 10 renk bloğu)
  * [2, 0xA0] kalıcı kaydet   |  [2, 0xB0] kaydedilmemişi iptal et
  Efektler: 0=Kapalı 1=Sabit 2=Nefes 3=Renk döngüsü.
  Renk bloğu = (Position 0-100, R, G, B): döngü içindeki yüzde konumu (zaman çizelgesi).

Mod türleri:
  [HW] donanım: komut bir kez gönderilir, animasyonu klavyenin kendisi oynatır.
       Uygulama kapansa da sürer, CPU kullanmaz, takılmaz.
  [PC] yazılım: renkler bilgisayardan sürekli gönderilir (tuşa tepki vb.).

Kullanım:
  python klavye_isigi_plus.py            -> arayüz
  python klavye_isigi_plus.py --apply    -> son ayarı uygula
  python klavye_isigi_plus.py --off      -> kapat
  python klavye_isigi_plus.py --list     -> HID cihazlarını listele (tanı)
  python klavye_isigi_plus.py --sim      -> donanımsız dene
"""
import sys, os, json, math, time, struct, threading, argparse, queue, random
from collections import deque

APP_NAME = "Klavye Işığı Plus"
MSI_VID = 0x1462
EFF_OFF, EFF_STEADY, EFF_BREATHE, EFF_CYCLE = 0, 1, 2, 3
MAX_BLOCKS = 10


# --------------------------------------------------------------------------
#  Paketler (64 baytlık HID feature report'lar)
# --------------------------------------------------------------------------
def pkt_select(mask):
    b = bytearray(64)
    b[0], b[1] = 2, 1
    for i in range(32):
        b[2 + i] = (mask >> ((i * 8) & 31)) & 0xFF
    return bytes(b)


def pkt_effect(effect, period, blocks, random_flag=False):
    if not 0 <= effect <= 3:
        raise ValueError("efekt 0..3 olmalı")
    if len(blocks) > MAX_BLOCKS:
        raise ValueError("en fazla %d renk bloğu" % MAX_BLOCKS)
    period = max(1, min(0xFFFF, int(period)))
    b = bytearray(64)
    b[0], b[1], b[2] = 2, 2, effect
    b[3], b[4] = period & 0xFF, (period >> 8) & 0xFF
    b[7] = 10
    if random_flag:
        b[9] = 1
    for i, (pos, r, g, bl) in enumerate(blocks):
        b[10 + 4 * i: 14 + 4 * i] = bytes((pos & 255, r & 255, g & 255, bl & 255))
    return bytes(b)


def pkt_save():
    b = bytearray(64); b[0], b[1] = 2, 0xA0
    return bytes(b)


def pkt_cancel():
    b = bytearray(64); b[0], b[1] = 2, 0xB0
    return bytes(b)


# --------------------------------------------------------------------------
#  Modeller. 24 bölgeli klavyede bölgeler soldan sağa 9 sütun grubunda toplanır.
#  Bölgelerin yaklaşık yerleşimi: 1..11 üst sıra, 12..24 alt sıra; aynı sütundaki
#  birden çok bölge sütunu yatayda paylaşır. Gerçek yerleşimi "Kalibrasyon" ölçer.
# --------------------------------------------------------------------------
class Model:
    def __init__(self, name, pid, groups, top_rows=0):
        self.name, self.pid, self.groups = name, pid, groups
        self.all_mask = 0
        for g in groups:
            self.all_mask |= g
        self.nz = self.all_mask.bit_length()
        ng = len(groups)
        self.zone_frac = [None] * self.nz          # z -> (yatay oran 0..1, satır 0/1)
        self.zone_col = [0] * self.nz
        for gi, mask in enumerate(groups):
            zs = [z for z in range(self.nz) if mask >> z & 1]
            for row in (0, 1):
                sub = [z for z in zs if (0 if (not top_rows or z < top_rows) else 1) == row]
                for k, z in enumerate(sub):
                    self.zone_frac[z] = ((gi + (k + 0.5) / len(sub)) / ng, row)
                    self.zone_col[z] = gi


MODELS = {
    0x1603: Model("24 bölgeli klavye (VID 1462 / PID 1603)", 0x1603,
                  [6145, 24578, 32772, 65544, 131088, 262176, 524352, 3146112, 12584448], top_rows=11),
    0x1601: Model("4 bölgeli klavye (VID 1462 / PID 1601)", 0x1601, [1, 2, 4, 8]),
}


# --------------------------------------------------------------------------
#  Aktarım katmanları
# --------------------------------------------------------------------------
class MockTransport:
    def __init__(self):
        self.sent = []

    def send(self, data):
        self.sent.append(bytes(data))
        return True

    def close(self):
        pass


class WinHid:
    def __init__(self, handles, info):
        self.handles, self.active, self.info = handles, None, info
        self._hid = _win()["hid"]

    def send(self, data):
        import ctypes
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        order = ([self.active] if self.active else []) + [h for h in self.handles if h != self.active]
        for h in order:
            if self._hid.HidD_SetFeature(h, buf, len(data)):
                self.active = h
                return True
        return False

    def close(self):
        k32 = _win()["k32"]
        for h in self.handles:
            k32.CloseHandle(h)
        self.handles = []


_WIN = {}


def _win():
    if _WIN:
        return _WIN
    import ctypes
    from ctypes import wintypes as wt

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    class SP_DID(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("Guid", GUID), ("Flags", wt.DWORD),
                    ("Reserved", ctypes.c_void_p)]

    class ATTR(ctypes.Structure):
        _fields_ = [("Size", wt.ULONG), ("VendorID", wt.USHORT),
                    ("ProductID", wt.USHORT), ("Version", wt.USHORT)]

    class CAPS(ctypes.Structure):
        _fields_ = [("Usage", wt.USHORT), ("UsagePage", wt.USHORT),
                    ("InputLen", wt.USHORT), ("OutputLen", wt.USHORT),
                    ("FeatureLen", wt.USHORT), ("Reserved", wt.USHORT * 17),
                    ("Rest", wt.USHORT * 10)]

    hid = ctypes.WinDLL("hid.dll")
    sapi = ctypes.WinDLL("setupapi.dll", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    V = ctypes.c_void_p
    hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    hid.HidD_GetAttributes.argtypes = [V, ctypes.POINTER(ATTR)]
    hid.HidD_GetPreparsedData.argtypes = [V, ctypes.POINTER(V)]
    hid.HidD_FreePreparsedData.argtypes = [V]
    hid.HidD_SetFeature.argtypes = [V, V, wt.ULONG]
    hid.HidP_GetCaps.argtypes = [V, ctypes.POINTER(CAPS)]
    sapi.SetupDiGetClassDevsW.restype = V
    sapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wt.LPCWSTR, V, wt.DWORD]
    sapi.SetupDiEnumDeviceInterfaces.argtypes = [V, V, ctypes.POINTER(GUID), wt.DWORD, ctypes.POINTER(SP_DID)]
    sapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [V, ctypes.POINTER(SP_DID), V, wt.DWORD,
                                                      ctypes.POINTER(wt.DWORD), V]
    sapi.SetupDiDestroyDeviceInfoList.argtypes = [V]
    k32.CreateFileW.restype = V
    k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, V, wt.DWORD, wt.DWORD, V]
    k32.CloseHandle.argtypes = [V]
    _WIN.update(dict(ctypes=ctypes, wt=wt, GUID=GUID, SP_DID=SP_DID, ATTR=ATTR, CAPS=CAPS,
                     hid=hid, sapi=sapi, k32=k32, INVALID=ctypes.c_void_p(-1).value))
    return _WIN


def enumerate_hid(vid=MSI_VID):
    if os.name != "nt":
        return []
    w = _win()
    ctypes, wt = w["ctypes"], w["wt"]
    guid = w["GUID"]()
    w["hid"].HidD_GetHidGuid(ctypes.byref(guid))
    hdev = w["sapi"].SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x2 | 0x10)
    found, idx = [], 0
    while True:
        did = w["SP_DID"](); did.cbSize = ctypes.sizeof(did)
        if not w["sapi"].SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(guid), idx, ctypes.byref(did)):
            break
        idx += 1
        need = wt.DWORD()
        w["sapi"].SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(did), None, 0, ctypes.byref(need), None)
        buf = ctypes.create_string_buffer(need.value)
        struct.pack_into("I", buf, 0, 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6)
        if not w["sapi"].SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(did), buf, need, None, None):
            continue
        path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
        if "vid_%04x" % vid not in path.lower():
            continue
        h = w["k32"].CreateFileW(path, 0xC0000000, 3, None, 3, 0, None)
        if h in (None, w["INVALID"]):
            h = w["k32"].CreateFileW(path, 0, 3, None, 3, 0, None)
        if h in (None, w["INVALID"]):
            found.append(dict(path=path, pid=None, feat=None, handle=None))
            continue
        at = w["ATTR"](); at.Size = ctypes.sizeof(at)
        w["hid"].HidD_GetAttributes(h, ctypes.byref(at))
        pre = ctypes.c_void_p(); feat = None
        if w["hid"].HidD_GetPreparsedData(h, ctypes.byref(pre)):
            caps = w["CAPS"]()
            if w["hid"].HidP_GetCaps(pre, ctypes.byref(caps)) == 0x110000:
                feat = caps.FeatureLen
            w["hid"].HidD_FreePreparsedData(pre)
        found.append(dict(path=path, pid=at.ProductID, feat=feat, handle=h))
    w["sapi"].SetupDiDestroyDeviceInfoList(hdev)
    return found


def open_keyboard():
    cands = enumerate_hid()
    for pid, model in MODELS.items():
        good = [c for c in cands if c["pid"] == pid and c["handle"] and c["feat"] == 64]
        if good:
            good.sort(key=lambda c: "mi_00" not in c["path"].lower())
            hs = [c["handle"] for c in good]
            for c in cands:
                if c["handle"] and c["handle"] not in hs:
                    _win()["k32"].CloseHandle(c["handle"])
            return WinHid(hs, good[0]), model
    for c in cands:
        if c["handle"]:
            _win()["k32"].CloseHandle(c["handle"])
    return None, None


# --------------------------------------------------------------------------
#  Klavye sürücüsü
# --------------------------------------------------------------------------
class Keyboard:
    def __init__(self, transport, model):
        self.t, self.m = transport, model
        self.lock = threading.RLock()
        self.errors = 0
        self.lat_ms = None          # ortalama paket gönderim süresi (tanı)

    def _send(self, data):
        t0 = time.perf_counter()
        with self.lock:
            ok = self.t.send(data)
        dt = (time.perf_counter() - t0) * 1000.0
        self.lat_ms = dt if self.lat_ms is None else 0.9 * self.lat_ms + 0.1 * dt
        if not ok:
            self.errors += 1
        return ok

    def mask_effect(self, mask, eff, period, blocks):
        with self.lock:                       # seç + uygula ayrılmaz bir çift
            ok = self._send(pkt_select(mask))
            return self._send(pkt_effect(eff, period, blocks)) and ok

    def group_effect(self, g, eff, period, blocks):
        return self.mask_effect(self.m.groups[g], eff, period, blocks)

    def zone_effect(self, z, eff, period, blocks):
        return self.mask_effect(1 << z, eff, period, blocks)

    def all_effect(self, eff, period, blocks):
        return self.mask_effect(self.m.all_mask, eff, period, blocks)

    def off(self):
        return self.all_effect(EFF_OFF, 600, [(0, 0, 0, 0)])

    def save(self):
        return self._send(pkt_save())

    def cancel(self):
        return self._send(pkt_cancel())


# --------------------------------------------------------------------------
#  Renk matematiği
# --------------------------------------------------------------------------
PALETTES = {
    "Gökkuşağı": [(255, 0, 0), (255, 255, 0), (0, 255, 0), (0, 255, 255), (0, 0, 255), (255, 0, 255)],
    "Okyanus": [(0, 40, 255), (0, 200, 255), (0, 255, 170), (0, 120, 255)],
    "Gün batımı": [(255, 40, 0), (255, 140, 0), (255, 0, 120), (120, 0, 255)],
    "Ateş": [(255, 0, 0), (255, 110, 0), (255, 210, 0), (255, 50, 0)],
    "Neon": [(255, 0, 200), (0, 255, 255), (130, 0, 255), (0, 255, 120)],
    "Orman": [(0, 255, 60), (0, 150, 90), (170, 255, 0), (0, 210, 150)],
    "Buz": [(255, 255, 255), (120, 200, 255), (0, 90, 255), (120, 200, 255)],
    "Şeker": [(255, 80, 160), (255, 200, 60), (80, 220, 255), (170, 120, 255)],
    "Özel (renkler 1..N)": None,
}
FIRE_STOPS = [(255, 30, 0), (255, 100, 0), (255, 180, 0), (200, 20, 0)]
AURORA_STOPS = [(0, 255, 120), (0, 200, 210), (90, 60, 255), (0, 255, 60), (0, 120, 255)]


def shade(c, k=1.0, boost=0.0, white=0.0):
    """
    k      : parlaklık çarpanı (0..1)
    boost  : orta tonları gamma ile parlat (0..1)
    white  : beyaz karışımı (0..1). Her LED kanalı zaten en fazla 255 olabilir; daha
             parlak görünmenin tek yolu daha çok kanalı birlikte açmaktır. Siyah siyah kalır.
    """
    g = 1.0 - 0.5 * max(0.0, min(1.0, boost))
    v = [255.0 * ((max(0.0, x) / 255.0) ** g) for x in c]
    if white > 0:
        m = max(v)
        v = [x + (m - x) * white for x in v]
    return tuple(max(0, min(255, int(round(x * k)))) for x in v)


def lerp(a, b, f):
    return tuple(a[i] + (b[i] - a[i]) * f for i in range(3))


def sample(stops, t):
    n = len(stops)
    x = (t % 1.0) * n
    i = int(x) % n
    return lerp(stops[i], stops[(i + 1) % n], x - int(x))


def cyc_blocks(points, sh):
    """
    Kapalı döngü zaman çizelgesi. points = [(t, (r,g,b)), ...], t herhangi bir gerçek
    sayı (mod 1 alınır). 0 ve 100'e dikişsiz kapanan renk blokları döndürür.
    Aynı yüzdeye düşen noktalarda parlak olan kazanır.
    """
    pts = {}
    for t, col in points:
        pos = int(round((t % 1.0) * 100)) % 100
        if pos in pts and sum(col) <= sum(pts[pos]):
            continue
        pts[pos] = tuple(col)
    keys = sorted(pts)
    if 0 not in pts:
        a, b = keys[-1], keys[0]
        f = (100 - a) / float((b + 100) - a)
        pts[0] = lerp(pts[a], pts[b], f)
    blocks = [(p,) + sh(pts[p]) for p in sorted(pts)] + [(100,) + sh(pts[0])]
    if len(blocks) > MAX_BLOCKS:
        raise ValueError("çok fazla renk bloğu: %d" % len(blocks))
    return blocks


def wave_blocks(stops, phase, sh):
    """Sütunun rengi her an palette(t + phase). Palet durakları (j/n - phase) konumuna oturur."""
    n = len(stops)
    if n > MAX_BLOCKS - 2:
        raise ValueError("Donanım dalgası için en fazla %d palet rengi" % (MAX_BLOCKS - 2))
    c0 = sample(stops, phase)
    keys = {0: c0, 100: c0}
    for j in range(n):
        pos = int(round(((j / n - phase) % 1.0) * 100))
        if pos not in (0, 100):
            keys[pos] = stops[j]
    return [(p,) + sh(c) for p, c in sorted(keys.items())]


def default_settings():
    return {
        "mode": "wave_hw",
        "palette": "Gökkuşağı",
        "colors": [[255, 0, 0], [0, 0, 255], [0, 255, 0], [255, 255, 0], [255, 0, 255],
                   [0, 255, 255], [255, 128, 0], [255, 255, 255], [128, 0, 255]],
        "ncolors": 3,
        "speed": 6,           # 1 = en hızlı ... 20 = en yavaş
        "waves": 1.0,
        "ltr": True,
        "brightness": 100,
        "boost": 60,          # canlılık
        "white": 25,          # beyaz karışımı: daha parlak, biraz pastel
        "kbwidth": 18.0,      # tuş sütunlarının kapsadığı genişlik (tuş birimi)
        "zone_pos": None,     # kalibrasyon sonucu: 24 x [x, y] (tuş biriminde)
        "auto": True,
    }


def get_stops(s):
    pal = PALETTES.get(s["palette"])
    if pal is None:
        n = max(2, min(8, int(s["ncolors"])))
        pal = [tuple(c) for c in s["colors"][:n]]
    return pal


# --------------------------------------------------------------------------
#  Tuş konumları (tuş biriminde: x soldan, y satır numarası). Sanal tuş kodları
#  fiziksel konuma bağlı olduğundan Türkçe/İngilizce düzende aynı çalışır.
# --------------------------------------------------------------------------
def _build_keys():
    kx, ky = {}, {}

    def row(vks, xs, y):
        for v, x in zip(vks, xs):
            kx[v], ky[v] = x, y
    L = lambda s: [ord(c) for c in s]
    row([0x1B] + [0x70 + i for i in range(12)], [0.5] + [2.0 + i * 1.05 for i in range(12)], 0)
    row([0xC0] + L("1234567890") + [0xBD, 0xBB, 0x08], [0.5 + i for i in range(13)] + [14.0], 1)
    row([0x09] + L("QWERTYUIOP") + [0xDB, 0xDD, 0xDC], [0.75] + [2.0 + i for i in range(12)] + [14.25], 2)
    row([0x14] + L("ASDFGHJKL") + [0xBA, 0xDE, 0x0D], [0.9] + [2.3 + i for i in range(11)] + [14.0], 3)
    row([0xA0, 0xE2] + L("ZXCVBNM") + [0xBC, 0xBE, 0xBF, 0xA1],
        [0.8, 1.8] + [2.8 + i for i in range(10)] + [14.0], 4)
    row([0xA2, 0x5B, 0xA4, 0x20, 0xA5, 0xA3], [0.6, 1.9, 3.1, 7.0, 10.9, 12.4], 5)
    row([0x25, 0x26, 0x28, 0x27], [15.3, 16.3, 16.3, 17.3], 5)
    return kx, ky


KEY_X, KEY_Y = _build_keys()
Y_WEIGHT = 0.35            # dikey mesafenin ağırlığı (bölgeler çoğunlukla yatay dizili)


class KeyWatcher(threading.Thread):
    """GetAsyncKeyState ile tuş basışlarını izler. Kanca (hook) KULLANMAZ, hiçbir
    sürece enjekte etmez; yalnızca 'şu tuş basılı mı' diye sorar."""
    def __init__(self, on_key, stop_evt):
        threading.Thread.__init__(self, daemon=True)
        self.on_key, self.stop_evt = on_key, stop_evt

    def run(self):
        if os.name != "nt":
            return
        import ctypes
        gas = ctypes.windll.user32.GetAsyncKeyState
        down = set()
        while not self.stop_evt.is_set():
            for vk in KEY_X:
                if gas(vk) & 0x8000:
                    if vk not in down:
                        down.add(vk)
                        self.on_key(vk)
                else:
                    down.discard(vk)
            time.sleep(0.006)


def zone_positions(model, s):
    """Her bölgenin (x, y) konumu, tuş biriminde. Kalibrasyon varsa o, yoksa tahmin."""
    kbw = float(s.get("kbwidth", 18.0))
    cal = s.get("zone_pos")
    out = []
    for z, (xf, row) in enumerate(model.zone_frac):
        if cal and len(cal) == model.nz and cal[z]:
            out.append((float(cal[z][0]), float(cal[z][1])))
        else:
            out.append((xf * kbw, 1.8 if row == 0 else 3.6))
    return out


# --------------------------------------------------------------------------
#  Efekt bağlamı ve donanım (HW) stilleri
# --------------------------------------------------------------------------
class Ctx:
    pass


def make_ctx(kb, s):
    c = Ctx()
    c.kb, c.s, c.m = kb, s, kb.m
    c.bright = s["brightness"] / 100.0
    c.boost = s.get("boost", 0) / 100.0
    c.white = s.get("white", 0) / 100.0
    c.sh = lambda col: shade(col, c.bright, c.boost, c.white)
    c.period = max(1, int(s["speed"])) * 100
    c.nz = kb.m.nz
    c.kbw = float(s.get("kbwidth", 18.0))
    c.pos = zone_positions(kb.m, s)
    xs = [p[0] for p in c.pos]
    lo, hi = min(xs), max(xs)
    c.x = [((x - lo) / (hi - lo)) if hi > lo else 0.5 for x in xs]     # 0..1 normalize
    # sütun grupları için ortalama yatay konum
    c.gx = []
    for mask in kb.m.groups:
        zs = [z for z in range(c.nz) if mask >> z & 1]
        c.gx.append(sum(c.x[z] for z in zs) / len(zs))
    c.sign = 1 if s["ltr"] else -1
    c.waves = float(s["waves"])
    c.colors = [tuple(x) for x in s["colors"]]
    c.stops = get_stops(s)
    c.rng = random.Random()
    return c


def st_wave(c):
    return [(1 << z, EFF_CYCLE, c.period, wave_blocks(c.stops, -c.sign * c.waves * c.x[z], c.sh))
            for z in range(c.nz)]


def st_center(c):
    out = []
    for z in range(c.nz):
        d = abs(c.x[z] - 0.5) * 2.0
        out.append((1 << z, EFF_CYCLE, c.period, wave_blocks(c.stops, -c.sign * c.waves * d, c.sh)))
    return out


def st_scanner(c):
    bg, head, w = c.colors[0], c.colors[1], 0.07
    out = []
    for z in range(c.nz):
        x = c.x[z] if c.sign > 0 else 1.0 - c.x[z]
        t1, t2 = x / 2.0, 1.0 - x / 2.0
        pts = [(t1 - w, bg), (t1, head), (t1 + w, bg), (t2 - w, bg), (t2, head), (t2 + w, bg)]
        out.append((1 << z, EFF_CYCLE, c.period, cyc_blocks(pts, c.sh)))
    return out


def st_meteor(c):
    bg, head = c.colors[0], c.colors[1]
    mid = lerp(bg, head, 0.35)
    out = []
    for z in range(c.nz):
        x = c.x[z]
        tp = 0.12 + 0.6 * x if c.sign > 0 else 0.72 - 0.6 * x
        pts = [(tp - 0.03, bg), (tp, head), (tp + 0.10, mid), (tp + 0.28, bg)]
        out.append((1 << z, EFF_CYCLE, c.period, cyc_blocks(pts, c.sh)))
    return out


def st_twinkle(c):
    bg, out = c.colors[0], []
    for z in range(c.nz):
        per = int(c.period * c.rng.uniform(0.6, 1.8))
        p = c.rng.random()
        star = sample(c.stops, c.rng.random())
        pts = [(p - 0.05, bg), (p, star), (p + 0.08, bg)]
        out.append((1 << z, EFF_CYCLE, per, cyc_blocks(pts, c.sh)))
    return out


def st_fire(c):
    out = []
    for z in range(c.nz):
        per = int(c.period * c.rng.uniform(0.25, 0.6))
        pts = []
        for i in range(6):
            f = c.rng.uniform(0.3, 1.0)
            col = tuple(v * f for v in sample(FIRE_STOPS, c.rng.random()))
            pts.append((i / 6.0 + c.rng.uniform(-0.04, 0.04), col))
        out.append((1 << z, EFF_CYCLE, per, cyc_blocks(pts, c.sh)))
    return out


def st_aurora(c):
    out = []
    for z in range(c.nz):
        per = int(c.period * c.rng.uniform(1.6, 2.6))
        ph = -0.9 * c.x[z] + c.rng.uniform(-0.08, 0.08)
        out.append((1 << z, EFF_CYCLE, per, wave_blocks(AURORA_STOPS, ph, c.sh)))
    return out


def st_heartbeat(c):
    bg, pk = c.colors[0], c.colors[1]
    pts = [(0.0, bg), (0.06, pk), (0.14, lerp(bg, pk, 0.15)), (0.22, lerp(bg, pk, 0.8)), (0.34, bg)]
    return [(c.m.all_mask, EFF_CYCLE, int(c.period * 1.4), cyc_blocks(pts, c.sh))]


def st_siren(c):
    A, B, off = c.colors[0], c.colors[1], (0, 0, 0)
    def flash(col, shift):
        pts = [(0.00, col), (0.05, col), (0.06, off), (0.12, off), (0.13, col), (0.18, col), (0.19, off)]
        return [(t + shift, k) for t, k in pts]
    left = sum(1 << z for z in range(c.nz) if c.x[z] < 0.5)
    right = c.m.all_mask & ~left
    per = max(1, c.period // 2)
    return [(left, EFF_CYCLE, per, cyc_blocks(flash(A, 0.0), c.sh)),
            (right, EFF_CYCLE, per, cyc_blocks(flash(B, 0.5), c.sh))]


def st_gradient(c):
    return [(1 << z, EFF_STEADY, 600,
             [(0,) + c.sh(sample(c.stops, -c.sign * c.waves * c.x[z] * 0.85))]) for z in range(c.nz)]


HW_STYLES = {
    "wave_hw": st_wave, "center": st_center, "scanner": st_scanner, "meteor": st_meteor,
    "twinkle": st_twinkle, "fire": st_fire, "aurora": st_aurora, "heartbeat": st_heartbeat,
    "siren": st_siren, "gradient": st_gradient,
}


# --------------------------------------------------------------------------
#  Yazılım (PC) stilleri için boyayıcı: sadece değişen bölgelere, en çok değişenden
#  başlayarak, aynı renkli bölgeleri tek komutta birleştirerek ve zaman bütçesiyle
#  paket gönderir. Tutukluğu azaltan kısım budur.
# --------------------------------------------------------------------------
class Painter:
    def __init__(self, kb, masks, q=4):
        self.kb, self.masks, self.q = kb, masks, q
        self.last = [None] * len(masks)

    def _quant(self, c):
        q = self.q
        return tuple(min(255, int(round(v / q)) * q) for v in c)

    def paint(self, colors, budget=0.05, exact=False):
        cols = [self._quant(c) for c in colors]
        ch = []
        for i, c in enumerate(cols):
            l = self.last[i]
            if l is None:
                ch.append((1e9, i))
            else:
                d = max(abs(a - b) for a, b in zip(c, l))
                if d >= self.q or (exact and d > 0):
                    ch.append((d, i))
        ch.sort(reverse=True)
        done, t0 = set(), time.perf_counter()
        for _, i in ch:
            if i in done:
                continue
            c, mask, ids = cols[i], self.masks[i], [i]
            for _, j in ch:
                if j not in done and j != i and cols[j] == c:
                    mask |= self.masks[j]
                    ids.append(j)
            self.kb.mask_effect(mask, EFF_STEADY, 600, [(0,) + c])
            for j in ids:
                self.last[j] = c
                done.add(j)
            if time.perf_counter() - t0 > budget:
                break
        return len(done)


def f_wave_sw(c, eng):
    cyc = max(1, int(c.s["speed"])) * 1.0
    t0 = time.time()
    def frame(now):
        t = now - t0
        return [c.sh(sample(c.stops, t / cyc - c.sign * c.waves * x)) for x in c.gx], False
    return frame


def _blob_frame(c, eng, ring):
    kbw, speed = c.kbw, max(1, int(c.s["speed"]))
    bg = c.sh(c.colors[0])
    rate = 6.67 * kbw / speed                      # tuş birimi / sn
    sigma = kbw * (0.07 if ring else 0.09)
    life = ((kbw + 3 * sigma) / rate + 0.15) if ring else (0.3 + 0.25 * speed)
    shots, count = [], [0]
    def frame(now):
        while eng.events:
            kx, ky = eng.events.popleft()
            col = c.sh(sample(c.stops, (count[0] * 0.17) % 1.0))
            count[0] += 1
            shots.append((kx, ky, now, col))
        shots[:] = [r for r in shots if now - r[2] < life]
        out = []
        for z in range(c.nz):
            zx, zy = c.pos[z]
            acc = list(bg)
            for kx, ky, t0, col in shots:
                age = now - t0
                d = math.hypot(zx - kx, (zy - ky) * Y_WEIGHT)
                if ring:
                    k = math.exp(-((d - rate * age) / sigma) ** 2) * (1.0 - age / life)
                    if age < 0.14:                       # tuşun olduğu yerde net bir parlama
                        k = max(k, math.exp(-(d / sigma) ** 2) * (1.0 - age / 0.14))
                else:
                    k = math.exp(-(d / sigma) ** 2) * math.exp(-age / (life / 3.0))
                for i in range(3):
                    acc[i] = acc[i] * (1 - k) + col[i] * k
            out.append(tuple(int(round(v)) for v in acc))
        return out, not shots
    return frame


def f_ripple(c, eng):
    return _blob_frame(c, eng, True)


def f_glow(c, eng):
    return _blob_frame(c, eng, False)


def _cpu_reader():
    if os.name != "nt":
        t0 = time.time()
        return lambda: 0.5 + 0.45 * math.sin((time.time() - t0) / 2.0)
    import ctypes
    from ctypes import wintypes as wt
    k32 = ctypes.WinDLL("kernel32.dll")
    prev = [None]
    def read():
        i, k, u = wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        k32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
        v = lambda f: (f.dwHighDateTime << 32) | f.dwLowDateTime
        cur = (v(i), v(k), v(u))
        if prev[0] is None:
            prev[0] = cur
            return 0.0
        di, dk, du = (cur[n] - prev[0][n] for n in range(3))
        prev[0] = cur
        tot = dk + du
        return max(0.0, min(1.0, 1.0 - di / tot)) if tot > 0 else 0.0
    return read


def f_cpu(c, eng):
    read, st = _cpu_reader(), {"t": 0.0, "load": 0.0, "shown": 0.0}
    lo, hi = c.colors[0], c.colors[1]
    def frame(now):
        if now - st["t"] >= 0.5:
            st["t"], st["load"] = now, read()
        st["shown"] += (st["load"] - st["shown"]) * 0.15
        out = []
        for z in range(c.nz):
            x = c.x[z]
            out.append(c.sh(lerp(lo, hi, x)) if x <= st["shown"] + 0.04 else (0, 0, 0))
        return out, False
    return frame


SW_STYLES = {"wave_sw": f_wave_sw, "ripple": f_ripple, "glow": f_glow, "cpu": f_cpu}
SW_ON_GROUPS = {"wave_sw"}          # 9 sütun yeter; daha az paket


# --------------------------------------------------------------------------
#  Motor
# --------------------------------------------------------------------------
class Engine:
    def __init__(self, kb, log=print):
        self.kb, self.log = kb, log
        self.stop_evt = threading.Event()
        self.threads = []
        self.events = deque(maxlen=64)
        self.fps = 0.0
        self._lock = threading.Lock()

    def stop(self):
        self.stop_evt.set()
        for th in self.threads:
            if th.is_alive():
                th.join(timeout=3)
        self.threads = []
        self.stop_evt = threading.Event()

    def press(self, kx, ky):
        self.events.append((kx, ky))

    def _spawn(self, fn, *args):
        th = threading.Thread(target=fn, args=args, daemon=True)
        self.threads.append(th)
        th.start()

    def _send_hw(self, cmds):
        merged = {}
        for mask, eff, period, blocks in cmds:
            key = (eff, period, tuple(blocks))
            merged[key] = merged.get(key, 0) | mask
        ok = True
        for (eff, period, blocks), mask in merged.items():
            ok &= self.kb.mask_effect(mask, eff, period, list(blocks))
        return ok

    def apply(self, s):
        with self._lock:
            self.stop()
            kb, mode = self.kb, s["mode"]
            c = make_ctx(kb, s)
            ok = True
            if mode == "off":
                ok = kb.off()
            elif mode == "steady":
                ok = kb.all_effect(EFF_STEADY, 600, [(0,) + c.sh(c.colors[0])])
            elif mode == "columns":
                for g in range(len(kb.m.groups)):
                    ok &= kb.group_effect(g, EFF_STEADY, 600, [(0,) + c.sh(c.colors[g % len(c.colors)])])
            elif mode == "breathe":
                a, b = c.sh(c.colors[0]), c.sh(c.colors[1])
                ok = kb.all_effect(EFF_BREATHE, c.period, [(0,) + a, (50,) + b, (100,) + a])
            elif mode == "cycle":
                n = max(2, min(8, int(s["ncolors"])))
                cl = [c.sh(x) for x in c.colors[:n]]
                blocks = [(int(round(i * 100 / n)),) + cl[i] for i in range(n)] + [(100,) + cl[0]]
                ok = kb.all_effect(EFF_CYCLE, c.period, blocks)
            elif mode in HW_STYLES:
                ok = self._send_hw(HW_STYLES[mode](c))
            elif mode in SW_STYLES:
                self._spawn(self._sw_loop, c, SW_STYLES[mode], mode)
                if mode in ("ripple", "glow"):
                    stop = self.stop_evt
                    w = KeyWatcher(lambda vk: self.press(KEY_X[vk], KEY_Y[vk]), stop)
                    self.threads.append(w)
                    w.start()
            else:
                raise ValueError("bilinmeyen mod: %s" % mode)
            if not ok:
                self.log("UYARI: bazı paketler gönderilemedi (hata: %d)" % kb.errors)
            return ok

    def _sw_loop(self, c, factory, mode):
        stop = self.stop_evt
        frame = factory(c, self)
        if mode in SW_ON_GROUPS:
            masks = list(self.kb.m.groups)
        else:
            masks = [1 << z for z in range(c.nz)]
        painter = Painter(self.kb, masks)
        frames, tl = 0, time.time()
        while not stop.is_set():
            now = time.time()
            colors, exact = frame(now)
            painter.paint(colors, budget=0.05, exact=exact)
            frames += 1
            if now - tl >= 1.0:
                self.fps = frames / (now - tl)
                frames, tl = 0, now
            time.sleep(0.004)


# --------------------------------------------------------------------------
#  Ayarlar
# --------------------------------------------------------------------------
def _settings_base():
    return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")


def settings_path():
    d = os.path.join(_settings_base(), "KlavyeIsigiPlus")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "settings.json")


def load_settings():
    s = default_settings()
    path = settings_path()
    if not os.path.exists(path):         # eski sürümün ayar klasöründen devral
        old = os.path.join(_settings_base(), "MSIKlavyeIsigiPlus", "settings.json")
        if os.path.exists(old):
            path = old
    try:
        with open(path, "r", encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    try:
        with open(settings_path(), "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


# --------------------------------------------------------------------------
#  Arayüz
# --------------------------------------------------------------------------
MODES = [
    # anahtar, etiket, açıklama
    ("off", "Kapalı", "Tüm ışıklar kapanır."),
    ("steady", "Sabit renk", "Renk 1 tüm klavyede sabit yanar."),
    ("columns", "Sütun renkleri", "Renk 1..9 soldan sağa 9 sütuna atanır."),
    ("gradient", "Gradyan (sabit)", "Seçili palet klavye boyunca sabit bir geçiş olarak yayılır. [HW]"),
    ("breathe", "Nefes alma", "Renk 1 ⇄ Renk 2. Renk 2 siyahsa klasik nefes. [HW]"),
    ("cycle", "Renk döngüsü", "Renk 1..N arası tüm klavye birlikte değişir. [HW]"),
    ("wave_hw", "Akan dalga  [HW]", "Palet soldan sağa (veya tersine) akar. Uygulama kapansa da sürer."),
    ("center", "Merkezden dışa dalga  [HW]", "Dalga ortadan kenarlara yayılır (Ters yön: kenarlardan içe)."),
    ("aurora", "Aurora (kuzey ışıkları)  [HW]", "Yavaş, organik; her bölge biraz farklı hızda süzülür."),
    ("scanner", "Tarayıcı (gidip gelen ışık)  [HW]", "Renk 2 ışık, Renk 1 arka plan; sağa sola gidip gelir."),
    ("meteor", "Meteor / kuyruklu yıldız  [HW]", "Renk 2 baş, kuyruğu Renk 1'e sönerek akar."),
    ("twinkle", "Yıldızlar (pırıltı)  [HW]", "Arka plan Renk 1; bölgeler rastgele paletten renkle pırıldar."),
    ("fire", "Ateş / şömine  [HW]", "Her bölge farklı hızda alev gibi titrer. (Palet/renk kullanmaz.)"),
    ("heartbeat", "Kalp atışı  [HW]", "Arka plan Renk 1, atış Renk 2; çift vuruşlu nabız."),
    ("siren", "Polis sireni  [HW]", "Sol yarı Renk 1, sağ yarı Renk 2 ile sırayla çakar."),
    ("wave_sw", "Akan dalga (yazılım)  [PC]", "Donanım dalgası takılırsa dene. Uygulama açık kalmalı."),
    ("ripple", "Tuştan yayılan halka  [PC]", "Arka plan Renk 1. Bastığın tuştan halka yayılır; renk paletten."),
    ("glow", "Tuş parıltısı (iz bırakır)  [PC]", "Bastığın tuşun çevresi parlar ve yavaşça söner."),
    ("cpu", "CPU yük çubuğu  [PC]", "Soldan sağa dolan çubuk: işlemci yükü. Renk 1 → Renk 2 geçişi."),
]
MODE_INFO = {k: (l, h) for k, l, h in MODES}


def run_gui(kb, sim):
    import tkinter as tk
    from tkinter import ttk, colorchooser, messagebox

    s = load_settings()
    q = queue.Queue()
    eng = Engine(kb, log=lambda m: q.put(m))
    root = tk.Tk()
    root.title(APP_NAME)
    root.resizable(False, False)
    hexc = lambda c: "#%02x%02x%02x" % tuple(c)

    status = ("Bağlı: %s" % kb.m.name) if not sim else "SİMÜLASYON modu (donanım yok)"
    ttk.Label(root, text=status, font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, columnspan=2, padx=10, pady=(10, 4), sticky="w")

    # ---- mod listesi
    mf = ttk.LabelFrame(root, text="Stil   ([HW] donanım: takılmaz, uygulama kapansa da sürer)")
    mf.grid(row=1, column=0, rowspan=2, padx=10, pady=4, sticky="nsew")
    lb = tk.Listbox(mf, height=19, width=38, exportselection=False, activestyle="none")
    sb = ttk.Scrollbar(mf, orient="vertical", command=lb.yview)
    lb.configure(yscrollcommand=sb.set)
    for k, label, _ in MODES:
        lb.insert("end", label)
    lb.pack(side="left", padx=(8, 0), pady=6)
    sb.pack(side="left", fill="y", pady=6)
    mode_var = tk.StringVar(value=s["mode"] if s["mode"] in MODE_INFO else "wave_hw")
    help_var = tk.StringVar()
    keys = [k for k, _, _ in MODES]
    lb.selection_set(keys.index(mode_var.get()))
    lb.see(keys.index(mode_var.get()))
    ttk.Label(root, textvariable=help_var, wraplength=330, foreground="#444").grid(
        row=3, column=0, padx=10, sticky="w")

    # ---- renkler
    cf = ttk.LabelFrame(root, text="Renkler (tıkla ve seç)")
    cf.grid(row=1, column=1, padx=10, pady=4, sticky="nsew")
    btns = []

    def pick(i):
        res = colorchooser.askcolor(color=hexc(s["colors"][i]), parent=root, title="Renk %d" % (i + 1))
        if res and res[0]:
            s["colors"][i] = [int(v) for v in res[0]]
            btns[i].configure(bg=hexc(s["colors"][i]))
            changed()

    for i in range(9):
        b = tk.Button(cf, text=str(i + 1), width=4, height=2, bg=hexc(s["colors"][i]), fg="white",
                      command=lambda i=i: pick(i))
        b.grid(row=0, column=i, padx=2, pady=6)
        btns.append(b)
    nrow = ttk.Frame(cf)
    nrow.grid(row=1, column=0, columnspan=9, pady=(0, 6))
    ttk.Label(nrow, text="Döngü/özel palet renk sayısı:").pack(side="left")
    ncol_var = tk.IntVar(value=int(s["ncolors"]))
    ttk.Spinbox(nrow, from_=2, to=8, width=3, textvariable=ncol_var, command=lambda: changed()).pack(side="left", padx=4)

    # ---- ayarlar
    sf = ttk.LabelFrame(root, text="Ayarlar")
    sf.grid(row=2, column=1, padx=10, pady=4, sticky="nsew")
    pal_var = tk.StringVar(value=s["palette"])
    speed_var = tk.IntVar(value=int(s["speed"]))
    waves_var = tk.DoubleVar(value=float(s["waves"]))
    ltr_var = tk.BooleanVar(value=bool(s["ltr"]))
    bri_var = tk.IntVar(value=int(s["brightness"]))
    boost_var = tk.IntVar(value=int(s["boost"]))
    white_var = tk.IntVar(value=int(s["white"]))
    kbw_var = tk.DoubleVar(value=float(s["kbwidth"]))
    auto_var = tk.BooleanVar(value=bool(s["auto"]))

    ttk.Label(sf, text="Palet").grid(row=0, column=0, sticky="w", padx=6, pady=3)
    cb = ttk.Combobox(sf, textvariable=pal_var, values=list(PALETTES), state="readonly", width=24)
    cb.grid(row=0, column=1, sticky="w", padx=6)
    cb.bind("<<ComboboxSelected>>", lambda e: changed())

    def slider(row, label, var, lo, hi, res=1):
        ttk.Label(sf, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=2)
        sc = tk.Scale(sf, from_=lo, to=hi, resolution=res, orient="horizontal", length=210, variable=var)
        sc.grid(row=row, column=1, sticky="w", padx=6)
        sc.bind("<ButtonRelease-1>", lambda e: changed())

    slider(1, "Süre / hız\n(1 hızlı … 20 yavaş)", speed_var, 1, 20)
    slider(2, "Dalga genişliği", waves_var, 0.3, 3.0, 0.1)
    slider(3, "Parlaklık %", bri_var, 5, 100)
    slider(4, "Beyaz karışımı %\n(parlaklığı artırır,\nrenkleri soldurur)", white_var, 0, 100)
    slider(5, "Canlılık %\n(ara tonları parlat)", boost_var, 0, 100)
    slider(6, "Klavye genişliği\n(tuş birimi; numpad\nyoksa ~18, varsa ~23)", kbw_var, 14, 25, 0.5)
    ttk.Checkbutton(sf, text="Soldan sağa / dışa doğru aksın", variable=ltr_var,
                    command=lambda: changed()).grid(row=7, column=0, columnspan=2, sticky="w", padx=6)
    ttk.Checkbutton(sf, text="Değişiklikte otomatik uygula", variable=auto_var).grid(
        row=8, column=0, columnspan=2, sticky="w", padx=6, pady=(0, 6))

    logbox = tk.Text(root, height=6, width=96, state="disabled", bg="#f6f6f6")
    logbox.grid(row=5, column=0, columnspan=2, padx=10, pady=4)

    def log(msg):
        q.put(msg)
    eng.log = log

    def pump():
        try:
            while True:
                m = q.get_nowait()
                logbox.configure(state="normal")
                logbox.insert("end", time.strftime("%H:%M:%S ") + m + "\n")
                logbox.see("end")
                logbox.configure(state="disabled")
        except queue.Empty:
            pass
        info = APP_NAME
        if kb.lat_ms:
            info += "  —  paket: %.1f ms" % kb.lat_ms
        if eng.fps and mode_var.get() in SW_STYLES:
            info += "  —  %.0f kare/sn" % eng.fps
        root.title(info)
        root.after(300, pump)

    job = {"id": None}

    def collect():
        sel = lb.curselection()
        if sel:
            mode_var.set(keys[sel[0]])
        s["mode"] = mode_var.get()
        s["palette"] = pal_var.get()
        s["speed"] = int(speed_var.get())
        s["waves"] = round(float(waves_var.get()), 2)
        s["ltr"] = bool(ltr_var.get())
        s["brightness"] = int(bri_var.get())
        s["boost"] = int(boost_var.get())
        s["white"] = int(white_var.get())
        s["kbwidth"] = float(kbw_var.get())
        s["ncolors"] = int(ncol_var.get())
        s["auto"] = bool(auto_var.get())
        help_var.set(MODE_INFO[s["mode"]][1])

    def do_apply():
        collect()
        save_settings(s)
        def work():
            try:
                eng.apply(s)
                log("Uygulandı: %s" % MODE_INFO[s["mode"]][0].strip())
            except Exception as e:
                log("HATA: %s" % e)
        threading.Thread(target=work, daemon=True).start()

    def changed():
        collect()
        if s["auto"]:
            if job["id"]:
                root.after_cancel(job["id"])
            job["id"] = root.after(350, do_apply)

    lb.bind("<<ListboxSelect>>", lambda e: changed())

    def do_save():
        def work():
            eng.stop()
            log("Klavyenin belleğine kaydedildi." if kb.save() else "Kaydetme başarısız.")
        threading.Thread(target=work, daemon=True).start()

    def do_cancel():
        def work():
            eng.stop()
            log("Kaydedilmemişler iptal edildi (klavyedeki kayıtlı ayara dönüldü)." if kb.cancel()
                else "İptal komutu gönderilemedi.")
        threading.Thread(target=work, daemon=True).start()

    def do_test():
        def work():
            eng.stop()
            log("Bölge testi: her bölge sırayla beyaz yanar. Hangi tuşların altında olduğuna bak.")
            for z in range(kb.m.nz):
                kb.off()
                kb.zone_effect(z, EFF_STEADY, 600, [(0, 255, 255, 255)])
                log("Bölge %d / %d" % (z + 1, kb.m.nz))
                time.sleep(0.6)
            eng.apply(s)
            log("Test bitti, ayar geri yüklendi.")
        threading.Thread(target=work, daemon=True).start()

    def do_calibrate():
        """Her bölge sırayla yanar; sen o bölgenin üstündeki bir tuşa basarsın."""
        collect()
        eng.stop()
        nz = kb.m.nz
        default_pos = zone_positions(kb.m, dict(s, zone_pos=None))
        res = [None] * nz
        st = {"i": 0, "t": 0.0, "pending": None}
        stop = threading.Event()
        kq = queue.Queue()
        KeyWatcher(lambda vk: kq.put(vk), stop).start()
        win = tk.Toplevel(root)
        win.title("Bölge kalibrasyonu")
        lbl = ttk.Label(win, wraplength=420, font=("Segoe UI", 10))
        lbl.pack(padx=14, pady=12)
        info = ttk.Label(win, wraplength=420, foreground="#555",
                         text="Yanan bölgenin tam üstünde/altında kalan bir tuşa bas. Bölge birkaç tuşu "
                              "kaplıyorsa ortadakini seç. Göremiyorsan Atla'ya bas.")
        info.pack(padx=14)

        def show():
            i = st["i"]
            if i >= nz:
                return finish()
            kb.off()
            kb.zone_effect(i, EFF_STEADY, 600, [(0, 255, 255, 255)])
            lbl.configure(text="Bölge %d / %d yanıyor. Üstündeki tuşa bas." % (i + 1, nz))
            st["t"] = time.time()

        def finish(cancel=False):
            stop.set()
            win.destroy()
            if cancel:
                log("Kalibrasyon iptal edildi.")
                eng.apply(s)
                return
            s["zone_pos"] = [list(res[z]) if res[z] else list(default_pos[z]) for z in range(nz)]
            save_settings(s)
            log("Kalibrasyon kaydedildi (%d/%d bölge ölçüldü)." % (sum(1 for r in res if r), nz))
            eng.apply(s)

        def tick():
            if stop.is_set():
                return
            try:
                while True:
                    vk = kq.get_nowait()
                    if time.time() - st["t"] > 0.5 and st["i"] < nz:       # bölge yanınca gelen ilk basış
                        res[st["i"]] = (KEY_X[vk], KEY_Y[vk])
                        st["i"] += 1
                        show()
            except queue.Empty:
                pass
            win.after(40, tick)

        bar = ttk.Frame(win)
        bar.pack(pady=10)
        def skip():
            if st["i"] < nz:
                st["i"] += 1
                show()
        def back():
            if st["i"] > 0:
                st["i"] -= 1
                res[st["i"]] = None
                show()
        ttk.Button(bar, text="Geri", command=back).pack(side="left", padx=4)
        ttk.Button(bar, text="Atla", command=skip).pack(side="left", padx=4)
        ttk.Button(bar, text="İptal", command=lambda: finish(True)).pack(side="left", padx=4)
        win.protocol("WM_DELETE_WINDOW", lambda: finish(True))
        show()
        tick()

    def do_reset_cal():
        s["zone_pos"] = None
        save_settings(s)
        log("Kalibrasyon silindi, tahmini yerleşim kullanılacak.")
        changed()

    def on_close():
        eng.stop()
        collect()
        save_settings(s)
        root.destroy()

    bf = ttk.Frame(root)
    bf.grid(row=4, column=0, columnspan=2, pady=6)
    for text, cmd in [("Uygula", do_apply), ("Bölge testi", do_test), ("Kalibrasyon", do_calibrate),
                      ("Kal. sıfırla", do_reset_cal), ("Klavyeye kalıcı kaydet", do_save),
                      ("Kayıtlıya dön", do_cancel)]:
        ttk.Button(bf, text=text, command=cmd).pack(side="left", padx=4)

    collect()
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(300, pump)
    if s["auto"]:
        root.after(500, do_apply)
    root.mainloop()


# --------------------------------------------------------------------------
#  Giriş noktası
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("--apply", action="store_true", help="son ayarı uygula")
    ap.add_argument("--off", action="store_true", help="ışıkları kapat")
    ap.add_argument("--list", action="store_true", help="HID cihazlarını listele")
    ap.add_argument("--sim", action="store_true", help="donanım olmadan çalıştır")
    a = ap.parse_args()

    if a.list:
        if os.name != "nt":
            print("Bu komut yalnızca Windows'ta çalışır.")
            return
        for c in enumerate_hid():
            print("pid=%s feature_len=%s açıldı=%s\n   %s" % (
                hex(c["pid"]) if c["pid"] else "?", c["feat"], bool(c["handle"]), c["path"]))
        return

    if a.sim:
        kb = Keyboard(MockTransport(), MODELS[0x1603])
    else:
        if os.name != "nt":
            print("Bu uygulama Windows içindir. Denemek için --sim kullan.")
            return
        tr, model = open_keyboard()
        if not tr:
            msg = ("Uyumlu klavye (VID 1462 / PID 1603 veya 1601) bulunamadı ya da açılamadı.\n"
                   "- Üreticinin klavye aydınlatma yazılımı açıksa kapat.\n"
                   "- Programı 'Yönetici olarak çalıştır' ile dene.\n"
                   "- 'python klavye_isigi_plus.py --list' çıktısını paylaş.")
            try:
                import tkinter as tk
                from tkinter import messagebox
                r = tk.Tk(); r.withdraw(); messagebox.showerror(APP_NAME, msg); r.destroy()
            except Exception:
                print(msg)
            return
        kb = Keyboard(tr, model)

    if a.off:
        kb.off()
        return
    if a.apply:
        s = load_settings()
        eng = Engine(kb)
        eng.apply(s)
        if s["mode"] in SW_STYLES:
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                eng.stop()
        return
    run_gui(kb, a.sim)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
EA Station - daemon de control para estación base TETRA
2026

- Sigue el log (journald) del motor radio (BlueStation / Nexus-BS) y lo
  convierte en eventos: registros, llamadas de grupo, SDS, estado.
- Genera el config.toml del motor a partir de /etc/eastation/eastation.json
  y una plantilla (bluestation.toml.tpl).
- Sirve el panel web y una API REST + SSE (eventos en vivo).

Solo usa la librería estándar de Python (nada que instalar).
Modo demo:  python3 eastation.py --demo --port 8080 --web ../web
"""
import argparse, base64, hashlib, json, os, random, re, shutil, subprocess
import threading, time, collections
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

VERSION = "0.28.0"
ETC = "/etc/eastation"
MASK = "••••"
PROFILE_NET_KEYS = ("mcc", "mnc", "core_host", "core_port", "core_tls", "core_user", "core_pass")

# Plantilla para el diseño Nextion de EA8DLF (Tetra_JCT_Nextion_Display):
# page0 reposo · page1 voz · page3 emergencia · page4 SDS
NEXTION_EA8DLF = {
    "enabled": False, "port": "/dev/serial0", "baud": 9600, "refresh_secs": 5, "encoding": "latin-1",
    "post_call_secs": 20, "sds_secs": 15, "emergency_secs": 25, "sds_line_chars": 30,
    "on_idle": ['page 0', 't_ip.txt="IP: {ip:.18}"', 't_temp.txt="{temp}°C"', 't_volt.txt="{volt}"',
                't_hora.txt="{time}"', 't_fecha.txt="{date}"', 't_mcc.txt="MCC:{mcc} MNC:{mnc}"',
                't_hist1.txt="{hist1:.50}"', 't_hist2.txt="{hist2:.50}"'],
    "on_call_start": ['page 1', 't_freq.txt="{freq_line:.45}"', 't_main.txt="{callsign}  {name:.22}"',
                      't_pais.txt="{pais:.20}"', 't_provincia.txt="{region:.25}"', 't_tipo.txt="{tipo:.25}"',
                      't_mcc_p1.txt="MCC:{mcc} MNC:{mnc}"', 't_tg.txt="TG: {gssi}"',
                      't_log1.txt="{log1:.50}"', 't_log2.txt="{log2:.50}"', 't_log3.txt="{log3:.50}"',
                      't_log4.txt="{log4:.50}"', 't_log5.txt="{log5:.50}"'],
    "on_call_tick": ['t_hora.txt="{time_s}  {elapsed} s  {temp}°C"'],
    "on_call_end": ['t_tipo.txt="Fin · {dur} s"', 't_log1.txt="{log1:.50}"', 't_log2.txt="{log2:.50}"',
                    't_log3.txt="{log3:.50}"', 't_log4.txt="{log4:.50}"', 't_log5.txt="{log5:.50}"'],
    "on_sds": ['page 4', 't_sfreq.txt="{freq_line:.45}"', 't_sds.txt="{callsign}  {name:.22}"',
               't_hora.txt="{date} {time}"', 't_smg.txt="{sds1}"', 't_smg2.txt="{sds2}"', 't_smg3.txt="{sds3}"',
               't_smg4.txt="{sds4}"', 't_smg5.txt="{sds5}"'],
    "on_emergency": ['page 3', 't_emerg_call.txt="{callsign} {name:.22}"', 't_emerg_issi.txt="ISSI: {issi}"',
                     't_emerg_tg.txt="TG: {dst}"', 't_emerg_gps.txt="GPS: --"', 't_ecalle.txt=""',
                     't_epob.txt="{region:.40}"', 't_emerg_hora.txt="{date} {time_s}"'],
    "on_register": [],
}
# Plantilla para el diseño propio «EA Station 480×320» (NX4832K035 y similares, carpeta nextion/ del repositorio):
# page0 reposo · page1 voz · page3 emergencia · page4 SDS. Las banderas van dentro del .tft (imágenes 0-84).
NX_FLAGS = ("es pt ad fr it de gb ie nl be lu ch at pl cz sk hu ro bg gr hr si rs ba me mk al dk no se fi is ee lv lt ua by "
            "ru tr cy mt mc sm us ca mx gt sv hn ni cr pa cu do pr ve co ec pe bo cl ar uy py br au nz jp kr cn tw ph th "
            "my id in za ma dz tn eg il ae sa").split()
NEXTION_EA480 = dict(NEXTION_EA8DLF, **{
    "on_idle": ['page 0', 't_hora.txt="{time}"', 't_fecha.txt="{date}"', 't_ip.txt="IP {ip:.18}"', 't_mcc.txt="{net_line:.30}"',
                't_temp.txt="{temp}°C"', 't_volt.txt="{volt}"', 't_hist1.txt="{hist1:.48}"', 't_hist2.txt="{hist2:.48}"'],
    "on_call_start": ['page 1', 't_freq.txt="{freq_line:.38}"', 't_ip.txt="IP {ip:.18}"', 't_main.txt="{callsign}  {name:.18}"',
                      'p_flag.pic={flag_pic}', 't_pais.txt="{pais:.18}"', 't_provincia.txt="{region:.28}"', 't_tg.txt="TG: {gssi:.12}"',
                      't_tipo.txt="{tipo:.24}"', 't_mcc_p1.txt="{net_line:.24}"', 't_log1.txt="{log1:.48}"', 't_log2.txt="{log2:.48}"',
                      't_log3.txt="{log3:.48}"', 't_log4.txt="{log4:.48}"', 't_log5.txt="{log5:.48}"'],
    "on_call_tick": ['t_hora.txt="{time_s}  {elapsed} s  {temp}°C"'],
    "on_sds": ['page 4', 't_sfreq.txt="{freq_line:.50}"', 't_sds.txt="{callsign}  {name:.18}"', 'p_flag.pic={flag_pic}',
               't_hora.txt="{date} {time}"', 't_smg.txt="{sds1}"', 't_smg2.txt="{sds2}"', 't_smg3.txt="{sds3}"',
               't_smg4.txt="{sds4}"', 't_smg5.txt="{sds5}"'],
    "on_emergency": ['page 3', 't_emerg_call.txt="{callsign} {name:.18}"', 'p_flag.pic={flag_pic}', 't_emerg_issi.txt="ISSI: {issi}"',
                     't_emerg_tg.txt="TG: {dst:.12}"', 't_emerg_gps.txt="GPS: --"', 't_ecalle.txt=""',
                     't_epob.txt="{region:.40}"', 't_emerg_hora.txt="{date} {time_s}"'],
})
# Versión 3,2" (400×240: NX4024T032 / NX4024K032): mismos objetos, 3 líneas de últimos pases
NEXTION_EA400 = dict(NEXTION_EA480, **{
    "sds_line_chars": 40,
    "on_call_start": [c for c in NEXTION_EA480["on_call_start"] if not c.startswith(("t_log4", "t_log5"))],
    "on_call_end": ['t_tipo.txt="Fin · {dur} s"', 't_log1.txt="{log1:.44}"', 't_log2.txt="{log2:.44}"', 't_log3.txt="{log3:.44}"'],
})
NX_EVENTS = ("on_idle", "on_call_start", "on_call_tick", "on_call_end", "on_sds", "on_emergency", "on_register")

# Prefijos de indicativo -> país (el más largo gana)
PREFIJOS = {"EA": "España", "EB": "España", "EC": "España", "ED": "España", "EE": "España", "EF": "España",
    "EG": "España", "EH": "España", "AM": "España", "AN": "España", "AO": "España", "CT": "Portugal", "CS": "Portugal",
    "CR": "Portugal", "CU": "Azores", "F": "Francia", "TM": "Francia", "I": "Italia", "IZ": "Italia", "IK": "Italia",
    "DL": "Alemania", "DA": "Alemania", "DB": "Alemania", "DC": "Alemania", "DD": "Alemania", "DF": "Alemania",
    "DG": "Alemania", "DH": "Alemania", "DJ": "Alemania", "DK": "Alemania", "DM": "Alemania", "DO": "Alemania",
    "G": "Inglaterra", "M": "Inglaterra", "2E": "Inglaterra", "GM": "Escocia", "MM": "Escocia", "GW": "Gales",
    "MW": "Gales", "GI": "Irlanda del Norte", "EI": "Irlanda", "ON": "Bélgica", "PA": "Países Bajos", "PD": "Países Bajos",
    "PE": "Países Bajos", "PH": "Países Bajos", "HB9": "Suiza", "OE": "Austria", "SP": "Polonia", "SQ": "Polonia",
    "SO": "Polonia", "OK": "Chequia", "OL": "Chequia", "OM": "Eslovaquia", "YO": "Rumanía", "LZ": "Bulgaria",
    "SV": "Grecia", "9A": "Croacia", "S5": "Eslovenia", "HA": "Hungría", "HG": "Hungría", "OZ": "Dinamarca",
    "SM": "Suecia", "SA": "Suecia", "LA": "Noruega", "LB": "Noruega", "OH": "Finlandia", "LY": "Lituania",
    "YL": "Letonia", "ES": "Estonia", "UR": "Ucrania", "UT": "Ucrania", "LX": "Luxemburgo", "3A": "Mónaco",
    "C3": "Andorra", "ZB": "Gibraltar", "9H": "Malta", "TA": "Turquía", "4X": "Israel", "CN": "Marruecos",
    "K": "EE. UU.", "W": "EE. UU.", "N": "EE. UU.", "AA": "EE. UU.", "AB": "EE. UU.", "AC": "EE. UU.",
    "AD": "EE. UU.", "AE": "EE. UU.", "AF": "EE. UU.", "AG": "EE. UU.", "AI": "EE. UU.", "AJ": "EE. UU.", "AK": "EE. UU.",
    "VE": "Canadá", "VA": "Canadá", "XE": "México", "LU": "Argentina", "PY": "Brasil", "PU": "Brasil",
    "CE": "Chile", "CX": "Uruguay", "HK": "Colombia", "YV": "Venezuela", "OA": "Perú", "CO": "Cuba", "VK": "Australia",
    "ZL": "Nueva Zelanda", "JA": "Japón", "ZS": "Sudáfrica"}
ZONAS_EA = {"1": "Noroeste", "2": "Norte", "3": "Cataluña", "4": "Centro", "5": "Levante",
            "6": "Baleares", "7": "Andalucía", "8": "Canarias", "9": "Ceuta y Melilla"}

def pais_de(cs):
    cs = str(cs or "").upper()
    for n in (3, 2, 1):
        if cs[:n] in PREFIJOS: return PREFIJOS[cs[:n]]
    return ""

def zona_de(cs):
    cs = str(cs or "").upper(); m = re.match(r"^(?:E[A-H]|A[M-O])(\d)", cs)
    return ZONAS_EA.get(m.group(1), "") if m else ""

# ----------------------------------------------------------------- países
# iso2, nombre en español, nombres en inglés (los de RadioID), prefijos de DMR ID (MCC)
PAISES = [
    ("es", "España", ("Spain",), (214,)), ("pt", "Portugal", ("Portugal",), (268,)),
    ("fr", "Francia", ("France",), (208,)), ("it", "Italia", ("Italy",), (222,)),
    ("de", "Alemania", ("Germany",), (262, 263, 264, 265)), ("gb", "Reino Unido", ("United Kingdom", "England", "Scotland", "Wales", "Northern Ireland"), (234, 235)),
    ("ie", "Irlanda", ("Ireland",), (272,)), ("be", "Bélgica", ("Belgium",), (206,)),
    ("nl", "Países Bajos", ("Netherlands", "The Netherlands"), (204,)), ("lu", "Luxemburgo", ("Luxembourg",), (270,)),
    ("ch", "Suiza", ("Switzerland",), (228,)), ("at", "Austria", ("Austria",), (232,)),
    ("pl", "Polonia", ("Poland",), (260,)), ("cz", "Chequia", ("Czech Republic", "Czechia"), (230,)),
    ("sk", "Eslovaquia", ("Slovakia", "Slovak Republic"), (231,)), ("hu", "Hungría", ("Hungary",), (216,)),
    ("ro", "Rumanía", ("Romania",), (226,)), ("bg", "Bulgaria", ("Bulgaria",), (284,)),
    ("gr", "Grecia", ("Greece",), (202,)), ("hr", "Croacia", ("Croatia",), (219,)),
    ("si", "Eslovenia", ("Slovenia",), (293,)), ("rs", "Serbia", ("Serbia",), (220,)),
    ("ba", "Bosnia y Herzegovina", ("Bosnia and Herzegovina", "Bosnia and Hercegovina"), (218,)),
    ("me", "Montenegro", ("Montenegro",), (297,)), ("mk", "Macedonia del Norte", ("North Macedonia", "Macedonia"), (294,)),
    ("al", "Albania", ("Albania",), (276,)), ("cy", "Chipre", ("Cyprus",), (280,)),
    ("mt", "Malta", ("Malta",), (278,)), ("dk", "Dinamarca", ("Denmark",), (238,)),
    ("se", "Suecia", ("Sweden",), (240,)), ("no", "Noruega", ("Norway",), (242,)),
    ("fi", "Finlandia", ("Finland",), (244,)), ("is", "Islandia", ("Iceland",), (274,)),
    ("ee", "Estonia", ("Estonia",), (248,)), ("lv", "Letonia", ("Latvia",), (247,)),
    ("lt", "Lituania", ("Lithuania",), (246,)), ("ua", "Ucrania", ("Ukraine",), (255,)),
    ("by", "Bielorrusia", ("Belarus",), (257,)), ("md", "Moldavia", ("Moldova",), (259,)),
    ("ru", "Rusia", ("Russia", "Russian Federation"), (250,)), ("tr", "Turquía", ("Turkey", "Türkiye"), (286,)),
    ("ad", "Andorra", ("Andorra",), (213,)), ("mc", "Mónaco", ("Monaco",), (212,)),
    ("sm", "San Marino", ("San Marino",), (292,)), ("va", "Vaticano", ("Vatican", "Vatican City"), (225,)),
    ("gi", "Gibraltar", ("Gibraltar",), (266,)), ("li", "Liechtenstein", ("Liechtenstein",), (295,)),
    ("fo", "Islas Feroe", ("Faroe Islands",), (288,)), ("il", "Israel", ("Israel",), (425,)),
    ("ma", "Marruecos", ("Morocco",), (604,)), ("dz", "Argelia", ("Algeria",), (603,)),
    ("tn", "Túnez", ("Tunisia",), (605,)), ("eg", "Egipto", ("Egypt",), (602,)),
    ("za", "Sudáfrica", ("South Africa",), (655,)), ("us", "EE. UU.", ("United States",), (310, 311, 312, 313, 314, 315, 316, 317, 318, 319)),
    ("ca", "Canadá", ("Canada",), (302,)), ("mx", "México", ("Mexico",), (334,)),
    ("ar", "Argentina", ("Argentina", "Argentina Republic"), (722,)), ("br", "Brasil", ("Brazil",), (724,)),
    ("cl", "Chile", ("Chile",), (730,)), ("uy", "Uruguay", ("Uruguay",), (748,)),
    ("py", "Paraguay", ("Paraguay",), (744,)), ("bo", "Bolivia", ("Bolivia",), (736,)),
    ("pe", "Perú", ("Peru",), (716,)), ("ec", "Ecuador", ("Ecuador",), (740,)),
    ("co", "Colombia", ("Colombia",), (732,)), ("ve", "Venezuela", ("Venezuela",), (734,)),
    ("cu", "Cuba", ("Cuba",), (368,)), ("do", "República Dominicana", ("Dominican Republic",), (370,)),
    ("pr", "Puerto Rico", ("Puerto Rico",), (330,)), ("cr", "Costa Rica", ("Costa Rica",), (712,)),
    ("pa", "Panamá", ("Panama",), (714,)), ("gt", "Guatemala", ("Guatemala",), (704,)),
    ("sv", "El Salvador", ("El Salvador",), (706,)), ("hn", "Honduras", ("Honduras",), (708,)),
    ("ni", "Nicaragua", ("Nicaragua",), (710,)), ("au", "Australia", ("Australia",), (505,)),
    ("nz", "Nueva Zelanda", ("New Zealand",), (530,)), ("jp", "Japón", ("Japan",), (440, 441)),
    ("kr", "Corea del Sur", ("Korea", "South Korea", "Korea Republic of"), (450,)), ("cn", "China", ("China",), (460,)),
    ("tw", "Taiwán", ("Taiwan",), (466,)), ("hk", "Hong Kong", ("Hong Kong",), (454,)),
    ("in", "India", ("India",), (404, 405)), ("th", "Tailandia", ("Thailand",), (520,)),
    ("my", "Malasia", ("Malaysia",), (502,)), ("sg", "Singapur", ("Singapore",), (525,)),
    ("id", "Indonesia", ("Indonesia",), (510,)), ("ph", "Filipinas", ("Philippines",), (515,)),
    ("ae", "Emiratos Árabes", ("United Arab Emirates",), (424,)), ("sa", "Arabia Saudí", ("Saudi Arabia",), (420,)),
]
PAIS_ISO = {iso: es for iso, es, _, _ in PAISES}
PAIS_EN = {en.lower(): iso for iso, _, ens, _ in PAISES for en in ens}
PAIS_ES = {es.lower(): iso for iso, es, _, _ in PAISES}
PAIS_ES.update({"inglaterra": "gb", "escocia": "gb", "gales": "gb", "irlanda del norte": "gb", "azores": "pt"})
PAIS_MCC = {m: iso for iso, _, _, ms in PAISES for m in ms}

def iso_de_issi(issi):
    """País por el prefijo del DMR ID (7 dígitos, o 9 con sufijo de equipo)."""
    s = str(issi or "")
    return PAIS_MCC.get(int(s[:3])) if s.isdigit() and len(s) in (7, 8, 9) else None

# ----------------------------------------------------------------- RadioID
class RadioID:
    """Base de datos de DMR ID (RadioID u otra fuente CSV) en SQLite.
    Se descarga en segundo plano cada `refresh_hours`; las búsquedas no tocan internet."""
    COLS = ("callsign", "first", "last", "city", "state", "country")

    def __init__(self, cfg, path):
        self.cfg = cfg; self.path = path; self.lock = threading.Lock(); self.db = None
        self.cache = {}; self.busy = False; self.status = "sin datos"; self.count = 0
        self.kick = threading.Event()
        self.open()

    @property
    def c(self): return self.cfg.data["radioid"]

    def open(self):
        import sqlite3
        with self.lock:
            if self.db: self.db.close(); self.db = None
            self.cache = {}
            if os.path.isfile(self.path):
                try:
                    self.db = sqlite3.connect(self.path, check_same_thread=False)
                    self.count = self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                    self.status = "lista"
                except Exception as e:
                    self.db = None; self.status = "error al abrir: " + str(e)

    def info(self):
        try: upd = os.path.getmtime(self.path)
        except OSError: upd = None
        return {"enabled": bool(self.c.get("enabled")), "url": self.c.get("url", ""),
                "refresh_hours": self.c.get("refresh_hours"), "count": self.count,
                "updated": upd, "status": "actualizando…" if self.busy else self.status}

    def lookup(self, issi):
        s = str(issi or "")
        if not s.isdigit() or not self.c.get("enabled"): return None
        with self.lock:
            if s in self.cache: return self.cache[s]
            if not self.db: return None
            r = None
            for k in ([s, s[:7]] if len(s) > 7 else [s]):     # 9 dígitos = DMR ID + nº de equipo
                row = self.db.execute("SELECT callsign,first,last,city,state,country FROM users WHERE id=?",
                                      (int(k),)).fetchone()
                if row: r = dict(zip(self.COLS, row)); break
            if len(self.cache) > 4000: self.cache.clear()
            self.cache[s] = r
            return r

    def update(self):
        """Descarga el CSV y reconstruye la base de datos (fichero nuevo + cambio atómico)."""
        import csv, io, sqlite3, urllib.request
        if self.busy: return False, "ya se está actualizando"
        self.busy = True
        tmp_csv, tmp_db = "/tmp/eastation-radioid.csv", self.path + ".part"   # el CSV va a /tmp (RAM), no a la SD
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            req = urllib.request.Request(self.c["url"], headers={"User-Agent": "EAStation/" + VERSION})
            h = hashlib.sha256()
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp_csv, "wb") as f:
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk: break
                    f.write(chunk); h.update(chunk)
            hfile = self.path + ".sha256"
            try: same = os.path.isfile(self.path) and open(hfile).read().strip() == h.hexdigest()
            except OSError: same = False
            if same:                              # la lista no ha cambiado: no reescribir la SD
                os.utime(self.path, None); self.status = "lista (sin cambios)"
                return True, "sin cambios"
            if os.path.exists(tmp_db): os.remove(tmp_db)
            db = sqlite3.connect(tmp_db)
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, callsign TEXT, first TEXT, last TEXT,"
                       " city TEXT, state TEXT, country TEXT)")
            n = 0
            with open(tmp_csv, encoding="utf-8", errors="replace", newline="") as f:
                rd = csv.reader(f); head = [h.strip().lower() for h in next(rd)]
                def col(*keys, avoid=()):
                    for i, h in enumerate(head):
                        if any(k in h for k in keys) and not any(a in h for a in avoid): return i
                    return None
                idc = col("radio_id", "radio id", "dmr id", "dmrid")
                ix = [idc if idc is not None else col("id", avoid=("valid",)),
                      col("callsign", "call sign", "call", avoid=("type", "alert")),
                      col("first", "name", avoid=("last",)), col("last", "surname"),
                      col("city"), col("state", "province", "provincia"), col("country", "pais")]
                if ix[0] is None or ix[1] is None: raise ValueError("el CSV no tiene columnas de ID e indicativo")
                rows = []
                for line in rd:
                    try: rid = int(line[ix[0]])
                    except (ValueError, IndexError): continue
                    rows.append((rid, *[(line[i].strip() if i is not None and i < len(line) else "") for i in ix[1:]]))
                    if len(rows) >= 5000:
                        db.executemany("INSERT OR REPLACE INTO users VALUES (?,?,?,?,?,?,?)", rows); n += len(rows); rows = []
                db.executemany("INSERT OR REPLACE INTO users VALUES (?,?,?,?,?,?,?)", rows); n += len(rows)
            db.commit(); db.close()
            if n < 1000: raise ValueError(f"solo {n} registros, no parece una lista de DMR ID")
            os.replace(tmp_db, self.path)
            with open(hfile, "w") as f: f.write(h.hexdigest())
            self.open(); self.status = "lista"
            self.refresh_known()
            S.emit("config", text=f"Base de datos DMR ID actualizada ({n} indicativos)")
            return True, f"{n} indicativos"
        except Exception as e:
            self.status = "error: " + str(e)[:160]
            return False, self.status
        finally:
            self.busy = False
            for p in (tmp_csv, tmp_db):
                try: os.remove(p)
                except OSError: pass

    def refresh_known(self):
        """Tras cargar la base de datos, completa los terminales y timeslots que ya estaban en pantalla."""
        for issi in list(S.terminals):
            inf = S.info(issi)
            with S.lock: S.terminals[issi].update(inf)
        for n in (2, 3, 4):
            sl = S.timeslots.get(n)
            if sl and sl.get("issi"):
                inf = S.info(sl["issi"])
                with S.lock: sl.update(inf)

    def loop(self):
        time.sleep(30)                          # dar tiempo a que haya red tras el arranque
        while True:
            c = self.c
            if c.get("enabled"):
                try: age = time.time() - os.path.getmtime(self.path)
                except OSError: age = 1e12
                if self.kick.is_set() or age > float(c.get("refresh_hours") or 24) * 3600:
                    self.kick.clear(); ok, msg = self.update(); print("radioid:", ok, msg)
            self.kick.wait(timeout=1800)

RID = None

# ------------------------------------------------------------- actualizar
def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:3]) or (0,)

class Updater:
    """Busca e instala versiones nuevas de EA Station desde GitHub (solo daemon y panel web;
    el motor radio y la configuración no se tocan). Guarda una copia para volver atrás."""
    def __init__(self, cfg, root, web):
        self.cfg = cfg; self.root = root; self.web = web
        self.backup = os.path.join(os.path.dirname(root.rstrip("/")) or "/", "eastation-anterior")
        self.state = {"checked": None, "remote_version": None, "remote_sha": None, "commits": [],
                      "status": "", "busy": False}
        self.kick = threading.Event()

    @property
    def c(self): return self.cfg.data["update"]

    def local_sha(self):
        try:
            with open(os.path.join(self.root, ".commit")) as f: return f.read().strip()
        except OSError: return ""

    def _get(self, url, timeout=30):
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "EAStation/" + VERSION,
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.read()

    def info(self):
        st = dict(self.state); sha = self.local_sha()
        st.update(version=VERSION, local_sha=sha[:7], repo=self.c["repo"], branch=self.c["branch"],
                  auto_check=bool(self.c.get("auto_check")), can_rollback=os.path.isdir(self.backup))
        rv = st["remote_version"]
        st["available"] = bool(rv) and (vtuple(rv) > vtuple(VERSION) or
                                        (vtuple(rv) == vtuple(VERSION) and bool(sha) and
                                         bool(st["remote_sha"]) and st["remote_sha"] != sha))
        if st["remote_sha"]: st["remote_sha"] = st["remote_sha"][:7]
        return st

    def check(self):
        repo, br = self.c["repo"], self.c["branch"]
        if not re.match(r"^[\w.-]+/[\w.-]+$", repo) or not re.match(r"^[\w./-]+$", br):
            self.state["status"] = "repositorio o rama no válidos"; return False
        try:
            commits = json.loads(self._get(f"https://api.github.com/repos/{repo}/commits?sha={br}&per_page=8"))
            sha = commits[0]["sha"]
            src = self._get(f"https://raw.githubusercontent.com/{repo}/{sha}/daemon/eastation.py").decode("utf-8", "replace")
            m = re.search(r'^VERSION\s*=\s*"([^"]+)"', src, re.M)
            self.state.update(remote_sha=sha, remote_version=m.group(1) if m else None, checked=time.time(),
                              commits=[{"sha": c["sha"][:7], "msg": c["commit"]["message"].split("\n")[0][:120],
                                        "date": c["commit"]["committer"]["date"]} for c in commits],
                              status="comprobado")
            return True
        except Exception as e:
            self.state.update(status="error al comprobar: " + str(e)[:140], checked=time.time()); return False

    def install(self, rollback=False):
        import tarfile, io, py_compile
        if self.state["busy"]: return False, "ya hay una actualización en marcha"
        self.state["busy"] = True
        tmp = "/tmp/eastation-update"
        try:
            shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
            if rollback:
                if not os.path.isdir(self.backup): return False, "no hay copia anterior"
                src = self.backup; label = "versión anterior"
            else:
                if not self.state["remote_sha"] and not self.check(): return False, self.state["status"]
                sha = self.state["remote_sha"]
                self.state["status"] = "descargando…"
                data = self._get(f"https://codeload.github.com/{self.c['repo']}/tar.gz/{sha}", timeout=120)
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                    for m in tf.getmembers():          # solo daemon/ y web/, sin rutas raras ni enlaces
                        parts = m.name.split("/", 1)
                        if len(parts) < 2 or not parts[1].startswith(("daemon/", "web/")): continue
                        if ".." in parts[1].split("/") or not (m.isfile() or m.isdir()): continue
                        m.name = parts[1]
                        try: tf.extract(m, tmp, filter="data")
                        except TypeError: tf.extract(m, tmp)
                src = tmp; label = self.state["remote_version"] or sha[:7]
                with open(os.path.join(tmp, ".commit"), "w") as f: f.write(sha)
            new_py = os.path.join(src, "daemon", "eastation.py")
            if not os.path.isfile(new_py) or not os.path.isdir(os.path.join(src, "web")):
                return False, "la descarga no trae daemon/ y web/"
            py_compile.compile(new_py, cfile=os.path.join(tmp, "check.pyc"), doraise=True)
            if not rollback:                            # copia de lo instalado para poder volver
                shutil.rmtree(self.backup, ignore_errors=True)
                os.makedirs(self.backup)
                shutil.copytree(os.path.join(self.root, "daemon"), os.path.join(self.backup, "daemon"))
                shutil.copytree(self.web, os.path.join(self.backup, "web"))
                if os.path.isfile(os.path.join(self.root, ".commit")):
                    shutil.copy2(os.path.join(self.root, ".commit"), self.backup)
            shutil.copy2(new_py, os.path.join(self.root, "daemon", "eastation.py"))
            os.chmod(os.path.join(self.root, "daemon", "eastation.py"), 0o755)
            shutil.copytree(os.path.join(src, "web"), self.web, dirs_exist_ok=True)
            c = os.path.join(src, ".commit")
            if os.path.isfile(c): shutil.copy2(c, os.path.join(self.root, ".commit"))
            elif rollback:
                try: os.remove(os.path.join(self.root, ".commit"))
                except OSError: pass
            S.emit("config", text=f"EA Station actualizado a {label}; reiniciando el panel")
            subprocess.Popen(["systemctl", "--no-block", "restart", "eastation.service"])
            return True, f"Instalado {label}. El panel se reinicia en unos segundos"
        except Exception as e:
            self.state["status"] = "error: " + str(e)[:160]; return False, self.state["status"]
        finally:
            self.state["busy"] = False
            shutil.rmtree(tmp, ignore_errors=True)

    def loop(self):
        time.sleep(90)
        while True:
            if self.c.get("auto_check") or self.kick.is_set():
                self.kick.clear(); self.check()
            self.kick.wait(timeout=12 * 3600)

UPD = None

# ------------------------------------------------------------ Last Heard
class LastHeard:
    """Historial de transmisiones (un registro por cada vez que alguien habla) en SQLite."""
    FIELDS = ("start", "dur", "issi", "callsign", "name", "city", "region", "country", "cc",
              "gssi", "ts", "source")

    def __init__(self, cfg, path):
        import sqlite3
        self.cfg = cfg; self.lock = threading.Lock(); self.last_prune = 0
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY AUTOINCREMENT, start REAL, dur REAL,"
                        " issi TEXT, callsign TEXT, name TEXT, city TEXT, region TEXT, country TEXT, cc TEXT,"
                        " gssi TEXT, ts INTEGER, source TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS calls_issi ON calls(issi)")
        self.db.execute("CREATE INDEX IF NOT EXISTS calls_start ON calls(start)")
        self.db.commit()

    def add(self, seg, end):
        dur = round(end - seg["since"], 1)
        if not seg.get("issi") or dur < 0.3: return
        row = {"start": seg["since"], "dur": dur, **{k: seg.get(k, "") for k in self.FIELDS[2:]}}
        row["ts"] = int(seg.get("ts") or 0)
        with self.lock:
            cur = self.db.execute(f"INSERT INTO calls ({','.join(self.FIELDS)}) VALUES ({','.join('?' * len(self.FIELDS))})",
                                  [row[k] for k in self.FIELDS])
            self.db.commit(); row["id"] = cur.lastrowid
            if time.time() - self.last_prune > 86400: self.prune()
        S.live({"kind": "lh", **row})

    def prune(self):
        days = int(self.cfg.data["lastheard"].get("keep_days") or 90)
        self.db.execute("DELETE FROM calls WHERE start < ?", (time.time() - days * 86400,))
        self.db.commit(); self.last_prune = time.time()

    def query(self, limit=100, unique=False, tg="", q="", source=""):
        where, args = [], []
        if tg: where.append("gssi = ?"); args.append(str(tg))
        if source in ("rf", "red"): where.append("source = ?"); args.append(source)
        if q:
            where.append("(callsign LIKE ? OR name LIKE ? OR city LIKE ? OR region LIKE ? OR country LIKE ? OR issi LIKE ?)")
            args += ["%" + q + "%"] * 6
        w = (" WHERE " + " AND ".join(where)) if where else ""
        cols = "id," + ",".join(self.FIELDS)
        with self.lock:
            if unique:
                sql = (f"SELECT {cols}, n FROM calls JOIN (SELECT MAX(id) AS mid, COUNT(*) AS n FROM calls{w} GROUP BY issi)"
                       f" ON id = mid ORDER BY id DESC LIMIT ?")
            else:
                sql = f"SELECT {cols}, 1 FROM calls{w} ORDER BY id DESC LIMIT ?"
            rows = self.db.execute(sql, args + [int(limit)]).fetchall()
            tgs = [r[0] for r in self.db.execute("SELECT gssi FROM calls GROUP BY gssi ORDER BY COUNT(*) DESC LIMIT 30")]
            total = self.db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        keys = ("id",) + self.FIELDS + ("count",)
        return {"rows": [dict(zip(keys, r)) for r in rows], "tgs": tgs, "total": total,
                "keep_days": int(self.cfg.data["lastheard"].get("keep_days") or 90)}

    def clear(self):
        with self.lock: self.db.execute("DELETE FROM calls"); self.db.commit()

    def stats(self, period="7d"):
        """Resumen del historial: totales, quién habla más, TG, países, horas y días."""
        now = time.time(); lt = time.localtime(now)
        midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        since = {"hoy": midnight, "7d": midnight - 6 * 86400, "30d": midnight - 29 * 86400}.get(period, 0)
        W = " WHERE start >= ?"; A = (since,)
        q = lambda sql, a=A: self.db.execute(sql, a).fetchall()
        with self.lock:
            n, secs, users, ccs = q(f"SELECT COUNT(*), COALESCE(SUM(dur),0), COUNT(DISTINCT issi),"
                                   f" COUNT(DISTINCT NULLIF(cc,'')) FROM calls{W}")[0]
            rf = q(f"SELECT COUNT(*) FROM calls{W} AND source='rf'")[0][0]
            longest = q(f"SELECT callsign, cc, country, dur, gssi, start FROM calls{W} ORDER BY dur DESC LIMIT 1")
            top = q(f"SELECT c.issi, COUNT(*) n, SUM(c.dur) t, l.callsign, l.name, l.city, l.country, l.cc"
                    f" FROM calls c JOIN calls l ON l.id = (SELECT MAX(id) FROM calls WHERE issi = c.issi)"
                    f" WHERE c.start >= ? GROUP BY c.issi ORDER BY n DESC, t DESC LIMIT 15")
            tgs = q(f"SELECT gssi, COUNT(*), SUM(dur), COUNT(DISTINCT issi) FROM calls{W} GROUP BY gssi ORDER BY 2 DESC LIMIT 12")
            countries = q(f"SELECT cc, MAX(country), COUNT(*), COUNT(DISTINCT issi) FROM calls{W}"
                          f" GROUP BY cc ORDER BY 3 DESC LIMIT 20")
            hours = dict(q(f"SELECT CAST(strftime('%H', start, 'unixepoch', 'localtime') AS INTEGER), COUNT(*)"
                           f" FROM calls{W} GROUP BY 1"))
            days = dict(q(f"SELECT strftime('%Y-%m-%d', start, 'unixepoch', 'localtime'), COUNT(*)"
                          f" FROM calls{W} GROUP BY 1"))
        ndays = {"hoy": 1, "7d": 7, "30d": 30}.get(period)
        if ndays is None:                                   # todo: desde el primer día con datos
            first = min(days) if days else time.strftime("%Y-%m-%d", lt)
            ndays = max(1, min(366, int((midnight - time.mktime(time.strptime(first, "%Y-%m-%d"))) // 86400) + 1))
        day_list = [time.strftime("%Y-%m-%d", time.localtime(midnight - i * 86400 + 43200)) for i in range(ndays - 1, -1, -1)]
        return {"period": period, "passes": n, "seconds": round(secs), "users": users, "countries_n": ccs,
                "rf": rf, "red": n - rf, "avg": round(secs / n, 1) if n else 0,
                "longest": dict(zip(("callsign", "cc", "country", "dur", "gssi", "start"), longest[0])) if longest else None,
                "top": [dict(zip(("issi", "count", "seconds", "callsign", "name", "city", "country", "cc"), r)) for r in top],
                "tgs": [dict(zip(("gssi", "count", "seconds", "users"), r)) for r in tgs],
                "countries": [dict(zip(("cc", "country", "count", "users"), r)) for r in countries],
                "hours": [hours.get(h, 0) for h in range(24)],
                "days": [{"day": d, "count": days.get(d, 0)} for d in day_list]}


LH = None

# ------------------------------------------------------------ terminales
class TermDB:
    """Terminales vistos (sobreviven a los reinicios) e historial de su señal.
    Usa la misma base de datos que el Last Heard. La señal se guarda como mucho 1 vez/min por terminal."""
    KEYS = ("issi", "callsign", "name", "city", "region", "country", "cc", "first", "last", "regs", "rssi_kind")

    def __init__(self, lh):
        self.lh = lh; self.db = lh.db; self.lock = lh.lock; self.last_sample = {}
        with self.lock:
            self.db.execute("CREATE TABLE IF NOT EXISTS terminals (issi TEXT PRIMARY KEY, callsign TEXT, name TEXT, city TEXT,"
                            " region TEXT, country TEXT, cc TEXT, first REAL, last REAL, regs INTEGER DEFAULT 0, rssi_kind TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS rssi (issi TEXT, t REAL, v REAL)")
            self.db.execute("CREATE INDEX IF NOT EXISTS rssi_it ON rssi(issi, t)")
            self.db.commit()

    def load(self):
        """Al arrancar: todos los terminales conocidos, como desconectados."""
        with self.lock:
            rows = self.db.execute(f"SELECT {','.join(self.KEYS)} FROM terminals").fetchall()
        for r in rows:
            d = dict(zip(self.KEYS, r)); d["online"] = False; d["regs"] = d["regs"] or 0
            try: d.update({k: v for k, v in S.info(d["issi"]).items() if v or k == "dmr"})
            except Exception: pass
            S.terminals.setdefault(d["issi"], d)

    def save(self, t, reg=False):
        vals = [t.get(k) for k in self.KEYS]
        with self.lock:
            self.db.execute(f"INSERT INTO terminals ({','.join(self.KEYS)}) VALUES ({','.join('?' * len(self.KEYS))})"
                            " ON CONFLICT(issi) DO UPDATE SET callsign=excluded.callsign, name=excluded.name,"
                            " city=excluded.city, region=excluded.region, country=excluded.country, cc=excluded.cc,"
                            " last=excluded.last, regs=excluded.regs, rssi_kind=COALESCE(excluded.rssi_kind, terminals.rssi_kind)",
                            vals)
            self.db.commit()

    def sample(self, issi, v, kind):
        now = time.time()
        if v is None or now - self.last_sample.get(issi, 0) < 60: return
        self.last_sample[issi] = now
        with self.lock:
            self.db.execute("INSERT INTO rssi VALUES (?,?,?)", (str(issi), now, float(v)))
            self.db.execute("UPDATE terminals SET last=?, rssi_kind=? WHERE issi=?", (now, kind, str(issi)))
            if now - getattr(self, "pruned", 0) > 86400:
                self.db.execute("DELETE FROM rssi WHERE t < ?", (now - 30 * 86400,)); self.pruned = now
            self.db.commit()

    def history(self, issi, hours=24):
        since = time.time() - hours * 3600
        with self.lock:
            pts = self.db.execute("SELECT t, v FROM rssi WHERE issi=? AND t>=? ORDER BY t", (str(issi), since)).fetchall()
            calls = self.db.execute("SELECT COUNT(*), COALESCE(SUM(dur),0), MAX(start) FROM calls WHERE issi=?", (str(issi),)).fetchone()
        vs = [v for _, v in pts]
        t = S.terminals.get(str(issi), {})
        return {"issi": str(issi), "hours": hours, "points": [[round(a), b] for a, b in pts],
                "min": min(vs) if vs else None, "max": max(vs) if vs else None,
                "avg": round(sum(vs) / len(vs), 1) if vs else None, "kind": t.get("rssi_kind") or "dBFS",
                "calls": calls[0], "seconds": round(calls[1]), "last_call": calls[2]}

    def forget(self, issi):
        with self.lock:
            self.db.execute("DELETE FROM terminals WHERE issi=?", (str(issi),))
            self.db.execute("DELETE FROM rssi WHERE issi=?", (str(issi),)); self.db.commit()
        with S.lock: S.terminals.pop(str(issi), None)

TDB = None

# ----------------------------------------------- alimentación y temperatura
THROTTLE_BITS = {0: "tensión baja", 1: "frecuencia limitada", 2: "CPU frenada", 3: "límite de temperatura"}

def read_throttled():
    """Valor de get_throttled del firmware de la Pi (None si no es una Raspberry)."""
    for p in ("/sys/devices/platform/soc/soc:firmware/get_throttled",):
        try:
            with open(p) as f: return int(f.read().strip(), 16)
        except Exception: pass
    try:
        o = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=3).stdout
        return int(o.strip().split("=")[1], 16)
    except Exception: return None

def read_volt():
    try:
        o = subprocess.run(["vcgencmd", "measure_volts", "core"], capture_output=True, text=True, timeout=3).stdout
        return float(o.strip().split("=")[1].rstrip("V"))
    except Exception: return None

class Health:
    """Vigila tensión baja y temperatura cada 5 s y avisa en el panel cuando cambian."""
    def __init__(self, cfg):
        self.cfg = cfg; self.st = {"supported": None, "level": "ok", "uv_now": False, "uv_boot": False,
                                   "thr_now": [], "thr_boot": [], "uv_count": 0, "uv_last": None,
                                   "temp": None, "temp_max": None, "volt": None, "temp_level": "ok", "raw": None}
        self.temps = collections.deque(maxlen=120)        # 1 muestra cada 30 s = 1 hora
        self.last_sample = 0

    @property
    def c(self): return self.cfg.data["health"]

    def info(self):
        return dict(self.st, temps=list(self.temps), temp_warn=self.c["temp_warn"], temp_crit=self.c["temp_crit"])

    def tick(self):
        st = self.st; now = time.time(); c = self.c
        thr = read_throttled()
        try:
            with open("/sys/class/thermal/thermal_zone0/temp") as f: temp = int(f.read()) / 1000
        except Exception: temp = None
        st["supported"] = thr is not None; st["raw"] = None if thr is None else hex(thr)
        if thr is not None:
            uv = bool(thr & 1)
            if uv and not st["uv_now"]:
                st["uv_count"] += 1; st["uv_last"] = now
                S.emit("alert", level="crit", what="volt",
                       text="Tensión baja en la Raspberry: revisa la fuente y el cable (sobre todo al emitir)")
            elif not uv and st["uv_now"]:
                S.emit("alert", level="ok", what="volt", text="Tensión normal de nuevo")
            st["uv_now"] = uv; st["uv_boot"] = bool(thr & (1 << 16))
            st["thr_now"] = [t for b, t in THROTTLE_BITS.items() if thr & (1 << b)]
            st["thr_boot"] = [t for b, t in THROTTLE_BITS.items() if thr & (1 << (b + 16))]
        if temp is not None:
            st["temp"] = round(temp, 1)
            warn, crit = float(c["temp_warn"]), float(c["temp_crit"])
            lv = st["temp_level"]
            if temp >= crit: new = "crit"                              # 3 °C de histéresis al bajar
            elif temp >= warn: new = "crit" if lv == "crit" and temp >= crit - 3 else "warn"
            elif lv == "ok" or temp < warn - 3: new = "ok"
            else: new = "warn"
            if new != lv:
                txt = {"crit": f"Temperatura crítica: {temp:.1f} °C (límite {crit:.0f} °C)",
                       "warn": f"Temperatura alta: {temp:.1f} °C (aviso a {warn:.0f} °C)",
                       "ok": f"Temperatura normal: {temp:.1f} °C"}[new]
                S.emit("alert", level=new, what="temp", text=txt)
            st["temp_level"] = new
            if now - self.last_sample >= 30:
                self.temps.append(round(temp, 1)); self.last_sample = now
                st["volt"] = read_volt()
            st["temp_max"] = max(self.temps) if self.temps else st["temp"]
        # el «límite de temperatura» del firmware (60 °C en la Pi 3B+) solo baja un poco la
        # velocidad: se ve en Sistema, pero no enciende el aviso de arriba
        thr = [t for t in st["thr_now"] if t != THROTTLE_BITS[3]]
        st["level"] = "crit" if st["uv_now"] or st["temp_level"] == "crit" else \
                      "warn" if st["temp_level"] == "warn" or thr else "ok"

    def loop(self):
        while True:
            try: self.tick()
            except Exception as e: print("health:", e)
            time.sleep(5)

HL = None

# ------------------------------------------------- tarjeta SD y watchdog
JOURNALD_CONF = "/etc/systemd/journald.conf.d/eastation.conf"
JOURNALD_TXT = """# EA Station: límite de los logs para cuidar la tarjeta SD
[Journal]
SystemMaxUse=50M
SystemMaxFileSize=10M
MaxRetentionSec=2week
SyncIntervalSec=15m
"""
WATCHDOG_CONF = "/etc/systemd/system.conf.d/eastation-watchdog.conf"
WATCHDOG_TXT = """# EA Station: si la Raspberry se cuelga, el watchdog del chip la reinicia
[Manager]
RuntimeWatchdogSec=15
RebootWatchdogSec=2min
"""
LOG2RAM_URL = "https://codeload.github.com/azlux/log2ram/tar.gz/a6bc20ad038ec8b3341fca6b653c5094ee3f8524"

# ----------------------------------------------- placa SX1255 (SXceiver / µCell)
SDR_LABELS = {"sx": "SXceiver (SX1255)", "mucell": "µCell BB (SX1255)", "lime": "LimeSDR", "plutosdr": "PlutoSDR"}

def hat_product():
    """Nombre de la placa HAT según su EEPROM ('' si no hay o no tiene EEPROM)."""
    try:
        with open("/proc/device-tree/hat/product", "rb") as f:
            return f.read().decode("utf-8", "replace").strip("\x00").strip()
    except OSError: return ""

def is_mucell_hat(prod=None):
    return (hat_product() if prod is None else prod).replace("\u00b5", "u").replace("\u03bc", "u").lower() == "ucell-bb"

def auto_board(cfg):
    """Con una µCell puesta y el SDR aún en el valor de fábrica (driver=sx), cambia a driver=mucell."""
    rf = cfg.data["rf"]
    dev = str(rf.get("device") or "").strip().replace(" ", "")
    if is_mucell_hat() and dev in ("", "driver=sx"):
        ok, out = _run(["SoapySDRUtil", "--info"], 30)
        if "libMuCellSupport" not in out:
            S.emit("alert", level="warn", what="sdr",
                   text="Placa µCell detectada pero falta su driver (SoapyMuCell): reinstala EA Station o instala mu-cell-bb-drivers")
            return False
        rf["device"] = "driver=mucell"; cfg._dirty = True
        S.emit("config", text="Placa µCell detectada: SDR cambiado a driver=mucell")
        return True
    return False

def _run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except Exception as e: return False, str(e)

def _du(path):
    tot = 0
    for root, _, files in os.walk(path):
        for f in files:
            try: tot += os.lstat(os.path.join(root, f)).st_size
            except OSError: pass
    return tot

class SysCare:
    """Estado y ajustes de la tarjeta SD (límite de logs, log2ram) y del watchdog."""
    def __init__(self):
        self.cache = None; self.cache_t = 0; self.busy = ""; self.msg = ""

    def sd_dev(self):
        try:
            for line in open("/proc/mounts"):
                p = line.split()
                if p[1] == "/" and p[0].startswith("/dev/"):
                    dev = os.path.basename(p[0])
                    return re.sub(r"p?\d+$", "", dev) if dev.startswith(("mmcblk", "nvme")) else re.sub(r"\d+$", "", dev)
        except OSError: pass
        return None

    def status(self, fresh=False):
        if not fresh and self.cache and time.time() - self.cache_t < 30:
            return dict(self.cache, busy=self.busy, msg=self.msg)
        st = {}
        try: mounts = open("/proc/mounts").read().splitlines()
        except OSError: mounts = []
        st["log2ram_installed"] = os.path.exists("/usr/local/bin/log2ram") or os.path.exists("/usr/sbin/log2ram")
        st["log2ram_active"] = any(l.split()[1:2] == ["/var/log"] and "log2ram" in l for l in mounts)
        st["journald_limits"] = os.path.exists(JOURNALD_CONF)
        st["journal_bytes"] = _du("/var/log/journal") + _du("/run/log/journal")
        st["varlog_bytes"] = _du("/var/log")
        dev = self.sd_dev(); st["dev"] = dev
        try:
            with open(f"/sys/block/{dev}/stat") as f: sectors = int(f.read().split()[6])
            with open("/proc/uptime") as f: up = float(f.read().split()[0])
            st["written_mb"] = round(sectors * 512 / 1e6, 1)
            st["written_mb_day"] = round(st["written_mb"] / max(up / 86400, 1 / 24), 1)
            st["uptime_h"] = round(up / 3600, 1)
        except Exception: st["written_mb"] = None
        st["watchdog_dev"] = os.path.exists("/dev/watchdog")
        st["watchdog_conf"] = os.path.exists(WATCHDOG_CONF)
        ok, out = _run(["systemctl", "show", "-p", "RuntimeWatchdogUSec", "--value"], 10)
        st["watchdog_runtime"] = out if ok else ""
        st["watchdog_active"] = bool(ok and out and out not in ("0", "infinity"))
        self.cache, self.cache_t = st, time.time()
        return dict(st, busy=self.busy, msg=self.msg)

    def journald(self):
        os.makedirs(os.path.dirname(JOURNALD_CONF), exist_ok=True)
        with open(JOURNALD_CONF, "w") as f: f.write(JOURNALD_TXT)
        ok, out = _run(["systemctl", "restart", "systemd-journald"])
        _run(["journalctl", "--vacuum-size=50M"], 120)
        return ok, "Límite de logs aplicado (50 MB, 2 semanas)" if ok else out

    def watchdog(self, on, force=False):
        if on:
            if not force and not os.path.exists("/dev/watchdog"): return False, "esta Raspberry no tiene /dev/watchdog"
            os.makedirs(os.path.dirname(WATCHDOG_CONF), exist_ok=True)
            with open(WATCHDOG_CONF, "w") as f: f.write(WATCHDOG_TXT)
        else:
            try: os.remove(WATCHDOG_CONF)
            except OSError: pass
        ok, out = _run(["systemctl", "daemon-reexec"])
        return ok, ("Watchdog activado: si se cuelga, se reinicia sola a los 15 s" if on else "Watchdog desactivado") if ok else out

    def log2ram(self):
        """Descarga e instala log2ram (versión fijada). Se activa al reiniciar."""
        import tarfile, io, urllib.request
        tmp = "/tmp/eastation-log2ram"
        try:
            if self.status(True)["log2ram_installed"]: return True, "log2ram ya está instalado"
            shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
            req = urllib.request.Request(LOG2RAM_URL, headers={"User-Agent": "EAStation/" + VERSION})
            with urllib.request.urlopen(req, timeout=60) as r: data = r.read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                try: tf.extractall(tmp, filter="data")
                except TypeError: tf.extractall(tmp)
            src = next(os.path.join(tmp, d) for d in os.listdir(tmp) if os.path.isfile(os.path.join(tmp, d, "install.sh")))
            r = subprocess.run(["bash", "install.sh"], cwd=src, capture_output=True, text=True, timeout=120)
            ok, out = r.returncode == 0, (r.stdout + r.stderr).strip()
            if not ok: return False, "log2ram: " + out[-200:]
            return True, "log2ram instalado: reinicia la Raspberry para activarlo"
        except Exception as e: return False, "log2ram: " + str(e)[:160]
        finally: shutil.rmtree(tmp, ignore_errors=True)

    def run(self, act):
        """Ejecuta una acción en segundo plano y deja el resultado en msg."""
        if self.busy: return False, "ya hay una acción en marcha"
        fn = {"journald": self.journald, "log2ram": self.log2ram,
              "watchdog_on": lambda: self.watchdog(True), "watchdog_off": lambda: self.watchdog(False)}.get(act)
        if not fn: return False, "acción desconocida"
        def job():
            self.busy = act
            try: ok, msg = fn()
            except Exception as e: ok, msg = False, str(e)[:160]
            self.busy = ""; self.msg = msg; self.cache = None
            S.emit("config", text=msg)
        threading.Thread(target=job, daemon=True).start()
        return True, "en marcha"

CARE = SysCare()

def setup_system(log2ram=True):
    """Para el instalador: límite de logs, watchdog y log2ram (sin preguntar)."""
    c = SysCare()
    for name, fn in (("logs", c.journald), ("watchdog", lambda: c.watchdog(True, force=True)),
                     ("log2ram", c.log2ram if log2ram else lambda: (True, "omitido"))):
        try: ok, msg = fn()
        except Exception as e: ok, msg = False, str(e)
        print(f"{name}: {'ok' if ok else 'ERROR'} - {msg}")

DEFAULT_CFG = {
    "station": {"name": "EA Station", "callsign": "N0CALL", "location": "",
                "lat": 0.0, "lon": 0.0},
    # red activa (se copia desde el perfil activo)
    "network": {"mcc": 901, "mnc": 1, "core_host": "",
                "core_port": 443, "core_tls": True, "core_user": "", "core_pass": ""},
    # [phy_io] + [phy_io.soapysdr]
    "rf": {"enabled": False, "device": "driver=sx", "dl_freq_hz": 438000000, "duplex_hz": -10000000,
           "ppm_err": 0.0, "sample_rate": 0, "rx_antenna": "", "tx_antenna": "",
           "gains": {}},
    # [cell_info]
    "cell": {"freq_band": 4, "duplex_spacing": 7, "freq_offset": 0, "location_area": 2, "late_entry_supported": True,
             "colour_code": 1, "timezone": "Europe/Madrid", "local_ssi_ranges": [[0, 90]],
             "system_wide_services": True, "voice_service": True,
             "flags": {"registration": True, "deregistration": True, "priority_cell": False,
                       "no_minimum_mode": False, "migration": False,
                       "circuit_mode_data_service": False, "aie_service": False,
                       "sndcp_service": False, "advanced_link": False},
             "reselect": {"enabled": False, "slow_threshold_db": 20, "fast_threshold_db": 10,
                          "slow_hysteresis_db": 10, "fast_hysteresis_db": 6},
             "home_text": "", "home_interval": 96,
             "issi_whitelist": [], "issi_blocklist": []},
    # temporizadores (claves de [cell_info] y [brew])
    "timers": {"hangtime_secs": 5, "call_timeout_secs": 120, "ul_inactivity_secs": 3,
               "periodic_registration_secs": 3600,
               "release_group_on_same_speaker_retake": False,
               "reconnect_delay_secs": 15, "backhaul_hysteresis_secs": 3},
    "brew_features": {"feature_sds_enabled": True, "feature_rssi_export": True},
    "advanced": {"extra_toml": ""},
    # acceso interno al panel del motor (solo 127.0.0.1) para leer eventos y datos RF
    "engine_dash": {"user": "eastation", "password": "", "port": 8443},
    # Pantalla Nextion por puerto serie. Cada evento envía una lista de comandos Nextion
    # con {variables}; así sirve para cualquier diseño HMI (.tft).
    "nextion": NEXTION_EA8DLF,
    "talkgroups": [9, 214, 91],
    # Base de datos de DMR ID: indicativo, nombre, ciudad y país de quien habla
    "radioid": {"enabled": True, "url": "https://radioid.net/static/user.csv", "refresh_hours": 24},
    # Avisos de temperatura (°C); la tensión baja la marca el firmware de la Pi
    "health": {"temp_warn": 70, "temp_crit": 80},
    # Servicios del motor (todos apagados de inicio)
    "services": {
        "ustatus": {"enabled": False, "authorized_issis": [],
                    "commands": [{"status_code": 61001, "action": "ip"}, {"status_code": 61002, "action": "temp"},
                                 {"status_code": 61003, "action": "info"}, {"status_code": 61004, "action": "kick_all"},
                                 {"status_code": 61005, "action": "restart"}]},
        "sdscmd": {"enabled": False, "authorized_issis": []},
        "wx": {"enabled": False, "service_issi": 9998, "periodic_enabled": False, "periodic_issi": 0,
               "periodic_is_group": True, "periodic_icao": "", "periodic_interval_secs": 1800},
        "aprs_wx": {"enabled": False, "apikey": "", "default_call": "", "max_age_secs": 3600, "periodic_enabled": False,
                    "periodic_call": "", "periodic_dest": 0, "periodic_is_group": True, "periodic_interval_secs": 1800},
        "dapnet": {"enabled": False, "api_url": "https://hampager.de/api/calls", "username": "", "password": "",
                   "poll_interval_secs": 30, "forward_sds": True, "sds_dest_issi": 0, "sds_dest_is_group": True,
                   "rwth_core_enabled": False, "rwth_core_callsign": "", "rwth_core_authkey": ""},
        "geoalarm": {"enabled": False, "lat": 0.0, "lon": 0.0, "radius_m": 500.0, "cooldown_secs": 300,
                     "sds_dest_issi": 0, "sds_dest_is_group": True, "tetra_issi_whitelist": [], "tetra_issi_blacklist": []},
        "sip": {"enabled": False, "outbound_prefix": "91", "strip_outbound_prefix": True, "inbound_prefix": "T",
                "register": True, "codec": "PCMU", "service_numbers": [], "remote_host": "", "remote_port": 5060,
                "bind_port": 5062, "contact_host": "", "from_domain": "", "local_user": "flowstation",
                "auth_user": "flowstation", "password": "", "realm": "asterisk"},
    },
    # Asistente de primer arranque
    "setup": {"done": False},
    # Varias celdas / varios SDR (experimental, apagado de inicio). Cada celda: id 1-7, su SDR y su portadora.
    "multicell": {"enabled": False, "cells": []},
    # Historial de quién ha hablado (Last Heard)
    "lastheard": {"keep_days": 90},
    # Actualizaciones del panel desde GitHub
    "update": {"repo": "ea7bw1809/eastation", "branch": "main", "auto_check": True},
    # Perfiles de conexión a distintos servidores Brew. Uno está activo.
    "profiles": [],
    "active_profile": "",
    "engine": {"unit": "eastation-bs.service", "journal_unit": "eastation-bs.service",
               "output": ETC + "/bluestation.toml"},
    "web": {"admin_user": "admin", "admin_pass_sha256":
            hashlib.sha256(b"eastation").hexdigest()},
}

# Tabla ETSI de separación dúplex para la banda de 400 MHz (freq_band = 4): Hz -> índice SYSINFO
DUPLEX_400 = {10_000_000: 0, 7_000_000: 1, 0: 2, 8_000_000: 3, 5_000_000: 4, 9_500_000: 5}

# Rangos válidos (los del config de ejemplo de FlowStation). (min, max, ¿0 permitido?)
RANGES = {
    ("timers", "hangtime_secs"): (0, 300, True),
    ("timers", "call_timeout_secs"): (30, 86400, True),
    ("timers", "ul_inactivity_secs"): (1, 30, False),
    ("timers", "periodic_registration_secs"): (60, 86400, True),
    ("timers", "reconnect_delay_secs"): (1, 3600, False),
    ("timers", "backhaul_hysteresis_secs"): (0, 300, True),
    ("cell", "colour_code"): (0, 63, True),
    ("cell", "location_area"): (1, 16383, False),
    ("cell", "home_interval"): (1, 10000, False),
}

# ----------------------------------------------------------------- estado
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.terminals = {}            # issi -> dict
        self.timeslots = {1: {"use": "MCCH"}, 2: None, 3: None, 4: None}
        self.events = collections.deque(maxlen=300)
        self.rawlog = collections.deque(maxlen=400)
        self.activity = collections.deque([0] * 60, maxlen=60)  # llamadas/min
        self.started = time.time()
        self.calls_today = 0
        self.sds_today = 0
        self.subs = []                 # colas SSE
        self.users = {}                # issi -> {callsign, name, region}  (users.csv, manda sobre RadioID)
        self.rf = {}                   # tx_visual / tx_quality / sdr_health del motor
        self.link = "sin conectar"     # estado del enlace con el motor
        self.link_ok = False
        self.brew = None               # True/False según el motor, None = desconocido
        self.calls = {}                # call_id -> (ts, gssi)
        self.segs = {}                 # ts -> tramo en curso (quién habla ahora) para Last Heard
        self.emerg = {}                # issi -> emergencia activa (estado de emergencia o llamada de emergencia)
        self.pos = {}                  # issi -> (lat, lon, t) última posición LIP recibida por RF

    def emerg_add(self, issi, kind, dst="", t0=None):
        issi = str(issi)
        with self.lock:
            new = issi not in self.emerg
            e = self.emerg.setdefault(issi, {"issi": issi, "kind": kind, "dst": str(dst or ""), "since": t0 or time.time()})
            if kind == "llamada": e["call"] = True
        if new:
            cs, nm = self.who(issi)
            self.emit("emergency", issi=issi, callsign=cs, dst=str(dst or ""), how=kind)
            self.live({"kind": "emerg"})
        return new

    def emerg_del(self, issi, why):
        issi = str(issi)
        with self.lock: e = self.emerg.pop(issi, None)
        if e:
            self.emit("emergency_end", issi=issi, callsign=self.who(issi)[0], why=why)
            self.live({"kind": "emerg"})
        return e

    def emerg_list(self):
        with self.lock: items = [dict(e) for e in self.emerg.values()]; pos = dict(self.pos)
        for e in items:
            e.update({k: v for k, v in self.info(e["issi"]).items()})
            p = pos.get(e["issi"])
            if p: e["lat"], e["lon"], e["pos_t"] = p
        return sorted(items, key=lambda x: x["since"])

    def live(self, ev):
        """Envía al panel sin guardarlo en el historial (datos RF en tiempo real)."""
        with self.lock: subs = list(self.subs)
        for q in subs:
            try: q.append(ev)
            except Exception: pass

    def emit(self, kind, **data):
        if data.get("issi"):
            for k, v in self.info(data["issi"]).items(): data.setdefault(k, v)
        ev = {"t": time.time(), "kind": kind, **data}
        with self.lock:
            self.events.appendleft(ev)
            subs = list(self.subs)
        if NX: NX.push(ev)
        for q in subs:
            try: q.append(ev)
            except Exception: pass

    def info(self, issi):
        """Datos de un ISSI: users.csv local > RadioID > prefijo del indicativo > prefijo del ID."""
        s = str(issi or ""); u = self.users.get(s, {}); r = (RID.lookup(s) if RID else None) or {}
        cs = u.get("callsign") or r.get("callsign") or s
        name = u.get("name") or " ".join(x for x in (r.get("first"), r.get("last")) if x).strip()
        city = r.get("city", ""); region = u.get("region") or r.get("state", "")
        if region.lower() == city.lower(): region = ""
        cc = (PAIS_EN.get((r.get("country") or "").lower()) or PAIS_ES.get(pais_de(cs).lower())
              or iso_de_issi(s) or "")
        country = PAIS_ISO.get(cc) or r.get("country") or pais_de(cs)
        return {"callsign": cs, "name": name, "city": city, "region": region,
                "country": country, "cc": cc, "dmr": bool(r)}

    def who(self, issi):
        i = self.info(issi)
        return i["callsign"], i["name"]

    PUBLIC = ("name", "city", "region", "country", "cc", "dmr")

    def speaker(self, ts, issi, source):
        """Cambia quien habla dentro de una llamada en curso: cierra su tramo y abre otro."""
        inf = self.info(issi); now = time.time()
        with self.lock:
            slot = self.timeslots.get(ts)
            if not slot: return inf
            slot.update({k: inf[k] for k in self.PUBLIC}, issi=str(issi), callsign=inf["callsign"], source=source)
            old = self.segs.pop(ts, None)
            if old and old.get("issi") == str(issi):      # mismo que ya hablaba: seguir el tramo
                self.segs[ts] = old; old = None
            else:
                self.segs[ts] = dict(slot, ts=ts, since=now)
        if old and LH: LH.add(old, now)
        return inf

    # --- acciones del parser
    def register(self, issi, rssi=None):
        inf = self.info(issi); cs = inf["callsign"]
        with self.lock:
            t = self.terminals.setdefault(str(issi), {"issi": str(issi), "first": time.time(), "regs": 0})
            t.update(inf, last=time.time(), online=True); t["regs"] = (t.get("regs") or 0) + 1
            if rssi is not None:
                try: t["rssi"] = float(rssi); t["rssi_kind"] = "dBm"
                except ValueError: pass
            snap = dict(t)
        if TDB:
            TDB.save(snap)
            if snap.get("rssi") is not None: TDB.sample(issi, snap["rssi"], "dBm")
        self.emit("register", issi=str(issi), callsign=cs)

    def deregister(self, issi):
        with self.lock:
            t = self.terminals.get(str(issi))
            if t: t["online"] = False; t["last"] = time.time()
            snap = dict(t) if t else None
        if TDB and snap: TDB.save(snap)
        self.emit("deregister", issi=str(issi), callsign=self.who(issi)[0])

    def call_start(self, issi, gssi, ts=None, source="rf"):
        inf = self.info(issi) if issi else {"callsign": "Red"}; cs = inf["callsign"]
        with self.lock:
            if ts is None:
                ts = next((n for n in (2, 3, 4) if self.timeslots[n] is None), 2)
            self.timeslots[ts] = {"use": "voz", "issi": str(issi or ""), "callsign": cs,
                                  "gssi": str(gssi or "?"), "since": time.time(), "source": source,
                                  **{k: inf[k] for k in self.PUBLIC if k in inf}}
            self.calls_today += 1
            self.activity[-1] += 1
            if issi and str(issi) in self.terminals:
                self.terminals[str(issi)]["last"] = time.time()
            old = self.segs.pop(ts, None)
            self.segs[ts] = dict(self.timeslots[ts], ts=ts)
        if old and LH: LH.add(old, time.time())
        self.emit("call_start", issi=str(issi or ""), callsign=cs, gssi=str(gssi or "?"), ts=ts, source=source)

    def call_end(self, gssi=None, issi=None):
        with self.lock:
            hit = None
            for n in (2, 3, 4):
                s = self.timeslots[n]
                if s and (gssi is None or s["gssi"] in (str(gssi), "?")):
                    hit = (n, s); self.timeslots[n] = None; break
        if hit:
            n, s = hit
            with self.lock: seg = self.segs.pop(n, None)
            if seg and LH: LH.add(seg, time.time())
            self.emit("call_end", ts=n, issi=s.get("issi", ""), callsign=s["callsign"], gssi=str(gssi or s["gssi"]),
                      dur=round(time.time() - s["since"], 1), source=s["source"])

    def sds(self, src, dst, text):
        with self.lock: self.sds_today += 1
        self.emit("sds", issi=str(src), callsign=self.who(src)[0], dst=str(dst), text=text)

    def snapshot(self):
        with self.lock:
            now = time.time()
            for t in self.terminals.values():
                if t.get("online") and now - t.get("last", 0) > 1800:
                    t["online"] = False
            return {"terminals": sorted(self.terminals.values(), key=lambda x: -x.get("last", 0)),
                    "timeslots": self.timeslots,
                    # la voz va al Last Heard; aquí el registro de la estación (altas, SDS, avisos, sistema)
                    "events": [e for e in self.events if e["kind"] not in ("call_start", "call_end", "speaker")][:120],
                    "activity": list(self.activity), "uptime": now - self.started,
                    "calls_today": self.calls_today, "sds_today": self.sds_today}

S = State()

LIP_RE = re.compile(r"LIP position:\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")

# --------------------------------------------------------------- config
def load_json(path, default):
    try:
        with open(path) as f: return json.load(f)
    except Exception: return default

def deep_merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = deep_merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out

class Config:
    def __init__(self, etc):
        self.etc = etc
        self.path = os.path.join(etc, "eastation.json")
        loaded = load_json(self.path, {})
        self.data = deep_merge(DEFAULT_CFG, loaded)
        if loaded and "setup" not in loaded: self.data["setup"] = {"done": True}   # instalación anterior: ya configurada
        if not self.data["engine_dash"]["password"]:
            import secrets
            self.data["engine_dash"]["password"] = secrets.token_hex(16)
            self._dirty = True
        if not self.data["profiles"]:            # primer arranque: perfil desde la red actual
            n = self.data["network"]
            self.data["profiles"] = [{"id": "mi-core", "name": "Mi core",
                **{k: n[k] for k in PROFILE_NET_KEYS}, "talkgroups": list(self.data["talkgroups"])}]
            self.data["active_profile"] = "mi-core"

    # ---- perfiles
    def profile(self, pid):
        return next((p for p in self.data["profiles"] if p["id"] == pid), None)

    def upsert_profile(self, p):
        p = dict(p)
        name = (p.get("name") or "").strip()
        if not name or not (p.get("core_host") or "").strip():
            raise ValueError("El perfil necesita nombre y servidor")
        pid = p.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "perfil"
        old = self.profile(pid)
        if not p.get("id"):                      # nuevo: id único
            base, i = pid, 2
            while self.profile(pid): pid = f"{base}-{i}"; i += 1
            old = None
        if p.get("core_pass") == MASK: p["core_pass"] = old.get("core_pass", "") if old else ""
        clean = {"id": pid, "name": name}
        for k in PROFILE_NET_KEYS:
            v = p.get(k, (old or {}).get(k, self.data["network"][k]))
            if k in ("mcc", "mnc", "core_port"): clean[k] = int(v)
            elif k == "core_tls": clean[k] = v in (True, "true", "1", 1, "on")
            else: clean[k] = str(v).strip()
        tgs = p.get("talkgroups", (old or {}).get("talkgroups", []))
        clean["talkgroups"] = [int(t) for t in tgs if str(t).strip().isdigit()]
        # temporizadores propios del perfil (vacío = usar el común)
        ptm = p.get("timers", (old or {}).get("timers", {})) or {}
        clean["timers"] = {}
        for k, v in ptm.items():
            if k not in self.data["timers"] or v in (None, ""): continue
            if k in TIMER_BOOL: clean["timers"][k] = v in (True, "true", "1", 1)
            else:
                e = check_range("timers", k, v)
                if e: raise ValueError(e)
                clean["timers"][k] = int(v)
        if old: self.data["profiles"][self.data["profiles"].index(old)] = clean
        else: self.data["profiles"].append(clean)
        return clean

    def delete_profile(self, pid):
        if pid == self.data["active_profile"]:
            raise ValueError("No puedes borrar el perfil activo")
        self.data["profiles"] = [p for p in self.data["profiles"] if p["id"] != pid]

    def activate_profile(self, pid):
        p = self.profile(pid)
        if not p: raise ValueError("Perfil no encontrado")
        for k in PROFILE_NET_KEYS: self.data["network"][k] = p[k]
        if p.get("talkgroups"): self.data["talkgroups"] = list(p["talkgroups"])
        self.data["active_profile"] = pid
        return p

    def save(self):
        os.makedirs(self.etc, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f: json.dump(self.data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def public(self):
        d = json.loads(json.dumps(self.data))
        d["network"]["core_pass"] = MASK if d["network"].get("core_pass") else ""
        for p in d["profiles"]:
            p["core_pass"] = MASK if p.get("core_pass") else ""
        d["web"] = {"admin_user": d["web"]["admin_user"]}
        sv = d.get("services", {})
        for sec, k in SERVICE_SECRETS:
            if sv.get(sec, {}).get(k): sv[sec][k] = MASK
        d.pop("engine_dash", None)
        return d

# ------------------------------------------------------ copia de seguridad
BACKUP_FILES = ("users.csv", "patterns.json")
# grupos que se pueden elegir al importar -> claves de la configuración
BACKUP_PARTS = {
    "station": ("station",),
    "network": ("network", "profiles", "active_profile", "talkgroups", "brew_features"),
    "rf": ("rf",),
    "cell": ("cell", "timers", "advanced"),
    "nextion": ("nextion",),
    "extras": ("radioid", "update", "lastheard", "health"),
    "services": ("services",),
    "web": ("web",),
    "wifi": (),            # redes Wi-Fi guardadas (NetworkManager), no van en eastation.json
}

def wifi_export():
    """Redes Wi-Fi guardadas, con su clave, para la copia de seguridad."""
    out = []
    if not shutil.which("nmcli"): return out
    ok, lst = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
    for line in (lst.splitlines() if ok else []):
        f = _nm_split(line)
        if len(f) < 2 or "wireless" not in f[1]: continue
        ok, det = _run(["nmcli", "-s", "-t", "-f", "802-11-wireless.ssid,802-11-wireless.hidden,"
                        "802-11-wireless-security.key-mgmt,802-11-wireless-security.psk,connection.autoconnect",
                        "connection", "show", f[0]])
        d = {}
        for l in (det.splitlines() if ok else []):
            kv = _nm_split(l); d[kv[0]] = ":".join(kv[1:])
        if d.get("802-11-wireless.ssid"):
            out.append({"name": f[0], "ssid": d["802-11-wireless.ssid"], "hidden": d.get("802-11-wireless.hidden") == "yes",
                        "key_mgmt": d.get("802-11-wireless-security.key-mgmt", ""), "psk": d.get("802-11-wireless-security.psk", ""),
                        "auto": d.get("connection.autoconnect", "yes") != "no"})
    return out

def wifi_import(nets):
    """Añade las redes de la copia que no existan (por SSID); no borra ni activa ninguna."""
    if not shutil.which("nmcli"): return 0, ["nmcli no disponible"]
    have = {n.get("ssid") for n in wifi_export()}; added, errs = 0, []
    for n in nets or []:
        ssid = str(n.get("ssid", ""))[:32]
        if not ssid or ssid in have: continue
        args = ["nmcli", "connection", "add", "type", "wifi", "con-name", str(n.get("name") or ssid)[:64], "ifname", "*", "ssid", ssid,
                "connection.autoconnect", "yes" if n.get("auto", True) else "no"]
        if n.get("hidden"): args += ["802-11-wireless.hidden", "yes"]
        if n.get("psk"): args += ["wifi-sec.key-mgmt", str(n.get("key_mgmt") or "wpa-psk"), "wifi-sec.psk", str(n["psk"])]
        ok, out = _run(args)
        if ok: added += 1
        else: errs.append(f"{ssid}: {out[-80:]}")
    return added, errs

def make_backup(cfg):
    conf = json.loads(json.dumps(cfg.data)); conf.pop("engine_dash", None); conf.pop("engine", None)
    files = {}
    for fn in BACKUP_FILES:
        try:
            with open(os.path.join(cfg.etc, fn), encoding="utf-8") as f: files[fn] = f.read()
        except OSError: pass
    try: wifi = wifi_export()
    except Exception: wifi = []
    return {"eastation_backup": 1, "version": VERSION, "wifi": wifi, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "hostname": os.uname().nodename, "callsign": cfg.data["station"].get("callsign", ""),
            "config": conf, "files": files}

def restore_backup(cfg, b, parts, files):
    """Devuelve (config nueva, ficheros a escribir) sin guardar nada; lanza ValueError si no vale."""
    if not isinstance(b, dict) or b.get("eastation_backup") != 1 or not isinstance(b.get("config"), dict):
        raise ValueError("no es una copia de EA Station")
    new = json.loads(json.dumps(cfg.data)); src = b["config"]
    for part in parts:
        for k in BACKUP_PARTS.get(part, ()):
            if k not in src: continue
            new[k] = deep_merge(DEFAULT_CFG[k], src[k]) if isinstance(DEFAULT_CFG.get(k), dict) and isinstance(src[k], dict) else src[k]
    if "network" in parts and new.get("profiles") and not any(p.get("id") == new.get("active_profile") for p in new["profiles"]):
        new["active_profile"] = new["profiles"][0]["id"]
    errs = validate(new)
    if errs: raise ValueError("; ".join(errs))
    out = {}
    for fn in files:
        if fn in BACKUP_FILES and isinstance((b.get("files") or {}).get(fn), str):
            txt = b["files"][fn]
            if fn.endswith(".json"): json.loads(txt)
            out[fn] = txt
    return new, out

def _tv(v):
    """Valor Python -> TOML."""
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, (int, float)): return repr(v)
    if isinstance(v, (list, tuple)): return "[" + ", ".join(_tv(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)

TIMER_BOOL = ("release_group_on_same_speaker_retake",)

def effective_timers(c):
    """Temporizadores comunes + los que sobrescribe el perfil activo."""
    tm = dict(c["timers"])
    prof = next((p for p in c.get("profiles", []) if p["id"] == c.get("active_profile")), None)
    if prof: tm.update({k: v for k, v in (prof.get("timers") or {}).items() if k in tm})
    return tm

def check_range(sec, key, v):
    lo, hi, zero = RANGES[(sec, key)]
    try: v = int(v)
    except Exception: return f"{key}: no es un número"
    if not ((zero and v == 0) or lo <= v <= hi):
        return f"{key}: {v} fuera de rango ({'0 o ' if zero else ''}{lo}–{hi})"

def multicell_errors(c):
    """Reglas del motor para [[cells]]: ids 1-7, portadoras distintas, todas con `device`."""
    mc = c.get("multicell") or {}
    if not mc.get("enabled"): return []
    errs, ids = [], set()
    def carrier(dl, off): return int(round((int(dl) - int(off) - 400_000_000) / 25_000))
    carriers = {carrier(c["rf"]["dl_freq_hz"], c["cell"]["freq_offset"])}
    if not str(c["rf"].get("device") or "").strip(): errs.append("Varias celdas: la celda principal necesita su `device` (Radio → Hardware)")
    for x in mc.get("cells", []):
        try: i = int(x["id"])
        except Exception: errs.append("Celda sin id"); continue
        if not 1 <= i <= 7: errs.append(f"Celda {i}: el id va de 1 a 7")
        if i in ids: errs.append(f"Celda {i}: id repetido")
        ids.add(i)
        if not str(x.get("device") or "").strip(): errs.append(f"Celda {i}: falta el SDR (device)")
        try: cr = carrier(x["dl_freq_hz"], c["cell"]["freq_offset"])
        except Exception: errs.append(f"Celda {i}: frecuencia no válida"); continue
        if x.get("enabled", True):
            if cr in carriers: errs.append(f"Celda {i}: la portadora coincide con otra celda")
            carriers.add(cr)
        try:
            if not 0 <= int(x.get("colour_code", 1)) <= 63: errs.append(f"Celda {i}: colour code 0–63")
        except Exception: errs.append(f"Celda {i}: colour code no válido")
    return errs

def validate(c):
    errs = multicell_errors(c)
    for p in c.get("profiles", []):
        for k, v in (p.get("timers") or {}).items():
            if ("timers", k) in RANGES:
                e = check_range("timers", k, v)
                if e: errs.append(f"Perfil «{p['name']}» · {e}")
    eff = {"timers": effective_timers(c)}
    for (sec, key), (lo, hi, zero) in RANGES.items():
        v = (eff.get(sec) or c[sec]).get(key)
        try: v = int(v)
        except Exception: errs.append(f"{key}: no es un número"); continue
        if not ((zero and v == 0) or lo <= v <= hi):
            errs.append(f"{key}: {v} fuera de rango ({'0 o ' if zero else ''}{lo}–{hi})")
    if c["cell"]["freq_offset"] not in (0, 6250, -6250, 12500):
        errs.append("freq_offset debe ser 0, 6250, -6250 o 12500")
    dl = int(c["rf"]["dl_freq_hz"])
    if not 400_000_000 <= dl < 500_000_000: errs.append("La frecuencia DL debe estar en la banda de 400 MHz")
    return errs

SERVICE_SECRETS = (("dapnet", "password"), ("dapnet", "rwth_core_authkey"), ("sip", "password"))
USTATUS_ACTIONS = ("ip", "temp", "info", "restart", "shutdown", "kick_all")

def services_toml(sv):
    """Secciones de los servicios del motor; solo se escriben las que están activadas."""
    L = []
    wx, ap = sv["wx"], sv["aprs_wx"]
    aprs_on = ap.get("enabled") and str(ap.get("apikey", "")).strip()
    if wx.get("enabled") or aprs_on:
        L += ["", "[wx_service]", "enabled = true", f"service_issi = {int(wx['service_issi'])}",
              f"periodic_enabled = {_tv(bool(wx['periodic_enabled'] and wx['periodic_icao']))}",
              f"periodic_issi = {int(wx['periodic_issi'])}", f"periodic_is_group = {_tv(bool(wx['periodic_is_group']))}",
              f"periodic_icao = {_tv(str(wx['periodic_icao']).upper())}", f"periodic_interval_secs = {int(wx['periodic_interval_secs'])}"]
    if aprs_on:
        L += ["", "[aprs_wx]", f"apikey = {_tv(ap['apikey'].strip())}", f"default_call = {_tv(ap['default_call'].upper())}",
              f"max_age_secs = {int(ap['max_age_secs'])}", f"periodic_enabled = {_tv(bool(ap['periodic_enabled']))}",
              f"periodic_call = {_tv(ap['periodic_call'].upper())}", f"periodic_dest = {int(ap['periodic_dest'])}",
              f"periodic_is_group = {_tv(bool(ap['periodic_is_group']))}", f"periodic_interval_secs = {int(ap['periodic_interval_secs'])}"]
    dp = sv["dapnet"]
    if dp.get("enabled"):
        L += ["", "[dapnet]", "enabled = true"] + [f"{k} = {_tv(dp[k])}" for k in
              ("api_url", "username", "password", "poll_interval_secs", "forward_sds", "sds_dest_issi",
               "sds_dest_is_group", "rwth_core_enabled", "rwth_core_callsign", "rwth_core_authkey")]
    ga = sv["geoalarm"]
    if ga.get("enabled"):
        L += ["", "[geoalarm]", "enabled = true", f"flowstation_lat = {float(ga['lat'])}", f"flowstation_lon = {float(ga['lon'])}",
              f"radius_m = {float(ga['radius_m'])}", f"cooldown_secs = {int(ga['cooldown_secs'])}",
              "trigger_tetra = true", "trigger_meshcom = false", f"forward_sds = {_tv(int(ga['sds_dest_issi']) > 0)}",
              f"sds_dest_issi = {int(ga['sds_dest_issi'])}", f"sds_dest_is_group = {_tv(bool(ga['sds_dest_is_group']))}",
              f"tetra_issi_whitelist = {_tv([int(x) for x in ga['tetra_issi_whitelist']])}",
              f"tetra_issi_blacklist = {_tv([int(x) for x in ga['tetra_issi_blacklist']])}"]
    sp = sv["sip"]
    if sp.get("enabled"):
        L += ["", "[asterisk]", "enabled = true"] + [f"{k} = {_tv(sp[k])}" for k in
              ("outbound_prefix", "strip_outbound_prefix", "inbound_prefix", "register", "codec", "service_numbers",
               "remote_host", "remote_port", "bind_port", "contact_host", "from_domain", "local_user", "auth_user",
               "password", "realm")]
    return L

def clean_service(sec, cur, body):
    """Valida y normaliza lo que llega del panel para un servicio. Lanza ValueError."""
    d = dict(cur)
    def num(k, lo, hi, flt=False):
        try: v = float(body[k]) if flt else int(float(body[k]))
        except Exception: raise ValueError(f"{k}: no es un número")
        if not (lo <= v <= hi): raise ValueError(f"{k}: fuera de rango ({lo}–{hi})")
        d[k] = v
    def ids(k):
        v = body[k]
        if isinstance(v, str): v = [x for x in re.split(r"[\s,;]+", v) if x]
        try: out = sorted({int(x) for x in v})
        except Exception: raise ValueError(f"{k}: pon números separados por comas")
        if any(not (1 <= x <= 16777215) for x in out): raise ValueError(f"{k}: ISSI fuera de rango")
        d[k] = out
    for k, v in body.items():
        if k not in cur: continue
        if (sec, k) in SERVICE_SECRETS and v == MASK: continue
        if isinstance(cur[k], bool): d[k] = bool(v)
        elif k in ("authorized_issis", "tetra_issi_whitelist", "tetra_issi_blacklist"): ids(k)
        elif k == "service_numbers":
            v = [x for x in re.split(r"[\s,;]+", v) if x] if isinstance(v, str) else list(v)
            if any(not re.fullmatch(r"[0-9A-Za-z*#+]{1,20}", str(x)) for x in v): raise ValueError("números SIP no válidos")
            d[k] = [str(x) for x in v]
        elif k == "commands":
            out, seen = [], set()
            for cm in v or []:
                try: code = int(cm["status_code"])
                except Exception: raise ValueError("código de estado no válido")
                act = str(cm.get("action", ""))
                if not (0 <= code <= 65535) or act not in USTATUS_ACTIONS: raise ValueError(f"orden no válida: {code} {act}")
                if code in seen: raise ValueError(f"código {code} repetido")
                seen.add(code); out.append({"status_code": code, "action": act})
            d[k] = out
        elif k in ("lat",): num(k, -90, 90, True)
        elif k in ("lon",): num(k, -180, 180, True)
        elif k == "radius_m": num(k, 10, 100000, True)
        elif k in ("periodic_interval_secs",): num(k, 300, 86400)
        elif k in ("cooldown_secs", "max_age_secs"): num(k, 0, 86400)
        elif k == "poll_interval_secs": num(k, 10, 3600)
        elif k in ("remote_port", "bind_port"): num(k, 1, 65535)
        elif isinstance(cur[k], (int, float)): num(k, 0, 16777215)
        else: d[k] = str(v).strip()[:200]
    if sec == "wx" and d["periodic_icao"] and not re.fullmatch(r"[A-Za-z]{4}", d["periodic_icao"]):
        raise ValueError("el código ICAO son 4 letras (p. ej. LEBA)")
    if sec in ("ustatus", "sdscmd") and d["enabled"] and not d["authorized_issis"]:
        raise ValueError("pon al menos un ISSI autorizado")
    if sec == "aprs_wx" and d["enabled"] and not d["apikey"]: raise ValueError("falta la clave API de aprs.fi")
    if sec == "dapnet" and d["enabled"] and not (d["username"] or d["rwth_core_enabled"]):
        raise ValueError("pon el usuario de hampager.de o activa el núcleo RWTH")
    if sec == "sip" and d["enabled"] and not (d["remote_host"] and d["service_numbers"]):
        raise ValueError("pon el servidor Asterisk y al menos un número")
    return d

def build_engine_toml(cfg):
    """Genera el config.toml completo del motor (formato FlowStation/BlueStation 0.6)."""
    c = cfg.data; rf, cell, net = c["rf"], c["cell"], c["network"]
    tm = effective_timers(c)
    dl = int(rf["dl_freq_hz"]); dx = int(rf["duplex_hz"]); ul = dl + dx
    off = int(cell["freq_offset"])
    main_carrier = int(round((dl - off - 400_000_000) / 25_000))
    L = ["# Generado por EA Station " + VERSION + " - no editar a mano (usa el panel)",
         'config_version = "0.6"', 'stack_mode = "Bs"', f'service_name = {_tv(c["engine"]["unit"].replace(".service", ""))}', "",
         "[phy_io]", f'backend = {_tv("SoapySdr" if rf["enabled"] else "None")}', "",
         "[phy_io.soapysdr]", f"tx_freq = {dl}", f"rx_freq = {ul}", f"ppm_err = {float(rf['ppm_err'])}"]
    if int(rf.get("sample_rate") or 0) > 0: L.append(f"sample_rate = {int(rf['sample_rate'])}")
    for k in ("device", "rx_antenna", "tx_antenna"):
        if str(rf.get(k) or "").strip(): L.append(f"{k} = {_tv(rf[k].strip())}")
    for k, v in (rf.get("gains") or {}).items():
        if re.fullmatch(r"[rt]x_gain_[a-z0-9_]+", k): L.append(f"{k} = {float(v)}")
    L += ["", "[net_info]", f"mcc = {int(net['mcc'])}", f"mnc = {int(net['mnc'])}", "",
          "[cell_info]", f"freq_band = {int(cell['freq_band'])}", f"main_carrier = {main_carrier}"]
    idx = DUPLEX_400.get(abs(dx))
    if idx is not None:      # separación estándar: va en SYSINFO y el terminal sabe dónde transmitir
        L.append(f"duplex_spacing = {idx}")
    else:                    # no estándar: solo vale si los terminales tienen esa tabla personalizada
        L += [f"duplex_spacing = {int(cell['duplex_spacing'])}", f"custom_duplex_spacing = {abs(dx)}"]
    L += [f"freq_offset = {off}", f"reverse_operation = {_tv(dx > 0)}",
          f"location_area = {int(cell['location_area'])}", f"colour_code = {int(cell['colour_code'])}"]
    if cell.get("timezone"): L.append(f"timezone = {_tv(cell['timezone'])}")
    L += [f"local_ssi_ranges = {_tv(cell['local_ssi_ranges'])}",
          f"system_wide_services = {_tv(bool(cell['system_wide_services']))}",
          f"late_entry_supported = {_tv(bool(cell.get('late_entry_supported', True)))}",
          f"voice_service = {_tv(bool(cell['voice_service']))}", "# temporizadores"]
    for k in ("hangtime_secs", "call_timeout_secs", "ul_inactivity_secs", "periodic_registration_secs"):
        L.append(f"{k} = {int(tm[k])}")
    L.append(f"release_group_on_same_speaker_retake = {_tv(bool(tm['release_group_on_same_speaker_retake']))}")
    L.append("# servicios anunciados (SYSINFO)")
    for k, v in cell["flags"].items(): L.append(f"{k} = {_tv(bool(v))}")
    rs = cell["reselect"]
    if rs.get("enabled"):
        L += ["", "[cell_info.cell_reselect]"] + [f"{k} = {int(rs[k])}" for k in
              ("slow_threshold_db", "fast_threshold_db", "slow_hysteresis_db", "fast_hysteresis_db")]
    if str(cell.get("home_text") or "").strip():
        L += ["", "[cell_info.home_mode_display]", "source_issi = 16777215",
              f"interval_multiframes = {int(cell['home_interval'])}", "protocol_id = 220",
              'text_coding_scheme = "LATIN"', f"text = {_tv(cell['home_text'].strip())}"]
    us = c["services"]["ustatus"]
    if us.get("enabled") and us.get("commands"):
        L += ["", "[cell_info.sds_command_control]", f"authorized_issis = {_tv([int(x) for x in us['authorized_issis']])}"]
        for cm in us["commands"]:
            L += ["", "[[cell_info.sds_command_control.commands]]", f"status_code = {int(cm['status_code'])}",
                  f"action = {_tv(cm['action'])}"]
    # El motor de Bost FlowStation trae su propio panel: lo dejamos solo en local y en otro
    # puerto para que no choque con el de EA Station (puerto 80).
    ed = c["engine_dash"]
    L += ["", "[dashboard]", "port = 0", f"https_port = {int(ed['port'])}", 'bind = "127.0.0.1"',
          f"username = {_tv(ed['user'])}", f"password = {_tv(ed['password'])}"]
    L += ["", "[security]", f"issi_whitelist = {_tv([int(x) for x in cell['issi_whitelist']])}"]
    if net.get("core_host"):
        user = str(net.get("core_user") or "")
        L += ["", "[brew]", f"host = {_tv(net['core_host'])}", f"port = {int(net['core_port'])}",
              f"tls = {_tv(bool(net.get('core_tls', True)))}",
              f"username = {user if user.isdigit() else _tv(user)}", f"password = {_tv(net.get('core_pass', ''))}",
              f"reconnect_delay_secs = {int(tm['reconnect_delay_secs'])}",
              f"backhaul_hysteresis_secs = {int(tm['backhaul_hysteresis_secs'])}"]
        for k, v in c["brew_features"].items(): L.append(f"{k} = {_tv(bool(v))}")
    L += services_toml(c["services"])
    mc = c.get("multicell") or {}
    if mc.get("enabled"):
        for x in mc.get("cells", []):
            xdl = int(x["dl_freq_hz"]); xdx = int(x.get("duplex_hz", dx))
            L += ["", "[[cells]]", f"id = {int(x['id'])}", f"enabled = {_tv(bool(x.get('enabled', True)))}",
                  "", "[cells.cell_info]",
                  f"main_carrier = {int(round((xdl - off - 400_000_000) / 25_000))}",
                  f"colour_code = {int(x.get('colour_code', cell['colour_code']))}"]
            if int(x.get("location_area") or 0) > 0: L.append(f"location_area = {int(x['location_area'])}")
            L += ["", "[cells.soapysdr]", f"device = {_tv(str(x['device']).strip())}", f"tx_freq = {xdl}", f"rx_freq = {xdl + xdx}"]
            if x.get("ppm_err") not in (None, ""): L.append(f"ppm_err = {float(x['ppm_err'])}")
    extra = (c["advanced"].get("extra_toml") or "").strip()
    if extra: L += ["", "# ---- TOML extra (Ajustes > Avanzado)", extra]
    return "\n".join(L) + "\n"

def apply_engine(cfg):
    """Tras escribir el config: aplicarlo en caliente si el motor puede; si no, reiniciar la BTS."""
    unit = cfg.data["engine"]["unit"]
    if ENG and S.link_ok:
        try:
            ok, body = ENG.post("/api/config/reload", {})
            r = json.loads(body) if ok else {}
            if r.get("applied"): return True, "Aplicado en caliente, sin cortar la BTS"
            why = ", ".join(r.get("restart") or []) or r.get("error") or ""
        except Exception as e: why = str(e)[:80]
    else: why = ""
    ok, msg = systemctl("restart", unit)
    return ok, (("BTS reiniciada" + (f" (hace falta por: {why})" if why else "")) if ok else msg)

def render_engine_config(cfg):
    """Valida, genera y escribe el config del motor. Guarda .bak del anterior."""
    errs = validate(cfg.data)
    if errs: return False, "; ".join(errs)
    out = build_engine_toml(cfg)
    try:
        import tomllib; tomllib.loads(out)          # comprobar que es TOML válido
    except ImportError: pass
    except Exception as e: return False, "TOML inválido (revisa el TOML extra): " + str(e)
    dst = cfg.data["engine"]["output"]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst): shutil.copy2(dst, dst + ".bak")
    tmp = dst + ".tmp"
    with open(tmp, "w") as f: f.write(out)
    os.chmod(tmp, 0o600); os.replace(tmp, dst)
    return True, dst

CFG = None

def engine_wanted(c):
    """¿Tiene sentido que corra el motor? Sin radio (backend None) solo llena el log
    con miles de avisos "entity Phy not found" por segundo y se come la CPU."""
    mc = c.get("multicell") or {}
    return bool(c["rf"].get("enabled")) or bool(mc.get("enabled") and any(x.get("enabled", True) for x in mc.get("cells") or []))

def systemctl(action, unit):
    if CFG and action in ("start", "restart") and unit == CFG.data["engine"]["unit"] and not engine_wanted(CFG.data):
        _systemctl("stop", unit)
        return True, "Radio desactivada: la BTS queda parada (actívala en Radio)"
    return _systemctl(action, unit)

def _systemctl(action, unit):
    try:
        r = subprocess.run(["systemctl", action, unit], capture_output=True, text=True, timeout=20)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except Exception as e:
        return False, str(e)

def engine_status(unit):
    ok, out = systemctl("is-active", unit)
    return out or ("active" if ok else "unknown")

# ------------------------------------------------------------ sistema
_cpu_prev = None
def sysinfo():
    global _cpu_prev
    info = {"version": VERSION}
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f: info["temp_c"] = int(f.read()) / 1000
    except Exception: info["temp_c"] = None
    try:
        with open("/proc/stat") as f: p = [int(x) for x in f.readline().split()[1:]]
        idle, total = p[3] + p[4], sum(p)
        if _cpu_prev:
            di, dt = idle - _cpu_prev[0], total - _cpu_prev[1]
            info["cpu_pct"] = round(100 * (1 - di / dt), 1) if dt else 0
        _cpu_prev = (idle, total)
    except Exception: pass
    try:
        m = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":"); m[k] = int(v.split()[0])
        info["mem_pct"] = round(100 * (1 - m["MemAvailable"] / m["MemTotal"]), 1)
    except Exception: pass
    try:
        du = shutil.disk_usage("/"); info["disk_pct"] = round(100 * du.used / du.total, 1)
    except Exception: pass
    try:
        info["ip"] = subprocess.run(["hostname", "-I"], capture_output=True, text=True,
                                    timeout=3).stdout.split()
    except Exception: info["ip"] = []
    try:
        with open("/proc/device-tree/model") as f: info["model"] = f.read().strip("\x00")
    except Exception: info["model"] = os.uname().machine
    info["hostname"] = os.uname().nodename
    return info

# -------------------------------------------------------- parser de log
class LogParser:
    """Patrones en /etc/eastation/patterns.json. Cada patrón tiene una
    acción y grupos con nombre (issi, gssi, ts, rssi, dst, text)."""
    def __init__(self, path):
        self.rules = []
        for r in load_json(path, {}).get("rules", []):
            try: self.rules.append((re.compile(r["re"]), r["action"]))
            except re.error as e: print("patrón inválido", r, e)

    def feed(self, line):
        S.rawlog.append(line)
        if S.link_ok: return            # el enlace con el motor ya da los eventos exactos
        for rx, action in self.rules:
            m = rx.search(line)
            if not m: continue
            g = {k: v for k, v in m.groupdict().items() if v is not None}
            if action == "register": S.register(g.get("issi"), g.get("rssi"))
            elif action == "deregister": S.deregister(g.get("issi"))
            elif action == "call_start": S.call_start(g.get("issi"), g.get("gssi"),
                                                      int(g["ts"]) if "ts" in g else None, "rf")
            elif action == "net_call_start": S.call_start(g.get("issi"), g.get("gssi"),
                                                          int(g["ts"]) if "ts" in g else None, "red")
            elif action == "call_end": S.call_end(g.get("gssi"), g.get("issi"))
            elif action == "sds": S.sds(g.get("issi", "?"), g.get("dst", "?"), g.get("text", ""))
            elif action == "engine_up": S.emit("engine", state="up")
            elif action == "engine_error": S.emit("engine", state="error", text=line[-160:])
            return

def follow_journal(unit, parser):
    while True:
        try:
            p = subprocess.Popen(["journalctl", "-u", unit, "-f", "-n", "50", "-o", "cat"],
                                 stdout=subprocess.PIPE, text=True, bufsize=1)
            for line in p.stdout: parser.feed(line.rstrip())
        except Exception as e:
            print("journal:", e)
        time.sleep(3)

def activity_ticker():
    while True:
        time.sleep(60)
        with S.lock: S.activity.append(0)

# ------------------------------------------------------------------ Wi-Fi
def _nm_split(line):
    """nmcli -t separa con ':' y escapa ':' y '\\' con '\\'."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc: cur += ch; esc = False
        elif ch == "\\": esc = True
        elif ch == ":": out.append(cur); cur = ""
        else: cur += ch
    out.append(cur); return out

def _nm(args, timeout=30):
    return _run(["nmcli"] + args, timeout)

class WiFi:
    def __init__(self): self.busy = ""; self.msg = ""; self.iface = "wlan0"

    def status(self):
        st = {"busy": self.busy, "msg": self.msg, "available": bool(shutil.which("nmcli"))}
        if not st["available"]: return st
        ok, out = _nm(["radio", "wifi"]); st["radio"] = out.strip() if ok else ""
        ok, out = _nm(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
        st["devices"] = [dict(zip(("device", "type", "state", "connection"), _nm_split(l))) for l in out.splitlines() if l] if ok else []
        w = next((d for d in st["devices"] if d.get("type") == "wifi"), None)
        if w: self.iface = w["device"]
        st["iface"] = self.iface if w else None
        ok, out = _nm(["-t", "-f", "NAME,TYPE,AUTOCONNECT,DEVICE", "connection", "show"])
        st["saved"] = [dict(zip(("name", "type", "auto", "device"), _nm_split(l))) for l in out.splitlines()
                       if l and "wireless" in l] if ok else []
        for d in st["devices"]:
            try:
                o = subprocess.run(["ip", "-4", "-o", "addr", "show", d["device"]], capture_output=True, text=True, timeout=3).stdout
                d["ip"] = [x.split()[3] for x in o.splitlines()]
            except Exception: d["ip"] = []
        return st

    def scan(self, rescan=True):
        ok, out = _nm(["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,CHAN", "device", "wifi", "list", "--rescan", "yes" if rescan else "no"], 45)
        if not ok: return False, out[-160:], []
        best = {}
        for l in out.splitlines():
            f = _nm_split(l)
            if len(f) < 5 or not f[1]: continue
            n = {"active": f[0] == "*", "ssid": f[1], "signal": int(f[2] or 0), "security": f[3], "chan": f[4]}
            if n["ssid"] not in best or n["active"] or n["signal"] > best[n["ssid"]]["signal"] and not best[n["ssid"]]["active"]:
                best[n["ssid"]] = n
        return True, "", sorted(best.values(), key=lambda n: (not n["active"], -n["signal"]))

    def connect(self, ssid, password="", hidden=False):
        """En segundo plano: si falla, vuelve a la conexión de antes."""
        if self.busy: return False, "ya hay una conexión en marcha"
        def job():
            self.busy = "conectando a " + ssid
            prev = next((d.get("connection") for d in self.status().get("devices", [])
                         if d.get("type") == "wifi" and d.get("state") == "connected"), None)
            args = ["device", "wifi", "connect", ssid, "ifname", self.iface]
            if password: args[4:4] = ["password", password]
            if hidden: args += ["hidden", "yes"]
            ok, out = _nm(args, 60)
            if not ok and prev and prev != ssid:
                _nm(["connection", "up", prev], 60)
                self.msg = f"No se pudo conectar a «{ssid}» ({out[-120:]}); se ha vuelto a «{prev}»"
            else:
                self.msg = f"Conectado a «{ssid}»" if ok else f"No se pudo conectar a «{ssid}»: {out[-120:]}"
            self.busy = ""; S.emit("config", text=self.msg)
        threading.Thread(target=job, daemon=True).start()
        return True, "Conectando… si estás entrando por esta Wi-Fi, la página dejará de responder un momento"

    def forget(self, name):
        ok, out = _nm(["connection", "delete", name])
        return ok, f"Red «{name}» olvidada" if ok else out[-160:]

    def radio_on(self, country="ES"):
        if shutil.which("raspi-config"): _run(["raspi-config", "nonint", "do_wifi_country", country], 60)
        _run(["rfkill", "unblock", "wifi"])
        ok, out = _nm(["radio", "wifi", "on"])
        return ok, "Wi-Fi activada" if ok else out[-160:]

WIFI = WiFi()

# ------------------------------------------------------- órdenes por SDS
def _norm(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn").strip()

def _host_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ip = s.getsockname()[0]; s.close(); return ip
    except Exception: return "?"

class SdsCommands:
    """Órdenes en SDS de texto al ISSI 9999 desde walkies autorizados:
    PERFILES · PERFIL <n|nombre> · ESTADO · AYUDA (también en inglés: PROFILES, PROFILE, STATUS, HELP)."""
    def __init__(self, cfg): self.cfg = cfg; self.last = {}; self.lock = threading.Lock()

    def reply(self, issi, text):
        for i in range(0, len(text), 120):                     # SDS cortos para cualquier walkie
            if ENG: ENG.command({"type": "sds", "dest_issi": int(issi), "dest_is_group": False, "message": text[i:i + 120]})
            time.sleep(0.6)

    def profiles_text(self):
        c = self.cfg.data
        return " · ".join(f"{i} {p['name']}" + (" (activo)" if p["id"] == c.get("active_profile") else "")
                          for i, p in enumerate(c.get("profiles", []), 1)) or "No hay perfiles"

    def status_text(self):
        c = self.cfg.data; prof = next((p for p in c.get("profiles", []) if p["id"] == c.get("active_profile")), None)
        try:
            with open("/sys/class/thermal/thermal_zone0/temp") as f: temp = f"{int(f.read()) / 1000:.0f}C"
        except Exception: temp = "?"
        online = sum(1 for t in S.terminals.values() if t.get("online"))
        return (f"EA Station {VERSION} · Perfil: {prof['name'] if prof else '-'} · Brew: "
                f"{'conectado' if S.brew else 'desconectado'} · {temp} · IP {_host_ip()} · {online} terminales")

    def handle(self, issi, text):
        sc = self.cfg.data["services"]["sdscmd"]
        if not sc.get("enabled"): return
        words = _norm(text).split(); cmd = words[0] if words else ""
        if cmd not in ("perfiles", "perfil", "estado", "ayuda", "profiles", "profile", "status", "help"): return
        allowed = {str(x) for x in sc.get("authorized_issis", [])}
        who = S.who(issi)[0]
        if issi not in allowed:
            S.emit("alert", level="warn", what="sdscmd", issi=issi, text=f"Orden por SDS de {who} no autorizado: {text[:40]}")
            return
        with self.lock:
            if time.time() - self.last.get(issi, 0) < 5: return
            self.last[issi] = time.time()
        S.emit("config", text=f"Orden por SDS de {who}: {text[:40]}")
        if cmd in ("perfiles", "profiles"): return self.reply(issi, "Perfiles: " + self.profiles_text())
        if cmd in ("estado", "status"): return self.reply(issi, self.status_text())
        if cmd in ("ayuda", "help") or len(words) < 2:
            return self.reply(issi, "Ordenes: PERFILES · PERFIL n · ESTADO")
        arg = " ".join(words[1:]); profs = self.cfg.data.get("profiles", [])
        prof = profs[int(arg) - 1] if arg.isdigit() and 1 <= int(arg) <= len(profs) else \
            next((p for p in profs if _norm(p["name"]) == arg), None) or next((p for p in profs if arg in _norm(p["name"])), None)
        if not prof: return self.reply(issi, f"No existe el perfil {arg}. " + self.profiles_text())
        if prof["id"] == self.cfg.data.get("active_profile"): return self.reply(issi, f"Ya estas en {prof['name']}")
        self.reply(issi, f"Cambiando a {prof['name']}...")
        time.sleep(1.5)
        try:
            self.cfg.activate_profile(prof["id"]); self.cfg.save()
            ok, msg = render_engine_config(self.cfg)
            if ok: ok, msg = apply_engine(self.cfg)
        except Exception as e: ok, msg = False, str(e)[:80]
        S.emit("config", text=f"Perfil activo: {prof['name']} (desde el walkie {who})")
        if not ok: return self.reply(issi, f"Error al cambiar: {msg[:80]}")
        t0 = time.time()
        while S.link_ok and time.time() - t0 < 15: time.sleep(1)   # el motor se reinicia: esperar a que caiga el enlace
        t1 = time.time()
        while time.time() - t1 < 120:                     # y a que vuelvan el Brew y el walkie
            t = S.terminals.get(issi, {})
            if S.link_ok and S.brew and t.get("online") and t.get("last", 0) > t1: break
            time.sleep(2)
        time.sleep(2)
        self.reply(issi, f"Conectado a {prof['name']}" if S.link_ok and S.brew else f"Perfil {prof['name']} activo, pero sin conexion con el Brew")

SDSCMD = None
ENG = None

# ------------------------------------------------------- enlace con el motor
class EngineLink:
    """Cliente WebSocket (solo librería estándar) del panel interno de bluestation-bs.
    Da eventos exactos (registros, llamadas, SDS, RSSI, Brew) y los datos RF en directo."""
    def __init__(self, cfg):
        self.cfg = cfg; self.last_visual = 0; self.sk = None; self.cookie = None; self.wlock = threading.Lock()
        threading.Thread(target=self.loop, daemon=True).start()

    def command(self, obj):
        """Manda una orden al motor por el WebSocket (SDS, kick…)."""
        sk = self.sk
        if not sk or not S.link_ok: return False, "el panel no está enlazado con el motor"
        try:
            with self.wlock: self.send_frame(sk, 0x1, json.dumps(obj).encode())
            return True, "enviado"
        except Exception as e: return False, "error enviando al motor: " + str(e)[:100]

    def post(self, path, obj):
        """POST autenticado al panel interno del motor (p. ej. lista blanca en caliente)."""
        import http.client
        ed = self.cfg.data["engine_dash"]
        for _ in range(2):
            if not self.cookie: self.cookie = self.login()
            h = http.client.HTTPSConnection("127.0.0.1", int(ed["port"]), context=self.ctx(), timeout=8)
            h.request("POST", path, json.dumps(obj), {"Content-Type": "application/json", "Cookie": self.cookie})
            r = h.getresponse(); body = r.read().decode("utf-8", "replace")
            if r.status == 401: self.cookie = None; continue
            return r.status == 200, body[:160]
        return False, "sin sesión con el motor"

    def ctx(self):
        import ssl
        c = ssl.create_default_context(); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
        return c        # certificado autofirmado del motor; la conexión no sale de la Pi

    def login(self):
        import http.client
        ed = self.cfg.data["engine_dash"]
        h = http.client.HTTPSConnection("127.0.0.1", int(ed["port"]), context=self.ctx(), timeout=5)
        h.request("POST", "/api/login", json.dumps({"user": ed["user"], "password": ed["password"]}),
                  {"Content-Type": "application/json"})
        r = h.getresponse(); r.read()
        if r.status != 200: raise RuntimeError(f"login del motor: HTTP {r.status}")
        for k, v in r.getheaders():
            if k.lower() == "set-cookie" and v.startswith("fs_session="): return v.split(";")[0]
        raise RuntimeError("el motor no devolvió sesión")

    def connect(self, cookie):
        import socket
        ed = self.cfg.data["engine_dash"]
        raw = socket.create_connection(("127.0.0.1", int(ed["port"])), timeout=15)
        sk = self.ctx().wrap_socket(raw, server_hostname="127.0.0.1")
        key = base64.b64encode(os.urandom(16)).decode()
        sk.sendall((f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nCookie: {cookie}\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = sk.recv(4096)
            if not d: raise RuntimeError("el motor cerró la conexión")
            buf += d
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]: raise RuntimeError("WebSocket rechazado: " + head.split(b"\r\n")[0].decode())
        return sk, rest

    @staticmethod
    def send_frame(sk, op, payload=b""):
        mask = os.urandom(4); n = len(payload)
        hdr = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + n.to_bytes(2, "big"))
        sk.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def frames(self, sk, buf):
        msg = b""
        while True:
            while len(buf) < 2:
                d = sk.recv(65536)
                if not d: return
                buf += d
            b0, b1 = buf[0], buf[1]; op = b0 & 0x0F; n = b1 & 0x7F; i = 2
            if n == 126: need = 4
            elif n == 127: need = 10
            else: need = 2
            while len(buf) < need:
                d = sk.recv(65536)
                if not d: return
                buf += d
            if n == 126: n = int.from_bytes(buf[2:4], "big"); i = 4
            elif n == 127: n = int.from_bytes(buf[2:10], "big"); i = 10
            if b1 & 0x80: i += 4                       # el servidor no debería enmascarar
            while len(buf) < i + n:
                d = sk.recv(max(65536, i + n - len(buf)))
                if not d: return
                buf += d
            payload, buf = buf[i:i + n], buf[i + n:]
            if op == 0x9: self.send_frame(sk, 0xA, payload); continue
            if op == 0x8: return
            if op in (0x1, 0x0, 0x2):
                msg += payload
                if b0 & 0x80:
                    yield msg; msg = b""

    def loop(self):
        while True:
            try:
                S.link = "conectando"; cookie = self.login(); self.cookie = cookie
                sk, rest = self.connect(cookie); sk.settimeout(60); self.sk = sk
                S.link = "conectado"; S.link_ok = True
                S.emit("engine", state="enlace", text="Conectado al motor: eventos y RF en directo")
                for m in self.frames(sk, rest):
                    try: self.handle(json.loads(m))
                    except Exception as e: print("motor:", e)
                raise RuntimeError("conexión cerrada")
            except Exception as e:
                was = S.link_ok; S.link_ok = False; S.link = "sin conexión: " + str(e)[:80]; self.sk = None
                if was: S.emit("engine", state="enlace", text="Perdida la conexión con el motor")
                time.sleep(5)

    def handle(self, m):
        t = m.get("type")
        if t in ("tx_visual", "tx_quality", "sdr_health"):
            S.rf[t] = m; S.rf[t]["_t"] = time.time()
            if t == "tx_visual":
                if time.time() - self.last_visual < 0.2: return
                self.last_visual = time.time()
            S.live({"kind": "rf", **m}); return
        if t == "snapshot":
            for k, src in (("tx_visual", "last_tx_visual"), ("tx_quality", "last_tx_quality"), ("sdr_health", "last_sdr_health")):
                if m.get(src): S.rf[k] = dict(m[src], type=k, _t=time.time())
            if m.get("brew_online") is not None: S.brew = bool(m["brew_online"])
            live = {str(e.get("issi")) for e in m.get("emergencies") or []}
            for e in m.get("emergencies") or []:
                S.emerg_add(e.get("issi"), "estado", e.get("dest_ssi"), time.time() - float(e.get("started_secs_ago") or 0))
            for i in [k for k, v in S.emerg.items() if v["kind"] == "estado" and k not in live]: S.emerg_del(i, "motor")
            return
        if t == "ms_registered":
            S.register(m["issi"])
            if str(m["issi"]) in {str(x) for x in self.cfg.data["cell"].get("issi_blocklist", [])}:
                self.command({"type": "kick", "issi": int(m["issi"])})
                S.emit("alert", level="warn", what="block", issi=str(m["issi"]),
                       text=f"Terminal bloqueado {S.who(m['issi'])[0]} intentó registrarse: expulsado")
        elif t == "ms_deregistered": S.deregister(m["issi"])
        elif t == "ms_rssi":
            with S.lock:
                tt = S.terminals.get(str(m["issi"]))
                if tt: tt["rssi_dbfs"] = round(float(m["rssi_dbfs"]), 1); tt["last"] = time.time(); tt["rssi_kind"] = "dBFS"
            if tt and TDB: TDB.sample(str(m["issi"]), tt["rssi_dbfs"], "dBFS")
        elif t == "call_started":
            ts = int(m.get("ts") or 0); ts = ts if ts in (2, 3, 4) else None
            issi = m.get("caller_issi") or None
            src = "rf" if issi and S.terminals.get(str(issi), {}).get("online") else "red"
            S.call_start(issi, m.get("gssi"), ts, src)
            if int(m.get("priority") or 0) >= 15 and issi:   # llamada de emergencia (prioridad 15)
                S.emerg_add(issi, "llamada", m.get("gssi") or m.get("called_issi"))
            with S.lock:
                n = next((k for k, v in S.timeslots.items() if v and v.get("gssi") == str(m.get("gssi"))), None)
                S.calls[m.get("call_id")] = (n, str(m.get("gssi")))
        elif t == "speaker_changed":
            info = S.calls.get(m.get("call_id"))
            if info and info[0]:
                issi = str(m.get("speaker_issi"))
                inf = S.speaker(info[0], issi, "rf" if S.terminals.get(issi, {}).get("online") else "red")
                cs = inf["callsign"]
                S.emit("speaker", issi=issi, callsign=cs, gssi=info[1], ts=info[0])
        elif t == "call_ended":
            info = S.calls.pop(m.get("call_id"), None)
            S.call_end(info[1] if info else None)
        elif t == "sds_log":
            if m.get("direction") == "rx" and int(m.get("protocol_id") or 0) == 10:   # posición LIP
                g = LIP_RE.search(m.get("text") or "")
                if g:
                    la, lo = float(g.group(1)), float(g.group(2))
                    if abs(la) <= 90 and abs(lo) <= 180 and not (abs(la) < 1e-9 and abs(lo) < 1e-9):
                        with S.lock: S.pos[str(m.get("source_issi"))] = (la, lo, time.time())
                        if str(m.get("source_issi")) in S.emerg: S.live({"kind": "emerg"})
                return
            S.sds(m.get("source_issi"), m.get("dest_issi"), m.get("text") or "")
            if (m.get("direction") == "rx" and str(m.get("dest_issi")) == "9999" and not m.get("is_group")
                    and (m.get("text") or "").strip()):
                threading.Thread(target=SDSCMD.handle, args=(str(m.get("source_issi")), m["text"]), daemon=True).start()
        elif t == "emergency_added":
            S.emerg_add(m.get("issi"), "estado", m.get("dest_ssi", ""))
        elif t == "emergency_removed":
            e = S.emerg.get(str(m.get("issi")))
            if e and not e.get("call"): S.emerg_del(m.get("issi"), "walkie")
        elif t == "brew_status":
            S.brew = bool(m.get("connected"))
            S.emit("engine", state="brew", text="Core Brew conectado" if S.brew else "Core Brew desconectado")

# ----------------------------------------------------------------- demo
DEMO_USERS = {"1000001": ("EA0DM1", "Operador 1"), "1000002": ("EA0DM2", "Operador 2"),
              "1000003": ("EA0DM3", "Operador 3"), "1000004": ("EA0DM4", "Operador 4"),
              "1000005": ("EA0DM5", "Operador 5"), "1000006": ("EA0DM6", "Operador 6")}

def demo_rf():
    import math
    S.link = "demo"; S.brew = True
    while True:
        sr = 600000; n = 512; spec = []
        for k in range(n):
            f = (k - n / 2) * sr / n
            v = -95 + random.uniform(-4, 4) + 75 * math.exp(-(f / 9000) ** 2)
            spec.append(int(v * 10))
        iq = []
        for _ in range(160):
            a = random.randrange(8) * math.pi / 4 + random.gauss(0, 0.09); r = 1 + random.gauss(0, 0.06)
            iq += [int(12000 * r * math.cos(a)), int(12000 * r * math.sin(a))]
        S.rf["tx_visual"] = {"type": "tx_visual", "sample_rate": sr, "center_freq_hz": 438000000.0,
                             "carriers": [[1520, 0.0]], "constellation_carrier": [1520, 0.0],
                             "rms_dbfs": -12.0 + random.uniform(-.3, .3), "peak_dbfs": -9.3 + random.uniform(-.3, .3),
                             "spectrum_db_tenths": spec, "constellation_iq": iq, "_t": time.time()}
        S.live({"kind": "rf", **S.rf["tx_visual"]})
        if int(time.time() * 4) % 4 == 0:
            S.rf["tx_quality"] = {"type": "tx_quality", "papr_db": 2.8 + random.uniform(-.2, .2), "evm_pct": 10.7 + random.uniform(-1, 1.5),
                                  "evm_carrier": [1520, 0.0], "dc_offset_i": 0.012, "dc_offset_q": -0.008,
                                  "iq_amplitude_imbalance_db": 0.15, "iq_phase_imbalance_deg": 0.8,
                                  "carrier_leakage_db": -21 + random.uniform(-1.5, 1.5), "occupied_bandwidth_hz": 23400 + random.uniform(-500, 500), "_t": time.time()}
            S.rf["sdr_health"] = {"type": "sdr_health", "temperature_c": None, "tx_gains": [["DAC", 9.0], ["MIXER", 30.0]],
                                  "rx_gains": [["LNA", 42.0], ["PGA", 16.0]], "_t": time.time()}
            S.live({"kind": "rf", **S.rf["tx_quality"]}); S.live({"kind": "rf", **S.rf["sdr_health"]})
        time.sleep(0.25)

def demo_loop(cfg):
    for issi, (cs, n) in DEMO_USERS.items(): S.users[issi] = {"callsign": cs, "name": n}
    for issi in list(DEMO_USERS)[:4]: S.register(issi, -60 - random.randint(0, 40))
    tgs = cfg.data["talkgroups"]
    while True:
        time.sleep(random.uniform(3, 8))
        r = random.random()
        if r < 0.55:
            issi = random.choice(list(DEMO_USERS))
            S.call_start(issi, random.choice(tgs), source=random.choice(["rf", "rf", "red"]))
            time.sleep(random.uniform(2, 9)); S.call_end()
        elif r < 0.75:
            S.register(random.choice(list(DEMO_USERS)), -55 - random.randint(0, 50))
        elif r < 0.85:
            S.sds(random.choice(list(DEMO_USERS)), "214", random.choice(
                ["Buenas desde Mi ciudad", "Probando EA Station", "73!", "¿Me copias?"]))
        elif r < 0.9:
            S.deregister(random.choice(list(DEMO_USERS)))

# --------------------------------------------------------------- Nextion
NX = None

class Nextion:
    """Pantalla Nextion por puerto serie (texto + 0xFF 0xFF 0xFF).
    Estados: reposo -> voz -> post-voz (N s) -> reposo · SDS (N s) · emergencia (prioridad, N s)."""
    def __init__(self, cfg):
        self.cfg = cfg; self.q = collections.deque(maxlen=200); self.fd = None; self.ev = threading.Event()
        self.status = "apagada"; self.page = None
        self.state = "idle"; self.until = 0; self.last_idle = 0; self.last_tick = 0
        self.call = {}; self.calls = 0; self.emerg = {}
        self.hist = collections.deque(maxlen=10)       # historial de voz (más reciente primero)
        threading.Thread(target=self.loop, daemon=True).start()

    @property
    def c(self): return deep_merge(NEXTION_EA8DLF, self.cfg.data.get("nextion", {}))

    def push(self, ev):
        if self.c["enabled"]: self.q.append(ev); self.ev.set()

    def open(self):
        import termios
        speeds = {9600: termios.B9600, 19200: termios.B19200, 38400: termios.B38400,
                  57600: termios.B57600, 115200: termios.B115200}
        fd = os.open(self.c["port"], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        a = termios.tcgetattr(fd); sp = speeds.get(int(self.c["baud"]), termios.B9600)
        a[0] = 0; a[1] = 0; a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL; a[3] = 0; a[4] = a[5] = sp
        termios.tcsetattr(fd, termios.TCSANOW, a)
        return fd

    def close(self):
        if self.fd is not None:
            try: os.close(self.fd)
            except Exception: pass
        self.fd = None; self.page = None

    def reload(self):
        self.close(); self.last_idle = 0; self.state = "idle"; self.ev.set()

    def send(self, cmds, extra=None):
        vals = {k: str(v).replace('"', "'") for k, v in self.vars().items()}
        vals.update({k: str(v).replace('"', "'") for k, v in (extra or {}).items()})
        out = []; enc = self.c.get("encoding") or "latin-1"
        for cmd in cmds:
            try: line = cmd.format_map(_SafeVars(vals)).strip()
            except (ValueError, IndexError, KeyError): line = cmd.strip()
            if not line: continue
            if line.startswith("page "):
                if line == self.page: continue          # no repetir la página (evita parpadeo)
                self.page = line
            out.append(line)
            if self.fd is None: self.fd = self.open()
            os.write(self.fd, line.encode(enc, "replace") + b"\xff\xff\xff")
            time.sleep(0.008)
        return out

    def volt(self):
        try:
            o = subprocess.run(["vcgencmd", "measure_volts", "core"], capture_output=True, text=True, timeout=2).stdout
            return o.strip().split("=")[1]
        except Exception: return "---V"

    def vars(self):
        c = self.cfg.data; si = sysinfo(); now = time.localtime(); rf = c["rf"]
        prof = next((p for p in c["profiles"] if p["id"] == c["active_profile"]), {})
        dl = rf["dl_freq_hz"] / 1e6; ul = (rf["dl_freq_hz"] + rf["duplex_hz"]) / 1e6
        v = {"station_callsign": c["station"]["callsign"], "station_name": c["station"]["name"],
             "location": c["station"]["location"], "mcc": c["network"]["mcc"], "mnc": c["network"]["mnc"],
             "profile": prof.get("name", ""), "ip": (si.get("ip") or [""])[0],
             "temp": f'{si["temp_c"]:.1f}' if si.get("temp_c") is not None else "--", "volt": self.volt(),
             "time": time.strftime("%H:%M", now), "time_s": time.strftime("%H:%M:%S", now),
             "date": time.strftime("%d/%m/%Y", now), "freq_dl": f"{dl:.4f}", "freq_ul": f"{ul:.4f}",
             "freq_line": f"DL {dl:.4f}  UL {ul:.4f} MHz",
             "net_line": f'MCC:{c["network"]["mcc"]} MNC:{c["network"]["mnc"]}',
             "online": sum(1 for t in S.terminals.values() if t.get("online")), "calls_today": S.calls_today,
             "elapsed": int(time.time() - self.call["since"]) if self.call.get("since") else 0}
        h = list(self.hist)
        for i in range(1, 6): v[f"log{i}"] = h[i - 1] if len(h) >= i else ""
        v["hist1"], v["hist2"] = v["log1"], v["log2"]
        return v

    def ev_vars(self, ev):
        issi = str(ev.get("issi", "")); u = S.info(issi) if issi else {}; cs = ev.get("callsign", "")
        src = "RED" if ev.get("source") == "red" else "RF"
        txt = str(ev.get("text", "")); n = int(self.c.get("sds_line_chars") or 30); lines = []
        for w in txt.split():
            if lines and len(lines[-1]) + 1 + len(w) <= n: lines[-1] += " " + w
            else: lines.append(w[:n])
        d = {"callsign": cs, "name": u.get("name", ""), "issi": issi, "gssi": ev.get("gssi", ""),
             "ts": ev.get("ts", ""), "dur": ev.get("dur", ""), "source": src, "text": txt[:160],
             "dst": ev.get("dst", ""), "pais": u.get("country") or pais_de(cs),
             "region": u.get("region") or u.get("city") or zona_de(cs), "city": u.get("city", ""),
             "tipo": f"Grupo · {src}"}
        cc = (u.get("cc") or PAIS_ES.get(pais_de(cs).lower()) or "").lower()
        d["cc"] = cc; d["flag_pic"] = NX_FLAGS.index(cc) + 1 if cc in NX_FLAGS else 0
        for i in range(1, 6): d[f"sds{i}"] = lines[i - 1] if len(lines) >= i else ""
        return d

    def loop(self):
        while True:
            self.ev.wait(timeout=1); self.ev.clear()
            c = self.c
            if not c["enabled"]:
                self.close(); self.status = "apagada"; continue
            try:
                now = time.time()
                while self.q:
                    ev = self.q.popleft(); k = ev["kind"]
                    if k == "emergency":
                        self.emerg = self.ev_vars(ev); self.state = "emergency"
                        self.until = now + int(c["emergency_secs"]); self.send(c["on_emergency"], self.emerg)
                    elif k == "emergency_end" and self.state == "emergency":
                        self.until = 0
                    elif k in ("call_start", "speaker"):
                        if k == "call_start": self.calls += 1
                        self.call = dict(self.ev_vars(ev), since=self.call.get("since") if k == "speaker" and self.call else now)
                        if self.state != "emergency":
                            self.state = "call"; self.send(c["on_call_start"], self.call)
                    elif k == "call_end":
                        self.calls = max(0, self.calls - 1)
                        d = self.ev_vars(ev)
                        self.hist.appendleft(f'{time.strftime("%H:%M")} {d["callsign"]} TG{d["gssi"]} {d["dur"]}s')
                        if not self.calls:
                            if self.state == "call":
                                self.send(c["on_call_end"], dict(self.call, dur=d["dur"]))
                                self.state = "post"; self.until = now + int(c["post_call_secs"])
                            self.call = {}
                    elif k == "sds" and self.state in ("idle", "post", "sds"):
                        self.state = "sds"; self.until = now + int(c["sds_secs"]); self.send(c["on_sds"], self.ev_vars(ev))
                    elif k == "register" and self.state == "idle":
                        self.send(c["on_register"], self.ev_vars(ev))
                if self.state in ("post", "sds", "emergency") and now >= self.until:
                    self.state = "call" if self.calls else "idle"; self.last_idle = 0
                    if self.state == "call": self.send(c["on_call_start"], self.call)
                if self.state == "call" and now - self.last_tick >= 1:
                    self.send(c["on_call_tick"], self.call); self.last_tick = now
                if self.state == "idle" and now - self.last_idle >= int(c["refresh_secs"] or 5):
                    self.send(c["on_idle"]); self.last_idle = now
                self.status = "conectada en " + c["port"]
            except Exception as e:
                self.status = "error: " + str(e); self.close(); time.sleep(5)

class _SafeVars(dict):
    def __missing__(self, k): return "{" + k + "}"

# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "EAStation/" + VERSION
    cfg = None; web = None; demo = False; parser_path = None

    def log_message(self, *a): pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "json" in ctype or "text" in ctype else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(body)

    def _auth(self):
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                u, p = base64.b64decode(h[6:]).decode().split(":", 1)
                w = self.cfg.data["web"]
                if u == w["admin_user"] and hashlib.sha256(p.encode()).hexdigest() == w["admin_pass_sha256"]:
                    return True
            except Exception: pass
        self._send(401, {"error": "auth"}); return False

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > 8 << 20: raise ValueError("demasiado grande")
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        u = urlparse(self.path); p = u.path
        if p == "/api/state":
            snap = S.snapshot()
            snap["engine"] = "demo" if self.demo else engine_status(self.cfg.data["engine"]["unit"])
            snap["system"] = sysinfo(); snap["config"] = self.cfg.public(); snap["demo"] = self.demo
            snap["nextion"] = NX.status if NX else "apagada"
            snap["link"] = S.link; snap["brew"] = S.brew
            snap["emergencies"] = S.emerg_list()
            snap["radioid"] = RID.info() if RID else None
            snap["health"] = HL.info() if HL else None
            snap["care"] = CARE.status()
            snap["update"] = {"available": UPD.info()["available"]} if UPD else None
            w = self.cfg.data["web"]
            snap["setup"] = {"done": bool(self.cfg.data["setup"].get("done")),
                             "default_pass": w["admin_pass_sha256"] == hashlib.sha256(b"eastation").hexdigest()}
            snap["rf"] = {k: v for k, v in S.rf.items() if k != "tx_visual"}
            return self._send(200, snap)
        if p == "/api/log":
            n = int(parse_qs(u.query).get("n", ["200"])[0])
            return self._send(200, {"lines": list(S.rawlog)[-n:]})
        if p == "/api/events": return self._sse()
        if p == "/api/update": return self._send(200, UPD.info())
        if p == "/api/wifi":
            if not self._auth(): return
            if self.demo:
                return self._send(200, {"available": True, "radio": "enabled", "iface": "wlan0", "busy": "", "msg": "",
                    "devices": [{"device": "wlan0", "type": "wifi", "state": "connected", "connection": "Casa", "ip": ["10.0.0.20/24"]},
                                {"device": "eth0", "type": "ethernet", "state": "unavailable", "connection": "", "ip": []}],
                    "saved": [{"name": "Casa", "type": "802-11-wireless", "auto": "yes", "device": "wlan0"},
                              {"name": "Router 4G", "type": "802-11-wireless", "auto": "yes", "device": ""}],
                    "networks": [{"active": True, "ssid": "Casa", "signal": 78, "security": "WPA2", "chan": "6"},
                                 {"active": False, "ssid": "Router 4G", "signal": 64, "security": "WPA2", "chan": "11"},
                                 {"active": False, "ssid": "MOVISTAR_1A2B", "signal": 41, "security": "WPA2 WPA3", "chan": "1"},
                                 {"active": False, "ssid": "Invitados", "signal": 22, "security": "", "chan": "11"}]})
            st = WIFI.status()
            if st.get("available") and st.get("iface"):
                ok, err, nets = WIFI.scan(parse_qs(u.query).get("rescan", ["0"])[0] == "1"); st["networks"] = nets
                if not ok: st["scan_error"] = err
            return self._send(200, st)
        if p == "/api/sdr/find":
            if not self._auth(): return
            if self.demo:
                return self._send(200, {"ok": True, "devices": [{"driver": "sx", "label": "SXceiver (SX1255)", "args": "driver=sx"},
                                                               {"driver": "mucell", "label": "µCell BB (SX1255)", "args": "driver=mucell"},
                                                               {"driver": "lime", "label": "LimeSDR Mini", "serial": "1D3AC..", "args": "driver=lime,serial=1D3AC"}]})
            ok, out = _run(["SoapySDRUtil", "--find"], 30)
            devs, cur = [], None
            for line in out.splitlines():
                line = line.strip()
                if line.startswith("Found device"): cur = {}; devs.append(cur); continue
                if cur is not None and "=" in line:
                    k, v = [x.strip() for x in line.split("=", 1)]; cur[k] = v
            res = []
            for d in devs:
                drv = d.get("driver", "?"); args = f"driver={drv}" + (f",serial={d['serial']}" if d.get("serial") else "")
                lab = SDR_LABELS.get(drv) or d.get("label") or d.get("product") or drv
                res.append({"driver": drv, "label": lab, "serial": d.get("serial", ""), "args": args})
            # los drivers del SX1255 aparecen aunque no haya placa: la que lleva la Pi según su EEPROM va primero
            mu = is_mucell_hat()
            for x in res:
                if x["driver"] == "mucell" and mu: x["label"] += " · detectada"
            res.sort(key=lambda x: 0 if (x["driver"] == "mucell") == mu and x["driver"] in ("sx", "mucell") else 1)
            return self._send(200, {"ok": ok or bool(res), "devices": res, "error": None if ok else out[-160:]})
        if p == "/api/terminal":
            qs = parse_qs(u.query); issi = qs.get("issi", [""])[0]
            try: hours = max(1, min(720, int(qs.get("hours", ["24"])[0])))
            except ValueError: hours = 24
            if not issi.isdigit(): return self._send(400, {"error": "issi"})
            return self._send(200, TDB.history(issi, hours))
        if p == "/api/stats":
            per = parse_qs(u.query).get("period", ["7d"])[0]
            return self._send(200, LH.stats(per if per in ("hoy", "7d", "30d", "todo") else "7d"))
        if p == "/api/lastheard":
            qs = parse_qs(u.query); g = lambda k, d="": qs.get(k, [d])[0]
            try: lim = max(1, min(500, int(g("limit", "100"))))
            except ValueError: lim = 100
            return self._send(200, LH.query(lim, g("unique") in ("1", "true"), g("tg").strip(),
                                            g("q").strip()[:40], g("source")))
        if p == "/api/backup":
            if not self._auth(): return
            b = make_backup(self.cfg)
            body = json.dumps(b, ensure_ascii=False, indent=2).encode()
            name = f'eastation-{b["callsign"] or b["hostname"]}-{time.strftime("%Y%m%d-%H%M")}.json'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", name)}"')
            self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store")
            self.end_headers(); self.wfile.write(body); return
        if p == "/api/engine-config":
            if not self._auth(): return
            txt = build_engine_toml(self.cfg)
            txt = re.sub(r'(?m)^(password\s*=\s*).*$', r'\1"••••"', txt)
            return self._send(200, txt.encode(), "text/plain")
        # estáticos
        rel = "index.html" if p in ("/", "") else p.lstrip("/")
        f = os.path.realpath(os.path.join(self.web, rel))
        if not f.startswith(os.path.realpath(self.web)) or not os.path.isfile(f):
            return self._send(404, {"error": "not found"})
        ct = {"html": "text/html", "js": "text/javascript", "css": "text/css", "svg": "image/svg+xml",
              "png": "image/png", "json": "application/json"}.get(f.rsplit(".", 1)[-1], "application/octet-stream")
        with open(f, "rb") as fh: self._send(200, fh.read(), ct)

    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache"); self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        q = collections.deque(maxlen=200)
        with S.lock: S.subs.append(q)
        try:
            last = time.time()
            while True:
                while q:
                    self.wfile.write(("data: " + json.dumps(q.popleft(), ensure_ascii=False) + "\n\n").encode())
                if time.time() - last > 15:
                    self.wfile.write(b": ping\n\n"); last = time.time()
                self.wfile.flush(); time.sleep(0.25)
        except Exception: pass
        finally:
            with S.lock:
                if q in S.subs: S.subs.remove(q)

    def do_POST(self):
        p = urlparse(self.path).path
        if not self._auth(): return
        unit = self.cfg.data["engine"]["unit"]
        try: body = self._body()
        except Exception: return self._send(400, {"error": "json"})
        if p == "/api/login": return self._send(200, {"ok": True})
        if p in ("/api/config", "/api/calibration"):
            for k in ("web", "profiles", "active_profile", "engine_dash"): body.pop(k, None)
            if p == "/api/calibration": body = {"rf": body}
            if body.get("network", {}).get("core_pass") == MASK: body["network"].pop("core_pass")
            apply = body.pop("apply", True)
            new = deep_merge(self.cfg.data, body)
            for sec in ("rf", "cell"):     # listas/dicts que se sustituyen enteros
                for k in ("gains", "issi_whitelist", "local_ssi_ranges"):
                    if k in body.get(sec, {}): new[sec][k] = body[sec][k]
            for k in NX_EVENTS:
                if k in body.get("nextion", {}): new["nextion"][k] = [str(x) for x in body["nextion"][k]][:40]
            errs = validate(new)
            if errs: return self._send(400, {"ok": False, "error": "; ".join(errs)})
            self.cfg.data = new
            if "nextion" in body:
                if NX: NX.reload()
                if set(body) == {"nextion"}:
                    if not self.demo: self.cfg.save()
                    return self._send(200, {"ok": True})
            if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se aplica"})
            self.cfg.save(); ok, msg = render_engine_config(self.cfg)
            if ok and apply: ok, msg = apply_engine(self.cfg)
            S.emit("config", text="Configuración aplicada" if ok else msg)
            return self._send(200 if ok else 500, {"ok": ok, "msg": msg})
        if p.startswith("/api/profiles/"):
            act = p.rsplit("/", 1)[-1]
            try:
                if act == "save":
                    prof = self.cfg.upsert_profile(body.get("profile", {}))
                    if body.get("activate"): act, body = "activate", {"id": prof["id"]}
                    else:
                        if not self.demo: self.cfg.save()
                        return self._send(200, {"ok": True, "id": prof["id"]})
                if act == "delete":
                    self.cfg.delete_profile(body.get("id"))
                    if not self.demo: self.cfg.save()
                    return self._send(200, {"ok": True})
                if act == "activate":
                    prof = self.cfg.activate_profile(body.get("id"))
                    S.emit("config", text="Perfil activo: " + prof["name"])
                    if self.demo: return self._send(200, {"ok": True, "msg": "demo"})
                    self.cfg.save(); ok, msg = render_engine_config(self.cfg)
                    if ok: ok, msg = apply_engine(self.cfg)
                    return self._send(200 if ok else 500, {"ok": ok, "msg": msg, "id": prof["id"]})
            except ValueError as e:
                return self._send(400, {"ok": False, "error": str(e)})
            return self._send(404, {"error": "acción"})
        if p == "/api/nextion/test":
            if not NX: return self._send(500, {"ok": False, "error": "sin Nextion"})
            try:
                if body.get("event"):
                    ev = {"kind": body["event"], "callsign": "EA0DM1", "issi": "1000001", "gssi": "214",
                          "ts": 2, "source": "rf", "text": "Prueba de EA Station con un texto largo para ver varias lineas", "dst": "214", "dur": 4.2}
                    if "on_" + body["event"] not in NX_EVENTS: return self._send(400, {"error": "evento"})
                    sent = NX.send(NX.c["on_" + body["event"]], NX.ev_vars(ev))
                    NX.state = "sds"; NX.until = time.time() + 15
                else:
                    sent = NX.send([str(x) for x in body.get("cmds", [])][:20])
                return self._send(200, {"ok": True, "sent": sent})
            except Exception as e:
                NX.close(); return self._send(500, {"ok": False, "error": str(e)})
        if p == "/api/radioid":
            r = dict(self.cfg.data["radioid"])
            if "enabled" in body: r["enabled"] = bool(body["enabled"])
            if body.get("url"):
                u = str(body["url"]).strip()
                if not re.match(r"^https?://", u): return self._send(400, {"ok": False, "error": "URL no válida"})
                r["url"] = u
            if "refresh_hours" in body:
                try: r["refresh_hours"] = max(1, min(720, int(body["refresh_hours"])))
                except Exception: return self._send(400, {"ok": False, "error": "horas no válidas"})
            self.cfg.data["radioid"] = r
            if not self.demo: self.cfg.save()
            with RID.lock: RID.cache = {}
            if body.get("update"):
                if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se descarga"})
                RID.kick.set(); return self._send(200, {"ok": True, "msg": "Actualizando en segundo plano"})
            return self._send(200, {"ok": True})
        if p == "/api/restore":
            try:
                new, files = restore_backup(self.cfg, body.get("backup"), [x for x in body.get("parts", []) if x in BACKUP_PARTS],
                                            body.get("files", []))
            except ValueError as e: return self._send(400, {"ok": False, "error": str(e)})
            except Exception as e: return self._send(400, {"ok": False, "error": "copia dañada: " + str(e)[:120]})
            if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se aplica"})
            for fn, txt in files.items():
                path = os.path.join(self.cfg.etc, fn)
                if os.path.exists(path): shutil.copy2(path, path + ".bak")
                with open(path + ".tmp", "w", encoding="utf-8") as f: f.write(txt)
                os.replace(path + ".tmp", path)
            wmsg = ""
            if "wifi" in (body.get("parts") or []) and isinstance(body["backup"].get("wifi"), list):
                n, errs = wifi_import(body["backup"]["wifi"])
                wmsg = f" {n} red(es) Wi-Fi añadidas." + (" Errores: " + "; ".join(errs) if errs else "")
            if os.path.exists(self.cfg.path): shutil.copy2(self.cfg.path, self.cfg.path + ".antes-de-importar")
            self.cfg.data = new; self.cfg.save()
            if "users.csv" in files: S.users = {}; load_users(os.path.join(self.cfg.etc, "users.csv"))
            if RID:
                with RID.lock: RID.cache = {}
            if NX: NX.reload()
            ok, msg = render_engine_config(self.cfg)
            if ok: ok, msg = apply_engine(self.cfg)
            S.emit("config", text="Configuración importada")
            if "patterns.json" in files:        # los patrones se cargan al arrancar el panel
                subprocess.Popen(["systemctl", "--no-block", "restart", "eastation.service"])
            return self._send(200 if ok else 500, {"ok": ok, "msg": ("Importado. " + msg + wmsg) if ok else msg,
                                                   "panel_restart": "patterns.json" in files})
        if p.startswith("/api/care/"):
            if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se aplica"})
            ok, msg = CARE.run(p.rsplit("/", 1)[-1])
            return self._send(200 if ok else 400, {"ok": ok, "msg": msg, "error": None if ok else msg})
        if p == "/api/health/settings":
            try: w, c = float(body.get("temp_warn")), float(body.get("temp_crit"))
            except Exception: return self._send(400, {"ok": False, "error": "valores no válidos"})
            if not (40 <= w < c <= 90): return self._send(400, {"ok": False, "error": "aviso < crítico, entre 40 y 90 °C"})
            self.cfg.data["health"] = {"temp_warn": w, "temp_crit": c}
            if not self.demo: self.cfg.save()
            return self._send(200, {"ok": True})
        if p == "/api/lastheard/settings":
            try: d = max(1, min(3650, int(body.get("keep_days", 90))))
            except Exception: return self._send(400, {"ok": False, "error": "días no válidos"})
            self.cfg.data["lastheard"] = {"keep_days": d}
            if not self.demo: self.cfg.save()
            with LH.lock: LH.prune()
            return self._send(200, {"ok": True})
        if p == "/api/sds":
            text = str(body.get("text", "")).strip()[:200]; dest = str(body.get("dest", "")).strip()
            if not text or not dest.isdigit() or not (1 <= int(dest) <= 16777215):
                return self._send(400, {"ok": False, "error": "pon destino (número) y texto"})
            group = bool(body.get("group"))
            if self.demo: ok, msg = True, "demo"
            else: ok, msg = ENG.command({"type": "sds", "dest_issi": int(dest), "dest_is_group": group, "message": text}) if ENG else (False, "motor no enlazado")
            if ok:
                with S.lock: S.sds_today += 1
                S.emit("sds", issi="", callsign="Panel", dst=("TG " if group else "") + dest, text=text, source="panel")
            return self._send(200 if ok else 503, {"ok": ok, "msg": "SDS enviado" if ok else msg, "error": None if ok else msg})
        if p == "/api/setup/skip":
            self.cfg.data["setup"]["done"] = True
            if not self.demo: self.cfg.save()
            return self._send(200, {"ok": True})
        if p == "/api/setup":
            d = body; c = self.cfg.data
            pw = str(d.get("password", ""))
            if pw:
                if len(pw) < 6 or pw == "eastation": return self._send(400, {"ok": False, "error": "la contraseña del panel: mínimo 6 caracteres y distinta de la de fábrica"})
            elif c["web"]["admin_pass_sha256"] == hashlib.sha256(b"eastation").hexdigest():
                return self._send(400, {"ok": False, "error": "hay que cambiar la contraseña de fábrica del panel"})
            st = d.get("station") or {}; rf = d.get("rf") or {}; nw = d.get("network") or {}
            try:
                new = json.loads(json.dumps(c))
                new["station"].update({"callsign": str(st.get("callsign", "")).upper().strip()[:12], "name": str(st.get("name", "EA Station"))[:40],
                                       "location": str(st.get("location", ""))[:60], "lat": float(st.get("lat") or 0), "lon": float(st.get("lon") or 0)})
                new["rf"].update({"device": str(rf.get("device", "")).strip()[:200], "dl_freq_hz": int(rf["dl_freq_hz"]),
                                  "duplex_hz": int(rf["duplex_hz"]), "ppm_err": float(rf.get("ppm_err") or 0), "enabled": bool(rf.get("enabled"))})
                if not 380_000_000 <= new["rf"]["dl_freq_hz"] <= 480_000_000: raise ValueError("la frecuencia DL debe estar en la banda de 400 MHz")
                idx = DUPLEX_400.get(abs(new["rf"]["duplex_hz"]))
                if idx is not None: new["cell"]["duplex_spacing"] = idx
                tgs = [int(t) for t in re.split(r"[\s,;]+", str(nw.get("talkgroups", ""))) if t.strip().isdigit()]
                if nw.get("host"):
                    self.cfg.data = new
                    prof = self.cfg.upsert_profile({"id": "mi-core", "name": str(nw.get("name") or "Mi core"), "core_host": nw["host"],
                        "core_port": int(nw.get("port") or 443), "core_tls": bool(nw.get("tls", True)), "mcc": int(nw.get("mcc") or 901),
                        "mnc": int(nw.get("mnc") or 1), "core_user": str(nw.get("user", "")), "core_pass": str(nw.get("pass", "")), "talkgroups": tgs})
                    self.cfg.activate_profile(prof["id"]); new = self.cfg.data
            except (ValueError, KeyError, TypeError) as e:
                self.cfg.data = c; return self._send(400, {"ok": False, "error": "datos no válidos: " + str(e)})
            errs = validate(new)
            if errs: self.cfg.data = c; return self._send(400, {"ok": False, "error": "; ".join(errs)})
            if pw: new["web"]["admin_pass_sha256"] = hashlib.sha256(pw.encode()).hexdigest()
            new["setup"]["done"] = True; self.cfg.data = new
            osmsg = ""
            ospw = str(d.get("os_password", ""))
            if ospw and not self.demo:
                import pwd
                try:
                    user = next(u.pw_name for u in pwd.getpwall() if u.pw_uid == 1000)
                    r = subprocess.run(["chpasswd"], input=f"{user}:{ospw}\n", capture_output=True, text=True, timeout=10)
                    osmsg = f" Contraseña de {user} cambiada." if r.returncode == 0 else " No se pudo cambiar la contraseña del usuario Linux."
                except StopIteration: osmsg = " No hay usuario Linux con uid 1000."
            if self.demo: return self._send(200, {"ok": True, "msg": "demo"})
            self.cfg.save(); ok, msg = render_engine_config(self.cfg)
            if ok: ok, msg = systemctl("restart", c["engine"]["unit"])
            S.emit("config", text="Asistente terminado")
            return self._send(200 if ok else 500, {"ok": ok, "msg": ("Configuración guardada. " + msg + osmsg) if ok else msg})
        if p == "/api/multicell":
            mc = {"enabled": bool(body.get("enabled")), "cells": []}
            try:
                for x in body.get("cells", []):
                    mc["cells"].append({"id": int(x["id"]), "enabled": bool(x.get("enabled", True)), "device": str(x.get("device", "")).strip()[:200],
                                        "dl_freq_hz": int(round(float(x["dl_mhz"]) * 1e6)),
                                        "duplex_hz": int(round(float(x.get("duplex_mhz", self.cfg.data["rf"]["duplex_hz"] / 1e6)) * 1e6)),
                                        "colour_code": int(x.get("colour_code") or self.cfg.data["cell"]["colour_code"]),
                                        "location_area": int(x.get("location_area") or 0),
                                        "ppm_err": float(x["ppm_err"]) if str(x.get("ppm_err", "")).strip() else ""})
            except (ValueError, KeyError, TypeError) as e:
                return self._send(400, {"ok": False, "error": "datos de celda no válidos: " + str(e)})
            old = self.cfg.data["multicell"]; self.cfg.data["multicell"] = mc
            errs = validate(self.cfg.data)
            if errs: self.cfg.data["multicell"] = old; return self._send(400, {"ok": False, "error": "; ".join(errs)})
            if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se aplica"})
            self.cfg.save(); ok, msg = render_engine_config(self.cfg)
            if ok: ok, msg = apply_engine(self.cfg)
            S.emit("config", text=("Varias celdas: " + ("activado" if mc["enabled"] else "desactivado") + ". " + msg))
            return self._send(200 if ok else 500, {"ok": ok, "msg": msg})
        if p == "/api/services":
            sec = body.get("section"); sv = self.cfg.data["services"]
            if sec not in sv: return self._send(400, {"ok": False, "error": "servicio"})
            try: sv[sec] = clean_service(sec, sv[sec], body.get("data") or {})
            except ValueError as e: return self._send(400, {"ok": False, "error": str(e)})
            if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se aplica"})
            if sec == "sdscmd":                      # lo gestiona EA Station: no toca el motor
                self.cfg.save(); S.emit("config", text="Órdenes por SDS: " + ("activadas" if sv[sec]["enabled"] else "desactivadas"))
                return self._send(200, {"ok": True, "msg": "Guardado"})
            self.cfg.save(); ok, msg = render_engine_config(self.cfg)
            if ok: ok, msg = apply_engine(self.cfg)
            S.emit("config", text=f"Servicio {sec}: {msg}")
            return self._send(200 if ok else 500, {"ok": ok, "msg": msg})
        if p == "/api/dgna":
            issi, gssi = str(body.get("issi", "")), str(body.get("gssi", "")).strip()
            if not issi.isdigit() or not gssi.isdigit() or not (1 <= int(gssi) <= 16777215):
                return self._send(400, {"ok": False, "error": "pon un TG válido"})
            attach = bool(body.get("attach", True))
            cmd = {"type": "dgna", "issi": int(issi), "gssi": int(gssi), "attach": attach}
            mn = str(body.get("mnemonic", "")).strip()[:15]
            if mn: cmd["mnemonic"] = mn
            if self.demo: ok, msg = True, "demo"
            else: ok, msg = ENG.command(cmd) if ENG else (False, "motor no enlazado")
            txt = f"TG {gssi} {'asignado a' if attach else 'quitado de'} {S.who(issi)[0]} por aire (DGNA)"
            if ok: S.emit("config", text=txt)
            return self._send(200 if ok else 503, {"ok": ok, "msg": txt if ok else msg, "error": None if ok else msg})
        if p == "/api/terminals/access":
            issi = str(body.get("issi", "")); act = body.get("action")
            if not issi.isdigit(): return self._send(400, {"ok": False, "error": "issi"})
            if act == "kick":
                if self.demo: return self._send(200, {"ok": True, "msg": "demo"})
                ok, msg = ENG.command({"type": "kick", "issi": int(issi)}) if ENG else (False, "motor no enlazado")
                return self._send(200 if ok else 503, {"ok": ok, "msg": "Terminal expulsado (puede volver a registrarse)" if ok else msg, "error": None if ok else msg})
            cell = self.cfg.data["cell"]; wl = [int(x) for x in cell.get("issi_whitelist", [])]; bl = [int(x) for x in cell.get("issi_blocklist", [])]
            n = int(issi)
            if act == "allow": wl = sorted(set(wl) | {n}); bl = [x for x in bl if x != n]
            elif act == "unallow": wl = [x for x in wl if x != n]
            elif act == "block": bl = sorted(set(bl) | {n}); wl = [x for x in wl if x != n]
            elif act == "unblock": bl = [x for x in bl if x != n]
            else: return self._send(400, {"ok": False, "error": "acción"})
            wl_changed = wl != [int(x) for x in cell.get("issi_whitelist", [])]
            cell["issi_whitelist"] = wl; cell["issi_blocklist"] = bl
            if self.demo: return self._send(200, {"ok": True, "msg": "demo"})
            self.cfg.save(); render_engine_config(self.cfg)
            msg = {"allow": "Añadido a permitidos", "unallow": "Quitado de permitidos",
                   "block": "Bloqueado: se le expulsará cada vez que intente entrar", "unblock": "Desbloqueado"}[act]
            if wl_changed:
                ok2, m2 = (ENG.post("/api/whitelist", {"issi_whitelist": wl}) if ENG and S.link_ok else (False, ""))
                if not ok2:                                      # sin enlace: aplicar reiniciando el motor
                    ok3, m3 = systemctl("restart", self.cfg.data["engine"]["unit"]); msg += " (BTS reiniciada)" if ok3 else " (" + m3 + ")"
            if act == "block" and ENG: ENG.command({"type": "kick", "issi": n})
            S.emit("config", text=f"{S.who(issi)[0]}: {msg}")
            return self._send(200, {"ok": True, "msg": msg})
        if p.startswith("/api/wifi/"):
            act = p.rsplit("/", 1)[-1]
            if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se cambia la red"})
            if act == "connect":
                ssid = str(body.get("ssid", "")).strip()
                if not ssid or len(ssid) > 32: return self._send(400, {"ok": False, "error": "nombre de red no válido"})
                pw = str(body.get("password", ""))
                if pw and not (8 <= len(pw) <= 63): return self._send(400, {"ok": False, "error": "la clave Wi-Fi debe tener 8–63 caracteres"})
                ok, msg = WIFI.connect(ssid, pw, bool(body.get("hidden")))
            elif act == "forget": ok, msg = WIFI.forget(str(body.get("name", "")))
            elif act == "radio": ok, msg = WIFI.radio_on(str(body.get("country", "ES"))[:2].upper())
            else: return self._send(404, {"error": "acción"})
            return self._send(200 if ok else 400, {"ok": ok, "msg": msg, "error": None if ok else msg})
        if p == "/api/terminals/forget":
            issi = str(body.get("issi", ""))
            if not issi.isdigit(): return self._send(400, {"ok": False, "error": "issi"})
            TDB.forget(issi); return self._send(200, {"ok": True})
        if p == "/api/lastheard/clear":
            LH.clear(); return self._send(200, {"ok": True})
        if p.startswith("/api/update/"):
            act = p.rsplit("/", 1)[-1]
            if act == "settings":
                u = dict(self.cfg.data["update"])
                if "repo" in body:
                    if not re.match(r"^[\w.-]+/[\w.-]+$", str(body["repo"]).strip()):
                        return self._send(400, {"ok": False, "error": "repositorio: usuario/proyecto"})
                    u["repo"] = str(body["repo"]).strip()
                if "branch" in body:
                    if not re.match(r"^[\w./-]+$", str(body["branch"]).strip()):
                        return self._send(400, {"ok": False, "error": "rama no válida"})
                    u["branch"] = str(body["branch"]).strip()
                if "auto_check" in body: u["auto_check"] = bool(body["auto_check"])
                self.cfg.data["update"] = u
                if not self.demo: self.cfg.save()
                UPD.state.update(remote_sha=None, remote_version=None, commits=[])
                return self._send(200, {"ok": True})
            if act == "check":
                ok = UPD.check(); return self._send(200 if ok else 502, {"ok": ok, "msg": UPD.state["status"], **UPD.info()})
            if act in ("install", "rollback"):
                if self.demo: return self._send(200, {"ok": True, "msg": "demo: no se instala"})
                ok, msg = UPD.install(rollback=(act == "rollback"))
                return self._send(200 if ok else 500, {"ok": ok, "msg": msg})
            return self._send(404, {"error": "acción"})
        if p == "/api/emergency/ack":
            issi = str(body.get("issi") or "").strip()
            if not issi.isdigit(): return self._send(400, {"error": "ISSI"})
            e = S.emerg.get(issi)
            if e and e["kind"] == "estado" and ENG: ENG.command({"type": "emergency_clear", "issi": int(issi)})
            S.emerg_del(issi, "atendida")
            return self._send(200, {"ok": True})
        if p == "/api/password":
            np = body.get("new", "")
            if len(np) < 6: return self._send(400, {"error": "mínimo 6 caracteres"})
            self.cfg.data["web"]["admin_pass_sha256"] = hashlib.sha256(np.encode()).hexdigest()
            self.cfg.save(); return self._send(200, {"ok": True})
        if p.startswith("/api/service/"):
            act = p.rsplit("/", 1)[-1]
            if act not in ("start", "stop", "restart"): return self._send(400, {"error": "acción"})
            if self.demo: return self._send(200, {"ok": True, "msg": "demo"})
            ok, msg = systemctl(act, unit); S.emit("engine", state=act, text=msg)
            return self._send(200 if ok else 500, {"ok": ok, "msg": msg})
        if p == "/api/reboot":
            if not self.demo: subprocess.Popen(["systemctl", "reboot"])
            return self._send(200, {"ok": True})
        if p == "/api/poweroff":
            S.emit("engine", state="apagar", text="Apagando la Raspberry")
            if not self.demo: subprocess.Popen(["systemctl", "poweroff"])
            return self._send(200, {"ok": True, "msg": "Apagando… para volver a encenderla hay que quitar y poner la alimentación"})
        self._send(404, {"error": "not found"})

def load_users(path):
    try:
        with open(path) as f:
            for line in f:
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 2 and parts[0].isdigit():
                    S.users[parts[0]] = {"callsign": parts[1], "name": parts[2] if len(parts) > 2 else "",
                                         "region": parts[3] if len(parts) > 3 else ""}
    except FileNotFoundError: pass

def engine_version_env(unit):
    """Pasa la versión de EA Station al motor (la muestra el core Brew). Se aplica la
    próxima vez que arranque el motor; no lo reinicia."""
    d = f"/etc/systemd/system/{unit}.d"; f = os.path.join(d, "eastation-version.conf")
    txt = f"# EA Station: versión que el motor anuncia al core Brew\n[Service]\nEnvironment=EASTATION_VERSION={VERSION}\n"
    try:
        with open(f) as fh:
            if fh.read() == txt: return
    except Exception: pass
    try:
        os.makedirs(d, exist_ok=True)
        with open(f, "w") as fh: fh.write(txt)
        subprocess.run(["systemctl", "daemon-reload"], capture_output=True, timeout=30)
    except Exception as e: print("versión del motor:", e)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--etc", default=ETC)
    ap.add_argument("--web", default="/opt/eastation/web")
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--data", default="/var/lib/eastation", help="datos (base de datos DMR ID)")
    ap.add_argument("--setup-sistema", action="store_true",
                    help="instalador: límite de logs, watchdog y log2ram, y salir")
    ap.add_argument("--sin-log2ram", action="store_true")
    a = ap.parse_args()
    if a.setup_sistema: return setup_system(log2ram=not a.sin_log2ram)
    cfg = Config(a.etc)
    Handler.cfg, Handler.web, Handler.demo = cfg, a.web, a.demo
    load_users(os.path.join(a.etc, "users.csv"))
    global NX, RID, UPD, LH, HL, TDB, SDSCMD, CFG
    CFG = cfg
    if not a.demo and not engine_wanted(cfg.data) and engine_status(cfg.data["engine"]["unit"]) == "active":
        _systemctl("stop", cfg.data["engine"]["unit"])      # systemd la arranca al encender aunque no haya radio
    RID = RadioID(cfg, os.path.join(a.data, "radioid.sqlite"))
    if not a.demo: threading.Thread(target=RID.loop, daemon=True).start()
    LH = LastHeard(cfg, os.path.join(a.data, "lastheard.sqlite"))
    TDB = TermDB(LH); TDB.load()
    SDSCMD = SdsCommands(cfg)
    HL = Health(cfg); threading.Thread(target=HL.loop, daemon=True).start()
    UPD = Updater(cfg, os.path.dirname(os.path.dirname(os.path.realpath(__file__))), os.path.realpath(a.web))
    if not a.demo: threading.Thread(target=UPD.loop, daemon=True).start()
    NX = Nextion(cfg)
    threading.Thread(target=activity_ticker, daemon=True).start()
    if a.demo:
        threading.Thread(target=demo_loop, args=(cfg,), daemon=True).start()
        threading.Thread(target=demo_rf, daemon=True).start()
    else:
        unit = cfg.data["engine"]["unit"]
        engine_version_env(unit if unit.endswith(".service") else unit + ".service")
        auto_board(cfg)                                     # µCell puesta: driver=mucell
        # Al arrancar (p. ej. tras actualizar EA Station) se regenera el config del motor;
        # si ha cambiado, se reinicia el motor para aplicarlo.
        if getattr(cfg, "_dirty", False): cfg.save()
        out = cfg.data["engine"]["output"]
        try:
            with open(out) as f: before = f.read()
        except FileNotFoundError: before = None
        ok, msg = render_engine_config(cfg)
        print("config del motor:", ok, msg)
        if ok and before is not None:
            with open(out) as f:
                if f.read() != before: systemctl("try-restart", cfg.data["engine"]["unit"])
        global ENG
        ENG = EngineLink(cfg)
        parser = LogParser(os.path.join(a.etc, "patterns.json"))
        threading.Thread(target=follow_journal, args=(cfg.data["engine"]["journal_unit"], parser),
                         daemon=True).start()
    S.emit("engine", state="daemon", text="EA Station " + VERSION + " iniciado")
    print(f"EA Station {VERSION} en :{a.port} {'(DEMO)' if a.demo else ''}")
    ThreadingHTTPServer(("0.0.0.0", a.port), Handler).serve_forever()

if __name__ == "__main__":
    main()

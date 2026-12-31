"""Zdroje OCR slov pro strany bez spolehlivého textu.

Rozhraní: zdroj(pdf_cesta, strana) → seznam slov (x0, y0, x1, text) v pixelech, nebo None.
- MapaOcr:    hotové TSV (y<TAB>x<TAB>slovo) podle mapy PDF → adresář; mapa je klíčovaná CELOU cestou PDF
              (chyba 2: mapování jen podle roku přiřadilo 468 adresářů více dokumentům).
- WindowsOcr: vykreslí stranu (pdftoppm), spustí Windows OCR (ocr.ps1), vybere nejlepší otočení (chyba 23/24).
Rotace a deskew: strana se zkusí v orientaci 0°; když je skóre kvality pod prahem, zkusí se 180°, 90°, 270°
a vezme se nejlepší (Windows OCR samo orientaci neřeší). Mírné natočení (deskew) zvládá Windows OCR do ~±10°;
větší → nízké skóre → strana jde na vision (stav „nepřečteno – sken nečitelný“ ve fast režimu).
"""
import os, re, glob, json, subprocess, tempfile
from .text import skore_kvality, PRAH_KVALITY
from . import pdf as _pdf

LIMIT_OCR = int(os.environ.get('JU_LIMIT_OCR', 300))  # s na jednu stranu (tesseract, RapidOCR, Windows OCR), katalog 120

TSV_SIRKA_ZNAKU = 13  # Windows OCR dává jen levý horní roh slova; šířka odhadem ~13 px/znak při 200 dpi


def nacti_tsv(f):
    ws = []
    for l in open(f, encoding='utf-8').read().splitlines():
        a = l.split('\t')
        if len(a) == 3 and a[0].lstrip('-').isdigit():
            ws.append((float(a[1]), float(a[0]), float(a[1]) + TSV_SIRKA_ZNAKU * len(a[2]), a[2]))
    return ws


class MapaOcr:
    """mapa: {klíč PDF: adresář s p-<n>.png.tsv}. klic(pdf) převede absolutní cestu na klíč mapy."""
    nazev = 'windows (hotové TSV)'

    def __init__(self, mapa, koren_tsv, klic=lambda p: p):
        self.mapa, self.koren, self.klic = mapa, koren_tsv, klic

    def __call__(self, pdf_cesta, strana):
        d = self.mapa.get(self.klic(pdf_cesta))
        if not d: return None
        f = os.path.join(self.koren, d, f'p-{strana}.png.tsv')
        return nacti_tsv(f) if os.path.exists(f) else None


class Retez:
    """Více zdrojů za sebou; první, který vrátí slova, vyhrává."""
    nazev = 'windows'

    def __init__(self, *zdroje):
        self.zdroje = [z for z in zdroje if z]

    def davka(self, pdf_cesta, strany):
        """Dávku předá jen zdroji, který ji umí, a jen pro strany, které dřívější zdroje nemají."""
        zbyva = list(strany)
        for z in self.zdroje:
            if hasattr(z, 'davka'):
                if zbyva: z.davka(pdf_cesta, zbyva)
                return
            zbyva = [s_ for s_ in zbyva if not z(pdf_cesta, s_)]

    def __call__(self, pdf_cesta, strana):
        for z in self.zdroje:
            r = z(pdf_cesta, strana)
            if r: return r
        return None


class WindowsOcr:
    """Windows OCR (cs) přes PowerShell skript. Výsledky cachuje do cache_dir/<hash pdf>/p-<n>[-r<úhel>].png.tsv."""
    nazev = 'windows'

    def __init__(self, cache_dir, ps1=os.path.join(os.path.dirname(__file__), 'ocr.ps1'), dpi=200, otaceni=True):
        self.cache, self.ps1, self.dpi, self.otaceni = cache_dir, ps1, dpi, otaceni

    def _ocr_png(self, pngs):
        with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8') as f:
            f.write('\n'.join(pngs)); lst = f.name
        try:
            subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', self.ps1, lst], capture_output=True,
                           timeout=LIMIT_OCR * max(1, len(pngs)))
        except subprocess.TimeoutExpired:
            os.unlink(lst); raise RuntimeError(f'časový limit Windows OCR ({LIMIT_OCR} s na stranu)')
        os.unlink(lst)

    def _adresar(self, pdf_cesta):
        import hashlib
        h = hashlib.sha1(open(pdf_cesta, 'rb').read()).hexdigest()[:16]
        d = os.path.join(self.cache, h); os.makedirs(d, exist_ok=True)
        return d

    def davka(self, pdf_cesta, strany):
        """Vykreslí a OCRuje víc stran jedním spuštěním PowerShellu (start PS ~2 s/volání je hlavní náklad)."""
        d = self._adresar(pdf_cesta); chybi = []
        for s_ in strany:
            png = os.path.join(d, f'p-{s_}.png')
            if os.path.exists(png + '.tsv'): continue
            if not os.path.exists(png): _pdf.render(pdf_cesta, s_, png, self.dpi)
            chybi.append(png)
        if chybi: self._ocr_png(chybi)

    def __call__(self, pdf_cesta, strana):
        import hashlib
        h = hashlib.sha1(open(pdf_cesta, 'rb').read()).hexdigest()[:16]
        d = os.path.join(self.cache, h); os.makedirs(d, exist_ok=True)
        png = os.path.join(d, f'p-{strana}.png')
        if not os.path.exists(png + '.tsv'):
            if not os.path.exists(png): _pdf.render(pdf_cesta, strana, png, self.dpi)
            self._ocr_png([png])
        if not os.path.exists(png + '.tsv'): return None
        ws = nacti_tsv(png + '.tsv')
        s, _ = skore_kvality(ws)
        if s >= PRAH_KVALITY or not self.otaceni:
            return ws
        best = (s, ws)
        try:
            from PIL import Image
        except ImportError:
            return ws
        for uhel in (180, 90, 270):
            pr = os.path.join(d, f'p-{strana}-r{uhel}.png')
            if not os.path.exists(pr + '.tsv'):
                Image.open(png).rotate(uhel, expand=True).save(pr)
                self._ocr_png([pr])
            if os.path.exists(pr + '.tsv'):
                w2 = nacti_tsv(pr + '.tsv'); s2, _ = skore_kvality(w2)
                if s2 > best[0]: best = (s2, w2)
            if best[0] >= PRAH_KVALITY: break
        return best[1]


def vyber_orientaci(kandidati):
    """kandidati: {úhel: slova}. Vrátí (úhel, slova) s nejvyšším skóre kvality – testovatelné bez OCR."""
    sk = {u: skore_kvality(ws)[0] for u, ws in kandidati.items()}
    u = max(sk, key=lambda k: (sk[k], -k))
    return u, kandidati[u]


def _tesseract_exe():
    import shutil
    for c in (os.environ.get('JU_TESSERACT', ''), 'C:/Program Files/Tesseract-OCR/tesseract.exe', shutil.which('tesseract') or ''):
        if c and os.path.exists(c): return c
    return None


def _tessdata():
    for d in (os.environ.get('JU_TESSDATA', ''), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'tessdata'),
              '/usr/share/tesseract-ocr/5/tessdata', '/usr/share/tessdata'):
        if d and os.path.exists(os.path.join(d, 'ces.traineddata')): return d
    return None


def _tessdata_fast():
    for d in (os.environ.get('JU_TESSDATA_FAST', ''), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'tessdata_fast')):
        if d and os.path.exists(os.path.join(d, 'ces.traineddata')): return d
    return None


class ZamekCache:
    """Zámek souboru v cache OCR (os.O_EXCL, funguje na Windows i Linuxu). Druhý proces čeká; zámek starší než
    `stary` s (spadlý proces) se převezme. Po vypršení `cekat` s vyhodí TimeoutError (strana pak = chyba OCR strany)."""

    def __init__(self, cesta, cekat=900, stary=900, krok=0.2):
        self.cesta, self.cekat, self.stary, self.krok = cesta, cekat, stary, krok

    def __enter__(self):
        import time
        konec = time.time() + self.cekat
        while True:
            try:
                fd = os.open(self.cesta, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode()); os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.cesta) > self.stary: os.remove(self.cesta); continue
                except OSError: pass
            except PermissionError:  # Windows: soubor se právě maže jiným procesem
                pass
            if time.time() > konec: raise TimeoutError('zámek OCR cache: ' + self.cesta)
            time.sleep(self.krok)

    def __exit__(self, *a):
        try: os.remove(self.cesta)
        except OSError: pass


PRAH_ROTACE = 5


def _rotace_pod_prahem(out):
    with open(out, encoding='utf-8') as fh: a = fh.readline().rstrip('\n').split('\t')
    try: return a[0] == '#rotace' and int(a[1]) != 0 and float(a[2]) < PRAH_ROTACE
    except (IndexError, ValueError): return False


class TesseractOcr:
    """Tesseract 5 (LSTM, čeština) – běží i na Linuxu (Apify actor: apt balíčky tesseract-ocr + tesseract-ocr-ces).

    - render 300 dpi, souřadnice se přepočtou na měřítko 200 dpi (stejné parametry čtečky jako u Windows OCR),
    - orientace přes Tesseract OSD (`--psm 0`), otočí se jen při jistotě ≥ 5 (chyba 23, 58; research 1.5: při prahu 2
      jedna chybná rotace ze 136, při 5 žádná ze 127),
    - slova s jistotou < 0 (prázdné prvky TSV) se zahodí; jistota slova se uloží do cache pro skóre kvality.
    Cache: <cache>/<sha1 PDF>/p-<n>.tess.tsv (zmrazený vstup testů). jen_cache=True → nic nespouští.
    """
    nazev = 'tesseract'
    pripona = ''  # rozliší cache a obrázek varianty

    def __init__(self, cache_dir, dpi=300, psm=4, jen_cache=False, model='best'):  # psm 4: na skenech výkazů výrazně lepší než 6 (2026-12-22)
        self.cache, self.dpi, self.psm, self.jen_cache, self.model = cache_dir, dpi, psm, jen_cache, model
        self.exe = _tesseract_exe()
        self.tessdata = _tessdata() if model == 'best' else _tessdata_fast()
        self.nazev = 'tesseract' if model == 'best' else 'tesseract-fast'

    def dostupny(self):
        return bool(self.exe and self.tessdata)

    def _adresar(self, pdf_cesta):
        import hashlib
        h = hashlib.sha1(open(pdf_cesta, 'rb').read()).hexdigest()[:16]
        d = os.path.join(self.cache, h); os.makedirs(d, exist_ok=True)
        return d

    def _spust(self, img, *args):
        # --tessdata-dir musí stát před konfigurací (tsv), jinak ho tesseract ignoruje
        try:  # katalog 120: zaseknutý tesseract = chyba strany „časový limit“ (dokument.cti ji zapíše, běh pokračuje)
            r = subprocess.run([self.exe, img, 'stdout', '--tessdata-dir', self.tessdata, *args], capture_output=True,
                               timeout=LIMIT_OCR)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f'časový limit tesseract ({LIMIT_OCR} s)')
        if r.returncode != 0:
            raise RuntimeError('tesseract: ' + r.stderr.decode('utf-8', 'replace')[:200])
        return r

    def _orientace(self, png):
        try: r = self._spust(png, '--psm', '0', '-l', 'osd')
        except RuntimeError: return 0, 0.0  # málo textu pro OSD
        t = r.stdout.decode('utf-8', 'replace')
        m = re.search(r'Rotate:\s+(\d+)', t); c = re.search(r'Orientation confidence:\s+([\d.]+)', t)
        return (int(m.group(1)) if m else 0), (float(c.group(1)) if c else 0.0)

    def _orientace_sdilena(self, d, strana, png):
        """OSD jednou na stranu pro fast i best (research_stack_2026-12.md: ~6,7 CPU s na stranu ušetřeno u best).
        Model OSD je u obou stejný (osd.traineddata z tessdata_fast, shodný hash) → výsledek se nemění.
        Pořadí: uložené OSD strany → hlavička #rotace cache druhého modelu (obsahuje surový výstup OSD) → spustit OSD."""
        f = os.path.join(d, f'p-{strana}.t{self.dpi}.osd')
        if os.path.exists(f):
            a = open(f, encoding='utf-8').read().split('\t')
            return int(a[0]), float(a[1])
        uhel = None
        for m in ('', 'f'):
            o = os.path.join(d, f'p-{strana}.tess{self.psm}{m}{"" if self.dpi == 300 else f".d{self.dpi}"}.tsv')
            if os.path.exists(o):
                a = open(o, encoding='utf-8').readline().rstrip('\n').split('\t')
                if a[0] == '#rotace' and len(a) >= 3:
                    uhel, jist = int(a[1]), float(a[2]); break
        if uhel is None: uhel, jist = self._orientace(png)
        with open(f + '.tmp', 'w', encoding='utf-8') as fh: fh.write(f'{uhel}\t{jist}')
        os.replace(f + '.tmp', f)
        return uhel, jist

    def _ocr(self, pdf_cesta, strana, out):
        d = os.path.dirname(out)
        png = os.path.join(d, f'p-{strana}.t{self.dpi}.png')
        if not os.path.exists(png): _pdf.render(pdf_cesta, strana, png, self.dpi)
        uhel, jist = self._orientace_sdilena(d, strana, png)
        src = png
        if uhel and jist >= PRAH_ROTACE:
            from PIL import Image
            src = os.path.join(d, f'p-{strana}.t{self.dpi}.r{uhel}.png')
            # OSD „Rotate: X“ = o kolik stupňů otočit po směru hodin; PIL rotate je proti směru
            Image.open(png).rotate(-uhel, expand=True).save(src)
        src = self._uprav(src)
        if src is None:  # varianta pro tuto stranu nic nepřináší
            with open(out, 'w', encoding='utf-8') as fh: fh.write(f'#rotace\t{uhel}\t{jist}')
            return
        r = self._spust(src, '-l', 'ces', '--psm', str(self.psm), '-c', 'tessedit_create_tsv=1')  # konfigurace 'tsv' je mimo vlastní tessdata
        f = 200.0 / self.dpi
        rows = [f'#rotace\t{uhel}\t{jist}']
        for l in r.stdout.decode('utf-8', 'replace').splitlines()[1:]:
            a = l.split('\t')
            if len(a) < 12 or not a[11].strip(): continue
            try:
                conf = float(a[10]); x, y, w = int(a[6]), int(a[7]), int(a[8])
            except ValueError: continue
            if conf < 0: continue
            rows.append(f'{x * f:.1f}\t{y * f:.1f}\t{(x + w) * f:.1f}\t{a[11].strip()}\t{conf:.0f}')
        with open(out + '.tmp', 'w', encoding='utf-8') as fh: fh.write('\n'.join(rows))
        os.replace(out + '.tmp', out)  # atomicky: přerušení nenechá poloviční cache

    def _uprav(self, png): return png

    def davka(self, pdf_cesta, strany):
        for s_ in strany: self(pdf_cesta, s_)

    def soubor_cache(self, d, strana):
        # dpi je součástí klíče: jiné dpi = jiné souřadnice; 300 dpi bez přípony
        # (stávající zmrazená cache testů vznikla při 300 dpi)
        return os.path.join(d, f'p-{strana}.tess{self.psm}{"" if self.model == "best" else "f"}'
                               f'{self.pripona}{"" if self.dpi == 300 else f".d{self.dpi}"}.tsv')

    def __call__(self, pdf_cesta, strana):
        if not self.jen_cache and not self.dostupny(): return None
        d = self._adresar(pdf_cesta)
        out = self.soubor_cache(d, strana)
        if os.path.exists(out) and not self.jen_cache and _rotace_pod_prahem(out):
            os.remove(out)  # cache vznikla při prahu rotace 2 → strana se přečte znovu bez otočení
        if not os.path.exists(out):
            if self.jen_cache: return None
            # zámek strany: dva souběžné procesy nad jednou cache (Windows: PermissionError při os.replace / renderu)
            with ZamekCache(os.path.join(d, f'p-{strana}.t{self.dpi}.lock')):
                if not os.path.exists(out): self._ocr(pdf_cesta, strana, out)
        ws = []
        for l in open(out, encoding='utf-8').read().splitlines():
            a = l.split('\t')
            if l.startswith('#') or len(a) < 4: continue
            ws.append((float(a[0]), float(a[1]), float(a[2]), a[3]))
        return ws


class TesseractBezBarvy(TesseractOcr):
    """Katalog 224: tiskopis s barevně podloženými řádky (růžová, žlutá, zelená) se skenuje s barevným rastrem a OCR z podložených řádků nevrátí
    popisky. Nejsvětlejší ze tří barevných složek podklad vybělí, černý tisk zůstane. Poslední zdroj, jen strany s barevnou plochou ≥ 4 %."""
    jen_obrazove = True
    pripona = 'b'

    def __init__(self, cache_dir, **kw):
        super().__init__(cache_dir, **kw); self.nazev = 'tesseract bez barevného podkladu'

    def _uprav(self, png):
        from PIL import Image, ImageChops
        im = Image.open(png).convert('RGB')
        r, g, b = im.resize((im.width // 8, im.height // 8), Image.BOX).split()  # průměr 8 × 8 bodů: rastr splyne v barvu
        mx = ImageChops.lighter(ImageChops.lighter(r, g), b); mn = ImageChops.darker(ImageChops.darker(r, g), b)
        if sum(ImageChops.subtract(mx, mn).histogram()[25:]) < 0.04 * mx.width * mx.height: return None
        r, g, b = im.split(); out = png[:-4] + '.bezbarvy.png'
        ImageChops.lighter(ImageChops.lighter(r, g), b).save(out)
        return out


class RapidOcr:
    """PaddleOCR PP-OCRv5 (latin) přes RapidOCR / ONNX Runtime – 3. OCR jen na strany, kde Tesseract neprošel
    (research_pdf_ocr_vrstva.md, vrstva 1c). Balíček `rapidocr` 3.10.1 prověřen 2026-12-22 (Apache-2.0; síť jen stažení
    modelů z modelscope.cn s kontrolou SHA256). Modely do `model_dir` (v Dockeru stáhnout při buildu, souběžné stahování
    je poškodí). Render 300 dpi jako Tesseract, souřadnice slov v měřítku 200 dpi. Cache <cache>/<sha1>/p-<n>.rapid.tsv."""
    nazev = 'rapidocr'
    jen_obrazove = True  # v kaskádě jen strany bez textové vrstvy nebo s nekvalitní vrstvou

    # Varianta = (max. strana obrázku pro detektor, model detektoru, klasifikátor otočení řádku). Měřeno 2026-12-23:
    # plna (2026-12-22) ~35 s/strana při zátěži; m2000 ~20 s (−44 %), zlatý 520 → 527, těžká 1 242 → 1 293, 0 špatných → výchozí;
    # rychla (det tiny) ~15 s, ale 2 špatná čísla (příklad) → nepřijata. Cache plna = bez přípony (stará cache platí).
    VARIANTY = {'plna': (4000, 'small', True), 'm2000': (2000, 'small', False), 'rychla': (2000, 'tiny', False)}
    VYCHOZI = 'm2000'

    def __init__(self, cache_dir, dpi=300, jen_cache=False, model_dir=None, varianta=None):
        varianta = varianta or self.VYCHOZI
        self.cache, self.dpi, self.jen_cache = cache_dir, dpi, jen_cache
        self.varianta = varianta
        self.max_strana, self.det, self.cls = self.VARIANTY[varianta]
        self.model_dir = model_dir or os.path.join(cache_dir, '_modely')
        self._eng = None
        import threading
        self._lock = threading.Lock()  # jeden engine na proces; ONNX Runtime sám paralelizuje uvnitř strany

    def dostupny(self):
        try:
            import rapidocr  # noqa: F401
            return True
        except ImportError:
            return False

    def _engine(self):
        if self._eng is None:
            from rapidocr import RapidOCR
            from rapidocr.utils.typings import LangRec, OCRVersion, ModelType
            os.makedirs(self.model_dir, exist_ok=True)
            self._eng = RapidOCR(params={'Global.log_level': 'error', 'Global.model_root_dir': self.model_dir,
                                         'Global.max_side_len': self.max_strana, 'Global.use_cls': self.cls,
                                         'Det.model_type': ModelType.TINY if self.det == 'tiny' else ModelType.SMALL,
                                         'Rec.lang_type': LangRec.LATIN, 'Rec.ocr_version': OCRVersion.PPOCRV5,
                                         'Rec.model_type': ModelType.MOBILE})
        return self._eng

    def _ocr(self, pdf_cesta, strana, out):
        d = os.path.dirname(out)
        png = os.path.join(d, f'p-{strana}.t{self.dpi}.png')
        if not os.path.exists(png): _pdf.render(pdf_cesta, strana, png, self.dpi)
        # katalog 120: RapidOCR běží v procesu – ohraničit vláknem s limitem (zaseknuté vlákno doběhne samo, běh pokračuje)
        import concurrent.futures as _cf
        ex = _cf.ThreadPoolExecutor(1)
        fut = ex.submit(lambda: self._engine()(png, return_word_box=True))
        try:
            r = fut.result(timeout=LIMIT_OCR)
        except _cf.TimeoutError:
            ex.shutdown(wait=False)
            raise RuntimeError(f'časový limit rapidocr ({LIMIT_OCR} s)')
        ex.shutdown(wait=False)
        f = 200.0 / self.dpi
        rows = []
        for slova in (x for x in r.word_results or () if x and len(x[0]) == 3):  # prázdná strana vrací prázdný řádek (příklad)  # po řádcích detektoru: (text, skóre, box 4 bodů) pro každé slovo
            for t, sk, box in slova:
                t = str(t).strip()
                if not t: continue
                xs = [p[0] for p in box]; ys = [p[1] for p in box]
                rows.append(f'{min(xs) * f:.1f}\t{min(ys) * f:.1f}\t{max(xs) * f:.1f}\t{t}\t{float(sk) * 100:.0f}')
        with open(out + '.tmp', 'w', encoding='utf-8') as fh: fh.write('\n'.join(rows))
        os.replace(out + '.tmp', out)

    def davka(self, pdf_cesta, strany):
        for s_ in strany: self(pdf_cesta, s_)

    def __call__(self, pdf_cesta, strana):
        if not self.jen_cache and not self.dostupny(): return None
        import hashlib
        h = hashlib.sha1(open(pdf_cesta, 'rb').read()).hexdigest()[:16]
        d = os.path.join(self.cache, h); os.makedirs(d, exist_ok=True)
        out = os.path.join(d, f'p-{strana}.rapid{"" if self.dpi == 300 else f".d{self.dpi}"}{"" if self.varianta == "plna" else "." + self.varianta}.tsv')
        if not os.path.exists(out):
            if self.jen_cache: return None
            if not self._lock.acquire(timeout=LIMIT_OCR):  # engine drží zaseknuté vlákno → strana „časový limit“
                raise RuntimeError(f'časový limit rapidocr (engine obsazen {LIMIT_OCR} s)')
            self._lock.release()
            with self._lock, ZamekCache(os.path.join(d, f'p-{strana}.t{self.dpi}.lock')):
                if not os.path.exists(out): self._ocr(pdf_cesta, strana, out)
        ws = []
        for l in open(out, encoding='utf-8').read().splitlines():
            a = l.split('\t')
            if len(a) < 4: continue
            ws.append((float(a[0]), float(a[1]), float(a[2]), a[3]))
        return ws

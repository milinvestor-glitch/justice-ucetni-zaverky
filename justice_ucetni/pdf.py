"""PDF vrstva: poppler (pdfinfo, pdftotext -bbox, pdftoppm). Slovo = (x0, y0, x1, text) v bodech PDF.

Chyba 22: pdftotext z Gitu (xpdf) kazí češtinu a sloupce → vždy poppler (cesta z JU_POPPLER, potom PATH, na Windows ještě balíčky WinGet).
"""
import glob, os, re, html, shutil, subprocess
from functools import lru_cache

def _winget():
    """Poppler nainstalovaný přes WinGet (nemusí být v PATH), nejnovější verze první."""
    k = os.environ.get('LOCALAPPDATA')
    if os.name != 'nt' or not k: return []
    f = glob.glob(os.path.join(glob.escape(k), 'Microsoft', 'WinGet', 'Packages', '*Poppler*', 'poppler-*', 'Library', 'bin'))
    return sorted(f, key=lambda d: [int(x) for x in re.findall(r'\d+', d.rsplit('poppler-', 1)[-1])], reverse=True)


@lru_cache(maxsize=None)
def _najdi(ju_poppler, path):
    ma = lambda d: d and os.path.exists(os.path.join(d, 'pdftotext.exe' if os.name == 'nt' else 'pdftotext'))
    if ma(ju_poppler): return ju_poppler
    xpdf = False
    for d in path.split(os.pathsep):
        if not ma(d): continue
        if any(re.fullmatch(r'(portable)?git(-\d.*)?', x) for x in re.split(r'[\\/]+', d.lower())): xpdf = True; continue  # xpdf z Gitu, ne poppler
        return d
    for d in _winget():
        if ma(d): return d
    if xpdf: raise RuntimeError('pdftotext v PATH je xpdf z Gitu (kazí češtinu) – nainstaluj Poppler nebo nastav JU_POPPLER na poppler/bin')
    return ''


def poppler_bin():
    return _najdi(os.environ.get('JU_POPPLER', ''), os.environ.get('PATH', ''))


def _exe(name):
    b = poppler_bin()
    return os.path.join(b, name + ('.exe' if os.name == 'nt' else '')) if b else name


class PdfChyba(Exception):
    """Zaheslované / poškozené / nečitelné PDF (chyba 33)."""


# katalog 120: žádný externí program nesmí zastavit běh – zaseknuté PDF = „časový limit“
LIMIT_PDF = int(os.environ.get('JU_LIMIT_PDF', 120))    # pdfinfo, pdftotext (s)
LIMIT_RENDER = int(os.environ.get('JU_LIMIT_RENDER', 300))  # pdftoppm jedné strany (s); katalog 274: na vytíženém počítači 120 s nestačilo


def _run(args, limit, co):
    try:
        return subprocess.run(args, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise PdfChyba(f'časový limit {co} ({limit} s)')


def info(p):
    """Počet stran, zaheslování, rotace stran. Poškozené PDF → PdfChyba."""
    r = _run([_exe('pdfinfo'), '-f', '1', '-l', '9999', p], LIMIT_PDF, 'pdfinfo')
    out = r.stdout.decode('latin1', 'replace'); err = r.stderr.decode('latin1', 'replace')
    m = re.search(r'Pages:\s+(\d+)', out)
    if r.returncode != 0 or not m:
        if re.search(r'password|encrypt', err, re.I):
            raise PdfChyba('zaheslované PDF')
        raise PdfChyba('poškozené PDF: ' + err.strip()[:120])
    enc = re.search(r'Encrypted:\s+(\w+)', out)
    rot = {int(a): int(b) for a, b in re.findall(r'Page\s+(\d+)\s+rot:\s+(\d+)', out)}
    sizes = {int(a): (float(b), float(c)) for a, b, c in re.findall(r'Page\s+(\d+)\s+size:\s+([\d.]+) x ([\d.]+)', out)}
    return dict(stran=int(m.group(1)), zaheslovane=bool(enc and enc.group(1) == 'yes'), rotace=rot, rozmery=sizes,
                producer=(re.search(r'Producer:\s+(.*)', out) or [None, ''])[1].strip())


def slova(p):
    """Seznam stran, každá = seznam slov (x0, y0, x1, text)."""
    r = _run([_exe('pdftotext'), '-bbox', p, '-'], LIMIT_PDF, 'pdftotext')
    if r.returncode != 0 and re.search(rb'password|encrypt', r.stderr, re.I):
        raise PdfChyba('zaheslované PDF (heslo pro otevření)')
    if r.returncode != 0:
        raise PdfChyba('pdftotext selhal: ' + r.stderr.decode('latin1', 'replace')[:120])
    t = r.stdout.decode('utf-8', 'replace')
    pages = []
    for pg in re.split(r'<page ', t)[1:]:
        pages.append([(float(a), float(b), float(c), html.unescape(w)) for a, b, c, w in
                      re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="[\d.]+">([^<]*)</word>', pg)])
    return pages


def _dpi_strany(p, strana, dpi):
    """Katalog 212 (příklad, „sken“ z iPhonu): strana 61 × 86 cm by při 300 dpi měla 73 milionů bodů a vykreslení nestihlo limit. Strana
    výrazně větší než A3 se vykreslí tak, aby měla tolik bodů jako A4 při daném dpi (souřadnice slov tím odpovídají A4)."""
    try: t = _run([_exe('pdfinfo'), '-f', str(strana), '-l', str(strana), p], LIMIT_PDF, 'pdfinfo').stdout.decode('latin1', 'replace')
    except (PdfChyba, OSError): return dpi
    m = re.search(r'size:\s*([\d.]+) x ([\d.]+)', t); d = max(map(float, m.groups())) if m else 0
    return dpi if d <= 1260 else max(1, round(dpi * 842 / d))


def render(p, strana, out_png, dpi=200):
    """Vykreslí stranu (1-based) do PNG pro OCR / vision."""
    base = out_png[:-4] if out_png.endswith('.png') else out_png
    tmp = base + '.tmp'
    # zápis přes dočasný soubor + přejmenování: přerušený běh nenechá napůl zapsaný obrázek, který by další běh použil
    r = _run([_exe('pdftoppm'), '-r', str(_dpi_strany(p, strana, dpi)), '-png', '-singlefile', '-f', str(strana), '-l', str(strana), p, tmp],
             LIMIT_RENDER, f'pdftoppm s.{strana}')
    if r.returncode != 0: raise subprocess.CalledProcessError(r.returncode, 'pdftoppm', r.stdout, r.stderr)
    os.replace(tmp + '.png', base + '.png')
    return base + '.png'


def sken_pod_textem(p, inf):
    """Katalog 201: strany (0-based), jejichž podklad je obrázek přes celou stranu – text na nich je přepis skenu z cizího OCR, ne vlastní text
    výkazu. Bez pdfimages prázdná množina."""
    try: r = _run([_exe('pdfimages'), '-list', p], LIMIT_PDF, 'pdfimages')
    except (PdfChyba, OSError): return set()
    out = set()
    for l in r.stdout.decode('latin1', 'replace').splitlines()[2:]:
        x = l.split()
        if len(x) < 14 or x[2] != 'image' or not all(re.fullmatch(r'[\d.]+', x[i]) for i in (0, 3, 4, 12, 13)): continue
        s, w, h, dx, dy = int(x[0]), int(x[3]), int(x[4]), float(x[12]), float(x[13])
        if s not in inf.get('rozmery', {}) or not dx or not dy: continue
        a, b = sorted((w / dx * 72, h / dy * 72)); c, d = sorted(inf['rozmery'][s])
        if a >= 0.8 * c and b >= 0.8 * d: out.add(s - 1)
    return out

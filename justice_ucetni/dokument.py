"""Čtení jednoho PDF: třídění → výběr slov pro každou stranu → čtečky → výsledek se stranou, metodou a jednotkami.

Pořadí zdrojů slov (kaskáda bez LLM):
  1) textová vrstva; strany bez textu doplní OCR (smíšená PDF, chyba 3)
  2) když výkaz nevyjde (identita) nebo je text nekvalitní: celé OCR (chyba 4 – OCR podavatele s chybějícími řádky)
Vision (haiku/sonnet) není součástí balíčku – řídí ho SKILL podle stavů „nepřečteno – …“ (viz SKILL.md).
"""
import datetime, re
from . import pdf as _pdf
from .text import radky, cisla, narovnej, PARAM_TEXT, PARAM_OCR, PRAH_KVALITY, ND, skore_kvality
from .cteni import lab_vzz, lab_roz, read_vzz, read_vzz_rowno, read_vzz_vyplnene, read_vzz_bez_cisel, read_roz, read_roz_rowno, lab_roz_plus, skoro_nuly, nenulove_radky, sloz_vzz, srovnej_sloupce, ROWNO, ident_ok
from .zaver_vzz import cti_zaver
from .trideni import roztrid, SABL, DATUM as DATUM_KE
from .jednotky import z_hlavicky, z_desetinnych, FAKTOR
from .identita import firma_strany
from . import obdobi as _obdobi, rozpad
from .sablony import STROM_ROZ, STROM_VZZ
from .validace import strom


ROKY_RADEK = re.compile(r'\b(19[89]\d|20[0-4]\d)\b')


def vicelety_prehled(ws, tol):
    """Chyba 38: víceletý přehled (výroční zpráva, tabulka 2021 | 2022 | 2023 …). Řádek se ≥ 3 různými roky →
    strana se nečte jako výkaz (sloupce nejsou běžné/minulé období)."""
    for l in radky(ws, tol):
        if len({w[3] for w in l['w'] if ROKY_RADEK.fullmatch(w[3].strip())}) >= 3: return True
    return False


def znacky(ws, tol):
    """Levná kontrola strany: {'vzz'} když ≥ 4 popisky VZZ vč. provozního VH, {'rozv'} když AKTIVA/PASIVA CELKEM."""
    if not ws: return set()
    L = radky(ws, tol)
    v = {lab_vzz(l['t']) for l in L} - {None}; z = {lab_roz(l['t']) for l in L} - {None}
    return ({'vzz'} if len(v) >= 4 and 'P' in v else set()) | ({'rozv'} if z & {'AKT', 'PAS'} else set())


def dalsi_strana(pages, i):
    """Strana, kde výkaz pokračuje: následující, nebo přespříští, když je mezi nimi naskenovaný prázdný rub listu (katalog 210)."""
    return i + 2 if i + 2 < len(pages) and len(pages[i + 1]) < 10 <= len(pages[i + 2]) else i + 1


def _cti_vzz(pages, PP):
    vz = None; strana = None
    for i, ws in enumerate(pages):
        if not ws or vicelety_prehled(ws, PP[i][0]): continue
        tol, gap, dy = PP[i]
        L = radky(ws, tol); xmin = 0.4 * max(w[2] for w in ws)
        if len({lab_vzz(l['t']) for l in L} - {None}) >= 4 and (vz is None or vz.get('stav') != 'ok'):
            j = dalsi_strana(pages, i)
            nxt = radky(pages[j], PP[j][0]) if j < len(pages) and pages[j] else []
            xm2 = 0.4 * max(w[2] for w in pages[j]) if nxt else 0
            L2 = [dict(l, xmin=xmin, gap=gap) for l in L] + [dict(l, y=l['y'] + 1e5, xmin=xm2, gap=PP[j][1]) for l in nxt]  # výkaz přes dvě strany
            r = read_vzz(L2, gap, dy, xmin)
            if r and r.get('stav') == 'nesedí identita' and nxt and PP[i] == PP[j]:  # katalog 222
                ps = srovnej_sloupce(L2[:len(L)], L2[len(L):], gap, dy, xmin); r2 = ps and read_vzz(L2[:len(L)] + ps, gap, dy, xmin)
                if r2 and (r2['stav'] == 'ok' or r2.get('bunky')): r = r2
            if r and (vz is None or r['stav'] == 'ok'): vz = r; strana = i + 1
    if not vz or vz.get('stav') != 'ok':
        for i, ws in enumerate(pages):
            if not ws or vicelety_prehled(ws, PP[i][0]): continue
            tol, gap, dy = PP[i]
            L = radky(ws, tol)
            if len({lab_vzz(l['t']) for l in L} - {None}) >= 2 or re.search(r'zisku a ztr', ' '.join(l['t'] for l in L)):
                r = read_vzz_rowno(ws, gap, dy)
                if r and r['stav'] == 'ok': vz = r; strana = i + 1; break
                if r and vz is None: vz = r; strana = i + 1
    if vz is None:  # katalog 159
        for i, ws in enumerate(pages):
            if not ws or vicelety_prehled(ws, PP[i][0]): continue
            tol, gap, dy = PP[i]; L = radky(ws, tol)
            if re.search(r'zisku a ztr', ' '.join(l['t'] for l in L)):
                vz = read_vzz_vyplnene(L, gap, dy, 0.4 * max(w[2] for w in ws)); strana = i + 1
                if vz: break
    if vz is None or vz.get('nulova') or vz.get('stav') != 'ok':  # katalog 240
        for i, ws in enumerate(pages):
            if not ws or vicelety_prehled(ws, PP[i][0]): continue
            tol, gap, dy = PP[i]; L = radky(ws, tol)
            if not re.search(r'zisku a ztr', ' '.join(l['t'] for l in L)): continue
            r = read_vzz_bez_cisel(L, gap, dy, 0.4 * max(w[2] for w in ws))
            # katalog 266 (příklad): i sken, součty tu musí vycházet přesně; drobná čísla z OCR součet nepotvrdí
            if r and PP[i][1:] == PARAM_OCR[1:] and (r['stav'] != 'ok' or max(abs(x) for x in r['cur'].values()) < 100): r = None
            if r: vz = r; strana = i + 1; break
    if vz is not None and vz.get('stav') == 'ok' and not vz.get('nulova') and PP[strana - 1][1:] == PARAM_OCR[1:] and (vz.get('drobna_cisla') or skoro_nuly(vz['cur'])):
        vz = dict(stav='nesedí – z OCR jen nuly a drobná čísla, součet nic nepotvrzuje', metoda=vz.get('metoda', ''))
    if vz is not None and (vz.get('nulova') or vz.get('bez_cisel')): _dukaz_nul(vz, pages, PP, strana - 1)
    if vz is not None: vz['strana'] = strana
    return vz


def _dukaz_nul(vz, pages, PP, s):
    """Katalog 163 (příklad: provozní část samé nuly, na další straně náklady 1 a ztráta −1 → hlášeno „nulový výkaz“): nulový nebo
    prázdný výkaz se tvrdí jen podle celého výkazu včetně finanční části. vz['vh_dukaz'] = 0 (řádek 55 má výslovnou nulu a nikde není číslo),
    'prazdne' (řádek 55 je na straně a žádný řádek nemá číslo) nebo chybí; vz['nenulove'] = čísla, která tvrzení vyvracejí."""
    R = {}
    for i in (s, s + 1):
        if i >= len(pages) or not pages[i] or 'VH' in R: continue
        L = radky(pages[i], PP[i][0])
        for k, ns in nenulove_radky(L, PP[i][1], 0.4 * max(w[2] for w in pages[i])).items(): R.setdefault(k, []).extend(ns)
    nn = sorted({n for ns in R.values() for n in ns if n}, key=abs)
    if nn: vz['nenulove'] = nn
    elif 'VH' in R: vz['vh_dukaz'] = 0 if R['VH'] else 'prazdne'


DAN_DOPOCET = 'dopočteno: ř. 49 − ř. 53 (= ř. 51 + ř. 52 přesně; číslo na řádku 50 je nečitelné)'


def _zaver(r, pages, PP, ocr_nazev=None):
    """Doplní do r['navic'] ověřené řádky závěru výsledovky (zaver_vzz) za období, kde VH ještě chybí. Čtení dalším OCR
    (ocr_nazev) doplňuje jen to, co dřívější čtení neověřilo."""
    s0 = int(str(r['strana']).split(',')[0]) - 1; j = dalsi_strana(pages, s0)
    if j == s0 + 2: pages, PP = list(pages), list(PP); pages[s0 + 1], PP[s0 + 1] = pages[j], PP[j]; pages[j] = []
    z = cti_zaver(pages, PP, s0, r['cur']['P'], (r.get('pri') or {}).get('P'))
    dopocet = {per: z[per].pop('DAN_DOPOCET', None) for per in ('cur', 'pri')}
    ok = r.setdefault('zaver_ok', {'cur': {}, 'pri': {}}); kand = r.setdefault('vh_kand', {}); duv = r.setdefault('vh_duvod', {})
    for per in ('cur', 'pri'):
        if not r.get(per) or 'VH' in ok[per]: continue
        if ocr_nazev is None or 'VH' in z[per]:
            ok[per] = z[per]; r.setdefault('navic', {}).setdefault(per, {}).update(z[per])
            if ocr_nazev and z[per]: r.setdefault('zaver_ocr', {})[per] = ocr_nazev
            if dopocet[per] and 'VH' in z[per]:  # katalog 295
                r['navic'][per]['DAN'] = dopocet[per]; r.setdefault('odvozene' if per == 'cur' else 'odvozene_pri', {})['DAN'] = DAN_DOPOCET
        if 'VH' in ok[per]: kand.pop(per, None); duv.pop(per, None); continue
        if per in z['kand']: kand.setdefault(per, []).append(z['kand'][per])
        if per not in duv: duv[per] = z['duvod'].get(per)


def _cti_roz(pages, PP):
    r = _cti_roz_popisky(pages, PP)
    rr = None
    for i in range(len(pages)):  # okno 2 stran: aktiva | pasiva
        if not pages[i] or vicelety_prehled(pages[i], PP[i][0]): continue
        okno = [(pages[j], PP[j]) for j in (i, i + 1) if j < len(pages) and pages[j]]
        x = read_roz_rowno(okno)
        if x and x['stav'] == 'ok':
            x['strana'] = ','.join(str(j + 1) for j in (i, i + 1) if j < len(pages) and pages[j]); rr = x; break
    if rr is None or (r and r.get('tri_obdobi') and not rr.get('tri_obdobi')): return r  # katalog 143
    if r is None or r.get('stav') != 'ok' or r.get('jen_pasiva'):  # jen pasiva (katalog 100) až když nic jiného nevyjde
        return rr
    # obě čtení vyšla: shoda = dvojí nezávislé čtení; rozpor v položce = položka se nevydá; rozpor v aktivech = nepřečteno
    if r['cur']['AKT'] != rr['cur']['AKT']:
        return dict(stav='nesedí – popisky × čísla řádků', metoda='popisky + čísla řádků')
    for per in ('cur', 'pri'):
        a, b = r.get(per) or {}, rr.get(per) or {}
        for k in list(a):
            if k in b and a[k] != b[k]: a.pop(k); r.setdefault('rozpor_metod', []).append(f'{per} {k}')
    # dvojí čtení jen když OBĚ čtení obsahují všechny vydávané položky a shodují se v obou obdobích
    def _shoda(a, b): return bool(a) and bool(b) and set(a) <= set(b) and all(a[k] == b[k] for k in a)
    r['shoda_metod'] = _shoda(r['cur'], rr['cur']) and (not r.get('pri') or _shoda(r['pri'], rr.get('pri') or {}))
    return r


def _pokracovani(pages, PP, rp):
    """Katalog 147: strany mezi AKTIVA CELKEM a PASIVA CELKEM (aktiva) a nejvýš dvě za PASIVA CELKEM (pasiva), jen stejný zdroj slov."""
    lb = {i: {lab_roz(l['t']) for l in radky(pages[i], PP[i][0])} for i in rp}
    ia = next((i for i in rp if 'AKT' in lb[i]), None); ip = next((i for i in rp if 'PAS' in lb[i]), None)
    if ip is None: return []
    out = []
    for i, pas in ([(i, False) for i in range(ia + 1, ip)] if ia is not None and ip - ia <= 4 else []) + [(ip + 1, True), (ip + 2, True)]:
        if i >= len(pages) or i in rp or not pages[i] or PP[i] != PP[ip if pas else ia] or vicelety_prehled(pages[i], PP[i][0]):
            if pas: break
            continue
        Ls = radky(pages[i], PP[i][0])
        if sum(lab_vzz(l['t']) is not None for l in Ls) >= 3 or not any(lab_roz_plus(l['t'], pas) for l in Ls):
            if pas: break  # za pasivy už následuje jiný výkaz / příloha
            continue
        xm = 0.4 * max(w[2] for w in pages[i])
        out.append(([dict(l, xmin=xm, gap=PP[i][1]) for l in Ls], pas))
    return out


def _cti_roz_popisky(pages, PP):
    """Rozvaha podle popisků; katalog 225 (pekárna 2025: tříletý přehled s řádky Pasiva a Vlastní kapitál ve zprávě před závěrkou): když
    nevyjde, znovu bez stran před AKTIVA CELKEM, které mají jen pasiva."""
    r = _roz_popisky(pages, PP)
    if r is None or r.get('stav') == 'ok': return r
    lb = [{lab_roz(l['t']) for l in radky(ws, PP[i][0])} if ws else set() for i, ws in enumerate(pages)]
    ia = next((i for i, s in enumerate(lb) if 'AKT' in s), None)
    pred = {i for i in range(ia or 0) if 'PAS' in lb[i]}
    if not pred or not any('PAS' in s for s in lb[ia:]): return r
    r2 = _roz_popisky([[] if i in pred else ws for i, ws in enumerate(pages)], PP)
    return r2 if r2 and r2.get('stav') == 'ok' else r


def _roz_popisky(pages, PP):
    rp = [i for i, ws in enumerate(pages) if ws and not vicelety_prehled(ws, PP[i][0]) and any(lab_roz(l['t']) in ('AKT', 'PAS') for l in radky(ws, PP[i][0]))]
    if not rp: return None
    # katalog 205 (příklad): tabulka úprav v příloze má aktiva, pasiva i řádky výsledovky na jedné straně; není to rozvaha, když jiné strany
    # mají aktiva i pasiva celkem
    if len(rp) > 1:
        lb = {i: {lab_roz(l['t']) for l in radky(pages[i], PP[i][0])} for i in rp}
        smes = [i for i in rp if {'AKT', 'PAS'} <= lb[i] and re.search(r'uprav\w*\s+(?:\S+\s+){0,2}(?:v|ve)\s+(?:rozva|vykaz)|po\s+uprav|puvodni', ND(' '.join(w[3] for w in pages[i]))) and len({lab_vzz(l['t']) for l in radky(pages[i], PP[i][0])} - {None}) >= 1]
        zb = [i for i in rp if i not in smes]
        if smes and {'AKT', 'PAS'} <= set().union(*(lb[i] for i in zb)) if zb else False: rp = zb
        # katalog 214 (příklad): přehled „Hlavní údaje“ ve výroční zprávě (aktiva i pasiva na pár řádcích) není rozvaha, když je
        # v dokumentu plný výkaz: zbylé strany mají samy aktiva i pasiva celkem a dohromady aspoň 40 řádků s čísly
        poc = {i: sum(1 for l in radky(pages[i], PP[i][0]) if cisla(l, PP[i][1])) for i in rp}
        zb = [i for i in rp if not ({'AKT', 'PAS'} <= lb[i] and poc[i] <= 12)]
        if len(zb) < len(rp) and {'AKT', 'PAS'} <= set().union(*(lb[i] for i in zb), set()) and sum(poc[i] for i in zb) >= 40: rp = zb
    L = []
    for j, i in enumerate(rp[:4]):
        # hranice x a mezera tisíců PRO KAŽDOU STRANU: smíšené PDF má text v bodech a OCR v pixelech (příklad)
        xm = 0.4 * max(w[2] for w in pages[i])
        L += [dict(l, y=l['y'] + j * 1e5, xmin=xm, gap=PP[i][1]) for l in radky(pages[i], PP[i][0])]
    tol, gap, dy = PP[rp[0]]
    xmin = 0.4 * max(w[2] for w in pages[rp[0]])
    r = read_roz(L, gap, dy, xmin, pokr=_pokracovani(pages, PP, rp))
    # katalog 273: z OCR platí nulová bilance, jen když vlastní kapitál a cizí zdroje jsou aspoň dvojciferné a přesně opačné (−22 a 22)
    if r is not None and r.get('nulova_bilance') and abs((r.get('cur') or {}).get('VK') or 0) < 10 and any(PP[i][1:] == PARAM_OCR[1:] for i in rp[:4]): r = dict(stav='nesedí – z OCR aktiva i pasiva 0, součet neověřen', metoda=r['metoda'])
    if r is not None: r['strana'] = ','.join(str(i + 1) for i in rp[:4])
    return r


def _jednotky(pages, strana, tr):
    try: s = int(str(strana).split(',')[0]) - 1
    except (TypeError, ValueError): s = None
    j = (z_hlavicky(pages[s]) or z_desetinnych(pages[s])) if s is not None and 0 <= s < len(pages) else None
    return j or tr.get('jednotky') or 'tis', ('hlavička strany' if j else ('hlavička dokumentu' if tr.get('jednotky') else 'předpoklad tis. Kč'))


def _slad_jednotky(res, pages):
    """Katalog 145 (příklad: rozvaha „v jednotkách Kč“, výsledovka „v celých tisících Kč“, čísla obou v tis. → aktiva 5 místo
    5 403). Liší-li se jednotky výkazů téhož dokumentu, rozhodne VH: rozvaha P.22 = výsledovka 55 bez převodu → jednotky jsou
    stejné (které, řekne většina stran dokumentu); shoda až po převodu → hlavičky platí; jinak rozpor (r['jednotky_rozpor'])"""
    a, b = res.get('rozv'), res.get('vzz')
    if not (a and b and a.get('stav') == b.get('stav') == 'ok') or a['jednotky'] == b['jednotky']: return
    va = ((a.get('navic') or {}).get('cur') or {}).get('VH_BEZ'); nb = (b.get('navic') or {}).get('cur') or {}
    vb = nb.get('VH', (b.get('zaver_ok') or {}).get('cur', {}).get('VH', nb.get('PO')))
    if va and vb:
        fa, fb = FAKTOR[a['jednotky']], FAKTOR[b['jednotky']]
        if abs(va / fa - vb / fb) <= 2 and max(abs(va / fa), abs(vb / fb)) >= 10: return
        if abs(va - vb) <= 2 and abs(va) >= 10:
            # katalog 151: jednotky jednoho výkazu jen předpokládané, druhého z hlavičky jeho strany → platí hlavička
            dol = [r for r in (a, b) if r.get('jednotky_zdroj') == 'hlavička strany']
            if len(dol) == 1 and all(r.get('jednotky_zdroj') == 'předpoklad tis. Kč' for r in (a, b) if r is not dol[0]):
                r = b if dol[0] is a else a
                r['jednotky_zmena'] = f'jednotky bez hlavičky: VH = VH druhého výkazu v {dol[0]["jednotky"]} → {dol[0]["jednotky"]}'
                r['jednotky'] = dol[0]['jednotky']; r['jednotky_zdroj'] = 'hlavička druhého výkazu, VH souhlasí'; return
            h = [z_hlavicky(p) for p in pages if p]; n = {j: h.count(j) for j in (a['jednotky'], b['jednotky'])}
            if n[a['jednotky']] != n[b['jednotky']]:
                j = max(n, key=n.get)
                for r in (a, b):
                    if r['jednotky'] != j:
                        r['jednotky_zmena'] = f'jednotky: hlavička strany uvádí {r["jednotky"]}, ale VH = VH druhého výkazu v {j} → {j}'
                        r['jednotky'] = j
                return
    a['jednotky_rozpor'] = b['jednotky_rozpor'] = f'rozvaha {a["jednotky"]} × výsledovka {b["jednotky"]}'


ZMINKA_VZZ = re.compile(r'\bk\s+(?:rozvaze\s+a\s+)?vykaz\w*\s+zisku|rozvah\w*\s+a\s+vykaz\w*\s+zisku|nezverejn|vliv\w*\s+na\s+vykaz'
                        # katalog 132: věty a nadpisy přílohy („Výkaz zisku a ztráty je sestaven podle přílohy č. 2“, „Významné
                        # položky (z) výkazu zisku a ztráty“)
                        r'|ztrat\w*\s+(?:je|jsou|byl\w*|neobsahuje|podle\s+prilo\w*)\b|polozk\w*\s+(?:z\s+)?vykazu\s+zisku')
STOPA_VZZ = re.compile(r'zisku\s+a\s+ztr|vykonov\w*\s+spotreb|osobni\w*\s+naklad|provozni\w*\s+v\w*sled|trzby\s+z\s+prodeje|vysledovk')
# „účet zisků a ztrát 710“, „náklady | výnosy“ = výsledovka jako účet (příklad) – stačí jedna stopa
STOPA_VZZ_JISTA = re.compile(r'\bucet\w*\s+zisk\w*\s+a\s+ztr|\bnaklady\W+vynosy\b')
STOPA_ROZ = re.compile(r'(?:aktiva|pasiva)\W*celk|ozna\w+\W+(?:aktiva|pasiva)\b|\bucet\s+rozv\w*zny')
# \w+ a \W+ jsou disjunktní → lineární čas (první verze s \S+\W+ se na dlouhé straně OCR zasekla backtrackingem)
NEZVEREJNENO = re.compile(r'nezverejn\w*(?:\W+\w+){0,8}?\W+(?:zisku|ztrat)|zisku\W+a\W+ztrat\w*(?:\W+\w+){0,4}?\W+nezverejn'
                          r'|21a\W+odst\W*9\b')


def _titulek_vzz(ws, tol):
    """Strana nese titulek VZZ: řádek začínající „výkaz zisku a ztráty“ (nadpis) mimo věty přílohy, nebo ≥ 3 popisky řádků VZZ."""
    from .cteni import lab_vzz
    L = radky(ws, tol)
    if len({lab_vzz(l['t']) for l in L} - {None}) >= 3: return True  # RŮZNÉ popisky (katalog 132: třikrát „osobní náklady“ v příloze není výkaz)
    return any(re.match(r'\W*(?:\w+\W+){0,4}vykaz\w*\s+zisku\s+a\s+ztr', l['t']) and not ZMINKA_VZZ.search(l['t']) for l in L)


def _pocet_popisku_vzz(ws, tol):
    from .cteni import lab_vzz
    return len({lab_vzz(l['t']) for l in radky(ws, tol)} - {None})


def cti(cesta, ocr=None, cele_ocr=False, strany=None, ico=None):
    """ocr: zdroj OCR (callable(cesta, strana) → slova) nebo SEZNAM zdrojů v pořadí (např. Windows OCR, Tesseract).
    Průchod 1: text, strany bez textu z prvního zdroje, který vrátí slova. Průchod 2 (výkaz nevyšel / nekvalitní text):
    kandidátní strany postupně z každého zdroje OCR, dokud výkaz neprojde validací (kaskáda OCR, chyba 4).
    Vrací dict(trideni, vzz, rozv); u výkazu r['ocr'] = název zdroje OCR (auditní stopa).
    cele_ocr: OCR všech obrázkových stran (jinak se OCR zastaví po nalezení obou výkazů); strany: množina indexů stran
    (0-based), jen ty se čtou – ostatní jako prázdné (dělení víceletého PDF, katalog 121).
    ico: IČO firmy; strana s výkazem, která nese IČO jiné firmy, a strany za ní až po první s IČO naší se nečtou (katalog 126)."""
    try:
        inf = _pdf.info(cesta)
        text_pages = [narovnej(ws)[0] for ws in _pdf.slova(cesta)]  # heslo vlastníka čtení nebrání
    except _pdf.PdfChyba as e:
        return dict(trideni=dict(stav_souboru=str(e), strany=[]), vzz=None, rozv=None)
    if strany is not None: text_pages = [ws if i in strany else [] for i, ws in enumerate(text_pages)]
    # katalog 126: verze strany (text, OCR) pro kontrolu firmy; cizi = {strana: (IČO, druhy výkazu)} jen strany s výkazem
    verze = {i: [(ws, PARAM_TEXT[0])] for i, ws in enumerate(text_pages) if ws}; cizi = {}

    def zjisti(i, ws, tol):
        """Strana s tabulkou výkazu a IČO jiné firmy → cizi (výkaz se z ní nečte)."""
        if not ico or not ws: return
        zn = znacky(ws, tol)
        if not zn and i not in cizi: return
        f = firma_strany(verze.get(i, []), ico)
        if f in (None, 'nase'): cizi.pop(i, None)
        else: cizi[i] = (f, zn | (cizi[i][1] if i in cizi else set()))

    def cizi_strany():
        """Cizí strany včetně pokračování výkazu bez IČO (pasiva na další straně) – až po první stranu s naším IČO."""
        out, akt = {}, None
        for i in range(len(text_pages)) if cizi else ():
            if i in cizi: akt = cizi[i][0]
            elif akt and firma_strany(verze.get(i, []), ico) == 'nase': akt = None
            if akt: out[i] = akt
        return out

    def zakryj(pages):
        c = cizi_strany()
        return [[] if i in c else ws for i, ws in enumerate(pages)] if c else pages
    for i, ws in enumerate(text_pages): zjisti(i, ws, PARAM_TEXT[0])
    cizi_text = set(cizi_strany()); text_pages = zakryj(text_pages)  # i třídění (rok, jednotky, šablona) jen z vlastních stran
    tr = roztrid(cesta, text_pages, inf)
    if tr['stav_souboru'] != 'ok':
        return dict(trideni=tr, vzz=None, rozv=None)
    zdroje = [z for z in (ocr if isinstance(ocr, (list, tuple)) else [ocr]) if z]
    # katalog 201 (příklad: „2 339“ → „339“): text pod skenem je cizí OCR → podrobné řádky potvrdí vlastní OCR nebo součet
    sken = {i for i in _pdf.sken_pod_textem(cesta, inf) if i < len(text_pages) and len(text_pages[i]) >= 15} if any(len(ws) >= 15 for ws in text_pages) else set()
    n = len(text_pages)
    cache = {}; chyby_ocr = []

    def o(zi, i):
        k = (zi, i)
        if k not in cache:
            try:
                cache[k] = narovnej(zdroje[zi](cesta, i + 1) or [])[0]
                if cache[k]: verze.setdefault(i, []).append((cache[k], PARAM_OCR[0])); zjisti(i, cache[k], PARAM_OCR[0])
            except Exception as e:  # selhání OCR jedné strany (poškozený obrázek, chyba enginu) nesmí shodit dokument
                cache[k] = []; chyby_ocr.append(f's.{i + 1} {getattr(zdroje[zi], "nazev", "?")}: {str(e)[:60]}')
        return cache[k]
    davka_hotova = set()

    def davka(zi, strany):
        z = zdroje[zi]
        if zi not in davka_hotova and hasattr(z, 'davka') and strany:
            try: z.davka(cesta, [i + 1 for i in sorted(strany)])
            except Exception as e: chyby_ocr.append(f'dávka {getattr(z, "nazev", "?")}: {str(e)[:60]}')
            davka_hotova.add(zi)
    obr = [i for i in range(n) if len(text_pages[i]) < 15 and (strany is None or i in strany) and i not in cizi_text]
    # průchod 1: text, obrázkové strany POSTUPNĚ z OCR (po dávkách, v pořadí stran). OCR skončí, když jsou nalezené
    # strany výsledovky i rozvahy (a strana za nimi) – u skenu banky o 107 stranách se neOCRuje celý dokument
    # (cena a čas actoru). Výkazy nalezené už v textové vrstvě se nehledají znovu.
    p1 = list(text_pages); PP1 = [PARAM_TEXT] * n; src1 = {}
    nalez = {'vzz': None, 'rozv': None}; potvrzeno = set()
    for i in range(n):
        for k in znacky(text_pages[i], PARAM_TEXT[0]):
            if nalez[k] is None: nalez[k] = i
    vynechano = 0
    if obr and zdroje:
        DAVKA = 4
        for d0 in range(0, len(obr), DAVKA):
            if not cele_ocr and all(v is not None for v in nalez.values()) and max(nalez.values()) + 1 < obr[d0]:
                # katalog 226 (pekárna 2023: pětiletý přehled ve zprávě na s. 8, výkaz až na s. 15): značka bez čitelné tabulky není výkaz
                pz = zakryj(p1)
                for k, fn in (('vzz', _cti_vzz), ('rozv', _cti_roz)):
                    if nalez[k] in src1 and fn(pz, PP1) is None: nalez[k] = None
                    else: potvrzeno.add(k)
                if len(potvrzeno) == 2: vynechano = len(obr) - d0; break
            chunk = obr[d0:d0 + DAVKA]
            z0 = zdroje[0]
            if hasattr(z0, 'davka'):
                try: z0.davka(cesta, [i + 1 for i in chunk])
                except Exception as e: chyby_ocr.append(f'dávka s.{chunk[0] + 1}–{chunk[-1] + 1}: {str(e)[:60]}')  # chyba 71
            for i in chunk:
                for zi in range(len(zdroje)):
                    if o(zi, i): p1[i] = o(zi, i); PP1[i] = PARAM_OCR; src1[i] = zi; break
                for k in znacky(p1[i], PARAM_OCR[0]) if i in src1 and i not in cizi_strany() else ():
                    if nalez[k] is None: nalez[k] = i
    p1 = zakryj(p1)
    tr['ocr_vynechano_stran'] = vynechano; tr['chyby_ocr'] = chyby_ocr
    obr_ocr = set(src1) | {i for i in obr if (0, i) in cache}
    n_ocr = len(src1)
    zdroj1 = 'ocr' if n_ocr == n and n else ('text+ocr' if n_ocr else 'text')
    nizka = set(s - 1 for s in tr['strany_nizka_kvalita'])
    # strany pro OCR v průchodu 2: kandidáti výkazů + nekvalitní + obrázkové + sousedé; nic z toho → všechny
    # (obrázkové strany jen ty, které prošly OCR v průchodu 1 – žádné OCR celého skenu znovu)
    # obrázkové strany do průchodu 2 jen s náznakem výkazu po OCR (popisek, „rozvaha“, „aktiva“, „zisku a ztráty“) –
    # celý sken přílohy se druhým OCR nečte znovu
    naznak = {i for i in obr_ocr if i in src1 and re.search(r'rozvah|aktiv|pasiv|zisku\s+a\s+ztr|vysledovk|vykonov|osobn\w*\s+naklad',
                                                            ND(' '.join(w[3] for w in p1[i])))}
    nizka -= cizi_text
    kand = {s - 1 for s in tr['strany_vzz'] + tr['strany_rozv']} | naznak | nizka | {v for v in nalez.values() if v is not None}
    kand = {j for i in kand for j in (i - 1, i, i + 1) if 0 <= j < n and (j not in obr or j in obr_ocr or abs(j - i) <= 1)} \
        or set(range(min(n, 10)))
    kand |= {j for i in kand & sken for j in range(i + 1, min(i + 4, n)) if j in sken}  # katalog 201: pasiva na dalších stranách, text je neprozradí
    if strany is not None: kand = {j for j in kand if j in strany}
    res = {}
    for co, fn in (('vzz', _cti_vzz), ('rozv', _cti_roz)):
        r = fn(p1, PP1); zdroj = zdroj1; pages_u = p1
        nazev_ocr = ', '.join(sorted({getattr(zdroje[z], 'nazev', '?') for z in src1.values()}))
        strana_nizka = r is not None and any(int(x) - 1 in nizka for x in str(r.get('strana') or '').split(',') if x)
        bunky = [(r or {}).get('bunky')]; strana_b = (r or {}).get('strana')
        # „jen pasiva“ (katalog 100) není konečný výsledek: další OCR může přečíst i aktiva (příklad: RapidOCR)
        if (r is None or r.get('stav') != 'ok' or r.get('jen_pasiva') or strana_nizka) and zdroje:
            for zi in range(len(zdroje)):
                # zdroj, kterým už prošly všechny kandidátní strany v průchodu 1, nemá smysl opakovat
                if all(src1.get(i) == zi for i in kand): continue
                if not getattr(zdroje[zi], 'jen_obrazove', False): davka(zi, kand)
                # zdroj jen pro obrázkové / nekvalitní strany (RapidOCR: drahý, textovou vrstvu nenahrazuje)
                kz = {i for i in kand if not getattr(zdroje[zi], 'jen_obrazove', False) or i in obr or i in nizka or i in sken}
                p2 = zakryj([o(zi, i) if i in kz and o(zi, i) else p1[i] for i in range(n)])
                if not any(i in kz and o(zi, i) for i in range(n)): continue
                PP2 = [PARAM_OCR if (i in kz and o(zi, i)) or i in src1 else PARAM_TEXT for i in range(n)]
                r2 = fn(p2, PP2)
                if co == 'vzz' and r2 and r2.get('bunky') and strana_b in (None, r2.get('strana')):
                    strana_b = r2['strana']; bunky.append(r2['bunky'])
                    if r is None or r.get('stav') != 'ok' or r.get('oprava_tisicovky'):  # katalog 221
                        s2 = r2.get('stav') != 'ok' and sloz_vzz(bunky)
                        if s2: r2 = dict(s2, strana=strana_b)
                if r2 is not None and r2.get('stav') == 'ok' and (r2.get('jen_pasiva') is None or r is None or r.get('stav') != 'ok'):
                    if co == 'vzz' and r is not None and r.get('oprava_tisicovky') and r2.get('oprava_tisicovky'): continue
                    r = r2; zdroj = 'ocr'; pages_u = p2; nazev_ocr = getattr(zdroje[zi], 'nazev', '?')
                    # katalog 287 (příklad): číslici dopočtenou z identity nahradí další OCR, které výsledovku přečte celou (a s minulým rokem)
                    if not r2.get('jen_pasiva') and not (co == 'vzz' and r2.get('oprava_tisicovky')): break
        if (r is None or r.get('stav') != 'ok') and zdroje:
            # katalog 227: hustý tiskopis (řádky po 15 bodech → dva řádky slité v jeden) nebo popisek a číslo s jinou výškou písma (jeden řádek
            # rozpůlený) → stejná slova znovu, jen řádky se skládají s menší / větší tolerancí
            for zi, tol in ((zi, t) for t in TOLERANCE_ZNOVU for zi in range(len(zdroje))):
                p2 = zakryj([cache.get((zi, i)) or p1[i] for i in range(n)])
                je = [bool(cache.get((zi, i))) or i in src1 for i in range(n)]
                if not any(cache.get((zi, i)) for i in range(n)): continue
                PP2 = [(tol, *PARAM_OCR[1:]) if j else PARAM_TEXT for j in je]; r2 = fn(p2, PP2)
                if co == 'vzz' and r2 and r2.get('bunky') and strana_b in (None, r2.get('strana')):
                    strana_b = r2['strana']; bunky.append(r2['bunky']); s2 = sloz_vzz(bunky)
                    if s2: r2 = dict(s2, strana=strana_b)
                if r2 and r2.get('stav') == 'ok' and not r2.get('jen_pasiva'):
                    r = r2; zdroj = 'ocr'; pages_u = p2; nazev_ocr = getattr(zdroje[zi], 'nazev', '?'); break
        # katalog 297: aktiva mají i minulé období, u pasiv se sloupec nepřečetl → další OCR, které přečte obě období (běžné beze změny)
        if co == 'rozv' and zdroje and _rozvahu_znovu(r, sken):  # katalog 164: čtení z OCR, kde A. až D. nedají aktiva celkem → další OCR, pokud je přečte celá
            for zi in range(len(zdroje)):
                kz = [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]; kz = sorted({*kz, *(i for i in range(min(kz), max(kz)) if i in sken)}); kz = [i for i in kz if i in obr or i in nizka or i in src1 or i in sken]
                pz = {i: (davka(zi, [i]), o(zi, i))[1] for i in kz}
                if not any(pz.values()) or all(not ws or ws is pages_u[i] for i, ws in pz.items()): continue
                p2 = zakryj([pz.get(i) or pages_u[i] for i in range(n)]); PPu = PP2 if pages_u is not p1 else PP1
                PP3 = [PARAM_OCR if pz.get(i) else PPu[i] for i in range(n)]; r2 = fn(p2, PP3)
                if _lepsi_rozvaha(r, r2, sken):
                    r = r2; zdroj = 'ocr'; pages_u = p2; PP2 = PP3; nazev_ocr = getattr(zdroje[zi], 'nazev', '?'); break
        if co == 'rozv' and zdroje and r is not None and r.get('stav') == 'ok' and not r.get('jen_pasiva') and not all(_bilance_skore(r)):
            # katalog 267 (umělé skeny: aktiva i pasiva 715 místo 775; VK 771 403 místo 77 403): shodná aktiva a pasiva z OCR, ale vlastní kapitál
            # a cizí zdroje nevycházejí → další OCR; vezme se, jen když vyjde víc období a už ověřené období zůstane stejné
            kz = [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]; kz = [i for i in range(min(kz), max(kz) + 1) if i in obr or i in nizka or i in src1 or i in sken] if kz else []
            for zi in range(len(zdroje)) if kz else ():
                sk = _bilance_skore(r)
                if all(sk): break
                davka(zi, kz); pz = {i: o(zi, i) for i in kz}
                if not any(pz.values()) or all(not ws or ws is pages_u[i] for i, ws in pz.items()): continue
                PPu = PP2 if pages_u is not p1 else PP1
                p2 = zakryj([pz.get(i) or pages_u[i] for i in range(n)]); PP3 = [PARAM_OCR if pz.get(i) else PPu[i] for i in range(n)]; r2 = fn(p2, PP3)
                if r2 is None or r2.get('stav') != 'ok' or r2.get('jen_pasiva') or (r.get('pri') and not r2.get('pri')): continue
                s2 = _bilance_skore(r2)
                if sum(s2) > sum(sk) and all(b for a, b in zip(sk, s2) if a) and all(not a or all((r2.get(per) or {}).get(k) == v for k, v in (r.get(per) or {}).items() if k in ('AKT', 'PAS', 'VK', 'CIZ'))
                                                                                      for per, a in zip(('cur', 'pri'), sk)):
                    r = r2; zdroj = 'ocr'; pages_u = p2; PP2 = PP3; nazev_ocr = getattr(zdroje[zi], 'nazev', '?')
        if co == 'vzz' and r is not None and r.get('stav') == 'ok' and not r.get('nulova'):
            # katalog 134–138: řádky 48–55 zvlášť (jiná strana, jiné sloupce); když VH nevyjde, stejné dvě strany z dalších OCR
            _zaver(r, pages_u, PP2 if pages_u is not p1 else PP1)
            s0 = int(str(r.get('strana')).split(',')[0]) - 1
            for zi in range(len(zdroje)):
                if 'VH' in r['zaver_ok']['cur']: break
                kz = [i for i in (s0, dalsi_strana(pages_u, s0)) if i < n and (strany is None or i in strany) and i not in cizi_strany()
                      and (i in obr or i in nizka or i in src1 or i in sken)]
                pz = {i: o(zi, i) for i in kz}
                if not any(pz.values()): continue
                _zaver(r, [pz.get(i) or pages_u[i] for i in range(n)],
                       [PARAM_OCR if pz.get(i) else (PP2 if pages_u is not p1 else PP1)[i] for i in range(n)], getattr(zdroje[zi], 'nazev', '?'))
        if zdroje and r is not None and r.get('stav') == 'ok' and not r.get('jen_pasiva') and any(_soucty(co, {**((r.get('navic') or {}).get(per) or {}), **(r.get(per) or {})})[0] for per in ('cur', 'pri')):
            kz = [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]; kz = [i for i in range(min(kz), max(kz) + 1) if i in src1 or i in sken or pages_u is not p1 and (i in obr or i in nizka)] if kz else []
            for zi in range(len(zdroje)) if kz else ():
                davka(zi, kz); pz = {i: o(zi, i) for i in kz}
                if not any(pz.values()) or all(not ws or ws is pages_u[i] for i, ws in pz.items()): continue
                PPu = PP2 if pages_u is not p1 else PP1
                r2 = fn(zakryj([pz.get(i) or pages_u[i] for i in range(n)]), [PARAM_OCR if pz.get(i) else PPu[i] for i in range(n)])
                if r2 is not None and r2.get('stav') == 'ok' and not r2.get('jen_pasiva') and _presnejsi(co, r, r2): break
        if r is not None and r.get('stav') == 'ok': _rezervy_dvakrat(co, r); _minule_od_pulky_roku(r, pages_u)
        if r is not None:
            r['zdroj'] = zdroj
            if zdroj != 'text': r['ocr'] = nazev_ocr
            if zdroj != 'ocr' and any(int(x) - 1 in sken for x in str(r.get('strana') or '').split(',') if x): r['text_ze_skenu'] = True
            r['kvalita_textu_nizka'] = bool(strana_nizka and zdroj != 'ocr')
            r['jednotky'], r['jednotky_zdroj'] = _jednotky(pages_u, r.get('strana'), tr)
            if r['jednotky'] == 'tis' and _s_halerem(r, pages_u):
                # katalog 239: tisíce hlavička neuvádí, jen se předpokládaly („(Nezaokrouhlené)“), a čísla mají haléře → Kč. Malá čísla zůstanou sporná
                if r['jednotky_zdroj'] == 'předpoklad tis. Kč' and max(abs(x) for x in r['cur'].values() if isinstance(x, int)) >= 100000: r['jednotky'] = 'kc'; r['jednotky_zdroj'] = 'haléře, hlavička jednotky neuvádí'
                else: r['jednotky_halere'] = True  # katalog 179
            if co == 'rozv' and r.get('stav') == 'ok' and str(r.get('strana') or ''):  # katalog 184
                j = max(int(x) for x in str(r['strana']).split(',') if x)
                if j < n and j in obr and (0, j) not in cache and not KONEC_PASIV.search(ND(' '.join(w[3] for w in pages_u[j - 1]))):
                    ctena = o(0, j) if zdroje else []  # katalog 245: bez OCR není z čeho číst, dřív tu spadla celá firma
                    ws = zakryj([ctena if i == j else p for i, p in enumerate(pages_u)])[j]
                    if not ctena: r['pokracovani_neprecteno'] = j + 1
                    elif sum(lab_roz_plus(l['t'], True) is not None for l in radky(ws, PARAM_OCR[0])) >= 2:
                        pages_u[j] = ws; (PP2 if pages_u is not p1 else PP1)[j] = PARAM_OCR; src1.setdefault(j, 0); obr_ocr.add(j)
                        tr['ocr_vynechano_stran'] = max(0, tr['ocr_vynechano_stran'] - 1)
            if co == 'rozv' and r.get('stav') == 'ok': _bez_cizi_strany(r, pages_u, PP2 if pages_u is not p1 else PP1)  # katalog 251
            # šablona podle stran výkazu (ne celého PDF – „přidaná hodnota“ v příloze nesmí zablokovat moderní VZZ)
            st = [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]
            t = ' '.join(ND(' '.join(w[3] for w in pages_u[s])) for s in st if 0 <= s < n)
            if co == 'vzz' and st and st[0] + 1 < n:
                t += ' ' + ND(' '.join(w[3] for w in pages_u[st[0] + 1]))
            r['sablona'] = next((k for k, p in SABL if re.search(p, t)), 'podnikatel_2016')
            if r.get('stav') == 'ok' and not r.get('nulova') and r['sablona'] == 'podnikatel_2016':
                _podrobne(co, r, pages_u, PP2 if pages_u is not p1 else PP1, zdroje, o, cache, cizi_strany(), sken)
            if co == 'vzz' and r.get('stav') == 'ok' and cache: _znamenko_aktivace(r, {k: ws for k, ws in cache.items() if ws and k[1] + 1 == int(str(r['strana']).split(',')[0])})
        res[co] = r
    _slad_jednotky(res, text_pages)
    # katalog 111 (ověření oboru, příčina C): rozvahový den ze stran výkazu čtených OCR (třídění zná jen textovou vrstvu).
    # příklad: listina vedená „[2024]“ je závěrka k 31. 12. 2025 → rok výkazu podle dokumentu. „ke dni“ přednostně, jinak
    # konec roku 31. 12.; použije se jen jediný rok (víc let = běžné + minulé, rozhoduje rok podání).
    if not tr.get('roky_vykazu'):
        st_v = {int(x) - 1 for r in res.values() if r and r.get('zdroj') in ('ocr', 'text+ocr') for x in str(r.get('strana') or '').split(',') if x}
        txt = ' '.join(ND(' '.join(w[3] for w in ws)) for i in st_v for zi in range(len(zdroje)) for ws in [cache.get((zi, i))] if ws)
        ke = {int(m.group(3)) for m in DATUM_KE.finditer(txt) if (int(m.group(1)), int(m.group(2))) in ((31, 12), (30, 6), (30, 9), (31, 3))}
        roky_ocr = ke or {int(m.group(1)) for m in re.finditer(r'31\W{0,3}12\W{0,3}(20\d\d)(?!\d)', txt)}
        if len(roky_ocr) == 1: tr['roky_vykazu'] = sorted(roky_ocr); tr['roky_z_ocr'] = True
    # katalog 128: konec účetního období ze stran výkazů (text i OCR) – určuje rok výkazu u hospodářského roku
    st_o = {int(x) - 1 for r in res.values() if r for x in str(r.get('strana') or '').split(',') if x} | {s - 1 for s in tr['strany_vzz'] + tr['strany_rozv']}
    tr['obdobi_vykazu'] = _obdobi.z_vykazu([(ND(' '.join(w[3] for w in ws)), ocr_) for i in sorted(st_o) if 0 <= i < n
                                            for ws, ocr_ in [(text_pages[i], False)] + [(cache.get((zi, i)), True) for zi in range(len(zdroje))] if ws])
    # období jiné než roční uvádí často jen příloha → začátek se hledá na všech stranách (katalog 193)
    tr['zacatek_obdobi'] = _obdobi.zacatek([ND(' '.join(w[3] for w in ws)) for ws in [*text_pages, *cache.values()] if ws], (tr['obdobi_vykazu'] or (None, None))[1])
    # titulek VZZ bez přečtené tabulky (pro status). Katalog 107: jen nadpis výkazu nebo strana s popisky řádků VZZ; ne věta
    # přílohy „doplňující informace k rozvaze a výkazu zisku a ztrát“ (dřív stačila jakákoli zmínka → falešné „titulek bez tabulky“)
    tr['vzz_titulek'] = [i + 1 for i, ws in enumerate(p1) if ws and _titulek_vzz(ws, PP1[i][0])]
    # katalog 132: titulek na straně z dobré textové vrstvy, kde není ani tabulka (< 3 různé popisky VZZ) – komentář v příloze;
    # bez jediného popisku a OCR obrazu strany nevidí nic navíc → jen záhlaví prázdného tiskopisu
    tr['vzz_titulek_bez_tabulky'] = [i for i in tr['vzz_titulek'] if i - 1 not in obr and i - 1 not in nizka and _pocet_popisku_vzz(p1[i - 1], PP1[i - 1][0]) < 3]
    # katalog 163 (příklad): výkaz vyplněný jen ve finanční části má „0 popisků“ provozní části – není prázdný
    fin = lambda ws, PP: bool(nenulove_radky(radky(ws, PP[0]), PP[1], 0))
    tr['vzz_jen_financni'] = [i for i in tr['vzz_titulek'] if _pocet_popisku_vzz(p1[i - 1], PP1[i - 1][0]) == 0 and fin(p1[i - 1], PP1[i - 1])]
    tr['vzz_jen_zahlavi'] = [i for i in tr['vzz_titulek_bez_tabulky'] if _pocet_popisku_vzz(p1[i - 1], PP1[i - 1][0]) == 0
                             and not fin(p1[i - 1], PP1[i - 1]) and not any(fin(cache.get((zi, i - 1)) or [], PARAM_OCR) for zi in range(len(zdroje)))
                             and any(cache.get((zi, i - 1)) for zi in range(len(zdroje)))
                             and all(len(cache.get((zi, i - 1)) or []) <= 1.3 * len(p1[i - 1]) and not _pocet_popisku_vzz(cache.get((zi, i - 1)) or [], PARAM_OCR[0])
                                     for zi in range(len(zdroje)))]
    # katalog 188 (příklad): závěrka podle IFRS má jiné výkazy; bez přečteného českého výkazu to stav musí říct
    if sum(bool(VYKAZ_IFRS.search(ND(' '.join(w[3] for w in ws)))) for ws in p1 if ws) >= 2 and not any(r and r.get('stav') == 'ok' for r in res.values()): tr['ifrs'] = True
    # výslovné nezveřejnění VZZ v textu (§ 21a odst. 9 zákona o účetnictví: mikro a malá jednotka bez auditu)
    tr['vzz_nezverejnena'] = [i + 1 for i, ws in enumerate(p1) if ws and NEZVEREJNENO.search(ND(' '.join(w[3] for w in ws)))]
    # katalog 108: obrázkové / nekvalitní strany, které OCR přečetlo v dobré kvalitě nebo jsou prázdné (všechny spuštěné zdroje
    # OCR bez slova) – o nich víme, co obsahují; jen zbylé strany brání stavu „výkaz v dokumentech není“
    pokr = set()
    for i in set(obr) | nizka:
        vys = [cache[(zi, i)] for zi in range(len(zdroje)) if (zi, i) in cache]
        # strana se stopou VZZ v kterémkoli OCR (příklad: „Vybrané údaje z výkazu zisku a ztráty“, sken) se nepočítá
        # katalog 132: jedna zmínka („osobní náklady“ v textu přílohy) není stopa výkazu; titulek, ≥ 2 různé popisky nebo ≥ 2 různé stopy ano
        stopa = any(STOPA_VZZ_JISTA.search(ND(' '.join(w[3] for w in ws))) or _titulek_vzz(ws, PARAM_OCR[0]) or _pocet_popisku_vzz(ws, PARAM_OCR[0]) >= 2
                    or len(set(re.sub(r'\W+', ' ', m) for m in STOPA_VZZ.findall(ND(' '.join(w[3] for w in ws))))) >= 2 for ws in vys if ws)
        if (not stopa and any(ws and skore_kvality(ws)[0] >= PRAH_KVALITY for ws in vys)) or (vys and not any(vys)): pokr.add(i + 1)
    c = cizi_strany()
    if c:  # stránky výkazu jiné firmy: strana, IČO a druh výkazu (stav „nepřečteno – výkaz jiné firmy“)
        tr['cizi_firma'] = [dict(strana=i + 1, ico=f, vykaz=sorted(cizi[i][1]) if i in cizi else []) for i, f in sorted(c.items())]
        pokr |= {i + 1 for i in c}; p1 = zakryj(p1)
    tr['strany_pokryte_ocr'] = sorted(pokr)
    # katalog 133: řádky rozvahy v kterémkoli OCR strany → rozvaha v dokumentu je, i když se nepřečetla
    tr['rozv_stopa_ocr'] = sorted({i + 1 for (zi, i), ws in cache.items() if ws and i not in c and STOPA_ROZ.search(ND(' '.join(w[3] for w in ws)))})
    tr['ocr_stran'] = sum(1 for v in cache.values() if v)
    return dict(trideni=tr, vzz=res['vzz'], rozv=res['rozv'], _strany=p1)


TOLERANCE_ZNOVU = (24, 10)
VYKAZ_IFRS = re.compile(r'vykaz\w*\s+o\s+financni\s+(?:pozici|situaci)')
KONEC_PASIV = re.compile(r'casove\s+rozlis\w*\s+pasiv|v[yý]daje\s+pristich|vynosy\s+pristich')


def _s_halerem(r, pages):
    """Katalog 179: přečtené hlavní hodnoty výkazu jsou na stránce vytištěné s haléři („10 000,00“). Počítají se jen vlastní čísla výkazu –
    téměř prázdný tiskopis nemá dost čísel pro podíl z_desetinnych, čísla řádků nejsou částky. Všechny nenulové hodnoty, aspoň dvě."""
    t = ' '.join(w[3] for x in str(r.get('strana') or '').split(',') if x and int(x) <= len(pages) for w in pages[int(x) - 1])
    v = {abs(x) for k, x in (r.get('cur') or {}).items() if isinstance(x, int) and abs(x) >= 100}
    s = lambda a: any(re.search(r'(?<![\d,.])' + r'[ .\u00a0]?'.join(re.findall(r'\d{1,3}(?=(?:\d{3})*$)', str(b))) + r'[,.]\s?\d\d(?!\d)', t) for b in (a, a - 1))
    n = sum(1 for k, x in (r.get('cur') or {}).items() if isinstance(x, int) and abs(x) >= 100)
    return n >= 2 and bool(v) and all(s(a) for a in v)


def _aktiva_nesedi(r):
    """Rozvaha přečtená podle pasiv, ale stálá + oběžná aktiva (a ostatní přečtené složky) nedávají aktiva celkem (příklad: čtečka
    zachytila jen nuly minulého sloupce)."""
    if r is None or r.get('stav') != 'ok' or r.get('jen_pasiva') or not (r.get('cur') or {}).get('AKT'): return False
    h = {**((r.get('navic') or {}).get('cur') or {}), **r['cur']}; c = [h[k] for k in ('A_POHL_ZK', 'B_STALA', 'C_OBEZNA', 'D_CAS_ROZL') if k in h]
    return bool(c) and abs(sum(c) - h['AKT']) > 2


def _s_minusem(l, c):
    """Číslo c má na řádku před sebou samostatné mínus, i když stojí daleko u levého okraje buňky."""
    t = [w[3].strip('|[]! ') for w in l['w']]; s = f'{c:,}'.split(',')
    return any(t[i] in ('-', '–', '—') and (''.join(t[i + 1:i + 1 + len(s)]) == ''.join(s) or t[i + 1] == ''.join(s)) for i in range(len(t) - 1))


def _znamenko_aktivace(r, ocr_strany):
    """Katalog 207 (příklad: „-   7 423“, text pod skenem mínus nemá): provozní VH vychází s oběma znaménky aktivace, takže ztracené mínus
    nepozná. Čte-li vlastní OCR totéž číslo záporně, platí mínus."""
    for per in ('cur', 'pri'):
        c = (r.get(per) or {}).get('C')
        if not c or c < 0: continue
        for ws in ocr_strany.values():
            if any(lab_vzz(l['t']) == 'C' and _s_minusem(l, c) for l in radky(ws, PARAM_OCR[0])): r[per]['C'] = -c; break


def _bez_cizi_strany(r, pages, PP):
    """Katalog 251 (2024: rozvaha na stranách 8–10, na straně 14 finanční analýza s „celková aktiva“ a „vlastní jmění celkem“): strana dál než hned
    za pasivy celkem k rozvaze nepatří. Podle její „šablony“ se dřív zahodily podrobné řádky celé rozvahy."""
    s = [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]
    if len(s) < 3: return
    kl = {i: {lab_roz(l['t']) for l in radky(pages[i], PP[i][0])} for i in s if 0 <= i < len(pages)}
    # pasiva celkem i na pozdější straně (přehled na str. 5–6, tiskopis na 13–14, příklad): strany mezi nimi k rozvaze patří
    pas = next((i for i in sorted(kl, reverse=True) if 'PAS' in kl[i]), None)
    if pas is None or not any(i <= pas and 'AKT' in kl[i] for i in kl): return
    zb = [i for i in s if i <= pas + 1 or 'PAS' in kl.get(i, ())]
    if len(zb) < len(s): r['strana'] = ','.join(str(i + 1) for i in zb)


def _bilance_skore(r):
    """Katalog 267: (běžné, minulé) období, kde vlastní kapitál + cizí zdroje (+ časové rozlišení) = pasiva celkem ±2; období bez čísel se nepočítá."""
    def ok(per):
        h = r.get(per) or {}
        if not h.get('PAS'): return True
        cas = ((r.get('navic') or {}).get(per) or {}).get('CAS_ROZL_P') or 0
        return 'VK' in h and 'CIZ' in h and min(abs(h['VK'] + h['CIZ'] + c - h['PAS']) for c in (0, cas)) <= 2
    return ok('cur'), ok('pri')


def _rezervy_dvakrat(co, r):
    """Katalog 284 (příklad: prázdný řádek rezerv dostal číslo cizích zdrojů ze sousedního řádku): rezervy i závazky stejně velké jako
    cizí zdroje být nemohou, cizí zdroje = závazky."""
    for per in ('cur', 'pri') if co == 'rozv' else ():
        nv = (r.get('navic') or {}).get(per) or {}; h = {**nv, **(r.get(per) or {})}
        if h.get('CIZ') and h['CIZ'] == h.get('ZAV') == nv.get('REZ'): nv.pop('REZ')


def _minule_od_pulky_roku(r, pages):
    """Katalog 285 (příklad: sloupce „31.12.2019 | 01.07.2019“): druhý sloupec je stav k začátku zkráceného období uvnitř roku, ne minulý
    rok. 1. 1. téhož roku je konec minulého roku a platí."""
    for s in [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]:
        if not (0 <= s < len(pages) and pages[s]): continue
        xs = 0.35 * max(w[2] for w in pages[s])
        for l in radky(pages[s], 17 if max(w[2] for w in pages[s]) > 900 else 3):
            d = [m for w in l['w'] if w[0] > xs for m in [re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.(20\d\d)', w[3].strip('|[]():;, '))] if m]
            if len(d) != 2 or len(l['w']) > 4: continue
            try: a, b = (datetime.date(int(m[3]), int(m[2]), int(m[1])) for m in d)
            except ValueError: continue
            if b.day == 1 and b.month != 1 and 20 < (a - b).days < 350:
                r['pri'] = None; (r.get('navic') or {}).pop('pri', None); r['minule_cast_roku'] = str(b); return


def _ztracena_cislice(v, ma_byt):
    """Číslo v vzniklo z ma_byt vypuštěním právě jedné číslice (stejné znaménko)."""
    a, b = str(abs(v)), str(abs(ma_byt))
    return v * ma_byt > 0 and len(b) == len(a) + 1 and any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def _soucty(co, h):
    """(počet součtů, které vycházejí jen s tolerancí ±2, počet součtů, které nevycházejí)"""
    d = []
    for tot, parts in (STROM_VZZ if co == 'vzz' else STROM_ROZ + [('PAS', ['VK', 'CIZ', 'CAS_ROZL_P'])]):
        pk = [(q.lstrip('-'), -1 if q.startswith('-') else 1) for q in parts]
        if tot in h and any(k in h for k, _ in pk): d.append(h[tot] - sum(z * h.get(k, 0) for k, z in pk))
    if co == 'vzz' and 'P' in h: z = {k: h.get(k, 0) for k in ROWNO}; d.append(0 if ident_ok(z, 0) else 1 if ident_ok(z) else 9)
    # katalog 293: E.1 je E bez jedné číslice (222 → 22); může být i správně (zbytek v E.2, E.3), rozhodne jiné OCR
    if co == 'vzz' and _ztracena_cislice(h.get('E1', 0), h.get('E', 0)): d.append(1)
    return sum(0 < abs(x) <= 2 for x in d), sum(abs(x) > 2 for x in d)


def _presnejsi(co, r, r2):
    """Katalog 268: součet z OCR vychází jen s tolerancí zaokrouhlení (73 místo 75). Číslo, které jiné OCR čte jinak a se kterým součet vyjde
    přesně, platí. Vrací True, když jiné čtení všechna čísla potvrdilo (skutečné zaokrouhlení), nebo už není co opravit."""
    hotovo = True
    for per in ('cur', 'pri'):
        nv, nv2 = ((x.setdefault('navic', {}).get(per) or {}) for x in (r, r2)); a, b = r.get(per), r2.get(per)
        if not a or not b: continue
        ruzne = [k for k, v in {**nv2, **b}.items() if (k in a or k in nv) and isinstance(v, int) and {**nv, **a}[k] != v]
        for k in ruzne:
            h = {**nv, **a}; n, spatne = _soucty(co, h)
            if not n: break
            n2, spatne2 = _soucty(co, {**h, k: {**nv2, **b}[k]})
            if n2 < n and spatne2 <= spatne:
                (a if k in a else nv)[k] = {**nv2, **b}[k]; r.setdefault('zpresneno', []).append(f'{per} {k}')
        if ruzne and _soucty(co, {**nv, **a})[0]: hotovo = False
    return hotovo


def _aktiva_chybi(r, sken):
    """Katalog 201: rozvaha z textu pod skenem má jen aktiva celkem, stálá ani oběžná aktiva se nenašla."""
    if r is None or r.get('stav') != 'ok' or r.get('jen_pasiva') or not (r.get('cur') or {}).get('AKT') or not any(int(x) - 1 in sken for x in str(r.get('strana') or '').split(',') if x): return False
    h = {**((r.get('navic') or {}).get('cur') or {}), **r['cur']}
    return 'B_STALA' not in h and 'C_OBEZNA' not in h


def _rozvahu_znovu(r, sken):
    """Katalog 164, 201, 297: rozvahu přečíst dalším OCR (aktiva nesedí, chybí, nebo se u pasiv nepřečetl sloupec minulého období)."""
    return bool(_aktiva_nesedi(r) or _aktiva_chybi(r, sken) or (r or {}).get('minule_chybi'))


def _lepsi_rozvaha(r, r2, sken):
    """Druhé čtení má celá aktiva a stejná hlavní čísla; když prvnímu chybělo jen minulé období, musí ho mít."""
    if r2 is None or r2.get('stav') != 'ok' or r2.get('jen_pasiva') or _aktiva_nesedi(r2) or _aktiva_chybi(r2, sken): return False
    if any(r2['cur'].get(k) != r['cur'].get(k) for k in ('AKT', 'PAS', 'VK')): return False
    return bool(r2.get('pri') or _aktiva_nesedi(r) or _aktiva_chybi(r, sken))


def _bez_stran_v_korunach(ix, pages, PP, zn):
    """Katalog 289: za výkazem v tisících je v souboru tentýž výkaz ještě jednou v korunách; jeho strana nemá žádné z ověřených čísel,
    zato aspoň dvě z nich tisíckrát větší. Podřádky z ní by vyšly tisíckrát větší, proto se nečte."""
    zname = {abs(v) for p in ('cur', 'pri') for v in zn[p].values() if isinstance(v, int) and abs(v) >= 100}
    def strana(i):
        n = {abs(x[1]) for l in radky(pages[i], PP[i][0]) for x in cisla(l, PP[i][1]) if x[1]}
        return len(zname & n), sum(1 for v in zname if any(x >= 1e5 and abs(x / 1000 - v) <= 1 for x in n))
    s = {i: strana(i) for i in ix}
    zbyle = [i for i in ix if s[i][0] or s[i][1] < 2]
    return zbyle if any(s[i][0] for i in zbyle) else ix


def _podrobne(co, r, pages, PP, zdroje, o, cache, cizi, sken=()):
    """Katalog 154: podrobné řádky výkazu (celá osnova vyhlášky) → r['podrobne'] = [čtení z použitých stran, čtení z dalších OCR…].
    Další OCR jen u stran z OCR a jen když po prvním čtení zůstal vyplněný řádek neověřený; RapidOCR (drahý) jen když už strany četl."""
    vyk = 'VZZ' if co == 'vzz' else 'ROZ'
    ix = rozpad.strany_vykazu(vyk, r, pages, PP)
    if not ix: return
    zn = {}
    for per in ('cur', 'pri'):
        d = {k: v for k, v in (r.get(per) or {}).items() if vyk == 'ROZ' or not r.get('radky') or k in r['radky']}
        # katalog 164 (příklad): sloupec období smějí určit jen ověřená čísla; aktiva z minulého sloupce, která na aktiva
        # celkem nevycházela, jinak ukázala na „svůj“ sloupec a podřádky v něm si navzájem seděly
        nv = (r.get('navic') or {}).get(per) or {}; vse = {**nv, **d}
        ok = strom(vse, set(vse), STROM_VZZ if vyk == 'VZZ' else STROM_ROZ, set(d))
        zn[per] = {**{k: v for k, v in nv.items() if k in ok}, **d}
        zn[per + ' neověřené'] = {k: v for k, v in nv.items() if k not in zn[per]}
    ix = _bez_stran_v_korunach(ix, pages, PP, zn)
    r['podrobne'] = [rozpad.precti(vyk, [(pages[i], PP[i]) for i in ix], zn)]
    if all(PP[i] is PARAM_TEXT and i not in sken for i in ix): return
    def bez_zavazku():
        """Katalog 296: cizí zdroje nenulové, ale řádek C. Závazky tesseract nenašel nebo nepřečetl (nejmenší rozvahy jen s písmeny)."""
        if vyk != 'ROZ' or not zn['cur'].get('CIZ') or zn['cur'].get('ZAV'): return False
        v, st = rozpad.spoj(vyk, [y['cur'] for y in r['podrobne']], zn['cur'], True).get(('UD', 30), (None, ''))
        return v is None or st not in ('hlavní', 'soucet')
    # katalog 286: hotové musí být i minulé období (dřív se další OCR nečetlo, jakmile vyšlo běžné, a nečitelná buňka vedle zůstala)
    hotovo = lambda: all(st in ('hlavní', 'soucet', 'prazdne') for per in (('cur', 'pri') if r.get('pri') else ('cur',))
                         for _, st in rozpad.spoj(vyk, [x[per] for x in r['podrobne']], zn[per], True).values()) \
        and not min(x['neurcene']['cur'] for x in r['podrobne']) and not bez_zavazku()
    def nesedi():
        """Hlavní řádek z OCR nečitelný, nebo skupina se známým součtem nevychází (chybí jí řádek, který tesseract nenašel)."""
        if bez_zavazku(): return True
        for per in ('cur', 'pri') if r.get('pri') else ('cur',):
            for x, (v, st) in rozpad.spoj(vyk, [y[per] for y in r['podrobne']], zn[per], True).items():
                if st == 'nečitelná buňka' and x in rozpad.KLIC or st == 'součet s podřádky nesedí' and v and abs(v) >= 10: return True
        return False
    for zi in range(len(zdroje)):
        if hotovo(): break
        drahy = getattr(zdroje[zi], 'jen_obrazove', False)
        pz = {i: (cache.get((zi, i)) if drahy else o(zi, i)) for i in ix if (PP[i] is not PARAM_TEXT or i in sken) and i not in cizi}
        if drahy and not any(pz.values()) and nesedi():  # katalog 288: RapidOCR se na rozpad dřív použilo, jen když ho náhodou potřebovala hlavní čtečka
            pz = {i: o(zi, i) for i in ix if (PP[i] is not PARAM_TEXT or i in sken) and i not in cizi}
        if not any(pz.values()) or all(not ws or ws is pages[i] for i, ws in pz.items()): continue
        r['podrobne'].append(rozpad.precti(vyk, [(pz.get(i) or pages[i], PARAM_OCR if pz.get(i) else PP[i]) for i in ix], zn))
    ri = next((k for k, z in enumerate(zdroje) if getattr(z, 'jen_obrazove', False) and not getattr(z, 'pripona', '')), None)
    for per in ('cur', 'pri'): _jednicka_z_linky(vyk, r['podrobne'], per, zn[per], lambda: [ws for i in ix if i not in cizi for ws in [cache.get((ri, i)) or o(ri, i)] if ws] if ri is not None else [])


def _jednicka_z_linky(vyk, cteni, per, zn, strany):
    """Katalog 211 (příklad: „51¦“ → 511): jednička na konci může být linka tabulky a všechna čtení tesseractem se v tom pletou stejně.
    Číslo bez součtu, potvrzené jen shodou čtení, musí na stranách najít i RapidOCR; jinak je buňka nečitelná."""
    pod = {x: v for x, (v, st) in rozpad.spoj(vyk, [c[per] for c in cteni], zn, True).items() if st == 'dvojí čtení' and v and abs(v) > 10 and abs(v) % 10 == 1}
    if not pod: return
    try: je = {abs(n[1]) for ws in strany() for l in radky(ws, PARAM_OCR[0]) for n in cisla(l, PARAM_OCR[1])}
    except Exception: je = set()  # RapidOCR chybí nebo selhal → nepotvrzeno
    for x, v in pod.items():
        if abs(v) in je: continue
        for c in cteni:
            if x in c[per]: c[per][x] = (None, 'nečitelná buňka')


def cti_vicelete(cesta, ocr, roky, ico=None):
    """Katalog 121 (ověření oboru F, příklad): víceleté podání „[2020] 2018, 2019, 2020“ = víc závěrek v jednom PDF.
    Celé OCR, každé straně rok rozvahového dne (31. 12. RRRR / „ke dni“) z výčtu let podání (jiné roky = šum OCR); strana bez
    data patří k roku předchozí strany. Každý úsek se čte zvlášť. Vrací [(rok, výsledek cti)], bez dělení [(None, výsledek)]."""
    r0 = cti(cesta, ocr, cele_ocr=True, ico=ico)
    p = r0.get('_strany')
    if not p or len(roky) < 2: return [(None, r0)]
    rok_strany, akt = [], None
    for ws in p:
        t = ND(' '.join(w[3] for w in ws))
        ke = {int(m.group(3)) for m in DATUM_KE.finditer(t)} & roky
        dny = ke or ({int(m.group(1)) for m in re.finditer(r'31\W{0,3}12\W{0,3}((?:19|20)\d\d)(?!\d)', t)} & roky)
        if dny: akt = max(dny)
        rok_strany.append(akt)
    prvni = next((y for y in rok_strany if y), None)
    seg = {}
    for i, y in enumerate(rok_strany): seg.setdefault(y or prvni, set()).add(i)
    seg.pop(None, None)
    if len(seg) < 2: return [(None, r0)]
    return [(y, cti(cesta, ocr, strany=s, ico=ico)) for y, s in sorted(seg.items())]

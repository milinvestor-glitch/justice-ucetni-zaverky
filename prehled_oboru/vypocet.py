"""Výpočty pro přehled oboru. Bez vstupů a výstupů na disk kromě načítání; hodnoty v tis. Kč.
Zásada: co se nepřečetlo nebo má nízkou jistotu, je None (mezera). Nikdy nula, nikdy „nesplněno“."""
import csv, json, math, os, sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median, quantiles
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from justice_ucetni.financovani import SKUPINY, rozpis

KRAJE = {'CZ010': 'Praha', 'CZ020': 'Středočeský', 'CZ031': 'Jihočeský', 'CZ032': 'Plzeňský', 'CZ041': 'Karlovarský', 'CZ042': 'Ústecký',
         'CZ051': 'Liberecký', 'CZ052': 'Královéhradecký', 'CZ053': 'Pardubický', 'CZ063': 'Vysočina', 'CZ064': 'Jihomoravský',
         'CZ071': 'Olomoucký', 'CZ072': 'Zlínský', 'CZ080': 'Moravskoslezský'}
ZNAMENKA = {'I': 1, 'II': 1, 'III': 1, 'A': -1, 'B': -1, 'C': -1, 'D': -1, 'E': -1, 'F': -1}      # součet = provozní VH
# klíče parseru: III.1 a III.2 prodej majetku a materiálu, F.1 a F.2 jejich zůstatková cena, F.4 rezervy
III1, III2, F1, F4 = 'UB21', 'UB22', 'UB25', 'UB28'
PRAH_PRODEJ = 0.10                                                                              # III.1 nad 10 % tržeb: marže neříká nic o provozu, do statistik nejde
KRIT = ['trzby', 'marze', 'rust', 'zadluzeni']


# ---------- načtení ----------
def _tabulka(slozka, jmeno):
    """radky / uplnost z jsonl (velký běh) nebo csv (jeden běh skillu)."""
    j, c = (os.path.join(slozka, jmeno + x) for x in ('.jsonl', '.csv'))
    if jmeno == 'uplnost': j, c = c, j                                                         # úplnost má přednost v csv
    for p in (j, c):
        if not os.path.exists(p): continue
        if p.endswith('.jsonl'):
            for l in open(p, encoding='utf-8'):
                if l.strip(): yield json.loads(l)
        else: yield from csv.DictReader(open(p, encoding='utf-8-sig', newline=''), delimiter=';')
        return
    raise SystemExit(f'Ve složce {slozka} chybí {jmeno}.csv i {jmeno}.jsonl')


def _cislo(x):
    if x in ('', None, 'None'): return None
    x = float(x); return int(x) if x == int(x) else x


def nacti(data, firmy_csv, res=None):
    firmy = {r['ico'].zfill(8): dict(r, kraj='', vznik='') for r in csv.DictReader(open(firmy_csv, encoding='utf-8-sig'), delimiter=';')}
    if res:                                                                                      # kraj a vznik z registru ekonomických subjektů ČSÚ
        with open(res, encoding='utf-8', newline='') as f:
            hl = next(csv.reader([next(f)]))
            for l in f:
                if l[:8] in firmy:
                    r = dict(zip(hl, next(csv.reader([l])))); firmy[r['ICO']].update(kraj=KRAJE.get(r['OKRESLAU'][:5], ''), vznik=r['DDATVZN'])
    val, upl, dup, cizi = {}, defaultdict(dict), 0, set()
    for r in _tabulka(data, 'radky'):
        if r['varianta'] != 'hlavní' or r['entita'] != 'jednotlivá': continue
        i = r['ico'].zfill(8)
        if i not in firmy: cizi.add(i); continue
        h = _cislo(r['hodnota_tis'])
        if h is None: continue
        k = (i, int(r['rok']), r['vykaz'], r['klic']); dup += k in val
        val[k] = (h, r['jistota'], r.get('soubor', ''), str(r.get('strana', '')))
    if dup: raise SystemExit(f'{dup} hodnot je v datech dvakrát (stejná firma, rok a řádek); data nejdřív oprav')
    for u in _tabulka(data, 'uplnost'):
        i = u['ico'].zfill(8)
        if i in firmy: upl[i][int(u['rok'] or 0)] = u                                           # prázdný rok = stav celé firmy (žádná závěrka, nestaženo)
        else: cizi.add(i)
    return firmy, val, dict(upl), len(cizi)


def nacti_vlastniky(slozka):
    if not slozka: return None
    c = lambda n: list(csv.DictReader(open(os.path.join(slozka, n), encoding='utf-8-sig'), delimiter=';'))
    z = defaultdict(list)
    for r in c('vlastnici_zapisy.csv'): z[r['ico']].append(r)
    return {r['ico']: dict(stav=r['stav'], vznik=r['vznik'], zapisy=z.get(r['ico'], [])) for r in c('vlastnici_stav.csv')}


# ---------- jedna firma a rok ----------
def vysledovka(val, ico, rok):
    """(ukazatele, '') nebo (None, důvod)."""
    g = lambda k: val.get((ico, rok, 'VZZ', k))
    if g('U_I'): return None, 'účelové členění, EBITDA z něj nejde'
    P = g('P')
    if not P: return None, 'provozní výsledek nepřečten'
    r = {k: g(k) for k in ZNAMENKA}
    # chybějící řádek je nula jen tehdy, když bez něj součet dá provozní výsledek
    sedi = abs(sum(z * r[k][0] for k, z in ZNAMENKA.items() if r[k]) - P[0]) <= 2
    nula = (0, 'vysoka', '', '')
    I, II, E = (r[k] or (nula if sedi else None) for k in ('I', 'II', 'E'))
    odp, zdroj = (g('E1'), 'E.1') if g('E1') else (E, 'E')
    if not (I and II): return None, 'tržby nepřečteny'
    if not odp: return None, 'odpisy nepřečteny'
    zaklad = (P, I, II, odp)
    if any(x[1] == 'nizka' for x in zaklad): return None, 'nízká jistota'
    dobra = lambda x: x[0] if x and x[1] != 'nizka' else None
    hlavni = lambda k: dobra(r[k] or (nula if sedi else None))
    def detail(k, nadrazeny):                                                                    # nadřazený řádek je nula → podřádek také
        x = dobra(g(k)); return 0 if x is None and hlavni(nadrazeny) == 0 else x
    t, e = I[0] + II[0], P[0] + odp[0]
    d = dict(trzby=t, zbozi=II[0], ebitda=e, odpisy=odp[0], odpisy_zdroj=zdroj, provozni_vh=P[0], marze=e / t if t > 0 else None,
             osobni=hlavni('D'), iii=hlavni('III'), iii1=detail(III1, 'III'), iii2=detail(III2, 'III'), f1=detail(F1, 'F'), f4=detail(F4, 'F'),
             jistota='stredni' if any(x[1] == 'stredni' for x in zaklad) else 'vysoka', soubor=P[2], strana=P[3],
             zdroje=list(dict.fromkeys(x[2] + (f' s. {x[3]}' if x[3] else '') for x in zaklad if x[2])))
    n = None if None in (d['iii1'], d['f1'], d['f4']) else e - (d['iii1'] - d['f1']) + d['f4']
    d['ebitda_norm'] = n; d['marze_norm'] = n / t if n is not None and t > 0 else None
    d['marze_s_materialem'] = e / (t + d['iii2']) if d['iii2'] is not None and t + d['iii2'] > 0 else None
    d['prodej_majetku'] = d['iii1'] is not None and d['iii1'] > PRAH_PRODEJ * max(t, 0)
    if d['prodej_majetku']: d['marze'] = d['marze_norm'] = d['marze_s_materialem'] = None
    return d, ''


def rozvaha(val, ico, rok):
    def g(k):
        x = val.get((ico, rok, 'ROZ', k)); return x[0] if x and x[1] != 'nizka' else None
    A, C, V = g('AKT'), g('CIZ'), g('VK')
    if A is None or C is None or V is None: return None
    fin, uplny = rozpis(g)
    return dict(aktiva=A, cizi=C, vk=V, stala=g('B_STALA'), penize=g('PENIZE'), uver=fin['bankovni_uvery'], zavazky=g('ZAV'), fin=fin, rozpis_uplny=uplny, jistota=val[(ico, rok, 'ROZ', 'AKT')][1], soubor=val[(ico, rok, 'ROZ', 'AKT')][2])


def trida(stav):
    """Stav výkazu z uplnost.csv → (skupina, formát)."""
    s = stav or ''
    if s.startswith('přečteno'):
        f = 'XML' if 'XML' in s[:16] else 'PDF s textem' if s.startswith('přečteno – PDF-text') and '+OCR' not in s else 'sken (OCR)' if 'OCR' in s else 'jiný'
        return 'přečteno', f
    if s.startswith('nestaženo'): return 'nestaženo', ''
    if 'nepřečteno' in s: return 'nepřečteno', ''                 # i „VZZ nepodána (v XML); PDF: nepřečteno – …“: výkaz může v PDF být
    if 'prázdný výkaz' in s or 'nulový výkaz' in s: return 'podán prázdný nebo nulový výkaz', ''
    if 'nepodána' in s or 'nezveřejněna' in s or s.startswith('výkaz v dokumentech není'): return 'výkaz není zveřejněn', ''
    if s.startswith('bez dokumentu') or s.startswith(('žádná závěrka', 'žádná účetní závěrka')) or 'nenalezen v OR' in s: return 'bez závěrky', ''
    return 'nejasný stav', ''


def firma(ico, z, val, upl, roky):
    vz, rz, mez = {}, {}, {}
    for r in range(roky[0], roky[1] + 1):
        x, d = vysledovka(val, ico, r)
        if x: vz[r] = x
        elif r in upl: mez[r] = d if trida(upl[r]['stav_vzz'])[0] == 'přečteno' else trida(upl[r]['stav_vzz'])[0]
        y = rozvaha(val, ico, r)
        if y: rz[r] = y
    podala = any(trida(u[k])[0] not in ('bez závěrky', 'nestaženo') for r, u in upl.items() if roky[0] <= r <= roky[1] for k in ('stav_vzz', 'stav_roz'))
    return dict(ico=ico, nazev=z.get('firma', ''), kraj=z.get('kraj') or 'neuveden', zanikla=bool(z.get('zanik')), podala=podala, vzz=vz, roz=rz, mezery=mez)


# ---------- statistika ----------
def stat(x, min_n):
    """n, medián, kvartily a 95% interval mediánu (pořadové statistiky). Pod min_n jen n."""
    x = sorted(v for v in x if v is not None); n = len(x)
    if n < max(min_n, 2): return dict(n=n)
    q = quantiles(x, n=4, method='inclusive'); s = .98 * math.sqrt(n)
    return dict(n=n, median=median(x), q1=q[0], q3=q[2], ci=[x[max(0, math.floor(n / 2 - s) - 1)], x[min(n - 1, math.ceil(n / 2 + s))]])


def podil(x, min_n):
    x = [v for v in x if v is not None]
    return dict(n=len(x), pocet=sum(map(bool, x)), podil=sum(map(bool, x)) / len(x)) if len(x) >= max(min_n, 1) else dict(n=len(x))


def pasma(hranice):
    f = lambda v: f'{v:g}'.replace('.', ',')
    h = [(f'{f(a)}–{f(b)} mil. Kč', a * 1000, b * 1000) for a, b in zip(hranice, hranice[1:])]
    return h + [(f'nad {f(hranice[-1])} mil. Kč', hranice[-1] * 1000, float('inf'))]


def _den(s):
    try: return date.fromisoformat(s[:10])
    except (ValueError, TypeError): return None


def vek_pasmo(v):
    for n, a, b in (('do 39', 0, 40), ('40–49', 40, 50), ('50–59', 50, 60), ('60–64', 60, 65), ('65–69', 65, 70), ('70 a víc', 70, 200)):
        if a <= v < b: return n


def vlastnictvi(V, F, vek_k_roku, dnes):
    """Doplní do F vlastníky a vrátí souhrn. Jen existující firmy oboru."""
    ziji = {i for i, f in F.items() if not f['zanikla']}; firem_vlastnika = defaultdict(set); poc = Counter()
    for i, f in F.items():
        v = V.get(i); f['vlastnici'], f['vek'], f['n_fo'] = None, None, 0
        if not v or v['stav'] != 'ok':
            if i in ziji: poc['vlastník nezjištěn'] += 1
            continue
        akt = {r['klic']: r for r in v['zapisy'] if not r['vymazano']}
        f['vlastnici'] = sorted(akt); fo = [r for r in akt.values() if r['typ'] == 'FO']; f['n_fo'] = len(fo)
        roky = [int(r['rok_narozeni']) for r in fo if r['rok_narozeni'].isdigit()]
        # věk nejstaršího jen tehdy, když je znám rok narození všech vlastníků-lidí
        f['vek'] = vek_k_roku - min(roky) if roky and len(roky) == len(fo) else None
        if i not in ziji: continue
        poc['jen lidé' if len(fo) == len(akt) else 'jen firmy' if not fo else 'lidé i firmy'] += 1
        for k in akt: firem_vlastnika[k].add(i)
    # skupiny: firmy propojené společným vlastníkem, nebo tím, že jedna firma oboru vlastní druhou
    otec = {i: i for i in ziji}
    def koren(i):
        while otec[i] != i: otec[i] = otec[otec[i]]; i = otec[i]
        return i
    for k, fs in firem_vlastnika.items():
        fs = list(fs) + ([k[3:]] if k[3:] in ziji else [])
        for j in fs[1:]: otec[koren(j)] = koren(fs[0])
    sk = Counter(koren(i) for i in ziji)
    for i, f in F.items(): f['skupina'] = sk[koren(i)] if i in ziji and sk[koren(i)] > 1 else 0
    # změny vlastníků podle let
    zm = {}
    for rok in range(dnes.year - 10, dnes.year + 1):
        nova_fo = nova_po = cela = existovalo = 0; konec = min(date(rok, 12, 31), dnes); zac = date(rok - 1, 12, 31)
        for i in F:
            v = V.get(i); vznik = _den(v['vznik']) if v and v['stav'] in ('ok', 'vlastník nezapsán') else None
            if not vznik: continue
            Z = [(r, _den(r['zapsano']), _den(r['vymazano'])) for r in v['zapisy']]; Z = [x for x in Z if x[1]]
            pred = {r['osoba'] for r, a, b in Z if a <= zac and (not b or b > zac)}
            po = {r['osoba'] for r, a, b in Z if a <= konec and (not b or b > konec)}
            if not pred: continue
            existovalo += 1
            if po and not pred & po: cela += 1
            drive = {}
            for r, a, b in Z: drive[r['osoba']] = min(a, drive.get(r['osoba'], a))
            typ = {r['osoba']: r['typ'] for r, *_ in Z}
            nov = {typ[o] for o, a in drive.items() if zac < a <= konec and a > vznik + timedelta(120)}
            nova_fo += 'FO' in nov; nova_po += 'PO' in nov
        zm[rok] = dict(firem=existovalo, novy_clovek=nova_fo, nova_firma=nova_po, vymena_vsech=cela, neuplny=konec < date(rok, 12, 31))
    lide = [f for i, f in F.items() if i in ziji and f['n_fo']]; vek = [f['vek'] for f in lide if f['vek'] is not None]
    vic = {k: len(x) for k, x in firem_vlastnika.items() if len(x) > 1}
    return dict(firem=len(ziji), typ=dict(poc), vlastniku_lidi=sum(k.startswith('FO') for k in firem_vlastnika), vlastniku_firem=sum(k.startswith('PO') for k in firem_vlastnika),
                vlastniku_s_vice=len(vic), vlastniku_s_3=sum(n >= 3 for n in vic.values()), skupin=sum(n > 1 for n in sk.values()), firem_ve_skupine=sum(n for n in sk.values() if n > 1),
                nejvetsi_skupina=max(sk.values(), default=0), s_clovekem=len(lide), vek_n=len(vek), vek_median=median(vek) if vek else None, vek_k_roku=vek_k_roku,
                vek_nad={str(h): sum(v >= h for v in vek) for h in (60, 65, 70)}, vek_pasma={n: sum(vek_pasmo(v) == n for v in vek) for n in ('do 39', '40–49', '50–59', '60–64', '65–69', '70 a víc')}, zmeny=zm)


# ---------- trychtýř ----------
def ukazatele(f, t):
    """Ukazatele pro výběr: poslední rok, medián marže ze 3 let, růst za 2–3 roky, zadlužení."""
    vz, rz = f['vzz'], f['roz']; roky = sorted(r for r in vz if r >= t['od']); p = roky[-1] if roky and roky[-1] >= t['posledni_min'] else None
    m = [vz[r]['marze'] for r in roky[-3:] if vz[r]['marze'] is not None]
    z = next((r for r in roky if p and 2 <= p - r <= 3 and vz[r]['trzby'] > 0), None); q = max((r for r in rz if r >= t['posledni_min']), default=None)
    return dict(let_ok=len(roky) >= t['let_min'] and bool(p), posledni=p, roky_marze=roky[-3:] if p else [], rok_od=z, rok_roz=q, trzby=vz[p]['trzby'] if p else None,
                marze_med=median(m) if p and len(m) >= 3 else None, marze_rozptyl=max(m) - min(m) if p and len(m) >= 3 else None,
                rust=(max(vz[p]['trzby'], 0) / vz[z]['trzby']) ** (1 / (p - z)) - 1 if z else None,
                zadluzeni=rz[q]['cizi'] / rz[q]['aktiva'] if q and rz[q]['aktiva'] > 0 else None, vk=rz[q]['vk'] if q else None)


def posud(u, t):
    """Kritérium → True / False / None (nejde posoudit). Práh null v parametrech = kritérium se nepoužije."""
    o = lambda x, prah, c: None if x is None else c(x, prah); ge, le = (lambda x, y: x >= y), (lambda x, y: x <= y); out = {}
    if t.get('trzby_min') is not None or t.get('trzby_max') is not None:
        out['trzby'] = None if u['trzby'] is None else (t.get('trzby_min') or 0) <= u['trzby'] <= (t.get('trzby_max') or float('inf'))
    if t.get('marze_min') is not None: out['marze'] = o(u['marze_med'], t['marze_min'], ge)
    if t.get('rust_min') is not None: out['rust'] = o(u['rust'], t['rust_min'], ge)
    if t.get('zadluzeni_max') is not None: out['zadluzeni'] = False if u['vk'] is not None and u['vk'] <= 0 else o(u['zadluzeni'], t['zadluzeni_max'], le)
    return out


def priznaky(f, p, mzda):
    u, out = f['u'], []; r = u['posledni']; v = f['vzz'].get(r)
    if any(f['vzz'][y]['jistota'] == 'stredni' for y in u['roky_marze']): out.append('střední jistota čísel')
    if f.get('skupina'): out.append('ve skupině se stejným vlastníkem')
    if f.get('vlastnici') and not f['n_fo']: out.append('vlastní ji firma')
    if any(z and z.lower() in f['nazev'].lower() for z in p.get('znacky_siti') or []): out.append('značka sítě v názvu')
    if f.get('vek') is not None and f['vek'] >= 60: out.append('nejstarší majitel 60+')
    if v and v['trzby'] > 0:
        if f.get('n_fo') and v['osobni'] is not None and v['osobni'] / v['trzby'] < p['priznaky']['osobni_podil_min']: out.append('nízké osobní náklady, majitel si možná neplatí mzdu')
        if f.get('n_fo') and mzda and (v['ebitda'] - mzda) / v['trzby'] < (p['trychtyr'].get('marze_min') or 0): out.append('po mzdě majitele pod prahem marže')
        if v['zbozi'] / v['trzby'] > p['priznaky']['zbozi_podil_max']: out.append('převažuje prodej zboží')
        if v['prodej_majetku']: out.append('prodej majetku (III.1) nad 10 % tržeb, marži nepoužívat')
        if (v['iii2'] if v['iii2'] is not None else v['iii'] or 0) > .1 * v['trzby']: out.append('velké ostatní výnosy (III.), prověřit tržby')
        if v['ebitda_norm'] is not None and abs(v['ebitda_norm'] - v['ebitda']) > .2 * abs(v['ebitda']): out.append('normalizace mění EBITDA o víc než 20 %')
        if r - 1 in f['vzz'] and v['trzby'] < .95 * f['vzz'][r - 1]['trzby']: out.append('tržby v posledním roce klesly')
    if (u['marze_rozptyl'] or 0) > p['priznaky']['marze_rozptyl_max']: out.append('kolísavá marže')
    if u['rok_od'] and v and f['vzz'][u['rok_od']]['trzby'] * 3 < v['trzby']: out.append('růst z rozjezdu')
    return out


def trychtyr(F, p):
    t = p['trychtyr']; kraje = set(t.get('kraje') or []); kroky = [('Firmy ve vzorku' if p.get('vzorek_z') else 'Firmy v oboru', list(F.values()))]
    def krok(n, c): kroky.append((n, [f for f in kroky[-1][1] if c(f)]))
    if kraje: krok('Ve zvolených krajích', lambda f: f['kraj'] in kraje)
    krok('Existující', lambda f: not f['zanikla']); krok('Se závěrkou', lambda f: f['podala']); krok('S čitelnou výsledovkou', lambda f: f['vzz'])
    krok(f"Aspoň {t['let_min']} roky dat", lambda f: f['u']['let_ok']); dost = kroky[-1][1]; pouzita = [k for k in KRIT if k in posud(ukazatele(next(iter(F.values())), t), t)] if F else []
    f_ = lambda x: f'{x:g}'.replace('.', ','); pc = lambda x: f_(round(x * 100, 1)) + ' %'
    popis = dict(trzby='Tržby ' + ' a '.join(x for x in ((f"od {f_((t.get('trzby_min') or 0) / 1000)} mil. Kč" if t.get('trzby_min') is not None else ''), (f"do {f_(t['trzby_max'] / 1000)} mil. Kč" if t.get('trzby_max') is not None else '')) if x),
                 marze='EBITDA marže od ' + pc(t.get('marze_min') or 0), rust='Růst tržeb od ' + pc(t.get('rust_min') or 0) + ' ročně', zadluzeni='Cizí zdroje do ' + pc(t.get('zadluzeni_max') or 0) + ' aktiv a kladný VK')
    nejde = {}
    for k in pouzita:
        nejde[popis[k]] = sum(posud(f['u'], t)[k] is None for f in kroky[-1][1]); krok(popis[k], lambda f, k=k: posud(f['u'], t)[k])
    def zkus(**kw):
        b = {**t, **kw}; return sum(all(x is True for x in posud(f['u'], b).values()) for f in dost)
    cit = [dict(zmena='základ', firem=len(kroky[-1][1]))]
    if t.get('trzby_min'): cit += [dict(zmena=f"tržby od {f_(t['trzby_min'] * x / 1000)} mil. Kč", firem=zkus(trzby_min=t['trzby_min'] * x)) for x in (.5, 2)]
    if t.get('marze_min') is not None: cit += [dict(zmena='marže od ' + pc(t['marze_min'] + x), firem=zkus(marze_min=round(t['marze_min'] + x, 4))) for x in (-.05, .05)]
    if t.get('rust_min') is not None: cit += [dict(zmena='růst od ' + pc(t['rust_min'] + x), firem=zkus(rust_min=round(t['rust_min'] + x, 4))) for x in (-.05, .05)]
    if t.get('zadluzeni_max') is not None: cit += [dict(zmena='cizí zdroje do ' + pc(t['zadluzeni_max'] + x), firem=zkus(zadluzeni_max=round(t['zadluzeni_max'] + x, 4))) for x in (-.2, .2)]
    vyp = dict(trzby=dict(trzby_min=None, trzby_max=None), marze=dict(marze_min=None), rust=dict(rust_min=None), zadluzeni=dict(zadluzeni_max=None))
    cit += [dict(zmena='bez podmínky: ' + popis[k], firem=zkus(**vyp[k])) for k in pouzita]
    return dict(kroky=[(n, len(x)) for n, x in kroky], nejde_posoudit=nejde, citlivost=cit), kroky[-1][1]


# ---------- celý přehled ----------
def prehled(firmy, val, upl, V, p, dnes=None):
    dnes = dnes or date.today(); mn, roky, t = p['min_n'], p['roky'], p['trychtyr']; S = {}
    F = {i: firma(i, z, val, upl.get(i, {}), roky) for i, z in sorted(firmy.items())}
    vl = vlastnictvi(V, F, p['vek_k_roku'], dnes) if V is not None else None
    if V is None:
        for f in F.values(): f.update(vlastnici=None, vek=None, n_fo=0, skupina=0)
    for f in F.values(): f['u'] = ukazatele(f, t)
    ziji = [f for f in F.values() if not f['zanikla']]
    # 1 pokrytí
    po_letech = {}
    for r in range(roky[0], roky[1] + 1):
        c = {k: Counter(trida(u[r][k])[0] for u in upl.values() if r in u) for k in ('stav_vzz', 'stav_roz')}; fm = {k: Counter(trida(u[r][k])[1] for u in upl.values() if r in u and trida(u[r][k])[1]) for k in c}
        po_letech[r] = dict(vysledovka=dict(c['stav_vzz']), rozvaha=dict(c['stav_roz']), format_vysledovky=dict(fm['stav_vzz']), format_rozvahy=dict(fm['stav_roz']),
                            pouzitelna_vysledovka=sum(r in f['vzz'] for f in F.values()), pouzitelna_rozvaha=sum(r in f['roz'] for f in F.values()),
                            ze_srovnavaciho_sloupce=sum('minulé období' in u[r]['stav_vzz'] for u in upl.values() if r in u))
    soub = {(i, s.split(' s.')[0].strip()) for i, u in upl.items() for x in u.values() for k in ('soubor_vzz', 'soubor_roz') for s in (x.get(k) or '').split(',') if '/' in s or '\\' in s}
    def duvod(f):
        st = [trida(u['stav_vzz'])[0] for r, u in upl.get(f['ico'], {}).items() if roky[0] <= r <= roky[1]]
        for s, n in (('přečteno', 'přečtena, ale nepoužitelná (nízká jistota, účelové členění, chybějící řádek)'), ('nepřečteno', 'výsledovka je, ale nepřečetla se'), ('nejasný stav', 'nejasný stav'),
                     ('podán prázdný nebo nulový výkaz',) * 2, ('výkaz není zveřejněn', 'výsledovka není zveřejněna'), ('nestaženo',) * 2):
            if s in st: return n
        return 'nejasný stav'
    sz = [f for f in ziji if f['podala']]; bez = [f for f in sz if not f['vzz']]; akt = lambda fs: [f['roz'][max(f['roz'])]['aktiva'] for f in fs if f['roz']]
    J = Counter(v['jistota'] for f in F.values() for v in f['vzz'].values())
    S['pokryti'] = dict(firem=len(F), existujicich=len(ziji), se_zaverkou=len(sz), s_vysledovkou=len(sz) - len(bez), s_rozvahou=sum(bool(f['roz']) for f in sz), zdrojovych_souboru=len(soub),
                        vysledovek_firma_rok=sum(len(f['vzz']) for f in F.values()), rozvah_firma_rok=sum(len(f['roz']) for f in F.values()), jistota_vysledovek=dict(J),
                        nizka_jistota_vynechano=sum(d == 'nízká jistota' for f in F.values() for d in f['mezery'].values()), po_letech=po_letech, duvody_bez_vysledovky=dict(Counter(map(duvod, bez)).most_common()),
                        aktiva_s_vysledovkou=stat(akt([f for f in sz if f['vzz']]), mn), aktiva_bez_vysledovky=stat(akt(bez), mn), pravni_formy=dict(Counter(z.get('forma', '') for z in firmy.values()).most_common()))
    # průřez: poslední dostupný rok od prurez_od, tržby aspoň prurez_trzby_min
    X = []; malych = bez_trzeb = 0
    for f in F.values():
        r = max((r for r in f['vzz'] if r >= p['prurez_od']), default=None); f['rok_prurez'] = None
        if r is None: continue
        if f['vzz'][r]['trzby'] < p['prurez_trzby_min']: malych += 1; bez_trzeb += f['vzz'][r]['trzby'] <= 0; continue
        f['rok_prurez'] = r; X.append((f, f['vzz'][r]))
    # kam se poděly ostatní firmy: součet dá celý obor
    def kde(f):
        if f['rok_prurez']: return 'v průřezu tržeb a marže'
        if not f['podala']: return 'nestaženo' if any(trida(u['stav_vzz'])[0] == 'nestaženo' for u in upl.get(f['ico'], {}).values()) else 'závěrka není zveřejněná'
        if not f['vzz']: return duvod(f)
        return 'poslední čitelná výsledovka je starší' if max(f['vzz']) < p['prurez_od'] else 'tržby pod hranicí průřezu'
    S['pokryti']['prurez_rozpis'] = dict(Counter(map(kde, F.values())).most_common())
    P = pasma(p['pasma_mil']); T = sorted((v['trzby'] for _, v in X), reverse=True); pas = lambda x: next((n for n, a, b in P if a <= x < b), 'pod dolní hranicí pásem')
    # 2 tržby
    rust = [f['u']['rust'] for f, _ in X]
    S['trzby'] = dict(prurez=stat(T, mn), vynechano_malych=malych, z_toho_bez_trzeb=bez_trzeb, roky_prurezu=dict(sorted(Counter(f['rok_prurez'] for f, _ in X).items())), pasma={n: sum(pas(x) == n for x in T) for n, *_ in P},
                      soucet=sum(T) if len(T) >= mn else None, koncentrace={str(k): sum(T[:k]) / sum(T) for k in (5, 10, 20) if len(T) >= 4 * k}, rust=stat(rust, mn), rostoucich=podil([None if x is None else x > 0 for x in rust], mn),
                      rust_aspon_10=podil([None if x is None else x >= .1 for x in rust], mn), zbozi_nad_polovinu=podil([v['zbozi'] > .5 * v['trzby'] for _, v in X], mn))
    # 3 marže
    n_let = Counter(r for f in F.values() for r, v in f['vzz'].items() if v['trzby'] >= p['prurez_trzby_min'])
    pr = p.get('panel_roky')
    if not pr and n_let:
        konec = max(r for r in n_let if n_let[r] >= .7 * max(n_let.values())); pr = [max(roky[0], konec - 4), konec]
    PR = range(pr[0], pr[1] + 1) if pr else (); pan = [f for f in F.values() if PR and all(r in f['vzz'] and f['vzz'][r]['trzby'] >= p['prurez_trzby_min'] for r in PR)]
    norm = [(v['marze'], v['marze_norm']) for _, v in X if v['marze_norm'] is not None and v['marze'] is not None]; pod = lambda key, naz: {n: stat([v['marze'] for f, v in X if key(f, v) == n], mn) for n in naz}
    S['marze'] = dict(vykazana=stat([v['marze'] for _, v in X], mn), zaporna=podil([None if v['marze'] is None else v['marze'] < 0 for _, v in X], mn), nad_20=podil([None if v['marze'] is None else v['marze'] >= .2 for _, v in X], mn),
                      hodnoty=sorted(round(v['marze'], 4) for _, v in X if v['marze'] is not None),
                      prodej_majetku=dict(znamo=sum(v['iii1'] is not None for _, v in X), vyrazeno=sum(v['prodej_majetku'] for _, v in X), neznamy_nad_10=sum(v['iii1'] is None and (v['iii'] or 0) > PRAH_PRODEJ * v['trzby'] for _, v in X)),
                      ebitda=stat([v['ebitda'] for _, v in X], mn), podle_velikosti=pod(lambda f, v: pas(v['trzby']), [n for n, *_ in P]), podle_kraje=pod(lambda f, v: f['kraj'], sorted({f['kraj'] for f, _ in X})),
                      panel=dict(roky=pr, firem=len(pan), marze={r: stat([f['vzz'][r]['marze'] for f in pan], mn) for r in PR}, trzby={r: stat([f['vzz'][r]['trzby'] for f in pan], mn) for r in PR}),
                      normalizace=dict(n=len(norm), z_xml=sum(v['marze_norm'] is not None and v['soubor'].lower().endswith('.xml') for _, v in X), vykazana=stat([a for a, _ in norm], mn), normalizovana=stat([b for _, b in norm], mn), zmena_nad_2pb=podil([abs(a - b) > .02 for a, b in norm], mn)),
                      odpisy_z_celeho_E=sum(v['odpisy_zdroj'] == 'E' for _, v in X), osobni_podil=stat([v['osobni'] / v['trzby'] if v['osobni'] is not None else None for _, v in X], mn),
                      prodej_materialu=dict(znamo=sum(v['iii2'] is not None for _, v in X), nad_10=sum((v['iii2'] or 0) > .1 * v['trzby'] for _, v in X), marze_vykazana=stat([v['marze'] for _, v in X if v['iii2'] is not None], mn),
                                            marze_s_materialem=stat([v['marze_s_materialem'] for _, v in X], mn)))
    # 4 mzda majitele
    m = p.get('mzda_majitele'); mzda = None
    if m and m.get('hruba_mesicne'):
        if not m.get('zdroj'): raise SystemExit('mzda_majitele nemá v parametrech zdroj; doplň ho, bez zdroje se číslo nepoužije')
        mzda = m['hruba_mesicne'] * 12 * (1 + m['odvody']) / 1000; L = [(f, v) for f, v in X if f['n_fo'] and v['marze'] is not None]
        po = lambda f, v, k: (v['ebitda'] - mzda * k) / v['trzby']; k_ = lambda f: min(f['n_fo'], m.get('max_majitelu') or 3)
        S['mzda'] = dict(rocni_naklad=mzda, vstup=m, n=len(L), vykazana=stat([v['marze'] for _, v in L], mn), po_jedne=stat([po(f, v, 1) for f, v in L], mn), po_vsech=stat([po(f, v, k_(f)) for f, v in L], mn),
                         zaporna_po_jedne=podil([po(f, v, 1) < 0 for f, v in L], mn),
                         podle_velikosti={n: dict(vykazana=stat([v['marze'] for f, v in L if pas(v['trzby']) == n], mn), po_jedne=stat([po(f, v, 1) for f, v in L if pas(v['trzby']) == n], mn), po_vsech=stat([po(f, v, k_(f)) for f, v in L if pas(v['trzby']) == n], mn)) for n, *_ in P})
    # 5 vlastníci
    if vl:
        vp = lambda f: None if f['vek'] is None else '60 a víc' if f['vek'] >= 60 else 'do 59'
        vl['podle_veku'] = {n: dict(marze=stat([v['marze'] for f, v in X if vp(f) == n], mn), trzby=stat([v['trzby'] for f, v in X if vp(f) == n], mn)) for n in ('do 59', '60 a víc')}
        vl['ve_skupine'] = {n: stat([v['marze'] for f, v in X if f['vlastnici'] is not None and bool(f['skupina']) == b], mn) for n, b in (('samostatné', False), ('ve skupině', True))}
        S['vlastnici'] = vl
    # 6 rozvaha
    R = [(f, f['roz'][max(f['roz'])], max(f['roz'])) for f in F.values() if f['roz'] and max(f['roz']) >= p['prurez_od']]; RR = [(f, z, r) for f, z, r in R if z['aktiva'] > 0]
    k_trzbam = lambda z, f, r, c: z[c] / f['vzz'][r]['trzby'] if z[c] is not None and r in f['vzz'] and f['vzz'][r]['trzby'] >= p['prurez_trzby_min'] else None
    U = [(f, z, r) for f, z, r in RR if z['uver'] is not None]; nd = [(z['uver'] - z['penize']) / f['vzz'][r]['ebitda'] for f, z, r in U if z['penize'] is not None and r in f['vzz'] and f['vzz'][r]['ebitda'] > 0]
    S['rozvaha'] = dict(n=len(R), chybi=len(F) - len(R), nulova_aktiva=len(R) - len(RR), vk_aktiva=stat([z['vk'] / z['aktiva'] for _, z, _ in RR], mn), zaporny_vk=podil([z['vk'] < 0 for _, z, _ in R], mn), cizi_aktiva=stat([z['cizi'] / z['aktiva'] for _, z, _ in RR], mn),
                        stala_aktiva=stat([z['stala'] / z['aktiva'] if z['stala'] is not None else None for _, z, _ in RR], mn), stala_trzby=stat([k_trzbam(z, f, r, 'stala') for f, z, r in RR], mn), penize_trzby=stat([k_trzbam(z, f, r, 'penize') for f, z, r in RR], mn),
                        odpisy_trzby=stat([v['odpisy'] / v['trzby'] for _, v in X], mn), uver_vykazan=len(U), uver_z_xml=sum(z['soubor'].lower().endswith('.xml') for _, z, _ in U), s_uverem=podil([z['uver'] > 0 for _, z, _ in U], mn), cisty_dluh_ebitda=stat(nd, mn),
                        vic_penez_nez_uveru=podil([z['penize'] > z['uver'] if z['penize'] is not None else None for _, z, _ in U], mn))
    D = [z for _, z, _ in RR if z['rozpis_uplny'] and z['zavazky']]                                # úplný rozpis závazků a nějaké závazky
    skup = lambda z: z['fin']['zavazky_spriznene'] + z['fin']['zavazky_spolecnici']
    S['financovani'] = dict(rozvah=len(RR), bez_zavazku=sum(z['zavazky'] == 0 for _, z, _ in RR), s_rozpisem=len(D), z_xml=sum(z['soubor'].lower().endswith('.xml') for z in D),
                            zdroje={k: dict(firem=podil([z['fin'][k] > 0 for z in D], mn), podil=stat([z['fin'][k] / z['zavazky'] for z in D], mn)) for k in SKUPINY},
                            skupina=podil([skup(z) > 0 for z in D], mn), vk_aktiva=stat([z['vk'] / z['aktiva'] for z in D], mn), vk_a_skupina_aktiva=stat([(z['vk'] + skup(z)) / z['aktiva'] for z in D], mn))
    # 7 kandidáti
    S['kandidati'], K = trychtyr(F, p)
    for f in F.values(): f['priznaky'] = priznaky(f, p, mzda)
    S['kandidati'].update(priznaky=dict(Counter(x for f in K for x in f['priznaky']).most_common()), trzby=stat([f['u']['trzby'] for f in K], mn), marze=stat([f['u']['marze_med'] for f in K], mn), rust=stat([f['u']['rust'] for f in K], mn),
                          mimo_skupiny=sum(not f['skupina'] and not (f['vlastnici'] and not f['n_fo']) and 'značka sítě v názvu' not in f['priznaky'] for f in K) if vl else None)
    return S, F, K

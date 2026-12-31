"""Čtení českých účetních závěrek (justice_ucetni) z listin, které uživatel uložil do <data>/sl/<IČO>/. Nic nestahuje.

Výstupy: souhrn (IČO × rok: tržby, EBITDA, VH, aktiva, VK … s jistotou a zdrojem každého čísla, u chybějícího čísla důvod, nikdy
vymyšlená nula), řádky výkazů s auditní stopou, úplnost po letech, u audited fronta pro vision.
"""
import io, csv, os, re, shutil, tempfile

from justice_ucetni import listiny, pipeline, vstupy, souhrn as _souhrn, ocr as _ocr, vystup
from justice_ucetni.listiny import JenStazene, patri_do_vyberu, jen_uzitecne_soubory


def _csv(rows, cols):
    b = io.StringIO()
    w = csv.DictWriter(b, cols, delimiter=';', extrasaction='ignore', lineterminator='\n'); w.writeheader(); w.writerows(rows)
    return '\ufeff' + b.getvalue()


XHTML_STAV = 'nepřečteno – formát XHTML/iXBRL (ESEF), zatím nepodporováno'


def ocr_zdroje(rezim, cache, log=print):
    """Zdroje OCR pro režim. standard/audited bez Tesseractu (chybí program nebo tessdata) = chyba: běh jen s RapidOCR
    je ~10× pomalejší (velký běh 2026-12-23: 628 s na firmu) a na tom se nic neměřilo. JU_BEZ_TESSERACTU=1 to povolí
    s varováním."""
    if rezim == 'fast': return None
    t = [_ocr.TesseractOcr(cache, model='fast'), _ocr.TesseractOcr(cache)]
    chybi = [f"Tesseract {x.model if hasattr(x, 'model') else ''}".strip() + (' (chybí program)' if not x.exe else ' (chybí tessdata)')
             for x in t if not x.dostupny()]
    if chybi:
        msg = (f'režim {rezim}: OCR není kompletní – ' + ', '.join(chybi) +
               '. Nastav JU_TESSERACT / JU_TESSDATA / JU_TESSDATA_FAST, nebo spusť mode=fast.')
        if len(chybi) == 2 and not os.environ.get('JU_BEZ_TESSERACTU'): raise RuntimeError(msg)
        log('VAROVÁNÍ: ' + msg)
    # fast → best → RapidOCR (PP-OCRv5) jen na obrázkové strany, kde Tesseract neprošel
    z = [x for x in (*t, _ocr.RapidOcr(cache, model_dir=os.environ.get('JU_RAPID_MODELY')), _ocr.TesseractBezBarvy(cache)) if x.dostupny()]
    return z or None


def _jen_roky(rows, roky):
    """Jen požadované roky: sloupec minulého období přidá rok yearFrom − 1, za který uživatel neplatí."""
    return [x for x in rows if x.get('rok') == '' or int(x['rok']) in roky]


def _chybejici_roky(ico, u, roky, docs, bez_roku=(), cela_sbirka=True):
    """Přehled chybějících let: zvolený rok bez řádku úplnosti dostane stav, nesmí z výstupu tiše zmizet. u = úplnost PŘED filtrem
    let: nepřečtené podání ze zásoby (vedené jako [2020]) může být závěrka právě za tento rok – pak to stav řekne.
    cela_sbirka: známe seznam všech listin ve Sbírce; bez něj se dá říct jen to, že soubor není ve složce."""
    mam = {int(x['rok']) for x in u if x.get('rok') not in ('', None)}
    minule = {int(x['rok']) - 1: x.pop('minule_neprevzato') for x in u if x.get('minule_neprevzato')}
    nejiste = {}  # rok vedení → (co se s podáním stalo, soubor)
    for x in u:
        if x.get('rok') in ('', None): continue
        sv, sr = str(x.get('stav_vzz', '')), str(x.get('stav_roz', ''))
        if any('nelze určit účetní období' in s for s in (sv, sr)) or (
                int(x['rok']) not in roky and not any(s.startswith(('přečteno', 'jen konsolidovaná', 'nepřečteno – víceleté')) for s in (sv, sr))):
            nejiste[int(x['rok'])] = ('nepřečtené', x.get('soubor_roz') or x.get('soubor_vzz') or '')
    for z in docs:
        if z.get('rok') and not z.get('soubory') and z.get('nestazeno'): nejiste[z['rok']] = ('nestažené', '')
    out = []
    for y in sorted(set(roky) - mam):
        mozna = {b: v for b, v in nejiste.items() if -1 <= b - y <= 2}
        if mozna:
            st = ('nepřečteno – závěrka za tento rok nenalezena, může být v podání ' +
                  ', '.join(f'[{b}] ({v[0]})' for b, v in sorted(mozna.items())))
        elif not cela_sbirka: st = 'nestaženo – ve složce firmy není soubor za tento rok'
        else:
            st = 'žádná závěrka za tento rok ve Sbírce listin'
            if bez_roku: st += f' ({len(bez_roku)} listin bez roku v popisu nezpracováno)'
        sb = ' '.join(v[1] for _, v in sorted(mozna.items()) if v[1]); mn = minule.get(y, {})
        out.append(dict(ico=ico, rok=y, stav_vzz=st + mn.get('VZZ', ''), stav_roz=st + mn.get('ROZ', ''), jistota_vzz='', jistota_roz='', soubor_vzz=sb, soubor_roz=sb, konsolidace=0))
    return out


def nacti_icos(vstup):
    """(platná IČO bez duplicit v pořadí zadání, chyby vstupu). Duplicitní IČO by se stahovalo a účtovalo dvakrát."""
    icos, chyby, videno = [], [], set()
    for i in vstup.get('icos') or []:
        c = re.sub(r'[\s.]', '', str(i))
        if not c: continue
        if not c.isdigit() or len(c) > 8:
            chyby.append(dict(ico=str(i)[:20], chyba='neplatné IČO (čekáno nejvýš 8 číslic) – nezpracováno')); continue
        c = c.zfill(8)
        if c not in videno: videno.add(c); icos.append(c)
    return icos, chyby


def nacti_roky(vstup):
    try:
        od, do = int(vstup.get('yearFrom', 2020)), int(vstup.get('yearTo', 2025))
    except (TypeError, ValueError):
        raise ValueError('yearFrom a yearTo musí být celé roky')
    if od > do: raise ValueError(f'yearFrom ({od}) je větší než yearTo ({do})')
    return set(range(od, do + 1))


def zpracuj(vstup, pracovni, ocr=None, stahovac=None, log=print, po_firme=None, hotove=(), uklid=False, koren=None):
    """vstup: dict dle .actor/input_schema.json. Vrací dict(souhrn, radky, uplnost, fronta, chyby).
    po_firme(dict(ico, souhrn, radky, uplnost, fronta, chyby)) se volá po KAŽDÉ firmě → actor ukládá průběžně.
    hotove: IČO zpracovaná v přerušeném běhu (přeskočí se – žádné dvojí položky ani účtování).
    uklid: po zpracování firmy smazat její stažené soubory (stovky firem s výročními zprávami = desítky GB)."""
    icos, chyby0 = nacti_icos(vstup)
    roky = nacti_roky(vstup)
    hotove = set(hotove); icos = [i for i in icos if i not in hotove]
    rezim = vstup.get('mode', 'standard')
    koren = koren or os.path.join(pracovni, 'data'); os.makedirs(os.path.join(koren, 'sl'), exist_ok=True)
    st = stahovac or JenStazene(os.path.join(koren, 'sl'), listiny.CHYBI)
    zastaveno = None
    S, R, U, F, chyby = [], [], [], [], list(chyby0)
    if chyby0 and po_firme: po_firme(dict(ico='', souhrn=[], radky=[], uplnost=[], fronta=[], chyby=chyby0))
    for n, ico in enumerate(icos):
        r, u, ch = [], [], []
        try:
            idx = st.stahni(ico, roky=roky)
        except Exception as e:
            ch.append(dict(ico=ico, chyba='nestaženo: ' + str(e)[:160])); idx = None
        idx = idx if isinstance(idx, dict) else {}
        cela = 'vsechny_roky' in idx or bool(idx.get('err'))  # seznam všech listin ve Sbírce; ručně uložená složka ho nemá
        nezar = [dict(ico=ico, chyba=x) for x in listiny.nezarazene(os.path.join(koren, 'sl', ico), idx)]
        # výběr se zásobou (listina vedená jako [2020] může být k 31. 3. 2021); podle konce období se filtruje až po přečtení
        pod = [dict(p, soubory=jen_uzitecne_soubory(p['soubory'], roky)) for p in vstupy.podani_firmy(koren, ico, ('sl',))
               if patri_do_vyberu(p['rok'], p.get('popis', ''), roky)] if not ch else []
        docs = [z for z in idx.get('docs') or [] if patri_do_vyberu(z.get('rok'), z.get('popis', ''), roky)]
        if idx.get('err'):  # chyba stahování ≠ „žádná závěrka“ (nález 9)
            u.append(dict(ico=ico, rok='', stav_vzz='nestaženo – ' + str(idx['err'])[:160], stav_roz=''))
        elif not pod and not docs and not ch and idx.get('bez_roku'):
            u.append(dict(ico=ico, rok='', stav_vzz=f"žádná účetní závěrka s rokem za zvolené roky; {len(idx['bez_roku'])} listin bez roku "
                                                     f"v popisu nezpracováno: " + '; '.join(idx['bez_roku'])[:120], stav_roz=''))
        elif not pod and not docs and not ch:
            u.append(dict(ico=ico, rok='', stav_vzz='žádná účetní závěrka za zvolené roky ve Sbírce listin' if cela else
                          'nestaženo – ve složce firmy není soubor za zvolené roky', stav_roz=''))
        if pod:
            try:
                r, u2, _ = pipeline.zpracuj_firmu(ico, pod, ocr, koren, [(z.get('rok'), z.get('popis') or '', z.get('datum') or '') for z in (idx.get('docs') or []) + (idx.get('seznam') or [])])
                u += u2
            except Exception as e:  # chyba jedné firmy nesmí shodit celý běh
                ch.append(dict(ico=ico, chyba='nepřečteno – chyba zpracování: ' + str(e)[:160])); r = []
        # podání, ze kterého se nestáhl žádný soubor: důvod místo tichého vynechání (nález 9)
        mam = {x['rok'] for x in u if x.get('rok') != ''}
        for z in docs:
            if z.get('rok') in roky and not z.get('soubory') and z.get('nestazeno') and z['rok'] not in mam:
                t = 'nestaženo – ' + '; '.join(z['nestazeno'])[:160]
                u.append(dict(ico=ico, rok=z['rok'], stav_vzz=t, stav_roz=t)); mam.add(z['rok'])
        if (pod or docs) and not ch: u += _chybejici_roky(ico, u, roky, docs, idx.get('bez_roku') or (), cela)
        r, u = _jen_roky(r, roky), _jen_roky(u, roky)
        for x in u: x.pop('minule_neprevzato', None)
        for x in u:  # srozumitelný stav pro iXBRL místo obecného „nepodporovaný formát .xhtml“
            for v in ('stav_vzz', 'stav_roz'):
                if 'nepodporovaný formát .xhtml' in str(x.get(v, '')): x[v] = XHTML_STAV
        ch += nezar  # nepřečtený soubor nesmí zmizet potichu
        s_ = _souhrn.souhrn(r, [x for x in u if x.get('rok') != ''])
        if rezim == 'audited':
            F += [dict(ico=ico, rok=x['rok'], co=v, stav=x.get(f'stav_{v}', ''), soubor=x.get(f'soubor_{v}', ''), jistota=x.get(f'jistota_{v}', ''))
                  for x in u if x.get('rok') != '' for v in ('vzz', 'roz')
                  if x.get(f'stav_{v}', '').startswith(('nepřečteno', 'nestaženo')) or x.get(f'jistota_{v}') == 'nizka']
        f_ = [x for x in F if x['ico'] == ico] if rezim == 'audited' else []
        S += s_; R += r; U += u; chyby += ch
        if uklid: shutil.rmtree(os.path.join(koren, 'sl', ico), ignore_errors=True)
        if po_firme: po_firme(dict(ico=ico, souhrn=s_, radky=r, uplnost=u, fronta=f_, chyby=ch))
    # zastaveno: důvod, proč se běh zastavil (blokace, výpadek sítě, disk) – volající NESMÍ IČO označit jako hotová
    return dict(souhrn=S, radky=R, uplnost=U, fronta=F, chyby=chyby, zastaveno=zastaveno)


def _precteno(souhrn):
    return sum(1 for s in souhrn if s.get('trzby') not in ('', None) or s.get('aktiva') not in ('', None))


def _chybi_tesseract(x, model):
    if not x.exe: return 'chybí program Tesseract; nutný pro standard / audited (cesta: PATH nebo JU_TESSERACT)'
    slozka, env = ('tessdata_fast', 'JU_TESSDATA_FAST') if model == 'fast' else ('tessdata', 'JU_TESSDATA')
    cil = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', slozka)
    return (f'program je, chybí jazykové modely; ces.traineddata z https://github.com/tesseract-ocr/tessdata_{model} a osd.traineddata z '
            f'https://github.com/tesseract-ocr/tessdata_fast ulož do {cil} (jiné místo: {env})')


def kontrola_dat(data):
    """[(co, v pořádku?, podrobnost)] pro složku s listinami <data>/sl/<IČO>/: co se přečte a co ne."""
    sl = os.path.join(os.path.abspath(data), 'sl')
    if not os.path.isdir(sl): return [('Listiny', False, f'{sl} není; soubory každé firmy patří do {os.path.join(sl, "<IČO>")}')]
    firem = souboru = 0; potiz = []
    for n in sorted(os.listdir(sl)):
        d = os.path.join(sl, n)
        if not os.path.isdir(d): potiz.append((n, 'soubor patří do složky firmy <IČO>, tady se nečte')); continue
        if not re.fullmatch(r'\d{8}', n): potiz.append((n, 'název složky musí být IČO na 8 číslic včetně nul na začátku')); continue
        try: idx = listiny.nacti_index(d)
        except ValueError as e: potiz.append((n, f'index.json nejde přečíst: {str(e)[:80]}')); continue
        k = sum(os.path.exists(os.path.join(d, s)) for z in (idx or {}).get('docs') or [] if z.get('rok') for s in z.get('soubory') or [])
        if not k: potiz.append((n, 'žádná listina, kterou by šlo zařadit k roku'))
        else: firem += 1; souboru += k
        potiz += [(n, x) for x in listiny.nezarazene(d, idx)]
    return [('Listiny', bool(firem), f'{sl}: firem {firem}, souborů ke čtení {souboru}')] + [(f'Listiny {n}', False, x) for n, x in potiz]


def kontrola(res=None):
    """[(co, v pořádku?, podrobnost)] – co na tomto počítači chybí pro jednotlivé režimy."""
    from justice_ucetni import pdf as _pdf
    from justice_ucetni import velky_beh
    out = []
    for n in ('pdftotext', 'pdfinfo', 'pdftoppm'):
        try: c = _pdf._exe(n)
        except Exception as e: c = ''; e = str(e)
        ok = bool(c) and bool(shutil.which(c) or os.path.exists(c))
        out.append((f'Poppler {n}', ok, c if ok else 'nutné pro všechny režimy (JU_POPPLER)'))
    with tempfile.TemporaryDirectory() as t:
        for m in ('fast', 'best'):
            x = _ocr.TesseractOcr(t, model=m) if m == 'fast' else _ocr.TesseractOcr(t)
            out.append((f'Tesseract {m}', x.dostupny(), x.exe or '' if x.dostupny() else _chybi_tesseract(x, m)))
            if x.dostupny() and not os.path.exists(os.path.join(x.tessdata, 'osd.traineddata')):
                out.append((f'Tesseract {m}: model natočení', False, f'osd.traineddata z https://github.com/tesseract-ocr/tessdata_fast ulož do {x.tessdata}'))
        ok = _ocr.RapidOcr(t).dostupny()
        out.append(('RapidOCR', ok, '' if ok else 'nepovinné (pip install rapidocr==3.10.1 onnxruntime); bez něj víc skenů „nepřečteno“'))
    res = res or velky_beh.RES
    out.append(('Seznam firem RES (jen pro NACE)', os.path.exists(res), res if os.path.exists(res) else f'{res} není; stáhnout z {RES_URL}, cesta přes --res'))
    return out


RES_URL = 'https://opendata.csu.gov.cz/soubory/od/od_org03/res_data.csv'
SEKUND_ROK = dict(fast=1, standard=110, audited=110)  # průměr na firmu a rok: fast 40 firem; standard obor NACE 75 (552 firem, 8 let, 865 s/firma)


def firmy_oboru(nace, res, od, **k):
    """velky_beh.seznam_ico nad předvybranými řádky: soubor RES má 545 MB a csv ho čte minuty, regex nad mmap sekundy.
    Předvýběr je jen hrubý (řádek někde obsahuje kód z téhož oddílu), rozhoduje seznam_ico."""
    import mmap
    from justice_ucetni import velky_beh
    kody = nace[:2] + r'\d{0,4}'  # celý oddíl: seznam_ico pozná, jestli kratší kód firmy obor určuje
    vz = re.compile(rf'[,;"](?:{kody})[ ]*[",;\r\n]'.encode())
    with open(res, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m, tempfile.TemporaryDirectory() as t:
        maly = os.path.join(t, 'res.csv'); poz = m.find(b'\n') + 1
        with open(maly, 'wb') as g:
            g.write(m[:poz])
            while (x := vz.search(m, max(poz - 1, 0))):
                if x.start() < poz and x.end() <= poz: break
                z = m.rfind(b'\n', 0, x.start() + 1) + 1; e = m.find(b'\n', max(x.end() - 1, z)); e = len(m) if e < 0 else e + 1
                g.write(m[z:e]); poz = e
        return velky_beh.seznam_ico(nace, maly, od, **k)


def lokalne(argv):
    """Lokální běh (skill): python actor_main.py --ico … | --nace … --vystup <dir>. Navazuje po přerušení, výstup CSV."""
    import argparse, json, random, sys, time
    sys.stdout.reconfigure(encoding='utf-8')
    letos = time.localtime().tm_year
    ap = argparse.ArgumentParser(description='Účetní závěrky ze Sbírky listin: čtení, kontrola, CSV výstup')
    v = ap.add_mutually_exclusive_group()
    v.add_argument('--ico', nargs='+', help='IČO firem'); v.add_argument('--nace', help='kód CZ-NACE 2025 bez tečky (750, 6812)')
    v.add_argument('--kontrola', action='store_true', help='jen vypíše, co na počítači chybí')
    ap.add_argument('--od', type=int, default=letos - 5); ap.add_argument('--do', type=int, default=letos - 1)
    ap.add_argument('--mode', default='standard', choices=['fast', 'standard', 'audited']); ap.add_argument('--vystup')
    ap.add_argument('--data', help='složka s listinami (<data>/sl/<IČO>); výchozí <vystup>/data; s --kontrola vypíše, co se z ní přečte')
    ap.add_argument('--ocr-cache', help='výchozí <vystup>/ocr')
    ap.add_argument('--limit', type=int, default=0, help='NACE: jen náhodný vzorek N firem (pevný seed)')
    ap.add_argument('--nace-stare', action='store_true', help='NACE: kód je ze starého třídění (sloupec NACE místo NACE2025)')
    ap.add_argument('--nace-neuplne', action='store_true', help='NACE: přidat i firmy, u kterých RES zná jen kratší kód (68), který obor neurčuje')
    ap.add_argument('--res', help='res_data.csv z ČSÚ (RES)'); ap.add_argument('--seznam', action='store_true', help='jen počet firem a odhad času')
    a = ap.parse_args(argv)
    if a.kontrola:
        k = kontrola(a.res) + (kontrola_dat(a.data) if a.data else [])
        for co, ok, d in k: print(('OK    ' if ok else 'CHYBÍ ') + co + (f' – {d}' if d else ''))
        return 0 if all(ok for co, ok, _ in k if co.startswith(('Poppler', 'Tesseract'))) else 1
    if not a.ico and not a.nace: ap.error('zadej --ico nebo --nace')
    if a.od > a.do: ap.error('--od je větší než --do')
    firmy, chybne = [], []
    if a.nace:
        from justice_ucetni import velky_beh
        res = a.res or velky_beh.RES
        nace = re.sub(r'\D', '', a.nace)
        if len(nace) < 2: ap.error('--nace: aspoň dvě číslice')
        if not os.path.exists(res): ap.error(f'chybí seznam firem RES: {res}. Stáhnout z {RES_URL} a předat přes --res')
        info = {}; firmy = firmy_oboru(nace, res, a.od, stare=a.nace_stare, neuplne=a.nace_neuplne, info=info); celkem = len(firmy)
        print(f"NACE {nace} podle {'starého třídění' if a.nace_stare else 'NACE 2025'}: {celkem} firem"
              + (f", z toho {info['stara_klasifikace']} zaniklých bez nového kódu podle starého" if info['stara_klasifikace'] else '')
              + (f"; dalších {info['neuplny_kod']} firem má v RES jen kratší kód, obor z něj nejde určit, vynechány (--nace-neuplne je přidá)" if info['neuplny_kod'] else ''))
        if a.limit and a.limit < celkem:
            firmy = [dict(f, vzorek_z=celkem) for f in sorted(random.Random(velky_beh.SEED).sample(firmy, a.limit), key=lambda f: f['ico'])]
        icos = [f['ico'] for f in firmy]
    else:
        icos, chybne = nacti_icos(dict(icos=a.ico))
        for c in chybne: print('CHYBA', c['ico'], c['chyba'])
    print(f'firem {len(icos)}, roky {a.od}–{a.do}, režim {a.mode}, hrubý odhad {max(1, round(len(icos) * (a.do - a.od + 1) * SEKUND_ROK[a.mode] / 60))} min')
    if a.seznam: return 0
    if not icos: print('Žádná firma ke zpracování.'); return 1
    if not a.vystup: ap.error('chybí --vystup')
    os.makedirs(os.path.join(a.vystup, 'firmy'), exist_ok=True)
    par, pf = dict(od=a.od, do=a.do, mode=a.mode), os.path.join(a.vystup, 'parametry.json')
    if os.path.exists(pf):
        with open(pf, encoding='utf-8') as f: stare = json.load(f)
        if stare != par: ap.error(f've složce {a.vystup} je výstup s jinými parametry ({stare}) – použij jinou --vystup')
    with open(pf, 'w', encoding='utf-8') as f: json.dump(par, f)
    ocr = ocr_zdroje(a.mode, a.ocr_cache or os.path.join(a.vystup, 'ocr'))
    cesta = lambda ico: os.path.join(a.vystup, 'firmy', f'{ico}.json')
    hotove = {i for i in icos if os.path.exists(cesta(i))}
    if hotove: print(f'navazuji: {len(hotove)} firem už hotovo')
    t0, n = time.time(), [len(hotove)]

    def po_firme(f):
        for c in f['chyby']: print('CHYBA', c['ico'], c['chyba'])
        if not f['ico']: return
        n[0] += 1
        prec = _precteno(f['souhrn'])
        # chyba nebo chybějící soubory: výsledek jde do výstupu, ale příští spuštění firmu zkusí znovu
        znovu = bool(f['chyby']) or any(str(u.get('stav_vzz', '')).startswith('nestaženo') and 'nenalezen v OR' not in u['stav_vzz'] for u in f['uplnost'])
        docasne[f['ico']] = f
        if not znovu:
            with open(cesta(f['ico']) + '.tmp', 'w', encoding='utf-8') as fh: json.dump(f, fh, ensure_ascii=False)
            os.replace(cesta(f['ico']) + '.tmp', cesta(f['ico']))
        print(f"{n[0]}/{len(icos)} {f['ico']} let s čísly {prec}/{a.do - a.od + 1}, {time.time() - t0:.0f} s", flush=True)
    docasne = {}
    data = os.path.abspath(a.data or os.path.join(a.vystup, 'data'))
    st = JenStazene(os.path.join(data, 'sl'), listiny.CHYBI)
    out = zpracuj(dict(icos=icos, yearFrom=a.od, yearTo=a.do, mode=a.mode), a.vystup, ocr, st, print, po_firme, hotove, koren=data)
    S, R, U, F = [], [], [], []
    for ico in icos:
        f = docasne.get(ico)
        if f is None and os.path.exists(cesta(ico)):
            with open(cesta(ico), encoding='utf-8') as fh: f = json.load(fh)
        if f: S += f['souhrn']; R += f['radky']; U += f['uplnost']; F += f['fronta']
    w = lambda n_, rows, cols: vystup.zapis(os.path.join(a.vystup, n_), rows, cols)
    w('souhrn.csv', S, _souhrn.SLOUPCE); w('radky.csv', R, vystup.SLOUPCE_RADKY); w('uplnost.csv', U, vystup.SLOUPCE_UPLNOST)
    w('chyby.csv', chybne + out['chyby'], ['ico', 'chyba'])
    if firmy: w('firmy.csv', firmy, list(firmy[0]))
    if a.mode == 'audited': w('vision_fronta.csv', F, ['ico', 'rok', 'co', 'stav', 'soubor', 'jistota'])
    chybi = [u for u in U if not (str(u.get('stav_vzz', '')).startswith('přečteno') and str(u.get('stav_roz', '')).startswith('přečteno'))]
    # podrobný řádek (klíč UB21 …) s nízkou jistotou ještě neznamená nejistý výkaz
    nizka = {(r['ico'], r['rok'], r['vykaz']) for r in R if r.get('jistota') == 'nizka' and r.get('varianta') == 'hlavní'
             and not re.fullmatch(r'U[A-Z]\d+', r.get('klic') or '')}
    print(f'HOTOVO: firem {len({u["ico"] for u in U})}/{len(icos)}, let s čísly {_precteno(S)}, řádků {len(R)}, let s něčím nepřečteným nebo chybějícím {len(chybi)}'
          f' (uplnost.csv), s nízkou jistotou {len(nizka)} výkazů')
    return 0


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1: sys.exit(lokalne(sys.argv[1:]))
    sys.exit(lokalne(['--help']))

"""Vlastníci firem z veřejného API ARES (veřejný rejstřík): současní i vymazaní společníci, rok narození, data zápisů.
python vlastnici.py --firmy <firmy.csv> --vystup <dir>     (navazuje, hotové firmy přeskočí)
Vznikne <dir>/vlastnici_stav.csv (firma × stav) a <dir>/vlastnici_zapisy.csv (1 řádek = 1 zápis společníka).
Jména, adresy ani celá data narození se neukládají: osoba = klíč z náhodné soli (<dir>/sul.txt), z data narození jen rok.
I tak jde o pracovní data o lidech: nezveřejňovat, po dokončení přehledu smazat. Do zprávy jdou jen souhrny."""
import argparse, csv, hashlib, hmac, json, os, secrets, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

URL = 'https://ares.gov.cz/ekonomicke-subjekty-v-be/rest/ekonomicke-subjekty-vr/'
STAV = ['ico', 'stav', 'vznik', 'stazeno']
ZAPIS = ['ico', 'typ', 'klic', 'osoba', 'rok_narozeni', 'zapsano', 'vymazano']


def stahni(ico, brzda):
    """JSON firmy, {} = v rejstříku není, None = chyba. Nejvýš 4 dotazy za sekundu."""
    for pokus in range(4):
        with brzda['zamek']:
            cekat = max(0, brzda['dalsi'] - time.time()); brzda['dalsi'] = max(time.time(), brzda['dalsi']) + .25
        time.sleep(cekat)
        try:
            q = urllib.request.Request(URL + ico, headers={'User-Agent': 'prehled-oboru (automat)', 'Accept': 'application/json'})
            return json.loads(urllib.request.urlopen(q, timeout=30).read())
        except urllib.error.HTTPError as e:
            if e.code == 404: return {}
            if e.code == 403: return None                  # zákaz se neobchází
            time.sleep(5 * (pokus + 1))
        except (OSError, ValueError):
            time.sleep(3 * (pokus + 1))
    return None


def zapisy(ico, d, sul):
    """(stav, datum vzniku, řádky zápisů) z odpovědi ARES."""
    h = lambda p, *x: p + hmac.new(sul, '|'.join(str(v or '') for v in x).lower().encode(), hashlib.sha256).hexdigest()[:12]
    zs = [z for z in d.get('zaznamy', []) if z.get('primarniZaznam', True)] or d.get('zaznamy', [])
    if not zs: return 'v rejstříku nenalezeno', '', []
    z, out = zs[0], []
    for organ in (z.get('spolecnici') or []) + (z.get('akcionari') or []):
        for s in organ.get('spolecnik', []) + organ.get('akcionar', []) + organ.get('clenoveOrganu', []):
            o = s.get('osoba') or s
            r = dict(ico=ico, rok_narozeni='', zapsano=s.get('datumZapisu') or o.get('datumZapisu') or '',
                     vymazano=s.get('datumVymazu') or o.get('datumVymazu') or organ.get('datumVymazu') or '')
            if o.get('fyzickaOsoba'):
                f = o['fyzickaOsoba']; nar = f.get('datumNarozeni') or ''
                # klic = celé jméno a datum (spojení napříč firmami); osoba = křestní jméno a datum (změna příjmení není nový vlastník)
                r.update(typ='FO', klic=h('FO-', f.get('jmeno'), f.get('prijmeni'), nar), osoba=h('FO-', f.get('jmeno'), nar), rok_narozeni=nar[:4])
            elif o.get('pravnickaOsoba'):
                p = o['pravnickaOsoba']; k = p.get('ico') and 'PO-' + p['ico'] or h('PO-', p.get('obchodniJmeno') or p.get('nazev'))
                r.update(typ='PO', klic=k, osoba=k)
            else: continue
            out.append(r)
    ziji = [r for r in out if not r['vymazano']]
    return ('ok' if ziji else 'vlastník nezapsán'), str(z.get('datumZapisu') or ''), out


def cti(p):
    return list(csv.DictReader(open(p, encoding='utf-8-sig'), delimiter=';')) if os.path.exists(p) else []


def zapis(p, cols, rows):
    with open(p + '.tmp', 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, cols, delimiter=';'); w.writeheader(); w.writerows(rows)
    os.replace(p + '.tmp', p)


def main(argv=None, stahovac=stahni):
    a = argparse.ArgumentParser(); a.add_argument('--firmy', required=True); a.add_argument('--vystup', required=True); a = a.parse_args(argv)
    os.makedirs(a.vystup, exist_ok=True); ps, pz, pk = (os.path.join(a.vystup, x) for x in ('vlastnici_stav.csv', 'vlastnici_zapisy.csv', 'sul.txt'))
    if not os.path.exists(pk): open(pk, 'w').write(secrets.token_hex(32))
    sul = bytes.fromhex(open(pk).read().strip())
    icos = [r['ico'].zfill(8) for r in cti(a.firmy)]
    stav = {r['ico']: r for r in cti(ps) if r['stav'] != 'chyba stažení'}
    rad = [r for r in cti(pz) if r['ico'] in stav]
    brzda = dict(zamek=threading.Lock(), dalsi=0.0)
    def uloz(): zapis(ps, STAV, [stav[i] for i in icos if i in stav]); zapis(pz, ZAPIS, rad)
    zbyva = [i for i in icos if i not in stav]
    with ThreadPoolExecutor(4) as ex:
        for n, (i, d) in enumerate(zip(zbyva, ex.map(lambda i: stahovac(i, brzda), zbyva)), 1):
            s, v, z = ('chyba stažení', '', []) if d is None else zapisy(i, d, sul)
            stav[i] = dict(ico=i, stav=s, vznik=v, stazeno=time.strftime('%Y-%m-%d')); rad += z
            if n % 200 == 0: uloz(); print(n, 'z', len(zbyva), flush=True)
    uloz()
    poc = {}
    for r in stav.values(): poc[r['stav']] = poc.get(r['stav'], 0) + 1
    print(poc); return 1 if poc.get('chyba stažení') else 0


if __name__ == '__main__': raise SystemExit(main())

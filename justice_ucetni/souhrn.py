"""Souhrn ukazatelů pro uživatele (1 řádek = IČO × rok): odvozeno z radky.csv (jen entita jednotlivá, varianta hlavní).
Každý ukazatel má hodnotu, jistotu (nejnižší ze složek) a zdroj; chybějící složka = prázdná hodnota + důvod, nikdy nula.
Odvozené: tržby = I + II (účelové členění: U_I); EBITDA = provozní VH + úpravy hodnot DNM a DHM (E1; když E1 chybí, E s poznámkou);
EBITDA marže = EBITDA / tržby; čistý dluh se nepočítá (úvěry nejsou ve zkrácené rozvaze)."""
import re
from collections import Counter, defaultdict
from .financovani import CASTI, SKUPINY, rozpis

PORADI = ['nizka', 'stredni', 'vysoka']
UKAZATELE = [
    ('trzby', ['I', 'II'], 'VZZ', 'součet'), ('provozni_vh', ['P'], 'VZZ', None), ('odpisy', ['E1'], 'VZZ', None),
    ('ebitda', ['P', 'E1'], 'VZZ', 'součet'), ('vh_pred_zdanenim', ['PRED'], 'VZZ', None), ('cisty_zisk', ['VH'], 'VZZ', None),
    ('aktiva', ['AKT'], 'ROZ', None), ('vlastni_kapital', ['VK'], 'ROZ', None), ('cizi_zdroje', ['CIZ'], 'ROZ', None),
    ('zavazky', ['ZAV'], 'ROZ', None), ('penezni_prostredky', ['PENIZE'], 'ROZ', None), ('stala_aktiva', ['B_STALA'], 'ROZ', None),
    ('obezna_aktiva', ['C_OBEZNA'], 'ROZ', None), ('zakladni_kapital', ['ZK'], 'ROZ', None),
]
UKAZATELE += [('prodej_majetku', ['UB21'], 'VZZ', None), ('nakladove_uroky', ['UB43'], 'VZZ', None)]
FINANCOVANI = ['bankovni_uvery', 'zavazky_spriznene', 'zavazky_spolecnici', 'prijate_zalohy']  # z podrobné rozvahy; prázdné = rozvaha rozpis nemá
PRAH_PRODEJ = 0.10  # III.1 nad 10 % tržeb: EBITDA nese zisk z prodeje majetku, který v tržbách není
SLOUPCE = ['ico', 'rok'] + [f'{u}{s}' for u in [x[0] for x in UKAZATELE] + FINANCOVANI for s in ('', '_jistota')] + ['ebitda_marze', 'zdroj_vzz', 'zdroj_roz', 'poznamka', 'zdroj_odlisny']
DO_POZNAMKY = ('ROZPOR', 'NEVĚROHODNÉ', 'SKOK', 'VLASTNÍ VÝKAZ ROKU')  # začátky kontrol, které patří i do poznámky souhrnu


def zdroj_radku(r):
    """„PDF-OCR sl/…/2021_4_0.pdf s.4,5“; XML strany nemá."""
    return f"{r['zdroj']} {r['soubor']}" + (f" s.{r['strana']}" if r.get('strana') else '')


def _hlavni_zdroj(rows, vyk):
    """Zdroj většiny řádků výkazu; jednotlivé řádky můžou být převzaté z výkazu t+1 nebo z původní závěrky."""
    z = Counter(zdroj_radku(r) for (v, _), r in rows.items() if v == vyk)
    return z.most_common(1)[0][0] if z else ''


def _odlisne(pouzite, hlavni):
    """Ukazatele, jejichž číslo (nebo složka) není ze zdroje uvedeného ve zdroj_vzz / zdroj_roz."""
    out = defaultdict(list)
    for nazev, (vyk, slozky) in pouzite.items():
        z = list(dict.fromkeys(zdroj_radku(s) + (' (minulé období výkazu t+1)' if str(s.get('obdobi_ve_zdroji', '')).startswith('minulé') else '') for s in slozky))
        if any(zdroj_radku(s) != hlavni[vyk] for s in slozky): out[' + '.join(z)].append(nazev)
    return ' | '.join(f"{', '.join(n)}: {z}" for z, n in out.items())


def _varovani(rows, pouzite):
    """Rozpory a důvody z kontrol řádků. Co platí pro všechny použité řádky výkazu, je jednou za výkaz; ostatní se jménem ukazatele."""
    out = []
    for vyk, jmeno in (('VZZ', 'výsledovka'), ('ROZ', 'rozvaha')):
        kde = {n: s for n, (v, s) in pouzite.items() if v == vyk}; texty = defaultdict(list); videne = {r['klic'] for s in kde.values() for r in s}
        vsechny = {r['klic']: [t for t in str(r.get('kontroly') or '').split(' | ') if t.startswith(DO_POZNAMKY)] for (v, _), r in rows.items() if v == vyk}
        for n, s in kde.items():
            for t in dict.fromkeys(t for r in s for t in vsechny[r['klic']]): texty[t].append(n)
        for t, n in texty.items(): out.append((jmeno if len(n) == len(kde) else ', '.join(n)) + ': ' + t)
        dalsi = sum(1 for k, x in vsechny.items() if k not in videne and any(t not in texty for t in x))
        if dalsi: out.append(f'{jmeno}: rozpor nebo varování ještě u {dalsi} podrobných řádků, viz kontroly v radky.csv')
    return out


def souhrn(radky, uplnost):
    by = defaultdict(dict)
    for r in radky:
        if r.get('entita', 'jednotlivá') != 'jednotlivá' or r.get('varianta', 'hlavní') != 'hlavní': continue
        by[(r['ico'], int(r['rok']))][(r['vykaz'], r['klic'])] = r
    upl = {(u['ico'], int(u['rok'])): u for u in uplnost}
    out = []
    for key in sorted(set(by) | set(upl)):
        rows = by.get(key, {}); u = upl.get(key, {})
        row = dict(ico=key[0], rok=key[1]); pozn = []; pouzite = {}
        for nazev, klice, vyk, op in UKAZATELE:
            kl = list(klice)
            if nazev in ('odpisy', 'ebitda') and (vyk, 'E1') not in rows and (vyk, 'E') in rows:
                kl = [k if k != 'E1' else 'E' for k in kl]
                if nazev == 'ebitda': pozn.append('EBITDA s úpravami hodnot celkem (E), E.1 nevykázáno')
            if nazev == 'trzby' and (vyk, 'I') in rows and (vyk, 'II') not in rows:
                kl = ['I']  # tržby za zboží neuvedeny = řádek ve výkazu není (vydá se jen to, co výkaz obsahuje)
            if nazev == 'trzby' and (vyk, 'U_I') in rows and (vyk, 'I') not in rows:
                kl = ['U_I']  # účelové členění: I = tržby z prodeje výrobků, zboží a služeb (odpisy / EBITDA ve výkazu nejsou)
                pozn.append('VZZ v účelovém členění (EBITDA nelze, odpisy výkaz neuvádí)')
            slozky = [rows.get((vyk, k)) for k in kl]
            if all(slozky):
                pouzite[nazev] = (vyk, slozky)
                row[nazev] = sum(int(s['hodnota_tis']) for s in slozky)
                row[nazev + '_jistota'] = min((s['jistota'] for s in slozky), key=lambda j: PORADI.index(j) if j in PORADI else 0)
            else:
                row[nazev] = ''; row[nazev + '_jistota'] = ''
        if row['cisty_zisk'] == '' and any(v == 'VZZ' for v, _ in rows):  # katalog 141
            m = re.search(r'chybí VH \((.*)\)$', u.get('stav_vzz', ''))
            pozn.append('čistý zisk nepřečten' + (f' – {m.group(1)}' if m else ''))
        if row['aktiva'] == '' and ('ROZ', 'PAS') in rows:  # katalog 100: vydána jen pasiva
            pozn.append(next((p for p in rows[('ROZ', 'PAS')].get('poznamka', '').split(' | ') if p.startswith('aktiva nepřečtena')),
                             'aktiva nepřečtena'))
        if row.get('ebitda') not in ('', None) and row.get('trzby') not in ('', None, 0):
            row['ebitda_marze'] = round(row['ebitda'] / row['trzby'], 4)
        else:
            row['ebitda_marze'] = ''
        if row['prodej_majetku'] != '' and row['trzby'] != '' and row['prodej_majetku'] > PRAH_PRODEJ * max(row['trzby'], 0):
            pozn.append(f"MARŽE ZKRESLENÁ: prodej dlouhodobého majetku (III.1) {row['prodej_majetku']} není v tržbách ({row['trzby']}), EBITDA ale zisk z něj obsahuje – marži nepoužívat"
                        if row['ebitda_marze'] != '' else f"prodej dlouhodobého majetku (III.1) {row['prodej_majetku']} není v tržbách ({row['trzby']})")
        fin, _ = rozpis(lambda k: int(rows[('ROZ', k)]['hodnota_tis']) if ('ROZ', k) in rows else None)
        for n in FINANCOVANI:
            row[n], row[n + '_jistota'] = '', ''
            if fin[n] is None: continue
            slozky = [rows[('ROZ', k)] for k in ('ZAV', *CASTI, *(f'UD{x}' for x in SKUPINY[n])) if ('ROZ', k) in rows]
            row[n] = fin[n]; row[n + '_jistota'] = min((s['jistota'] for s in slozky), key=lambda j: PORADI.index(j) if j in PORADI else 0, default='')
        hlavni = {v: _hlavni_zdroj(rows, v) for v in ('VZZ', 'ROZ')}
        row['zdroj_vzz'] = hlavni['VZZ'] or u.get('stav_vzz', '')
        row['zdroj_roz'] = hlavni['ROZ'] or u.get('stav_roz', '')
        row['zdroj_odlisny'] = _odlisne(pouzite, hlavni)
        row['poznamka'] = ' | '.join(pozn + _varovani(rows, pouzite))
        out.append(row)
    return out

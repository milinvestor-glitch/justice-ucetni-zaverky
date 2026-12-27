"""XML účetní závěrky Finanční správy (příloha podání ve Sbírce listin). Strojová pravda, ale také se validuje
(UK Companies House i SEC upozorňují, že strukturovaná data podavatelů mají chyby; vyskytují se XML se
zaokrouhlením ±1–2 a XML, kde nesedí identita).

Struktura: <VetaD d_uv="31.12.2022" uv_rozsah_rozv="Z" uv_rozsah_vzz="P" uv_vyhl="500" zdobd_od=…/>
           <VetaUA c_radku kc_brutto kc_korekce kc_netto kc_netto_min/>   aktiva
           <VetaUD c_radku kc_sled kc_min/>                                pasiva
           <VetaUB c_radku kc_sled kc_min/>                                VZZ (druhové členění)
           <VetaUE c_radku kc_sled kc_min/>                                VZZ v účelovém členění (řádky 1–34)
Hodnoty jsou v tis. Kč (formulář FS).
"""
import re


def _atr(e, name):
    m = re.search(name + r'="(-?\d+)"', e)
    return int(m.group(1)) if m else None


def parse(text):
    """Vrátí dict nebo None (není to UcetniZaverka)."""
    if '<UcetniZaverka' not in text: return None
    hd = re.search(r'<VetaD [^>]*>', text)
    hd = hd.group(0) if hd else ''
    g = lambda a: (re.search(a + r'="([^"]*)"', hd) or [None, ''])[1]
    m = re.search(r'\d+\.\d+\.(\d{4})', g('d_uv'))
    out = dict(rok=int(m.group(1)) if m else None, d_uv=g('d_uv'), obdobi_od=g('zdobd_od'), vyhlaska=g('uv_vyhl'),
               rozsah=g('uv_rozsah'), uz_rad=g('uz_rad'), rozsah_rozv=g('uv_rozsah_rozv'), rozsah_vzz=g('uv_rozsah_vzz'),
               UA={'cur': {}, 'pri': {}, 'brutto': {}, 'korekce': {}}, UD={'cur': {}, 'pri': {}}, UB={'cur': {}, 'pri': {}}, UE={'cur': {}, 'pri': {}})
    for tag, cur, pri in (('UA', 'kc_netto', 'kc_netto_min'), ('UD', 'kc_sled', 'kc_min'), ('UB', 'kc_sled', 'kc_min'), ('UE', 'kc_sled', 'kc_min')):
        for e in re.findall(r'<Veta%s [^>]*>' % tag, text):
            r = _atr(e, 'c_radku')
            if r is None: continue
            v = _atr(e, cur)
            if v is None and tag == 'UD': v = _atr(e, 'kc_netto')
            if v is not None: out[tag]['cur'][r] = v
            p = _atr(e, pri)
            if p is not None: out[tag]['pri'][r] = p
            if tag == 'UA':
                for a, k in (('kc_brutto', 'brutto'), ('kc_korekce', 'korekce')):
                    x = _atr(e, a)
                    if x is not None: out['UA'][k][r] = x
    out['ma_vzz'] = bool(out['UB']['cur'] or out['UE']['cur'])
    out['vzz_cleneni'] = 'druhove' if out['UB']['cur'] or out['UB']['pri'] else ('ucelove' if out['UE']['cur'] or out['UE']['pri'] else '')
    out['ma_rozvahu'] = bool(out['UA']['cur'] or out['UD']['cur'])
    return out


def nacti(cesta):
    return parse(open(cesta, encoding='utf-8', errors='replace').read())

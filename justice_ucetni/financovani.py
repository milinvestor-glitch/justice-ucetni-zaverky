"""Kdo firmu financuje: závazky podle věřitele z podrobné rozvahy (C.I a C.II pasiv).
Chybějící řádek je nula, jen když to dokazuje součet: ostatní řádky dají nadřazený součet, nebo je nadřazený součet nula. Jinak None (nevíme)."""

SKUPINY = dict(bankovni_uvery=(35, 50), zavazky_spriznene=(39, 40, 54, 55), zavazky_spolecnici=(43, 57), prijate_zalohy=(36, 51),
               dluhopisy=(32, 47), obchodni=(37, 52), smenky_vypomoci=(38, 53, 58))
CASTI = {'ZAV_DL': (32, 35, 36, 37, 38, 39, 40, 41, 42), 'ZAV_KR': (47, 50, 51, 52, 53, 54, 55, 56)}   # C.I a C.II
DILCI = {42: (43, 44, 45), 56: (57, 58, 59, 60, 61, 62, 63)}                                           # „Závazky ostatní“
TOLERANCE = 2


def _dopln(h, nadrazeny, radky):
    """Prázdné řádky → 0, když nadřazený součet vychází z těch vyplněných."""
    if nadrazeny is None: return
    znam = [h[n] for n in radky if h.get(n) is not None]
    if abs(sum(znam) - nadrazeny) <= TOLERANCE and (znam or nadrazeny == 0):
        for n in radky:
            if h.get(n) is None: h[n] = 0


def rozpis(g):
    """g(klic) → hodnota řádku rozvahy nebo None. Vrací (dict skupina → součet | None, je rozpis závazků úplný?)."""
    h = {n: g(f'UD{n}') for x in (*CASTI.values(), *DILCI.values()) for n in x}
    z, cast = g('ZAV'), {k: g(k) for k in CASTI}
    if z == 0: cast = {k: 0 if v is None else v for k, v in cast.items()}
    for k, jina in (('ZAV_DL', 'ZAV_KR'), ('ZAV_KR', 'ZAV_DL')):   # jedna část dá celé závazky → druhá je nula
        if z is not None and cast[k] is None and cast[jina] is not None and abs(z - cast[jina]) <= TOLERANCE: cast[k] = 0
    for k, radky in CASTI.items(): _dopln(h, cast[k], radky)
    for n, radky in DILCI.items(): _dopln(h, h[n], radky)
    ven = {s: sum(h[n] for n in ns) if all(h[n] is not None for n in ns) else None for s, ns in SKUPINY.items()}
    return ven, z is not None and all(v is not None for v in ven.values())

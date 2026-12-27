"""Vstupy: rozložení složek se staženými podáními.

Rozložení (obecné pro libovolný obor):
  <koren>/<zdroj>/<ICO>/index.json   {"ico", "docs": [{"rok", "popis", "soubory": [...]}]}
  <koren>/<zdroj>/<ICO>/<soubor>     PDF / XML / ZIP
Bez index.json se rok bere z názvů souborů (listiny.index_ze_souboru).
Víc zdrojových složek (např. sl = novější, sl_old = starší podání) se sloučí.
"""
import os
from . import listiny


def podani_firmy(koren, ico, zdroje=('sl', 'sl_old')):
    out = []
    for z in zdroje:
        d = os.path.join(koren, z, ico)
        idx = listiny.nacti_index(d)
        if idx is None: continue
        for x in idx.get('docs', []):
            soubory = [os.path.join(d, s) for s in x.get('soubory', []) if os.path.exists(os.path.join(d, s))]
            if soubory and x.get('rok'):
                out.append(dict(rok=int(x['rok']), popis=x.get('popis', ''), soubory=soubory, datum=x.get('datum', '')))
    return out



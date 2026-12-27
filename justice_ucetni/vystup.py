"""Zápis výstupů: CSV se středníkem, utf-8-sig (Excel v české lokalizaci), deterministické pořadí (idempotence)."""
import csv

SLOUPCE_RADKY = ['ico', 'rok', 'entita', 'vykaz', 'varianta', 'radek', 'klic', 'popis', 'hodnota_tis', 'vzorec', 'obdobi_ve_zdroji', 'zdroj',
                 'soubor', 'strana', 'metoda', 'jednotky_zdroje', 'jistota', 'kontroly', 'poznamka']
SLOUPCE_UPLNOST = ['ico', 'rok', 'stav_vzz', 'jistota_vzz', 'soubor_vzz', 'stav_roz', 'jistota_roz', 'soubor_roz', 'konsolidace', 'radky_vzz', 'radky_roz', 'neprectene_soubory']


def zapis(cesta, rows, cols):
    rows = sorted(rows, key=lambda r: tuple(str(r.get(c, '')) for c in cols[:6]))
    with open(cesta, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, cols, delimiter=';', extrasaction='ignore', lineterminator='\n')
        w.writeheader(); w.writerows(rows)


def nacti(cesta):
    return list(csv.DictReader(open(cesta, encoding='utf-8-sig'), delimiter=';'))

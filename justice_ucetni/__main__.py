"""CLI: python -I -m justice_ucetni <koren_dat> <vystup_dir> [--ico 12345678 ...] [--rezim fast|standard|audited]
          [--ocr-mapa mapa.json --ocr-koren dir]  (hotové OCR TSV)  [--windows-ocr cache_dir]

fast      = jen XML + textová vrstva (bez OCR)
standard  = + OCR stran bez textu / s nekvalitním textem
audited   = standard + fronta úloh pro vision (vše s jistotou „nizka“ a vše „nepřečteno“) v vision_fronta.csv
"""
import argparse, json, os, sys
from . import pipeline, vstupy, vystup, souhrn as _souhrn, ocr as _ocr


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('koren'); ap.add_argument('vystup')
    ap.add_argument('--ico', nargs='*'); ap.add_argument('--rezim', default='standard', choices=['fast', 'standard', 'audited'])
    ap.add_argument('--zdroje', nargs='*', default=['sl', 'sl_old'])
    ap.add_argument('--ocr-mapa'); ap.add_argument('--ocr-koren'); ap.add_argument('--windows-ocr')
    ap.add_argument('--tesseract', help='cache adresář pro Tesseract OCR (druhý / jediný OCR, např. na Linuxu)')
    a = ap.parse_args(argv)
    ocr = None
    if a.rezim != 'fast':
        zdroje = []
        if a.ocr_mapa:
            m = json.load(open(a.ocr_mapa, encoding='utf-8'))
            zdroje.append(_ocr.MapaOcr(m, a.ocr_koren, klic=lambda p: os.path.relpath(p, a.koren).replace('\\', '/')))
        if a.windows_ocr: zdroje.append(_ocr.WindowsOcr(a.windows_ocr))
        ocr = [_ocr.Retez(*zdroje)] if zdroje else []
        if a.tesseract:
            # kaskáda tessdata_fast → tessdata_best (best jen když fast výkaz nepřečte): měřeno 2026-12-22 – těžká sada
            # 984 vs 991 hodnot (jen best), 0 špatných, ~2,5× levnější čas → výchozí pro Apify (Linux, bez Windows OCR)
            tf = _ocr.TesseractOcr(a.tesseract, model='fast'); tb = _ocr.TesseractOcr(a.tesseract)
            if tf.dostupny(): ocr.append(tf)
            if tb.dostupny(): ocr.append(tb)
            tr = _ocr.RapidOcr(a.tesseract)  # 3. OCR jen na obrázkové strany, kde Tesseract neprošel (balíček rapidocr volitelný)
            if tr.dostupny(): ocr.append(tr)
            if not (tf.dostupny() or tb.dostupny()): print('Tesseract nenalezen (JU_TESSERACT / JU_TESSDATA) – pokračuji bez něj')
        ocr = ocr or None
    icos = a.ico or sorted({d for z in a.zdroje if os.path.isdir(os.path.join(a.koren, z)) for d in os.listdir(os.path.join(a.koren, z))})
    os.makedirs(a.vystup, exist_ok=True)
    R, U, F = [], [], []
    for ico in icos:
        pod = vstupy.podani_firmy(a.koren, ico, a.zdroje)
        if not pod: continue
        r, u, _ = pipeline.zpracuj_firmu(ico, pod, ocr, a.koren)
        R += r; U += u
        if a.rezim == 'audited':
            F += [dict(ico=ico, rok=x['rok'], co=v, stav=x[f'stav_{v}'], soubor=x[f'soubor_{v}'], jistota=x[f'jistota_{v}'])
                  for x in u for v in ('vzz', 'roz') if x[f'stav_{v}'].startswith('nepřečteno') or x[f'jistota_{v}'] == 'nizka']
    vystup.zapis(os.path.join(a.vystup, 'radky.csv'), R, vystup.SLOUPCE_RADKY)
    vystup.zapis(os.path.join(a.vystup, 'uplnost.csv'), U, vystup.SLOUPCE_UPLNOST)
    vystup.zapis(os.path.join(a.vystup, 'souhrn.csv'), _souhrn.souhrn(R, U), _souhrn.SLOUPCE)
    if a.rezim == 'audited':
        vystup.zapis(os.path.join(a.vystup, 'vision_fronta.csv'), F, ['ico', 'rok', 'co', 'stav', 'soubor', 'jistota'])
    print(f'firem {len(icos)}, řádků {len(R)}, roků {len(U)}')


if __name__ == '__main__':
    main()

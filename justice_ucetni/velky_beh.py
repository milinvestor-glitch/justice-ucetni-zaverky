"""Velký běh: obor (CZ-NACE) → seznam IČO z RES (ČSÚ) → čtení listin z <vystup>/data/sl/<IČO>/ → výstup → report.
Navazuje po přerušení (hotove.jsonl). Firmy bez listin jsou v nestazeno.jsonl a v reportu, NEJSOU hotové.

python -u justice_ucetni/velky_beh.py --nace 750 --od 2018 --do 2025 --vystup <dir> [--zkouska 20] [--res <res_data.csv>]
python justice_ucetni/velky_beh.py --report <dir>
"""
import argparse, csv, json, os, random, re, sys, time
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# spuštěno jako skript: kořen balíčku místo složky justice_ucetni, aby její moduly (text, pdf, …) nezakryly cizí
sys.path[:] = [ROOT] + [p for p in sys.path if os.path.abspath(p or '.') != os.path.join(ROOT, 'justice_ucetni')]
RES = os.environ.get('JU_RES') or os.path.join(ROOT, 'data', 'res_data.csv')  # seznam firem ČSÚ; jinam přes --res
# právní formy s povinností zveřejnit závěrku: s.r.o., a.s., družstvo, v.o.s., k.s., o.p.s., ústav, nadace, nadační fond, SE
FORMY = {'112', '121', '205', '111', '113', '141', '161', '117', '118', '931'}
SEED = 20261223


def seznam_ico(nace, res, od=0, stare=False, neuplne=False, info=None):
    """Firmy oboru podle NACE 2025 (sloupec NACE2025; starší soubor RES bez něj: NACE). stare: starý sloupec NACE (CZ-NACE Rev. 2).
    Zaniklým firmám ČSÚ nový kód často nedoplnil → platí starý (nace_presnost „stara_klasifikace“).
    Firma s kratším kódem („75“) se bere, když pod ním v RES jiný obor není. Jinak (68 pod 68.12) obor neznáme: jen s neuplne, počet v info."""
    out, kody, kratke = [], set(), []; info = {} if info is None else info
    with open(res, encoding='utf-8', newline='') as f:
        for d in csv.DictReader(f):
            if not d['ICO'] or d['FORMA'] not in FORMY: continue
            # zaniklé firmy bereme, pokud zanikly až v období běhu (jinak survivorship bias; kontroly-ocr 2026-12-23)
            zan = re.search(r'(19|20)\d\d', d['DDATZAN'] or '')
            if zan and int(zan.group()) < od: continue
            stary = (d['NACE'] or '').strip(); k = stary if stare else (d.get('NACE2025') or '').strip()
            nahradni = not stare and not k; k = k or stary
            if k: kody.add(k)
            # RES má u části firem jen 2místný oddíl („75“): bereme i kratší kód, který je prefixem zadaného (139 vet. firem)
            if k and (k.startswith(nace) or (len(k) >= 2 and nace.startswith(k))):
                (out if k.startswith(nace) else kratke).append(dict(ico=d['ICO'].zfill(8), firma=d['FIRMA'], nace=k, forma=d['FORMA'], katpo=d['KATPO'],
                                nace_presnost='jen_oddil' if not k.startswith(nace) else 'stara_klasifikace' if nahradni and 'NACE2025' in d else 'presna', zanik=d['DDATZAN'] or ''))
    jednoznacny = lambda k: not any(c.startswith(k) and not c.startswith(nace) and not nace.startswith(c) for c in kody)
    ber = [r for r in kratke if neuplne or jednoznacny(r['nace'])]
    info.update(neuplny_kod=len(kratke) - len(ber), stara_klasifikace=sum(r['nace_presnost'] == 'stara_klasifikace' for r in out))
    out += ber
    return sorted(out, key=lambda r: r['ico'])


def _jl(path):
    return [json.loads(l) for l in open(path, encoding='utf-8')] if os.path.exists(path) else []


def beh(a):
    import actor_main
    from justice_ucetni.listiny import CHYBI
    os.makedirs(a.vystup, exist_ok=True)
    info = {}; firmy = seznam_ico(a.nace, a.res, a.od, stare=getattr(a, 'nace_stare', False), info=info)
    if info.get('neuplny_kod'): print(f"{info['neuplny_kod']} firem má v RES jen kratší kód, obor z něj nejde určit, vynechány")
    json.dump(dict(nace=a.nace, od=a.od, do=a.do, pocet_firem_res=len(firmy), **info, commit=os.environ.get('JU_COMMIT', ''),
                   start=time.strftime('%Y-%m-%d %H:%M:%S')), open(os.path.join(a.vystup, 'zadani.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    if a.zkouska:
        firmy = sorted(random.Random(SEED).sample(firmy, min(a.zkouska, len(firmy))), key=lambda r: r['ico'])
    with open(os.path.join(a.vystup, 'firmy.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, list(firmy[0]), delimiter=';'); w.writeheader(); w.writerows(firmy)
    # pořadí zpracování náhodné (pevný seed): přerušený běh je pak náhodný vzorek oboru, ne prvních N IČO
    firmy = firmy[:]; random.Random(SEED + 1).shuffle(firmy)
    hot = {h['ico'] for h in _jl(os.path.join(a.vystup, 'hotove.jsonl'))}
    ocr = actor_main.ocr_zdroje('standard', os.path.join(a.vystup, 'ocr'))
    log = open(os.path.join(a.vystup, 'log.txt'), 'a', encoding='utf-8')

    def L(*x):
        s = time.strftime('%H:%M:%S ') + ' '.join(map(str, x)); print(s, flush=True); log.write(s + '\n'); log.flush()

    L('START', len(firmy), 'firem,', len(hot), 'hotovo, OCR:', [o.nazev for o in ocr or []], 'procesů', a.procesy)
    from concurrent.futures import as_completed
    n = len(hot); zbyva = [fr for fr in firmy if fr['ico'] not in hot]; vypnuto = []
    if zbyva:
        with _EXEKUTOR(a.procesy, initializer=_init, initargs=(a.vystup,)) as ex:
            fut = {}

            def prevezmi(ft):
                nonlocal n
                fr = fut.pop(ft)
                if ft.cancelled(): return  # zrušená po zastavení: zůstává nehotová
                try: v, dt = ft.result()
                except Exception as e: L('CHYBA PROCESU', fr['ico'], str(e)[:200]); return
                if any(CHYBI in str(u.get('stav_vzz', '')) for u in v['uplnost']):
                    vypnuto.append(v); L('NESTAŽENO', fr['ico'], '–', CHYBI); return  # není hotová, příště se zkusí znovu
                zapis_firmu(a.vystup, fr['ico'], v, dt)
                hot.add(fr['ico']); n += 1
                L(f'{n}/{len(firmy)}', fr['ico'], f'{dt}s', 'řádků', len(v['radky']), 'roků', len({u.get("rok") for u in v['uplnost']}),
                  'chyby' if v['chyby'] else '')

            for fr in zbyva:
                idx = None
                fut[ex.submit(_firma, fr['ico'], a.od, a.do, a.vystup, idx)] = fr
                for ft in [f for f in fut if f.done()]: prevezmi(ft)
            for ft in as_completed(list(fut)): prevezmi(ft)
        with open(os.path.join(a.vystup, 'nestazeno.jsonl'), 'w', encoding='utf-8') as f:
            for v in vypnuto:
                for r in v['uplnost']: f.write(json.dumps(r, ensure_ascii=False) + '\n')
        if vypnuto: L(f'{len(vypnuto)} firem nestaženo – {CHYBI}; výčet v nestazeno.jsonl, nejsou zapsané jako hotové')
    L('HOTOVO')


def zapis_firmu(vystup, ico, v, dt):
    for k in ('souhrn', 'radky', 'uplnost', 'chyby'):
        with open(os.path.join(vystup, f'{k}.jsonl'), 'a', encoding='utf-8') as f:
            for r in v[k]: f.write(json.dumps(r, ensure_ascii=False) + '\n')
    with open(os.path.join(vystup, 'hotove.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(ico=ico, sekund=dt, radku=len(v['radky']), chyb=len(v['chyby'])), ensure_ascii=False) + '\n')


from concurrent.futures import ProcessPoolExecutor as _EXEKUTOR  # v testu se nahradí vlákny


_OCR = None


def _init(vystup):
    global _OCR
    import actor_main
    _OCR = actor_main.ocr_zdroje('standard', os.path.join(vystup, 'ocr'))


def _firma(ico, od, do, vystup, idx=None):
    import actor_main
    t0 = time.time()
    v = actor_main.zpracuj(dict(icos=[ico], yearFrom=od, yearTo=do, mode='standard', includeAllRows=True),
                           vystup, ocr=_OCR, log=lambda *x: None,
                           )
    return v, round(time.time() - t0, 1)


def report(d):
    hot, U, S, R, CH = (_jl(os.path.join(d, f'{k}.jsonl')) for k in ('hotove', 'uplnost', 'souhrn', 'radky', 'chyby'))
    ho = {h['ico'] for h in hot}
    U += [u for u in _jl(os.path.join(d, 'nestazeno.jsonl')) if u['ico'] not in ho]  # bez listin: firma nesmí z přehledu zmizet
    z = json.load(open(os.path.join(d, 'zadani.json'), encoding='utf-8'))
    out = [f"# Velký běh – NACE {z['nace']}, roky {z['od']}–{z['do']}", '',
           f"Firem v RES: {z['pocet_firem_res']}, zpracováno: {len(hot)}, čas celkem {sum(h['sekund'] for h in hot) / 3600:.1f} h, "
           f"medián {sorted(h['sekund'] for h in hot)[len(hot) // 2] if hot else 0} s/firma. Commit: {z.get('commit', '')}", '']
    for v in ('vzz', 'roz'):
        c = Counter((u.get(f'stav_{v}') or '').split(' – ')[0][:60] for u in U if u.get('rok') != '')
        out += [f'## Stav {v} (firma × rok)', ''] + [f'- {k or "(prázdné)"}: {n}' for k, n in c.most_common(15)] + ['']
    met = Counter((r.get('metoda') or '?').split(':')[0] for r in R if r.get('varianta', 'hlavní') == 'hlavní')
    out += ['## Řádky podle metody čtení', ''] + [f'- {k}: {n}' for k, n in met.most_common()] + ['']
    jis = Counter(r.get('jistota') for r in R)
    out += ['## Jistota řádků', ''] + [f'- {k}: {n}' for k, n in jis.most_common()] + ['']
    bez = Counter((u.get('stav_vzz') or '')[:80] for u in U if u.get('rok') == '')
    out += ['## Firmy bez období', ''] + [f'- {k}: {n}' for k, n in bez.most_common(10)] + ['']
    out += ['## Chyby', ''] + [f"- {c.get('ico')}: {c.get('chyba', '')[:150]}" for c in CH[:40]] + ['']
    ss = [s for s in S if s.get('trzby') not in ('', None) or s.get('aktiva') not in ('', None)]
    out += [f'Souhrn: {len(S)} firma×rok, s tržbami nebo aktivy {len(ss)}.']
    open(os.path.join(d, 'report.md'), 'w', encoding='utf-8').write('\n'.join(out) + '\n')
    from justice_ucetni import vystup as _v, souhrn as _s  # CSV
    _v.zapis(os.path.join(d, 'radky.csv'), R, _v.SLOUPCE_RADKY)
    _v.zapis(os.path.join(d, 'uplnost.csv'), U, _v.SLOUPCE_UPLNOST)
    _v.zapis(os.path.join(d, 'souhrn.csv'), S, _s.SLOUPCE)
    print('\n'.join(out))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser()
    p.add_argument('--nace', default='750'); p.add_argument('--od', type=int, default=2018); p.add_argument('--do', type=int, default=2025)
    p.add_argument('--vystup'); p.add_argument('--zkouska', type=int, default=0); p.add_argument('--res', default=RES)
    p.add_argument('--nace-stare', action='store_true', help='kód je ze starého třídění (sloupec NACE místo NACE2025)')
    p.add_argument('--report'); p.add_argument('--procesy', type=int, default=4)
    a = p.parse_args()
    if a.report: report(a.report)
    elif not a.vystup: p.error('chybí --vystup')
    elif not os.path.exists(a.res): p.error(f'chybí seznam firem RES: {a.res} (předat přes --res)')
    else: beh(a)


if __name__ == '__main__': sys.exit(main())

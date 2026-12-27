"""Grafy k přehledu oboru. Jen souhrny, žádné názvy firem. V každém grafu je počet firem a zdroj."""
import os
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker

MODRA, SVETLA, SEDA, INK, INK2, PLOCHA, MRIZKA = '#2a78d6', '#9ec5f4', '#c9c8c2', '#0b0b0b', '#52514e', '#fcfcfb', '#e6e5e0'
cz = lambda x, d=1: f'{x:.{d}f}'.replace('.', ',').replace('-', '−')


def _plocha(titulek, pod, v=4.6):
    f, a = plt.subplots(figsize=(9, v)); f.subplots_adjust(top=1 - .95 / v, bottom=.95 / v, left=.09, right=.97)
    f.text(.03, 1 - .36 / v, titulek, fontsize=14, weight='bold', color=INK); f.text(.03, 1 - .66 / v, pod, fontsize=10, color=INK2)
    for s in ('top', 'right', 'left'): a.spines[s].set_visible(False)
    a.spines['bottom'].set_color(SEDA); a.tick_params(length=0, colors=INK2, labelsize=10); a.set_axisbelow(True); return f, a


def _sloupce(a, x, y, barva=MODRA, popis=None):
    b = a.bar(range(len(x)), y, color=barva, width=.72); a.set_xticks(range(len(x)), x); a.set_yticks([])
    for i, v in enumerate(y): a.text(i, v + max(y or [1]) * .02, popis[i] if popis else str(v), ha='center', fontsize=10, color=INK)
    a.set_ylim(0, max(y or [1]) * 1.15 or 1); return b


def kresli(S, p, vystup):
    plt.rcParams.update({'font.family': ['Segoe UI', 'DejaVu Sans'] if os.name == 'nt' else 'DejaVu Sans', 'figure.facecolor': PLOCHA, 'axes.facecolor': PLOCHA, 'savefig.facecolor': PLOCHA})
    out, mn, obor = {}, p['min_n'], p['obor'] or 'NACE ' + p['nace']
    def uloz(f, n, zdroj='účetní závěrky ze Sbírky listin'):
        f.text(.03, .22 / f.get_figheight(), f'Zdroj: {zdroj}, vlastní zpracování. {obor}.', fontsize=8.5, color=INK2); f.savefig(os.path.join(vystup, f'graf_{n}.png'), dpi=160); plt.close(f); out[n] = f'graf_{n}.png'
    k, t, m = S['pokryti'], S['trzby'], S['marze']
    L = list(k['po_letech']); f, a = _plocha('Kolik výsledovek je k dispozici', 'počet firem podle roku a stavu výsledovky'); dno = [0] * len(L); sk = {'přečteno': (MODRA, ['přečteno']), 'výkaz není zveřejněn': (SEDA, ['výkaz není zveřejněn', 'podán prázdný nebo nulový výkaz']), 'nepřečteno nebo nejasné': (INK2, ['nepřečteno', 'nejasný stav', 'nestaženo'])}
    for n, (b, kl) in sk.items():
        y = [sum(k['po_letech'][r]['vysledovka'].get(x, 0) for x in kl) for r in L]; a.bar(range(len(L)), y, bottom=dno, color=b, width=.72, label=n, edgecolor=PLOCHA, linewidth=1.2)
        for i, v in enumerate(y):
            if v >= .07 * max(1, max(sum(k['po_letech'][r]['vysledovka'].values()) for r in L)): a.text(i, dno[i] + v / 2, v, ha='center', va='center', fontsize=9, color=INK if b == SEDA else 'white')
        dno = [q + w for q, w in zip(dno, y)]
    a.set_xticks(range(len(L)), L); a.set_yticks([]); a.set_ylim(0, max(dno + [1]) * 1.16); a.legend(frameon=False, ncol=3, loc='upper left', fontsize=9.5); uloz(f, 'pokryti')
    if t['prurez']['n'] >= mn:
        f, a = _plocha('Firmy podle ročních tržeb', f"počet firem, n = {t['prurez']['n']}, medián {cz(t['prurez']['median'] / 1000)} mil. Kč"); _sloupce(a, list(t['pasma']), list(t['pasma'].values())); uloz(f, 'trzby')
    h = m['hodnoty']
    if len(h) >= 4 * mn:
        kos = [(-9e9, -.1)] + [(x / 100, (x + 5) / 100) for x in range(-10, 50, 5)] + [(.5, 9e9)]; y = [sum(a_ <= x < b_ for x in h) for a_, b_ in kos]
        f, a = _plocha('Rozložení EBITDA marže', f"počet firem, n = {len(h)}, medián {cz(m['vykazana']['median'] * 100)} %"); a.bar(range(len(kos)), y, color=[SVETLA if b_ <= 0 else MODRA for _, b_ in kos], width=.9); a.set_yticks([]); a.set_ylim(0, max(y) * 1.15)
        for i, v in enumerate(y): a.text(i, v + max(y) * .02, v, ha='center', fontsize=9, color=INK)
        a.set_xticks(range(len(kos)), ['pod −10', '−10 až −5', '−5 až 0'] + [f'{x}–{x + 5}' for x in range(0, 50, 5)] + ['50+'], fontsize=8.5); a.set_xlabel('EBITDA marže v %', color=INK2); uloz(f, 'marze')
    pa = m['panel']
    if pa['firem'] >= mn:
        R = list(pa['marze']); y = [pa['marze'][r]['median'] * 100 for r in R]; d, u = ([pa['marze'][r][q] * 100 for r in R] for q in ('q1', 'q3')); f, a = _plocha('Vývoj EBITDA marže stejných firem', f"medián a střední polovina firem, n = {pa['firem']}")
        a.fill_between(range(len(R)), d, u, color=SVETLA, alpha=.45, lw=0); a.plot(range(len(R)), y, color=MODRA, lw=2, marker='o', ms=8); a.set_xticks(range(len(R)), R); a.grid(axis='y', color=MRIZKA); a.set_xlim(-.3, len(R) - .7); a.yaxis.set_major_formatter(lambda v, _: cz(v, 0) + ' %'); a.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(6, integer=True))
        for i, v in enumerate(y): a.annotate(cz(v) + ' %', (i, v), textcoords='offset points', xytext=(0, 10), ha='center', fontsize=10, color=INK)
        uloz(f, 'panel')
    v = S.get('vlastnici')
    if v and v['vek_n'] >= 4 * mn:
        f, a = _plocha('Věk nejstaršího majitele', f"počet firem, n = {v['vek_n']}, k roku {v['vek_k_roku']}"); _sloupce(a, list(v['vek_pasma']), list(v['vek_pasma'].values()), [MODRA if n[0] in '67' else SVETLA for n in v['vek_pasma']]); uloz(f, 'vek', 'veřejný rejstřík přes ARES')
    c = S['kandidati']['kroky']; f, a = _plocha('Výběr kandidátů', 'kolik firem zbývá po každém kroku', 1.9 + .42 * len(c)); a.barh(range(len(c)), [x for _, x in c], color=[SVETLA] * (len(c) - 1) + [MODRA], height=.68); a.invert_yaxis(); a.set_xticks([]); a.set_yticks(range(len(c)), [n for n, _ in c]); a.spines['bottom'].set_visible(False); f.subplots_adjust(left=.36, bottom=.5 / f.get_figheight())
    for i, (_, x) in enumerate(c): a.text(x + max(1, c[0][1]) * .01, i, x, va='center', fontsize=10, color=INK)
    uloz(f, 'trychtyr'); return out

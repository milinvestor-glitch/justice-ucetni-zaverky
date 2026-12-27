"""Syntetické strany pro jednotkové testy: řádek = (popisek, [čísla jako text]) → slova (x0, y0, x1, text)."""

SL_X = [400, 480, 560, 640]  # pravé okraje sloupců čísel (body PDF)


def slovo(x0, y, t, w=5.0):
    return (float(x0), float(y), float(x0 + w * max(1, len(t))), t)


def strana(radky, y0=100, krok=12, sloupce=SL_X, sklon=0.0, cislo_radku_x=None):
    """radky: [(popisek, [hodnoty jako str], číslo_řádku|None)]. Hodnoty se zarovnají vpravo do sloupců;
    „8 664 074“ se rozdělí na tokeny jako v PDF. sklon = natočení (dy/dx)."""
    ws = []
    for i, r in enumerate(radky):
        pop, hod = r[0], r[1]
        crad = r[2] if len(r) > 2 else None
        y = y0 + i * krok
        x = 40
        for t in pop.split():
            ws.append(slovo(x, y, t)); x += 5 * len(t) + 4
        if crad is not None and cislo_radku_x:
            ws.append(slovo(cislo_radku_x - 5 * len(str(crad)), y, str(crad)))
        for j, h in enumerate(hod):
            if h is None or h == '': continue
            toks = h.split(' ')
            right = sloupce[j]
            tw = [5 * len(t) for t in toks]
            total = sum(tw) + 3 * (len(toks) - 1)
            x = right - total
            for t, w_ in zip(toks, tw):
                ws.append(slovo(x, y, t)); x += w_ + 3
    if sklon:
        ws = [(a, b + a * sklon, c, d) for a, b, c, d in ws]
    return ws


VZZ_OK = [  # identita: 1000 + 0 − 400 − 0 − 300 − 50 + 10 − 20 = 240
    ('VÝKAZ ZISKU A ZTRÁTY', []),
    ('I. Tržby z prodeje výrobků a služeb', ['1 000', '900']),
    ('II. Tržby za prodej zboží', ['', '']),
    ('A. Výkonová spotřeba', ['400', '380']),
    ('B. Změna stavu zásob vlastní činnosti', ['', '']),
    ('C. Aktivace', ['', '']),
    ('D. Osobní náklady', ['300', '290']),
    ('E. Úpravy hodnot v provozní oblasti', ['50', '40']),
    ('III. Ostatní provozní výnosy', ['10', '5']),
    ('F. Ostatní provozní náklady', ['20', '15']),
    ('Provozní výsledek hospodaření', ['240', '180']),
]

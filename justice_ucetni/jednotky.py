"""Jednotky výkazu (chyba 9). Výstup balíčku je vždy v tis. Kč.

1) Hlavička strany: „v tisících Kč“ / „v celých tisících Kč“ = tis; „v Kč“ / „v celých Kč“ = Kč; „v milionech“ = mil.
2) Desetinná čísla „,00“ u většiny hodnot = Kč (haléře); desetinná čísla typu 12,5 u malých hodnot = mil. Kč.
3) Hlavička může lhát (příklad: „v tisících“, ale hodnoty v Kč). Kontrola proti sousedním rokům:
   poměr 300–3000× k DŮVĚRYHODNÉ referenci = výkaz je v Kč. Reference smí být jen XML nebo sloupec minulého období
   výkazu t+1 z JINÉHO dokumentu – nikdy vlastní dřívější výstupy čtečky (chyba 18, sdílené chyby).
"""
import re
from .text import ND

FAKTOR = {'tis': 1, 'kc': 1000, 'mil': 0.001}


def z_hlavicky(ws):
    """'tis' | 'kc' | 'mil' | None podle textu strany."""
    t = ND(' '.join(w[3] for w in ws))
    if re.search(r'v\s+(?:celych\s+)?(?:milion|mil\.)', t): return 'mil'
    if re.search(r'v\s+(?:celych\s+)?tis', t) or re.search(r'tis\w*\s+kc', t): return 'tis'
    hits = [m.start() for m in re.finditer(r'\bv\s+(?:celych\s+|jednotkach\s+)?k[cč]\b', t)]
    if any(not re.search(r'tis', t[max(0, h - 25):h + 3]) for h in hits): return 'kc'
    # katalog 246 (výsledovka 2018–2020): „(v korunách)“ slovem → čísla v Kč by se vydala jako tisíce
    if re.search(r'\(\s*v\s+(?:celych\s+)?korunach\s*\)', t) or re.search(r'\bv\s+celych\s+korunach\b', t): return 'kc'
    # katalog 151: hlavička „(v haléřích)“ = částky v Kč s haléři (příklad: 21 805 606,41)
    if re.search(r'\(\s*v\s+haler[iu]c?h?\s*\)', t): return 'kc'
    # katalog 239 (cukrárna 2022): pod datem jen „(Zaokrouhlené na celé koruny)“ → bez převodu vyšla čísla 1000× větší
    m = re.search(r'\bzaokrouhlen\w*\s+na\s+(?:cel\w+\s+)?(tis|korun|kc\b)', t)
    if m: return 'tis' if m[1] == 'tis' else 'kc'
    return None


def z_desetinnych(ws):
    """Haléře: ≥ 60 % číselných tokenů končí ,00/,dd → 'kc'. Jinak None."""
    nums = [w[3] for w in ws if re.fullmatch(r'-?\(?[\d .]+[,.]\d{1,2}\)?', w[3])]
    whole = [w[3] for w in ws if re.fullmatch(r'-?\(?\d[\d.]*\)?', w[3]) and len(w[3]) >= 3]
    if len(nums) >= 8:  # OCR rozdělí „79 516 043,30“ na tokeny: trojice číslic jsou skupiny tisíců, ne celá čísla (příklad)
        whole = [t for t in whole if not re.fullmatch(r'\d{3}', t)]
    if len(nums) >= 5 and len(nums) >= 0.6 * (len(nums) + len(whole)) and all(re.search(r'[,.]\d{2}\)?$', n) for n in nums):
        return 'kc'
    return None


def pomer_k_referenci(hodnota_tis, reference):
    """hodnota (přečtená jako tis.) vs seznam důvěryhodných referencí stejné položky (tis.). Vrátí 'kc', 'mil' nebo None."""
    for r in reference:
        if not r or not hodnota_tis: continue
        q = hodnota_tis / r
        if 300 <= q <= 3000: return 'kc'
        if 1 / 3000 <= q <= 1 / 300: return 'mil'
    return None


def skok(hodnota, ostatni, prah=50):
    """Skok > prah× (nebo < 1/prah) proti mediánu ostatních let → True (k ověření, ne automatická oprava)."""
    o = sorted(x for x in ostatni if x)
    if not hodnota or not o: return False
    med = o[len(o) // 2]
    q = abs(hodnota / med)
    return q > prah or q < 1 / prah

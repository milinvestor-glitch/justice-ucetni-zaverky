"""Úlohy pro vision model (haiku → sonnet) a příjem jejich odpovědí. Balíček model NEVOLÁ – úlohy zpracuje SKILL
(subagent s levným modelem) nebo později Apify actor přes API. Odpověď se přijme jen po strojové validaci (chyba 21:
modely pletou jednotky a znaménko C a při ukončení limitem nechají částečný výstup).
"""
import json, os, re
from . import pdf as _pdf
from .validace import validuj_vzz, validuj_roz, strom
from .sablony import STROM_VZZ
from .identita import platne_ico, podobne

VZZ_VYSLEDEK = ['FIN', 'PRED', 'DAN', 'PO', 'ROZD', 'VH']  # katalog 122: výsledek hospodaření z vision

# katalog 125: řádky jen pro kontrolu vnitřní shody rozvahy (nevydávají se)
ROZ_KONTROLNI = ['REZ', 'ZAV_DL', 'ZAV_KR', 'CAS_ROZL_P', 'AKT_BRUTTO', 'AKT_KOREKCE']

SCHEMA = {
    'vzz': {'ico': 'IČO uvedené na výkazu nebo null', 'jednotky': 'tis|kc|mil', 'rok_vykazu': 'YYYY', 'bezne': {k: 'int|null' for k in
            ['I', 'II', 'A', 'B', 'C', 'D', 'E', 'E1', 'III', 'F', 'P'] + VZZ_VYSLEDEK}, 'minule': '… stejné klíče nebo null'},
    'rozv': {'ico': 'IČO uvedené na výkazu nebo null', 'jednotky': 'tis|kc|mil', 'rok_vykazu': 'YYYY', 'bezne': {k: 'int|null' for k in ['AKT', 'PAS', 'VK', 'CIZ', 'ZAV'] + ROZ_KONTROLNI},
             'minule': '… stejné klíče nebo null'},
}
INSTRUKCE = ('Přečti z obrázku strany účetní výkaz. Vrať JEN JSON podle schématu. Hodnoty opiš přesně tak, jak jsou na '
             'obrázku (bez přepočtu jednotek), záporná čísla se znaménkem minus. Řádek, který ve výkazu JE a má prázdnou '
             'buňku (nebo pomlčku), = 0; řádek, který ve výkazu vůbec není, = null. Klíče = řádky výkazu '
             'podle vyhlášky 500/2002: I tržby z prodeje výrobků a služeb (ř. 1), II tržby za zboží (2), A výkonová spotřeba (3), '
             'B změna stavu zásob (7), C aktivace (8), D osobní náklady (9), E úpravy hodnot v provozní oblasti (14), '
             'E1 z toho DNM a DHM (15), III ostatní provozní výnosy (20), F ostatní provozní náklady (24), P provozní VH (30), '
             'FIN finanční VH (48), PRED VH před zdaněním (49), DAN daň z příjmů (50), PO VH po zdanění (53), '
             'ROZD převod podílu na VH společníkům (54), VH výsledek hospodaření za účetní období (55); '
             'rozvaha: AKT aktiva celkem, PAS pasiva celkem, VK vlastní kapitál, CIZ cizí zdroje, ZAV závazky, REZ rezervy, ZAV_DL dlouhodobé závazky, ZAV_KR krátkodobé závazky, '
             'CAS_ROZL_P časové rozlišení pasiv, AKT_BRUTTO a AKT_KOREKCE aktiva celkem ve sloupcích brutto a korekce. '
             'Čísla neopravuj, ani když součty ve výkazu nesedí. '
             'Jednotky urči z hlavičky („v tisících Kč“ = tis). Když výkaz na obrázku není, vrať {"vykaz_na_obrazku": false}.')


def uloha(pdf_cesta, strany, co, out_dir, dpi=200):
    """Vykreslí strany a vrátí popis úlohy (JSON-serializovatelný)."""
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(pdf_cesta))[0]
    pngs = [_pdf.render(pdf_cesta, s, os.path.join(out_dir, f'{base}_s{s}.png'), dpi) for s in strany]
    return dict(pdf=pdf_cesta, strany=strany, co=co, obrazky=pngs, instrukce=INSTRUKCE, schema=SCHEMA[co])


JEDNOTKY = ('tis', 'kc', 'mil')


def _cislo(v, desetiny=False):
    """Hodnota z modelu → int. Přijme int, celé float (1234.0) a řetězec s mezerami tisíců („1 234“, „-1 234“);
    text, bool → ValueError.
    desetiny=True (jednotka z hlavičky je Kč nebo tis. Kč): nejvýš dvě desetinná místa („79516043.30“, „1 234,56“) se
    zaokrouhlí půl nahoru jako v PDF (katalog 113, 127). Desetiny jednotku nikdy neurčují; bez známé jednotky a v mil. → ValueError."""
    if isinstance(v, bool): raise ValueError(v)
    if isinstance(v, int): return v
    if isinstance(v, float) and v.is_integer(): return int(v)
    if isinstance(v, str):
        t = v.replace('\u00a0', '').replace(' ', '').replace('\u2212', '-')
        if re.fullmatch(r'-?\d+', t): return int(t)
    if desetiny and isinstance(v, (float, str)):
        t = repr(v) if isinstance(v, float) else t
        if re.fullmatch(r'-?\d{1,3}(\.\d{3})+,\d{1,2}', t): t = t.replace('.', '')  # „1.234,56“
        m = re.fullmatch(r'(-?)(\d+)[.,](\d{1,2})', t)
        if m:
            n = int(m.group(2)) + (int(m.group(3).ljust(2, '0')) >= 50)
            return -n if m.group(1) else n
    raise ValueError(v)


def vady_rozvahy(b):
    """Vnitřní shoda přečtené rozvahy (katalog 125): [(klíče, popis)]. Číslo může být opsané správně a výkaz přitom sám se
    sebou nesedí (příklad: závazky netto 2 852, brutto i cizí zdroje 3 263) → hodnoty jdou ven jen s nízkou jistotou.
    Které z čísel je vadné, identita neřekne, proto se označí všechna. Tolerance = zaokrouhlení na tisíce."""
    from .validace import TOLERANCE as T
    g, out = b.get, []
    if g('CIZ') is not None and g('ZAV') is not None:
        if g('REZ') is not None:
            if abs(g('CIZ') - g('REZ') - g('ZAV')) > T: out.append((('CIZ', 'ZAV'), f'CZ {g("CIZ")} ≠ součet složek (rezervy {g("REZ")} + závazky {g("ZAV")})'))
        elif abs(g('CIZ') - g('ZAV')) > T:
            out.append((('CIZ', 'ZAV'), f'NEOVĚŘENO: CZ {g("CIZ")} ≠ závazky {g("ZAV")} a rezervy nejsou přečtené (buď rezervy, nebo výkaz vnitřně nesedí)'))
    if None not in (g('ZAV'), g('ZAV_DL'), g('ZAV_KR')):
        roz = g('ZAV') - g('ZAV_DL') - g('ZAV_KR')  # časové rozlišení smí být uvnitř závazků (C.III)
        if abs(roz) > T and abs(roz - (g('CAS_ROZL_P') or 0)) > T:
            out.append((('ZAV',), f'závazky {g("ZAV")} ≠ součet složek (dlouhodobé {g("ZAV_DL")} + krátkodobé {g("ZAV_KR")})'))
    if None not in (g('PAS'), g('VK'), g('CIZ')):
        roz = g('PAS') - g('VK') - g('CIZ')
        if roz < -T: out.append((('VK', 'CIZ'), f'VK {g("VK")} + CZ {g("CIZ")} > pasiva {g("PAS")}'))
        elif g('CAS_ROZL_P') is not None and abs(roz) > T and abs(roz - g('CAS_ROZL_P')) > T:
            out.append((('VK', 'CIZ'), f'pasiva {g("PAS")} ≠ součet složek (VK {g("VK")} + CZ {g("CIZ")} + čas. rozlišení {g("CAS_ROZL_P")})'))
    if None not in (g('AKT'), g('AKT_BRUTTO'), g('AKT_KOREKCE')) and abs(g('AKT') - g('AKT_BRUTTO') + abs(g('AKT_KOREKCE'))) > T:
        out.append((('AKT',), f'netto {g("AKT")} ≠ brutto {g("AKT_BRUTTO")} − korekce {abs(g("AKT_KOREKCE"))}'))
    return out


def _over(per, co, desetiny=False):
    """(ok, data, popis): jen ověřené klíče – u rozvahy VK/CIZ/ZAV jen se strukturou VK + CZ ≈ pasiva (stejně jako PDF)."""
    if not isinstance(per, dict): return False, None, 'bez hodnot'
    try:
        b = {k: _cislo(v, desetiny) for k, v in per.items() if v is not None}
    except ValueError as e:
        return False, None, f'nečíselná hodnota {e}'
    if not b: return False, None, 'bez hodnot'
    if co == 'vzz':
        vys = {k: b.pop(k) for k in VZZ_VYSLEDEK if k in b}
        ok, popis = validuj_vzz(b)
        if ok and vys:  # katalog 122: FIN, PRED, DAN, PO, ROZD, VH jen přes strom (PRED = P + FIN, PO = PRED − DAN, VH = PO − ROZD)
            vse = dict(b, **vys)
            jiste = strom(vse, set(vse), STROM_VZZ, {'P'})
            b.update({k: v for k, v in vys.items() if k in jiste})
            if set(vys) - jiste: popis += '; nevydáno (nesedí strom): ' + ', '.join(sorted(set(vys) - jiste))
        return ok, b, popis
    # katalog 122b: VK = pasiva PŘESNĚ a cizí zdroje / závazky prázdné → CZ = ZAV = 0 (PAS = VK + CZ + čas. rozlišení,
    # všechny ≥ 0); model dřív vracel null u prázdné buňky (příklad) a VK se nevydal
    if b.get('VK') is not None and b.get('PAS') is not None and b['VK'] == b['PAS'] and not b.get('CIZ') and not b.get('ZAV'):
        odv = [k for k in ('CIZ', 'ZAV') if b.get(k) is None]  # přečtené nuly zůstávají přečtené
        b['CIZ'] = 0; b['ZAV'] = 0
        if odv: b['_odvozene'] = {k: 'odvozeno (katalog 122b): VK = PAS přesně → CZ = ZAV = 0 (PAS = VK + CZ + čas. rozlišení, vše ≥ 0); v dokumentu prázdné / neuvedené' for k in odv}
    vady = vady_rozvahy(b)
    for k in ROZ_KONTROLNI: b.pop(k, None)
    ok, oks, popis = validuj_roz(b)
    if ok and not oks: b = {k: v for k, v in b.items() if k not in ('VK', 'CIZ', 'ZAV')}
    vady = [(kl, p) for kl, p in vady if any(k in b for k in kl)]
    if vady: b['_vady'] = vady
    return ok, b, popis


def prijmi(odpoved, co, rok=None, jednotky=None, ico=None):
    """Validace odpovědi modelu. Vrací (stav, data). Identitu počítá skript; jednotky se převedou až v pipeline.
    rok / jednotky = očekávané hodnoty z třídění (rozvahový den, hlavička strany); nesouhlas → nepřečteno.
    Minulé období se ověří zvlášť; neprojde-li, vrátí se None (nevydá se neověřené)."""
    try:
        d = odpoved if isinstance(odpoved, dict) else json.loads(odpoved)
    except (ValueError, TypeError):
        return 'nepřečteno – vision vrátil neplatný JSON', None
    if not isinstance(d, dict): return 'nepřečteno – vision vrátil neplatný JSON', None
    if d.get('vykaz_na_obrazku') is False:
        return 'vision: výkaz na obrázku není', None
    if not d.get('bezne'): return 'nepřečteno – vision bez hodnot', None
    ci = re.sub(r'\D', '', str(d.get('ico') or '')).zfill(8)  # katalog 126: výkaz jiné firmy založený ve sbírce
    if ico and platne_ico(ci) and not podobne(ci, ico): return f'nepřečteno – výkaz jiné firmy (IČO {ci})', None
    j = d.get('jednotky')
    if j is not None and j not in JEDNOTKY: return f'nepřečteno – vision: neznámé jednotky {j!r}', None
    if jednotky and j and j != jednotky: return f'nepřečteno – vision: jednotky {j} × hlavička strany {jednotky}', None
    rv = d.get('rok_vykazu')
    if rv not in (None, ''):
        try: rv = int(str(rv).strip())
        except ValueError: return f'nepřečteno – vision: neplatný rok {rv!r}', None
        if rok and rv != rok: return f'nepřečteno – vision: rok výkazu {rv} × očekávaný {rok}', None
    des = (j or jednotky) in ('kc', 'tis')
    ok, b, popis = _over(d['bezne'], co, des)
    if not ok: return f'nepřečteno – vision: {popis}', None
    m = None
    if d.get('minule'):
        okm, bm, _ = _over(d['minule'], co, des)
        m = bm if okm else None
    # katalog 122b: odvozené (ne přečtené) hodnoty zvlášť – auditní stopa: pravidlo a identita, ze které vznikly
    odv = {'bezne': b.pop('_odvozene', {}), 'minule': (m or {}).pop('_odvozene', {}) if m else {}}
    # katalog 125: výkaz vnitřně nesedí → vydá se jen jako ROZPOR s nízkou jistotou a důvodem; ostatní klíče střední
    vady, jistota = {}, {}
    for obd, x in (('bezne', b), ('minule', m)):
        if not x: continue
        v = x.pop('_vady', [])
        if v: vady[obd] = [p if p.startswith('NEOVĚŘENO') else 'ROZPOR: výkaz vnitřně nesedí: ' + p for _, p in v]
        spatne = {k for kl, _ in v for k in kl}
        jistota[obd] = {k: 'nizka' if k in spatne else 'stredni' for k in x}
    return 'ok', dict(jednotky=j, rok_vykazu=rv if rv not in ('',) else None, bezne=b, minule=m,
                      odvozene={k: v for k, v in odv.items() if v}, vady=vady, jistota=jistota)


def shoda_dvou_cteni(a, b, klice):
    """Dvojí nezávislé čtení (dva modely / dva rendery): shoda všech společných klíčů → True."""
    spol = [k for k in klice if a.get(k) is not None and b.get(k) is not None]
    return len(spol) >= 3 and all(a[k] == b[k] for k in spol)


# ---------- adaptéry modelů (actor může běžet na Claudovi i na jiném / open-source modelu) ----------
class VisionAdapter:
    """Rozhraní: precti(obrazky, instrukce, schema) → (text odpovědi | None, poznámka). Model se volí VŽDY explicitně
    (ID v konfiguraci actoru) a zapisuje se do auditní stopy; každý model se měří na zlatém vzorku zvlášť."""
    nazev = 'abstraktni'

    def __init__(self, model_id):
        if not model_id: raise ValueError('model_id je povinný (zafixované ID modelu, žádný výchozí)')
        self.model_id = model_id

    def precti(self, obrazky, instrukce, schema):
        raise NotImplementedError


class AnthropicAdapter(VisionAdapter):
    """Claude přes oficiální SDK `anthropic` (načte se až při použití). Klíč: ANTHROPIC_API_KEY / secret input actoru."""
    nazev = 'anthropic'

    def __init__(self, model_id, max_tokens=4000, client=None):
        super().__init__(model_id); self.max_tokens = max_tokens; self._client = client

    def precti(self, obrazky, instrukce, schema):
        import base64
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()
        obsah = []
        for p in obrazky:
            with open(p, 'rb') as f:
                obsah.append({'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png',
                                                          'data': base64.standard_b64encode(f.read()).decode('utf-8')}})
        obsah.append({'type': 'text', 'text': instrukce + '\nSchéma: ' + json.dumps(schema, ensure_ascii=False)})
        r = self._client.messages.create(model=self.model_id, max_tokens=self.max_tokens, messages=[{'role': 'user', 'content': obsah}])
        if r.stop_reason == 'refusal': return None, 'model odmítl'
        if r.stop_reason == 'max_tokens': return None, 'odpověď useknutá limitem (chyba 21)'
        return ''.join(b.text for b in r.content if getattr(b, 'type', '') == 'text'), ''


def cti_vision(u, adapter, ico=None):
    """Úloha z uloha() → (stav, data, audit). Odpověď projde vision.prijmi (identity počítá skript)."""
    text, pozn = adapter.precti(u['obrazky'], u['instrukce'], u['schema'])
    audit = dict(model=adapter.model_id, poskytovatel=adapter.nazev, strany=u['strany'], pdf=u['pdf'])
    if text is None: return 'nepřečteno – vision: ' + pozn, None, audit
    t = text.strip()
    if t.startswith('```'): t = t.strip('`').split('\n', 1)[-1]
    stav, data = prijmi(t, u['co'], ico=ico)
    return stav, data, audit

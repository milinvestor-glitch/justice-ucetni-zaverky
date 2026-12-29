"""Přehled oboru z výstupu skillu účetních závěrek: zpráva, tabulky a grafy pro libovolný NACE.
  python prehled.py --vzor parametry.json [--obor "název" --nace 75]                       vzor parametrů, vyplnit PŘED prvním během
  python prehled.py --data <výstup skillu> --firmy <firmy.csv> --parametry parametry.json --vystup <dir> [--res res_data.csv] [--vlastnici <dir>] [--listiny <složka se sl/>] [--bez-grafu]
Výstup: prehled.md, prehled_tabulky.xlsx, prehled.json, graf_*.png (jen souhrny) a INTERNI_firmy.csv (jmenný seznam, nezveřejňovat)."""
import argparse, csv, hashlib, json, os, sys, time
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vypocet as V_


def vzor(obor='', nace=''):
    r = date.today().year - 1
    return {'obor': obor, 'nace': nace, 'zapsano': date.today().isoformat(), 'roky': [r - 7, r], 'prurez_od': r - 3, 'prurez_trzby_min': 1000, 'pasma_mil': [1, 10, 30, 100],
            'panel_roky': None, 'vzorek_z': None, 'min_n': 5, 'vek_k_roku': r + 1,
            'mzda_majitele': {'hruba_mesicne': None, 'odvody': 0.338, 'max_majitelu': 3, 'zdroj': '', 'k_datu': ''},
            'trychtyr': {'trzby_min': 10000, 'trzby_max': None, 'marze_min': 0.10, 'rust_min': 0.05, 'zadluzeni_max': 0.70, 'let_min': 3, 'od': r - 5, 'posledni_min': r - 2, 'kraje': [], 'zduvodneni': ''},
            'priznaky': {'osobni_podil_min': 0.30, 'zbozi_podil_max': 0.50, 'marze_rozptyl_max': 0.15}, 'znacky_siti': [], 'poznamky_k_oboru': []}


def prahy(p, vystup):
    """Zapíše otisk prahů při každém běhu. Vrací (počet předchozích běhů, počet změn prahů)."""
    f = os.path.join(vystup, 'prahy_log.jsonl'); stare = [json.loads(l) for l in open(f, encoding='utf-8')] if os.path.exists(f) else []
    t = {k: v for k, v in p['trychtyr'].items() if k != 'zduvodneni'}; o = hashlib.sha256(json.dumps(t, sort_keys=True).encode()).hexdigest()[:12]
    with open(f, 'a', encoding='utf-8') as h: h.write(json.dumps(dict(cas=time.strftime('%Y-%m-%d %H:%M:%S'), otisk=o, prahy=t), ensure_ascii=False) + '\n')
    x = [s['otisk'] for s in stare] + [o]; return len(stare), sum(a != b for a, b in zip(x, x[1:]))


# ---------- formát ----------
def cs(x, d=1): return f'{x:,.{d}f}'.replace(',', '\u00a0').replace('.', ',').replace('-', '−') if x is not None else '–'
def pc(x): return cs(x * 100) + ' %' if x is not None else '–'
def mil(x): return cs(x / 1000) + ' mil. Kč' if x is not None else '–'
def rozp(s, f): return f"{f(s['median'])} (kvartily {f(s['q1'])} až {f(s['q3'])}, n = {s['n']})" if 'median' in s else f"málo firem (n = {s['n']})"
def dil(s): return f"{pc(s['podil'])} ({s['pocet']} z {s['n']})" if 'podil' in s else f"málo firem (n = {s['n']})"
def radek_stat(s, f): return [s['n']] + ([f(s['median']), f(s['q1']), f(s['q3']), f"{f(s['ci'][0])} až {f(s['ci'][1])}"] if 'median' in s else ['málo firem', '', '', ''])
ZDROJE = dict(bankovni_uvery='banky', zavazky_spriznene='spřízněné firmy (ovládající osoba, podstatný vliv)', zavazky_spolecnici='společníci', prijate_zalohy='zálohy od zákazníků',
              dluhopisy='dluhopisy', obchodni='dodavatelé', smenky_vypomoci='směnky a krátkodobé výpomoci')
HL = ['n', 'medián', 'dolní kvartil', 'horní kvartil', '95% interval mediánu']


def tabulky(S, p):
    """[(název, hlavička, řádky)] – stejné tabulky jdou do zprávy i do Excelu."""
    k, t, m = S['pokryti'], S['trzby'], S['marze']; T = []
    sl = ['přečteno', 'výkaz není zveřejněn', 'podán prázdný nebo nulový výkaz', 'nepřečteno', 'nejasný stav', 'nestaženo']
    for co, naz in (('vysledovka', 'Výsledovky podle roku'), ('rozvaha', 'Rozvahy podle roku')):
        sl_ = [s for s in sl if any(x[co].get(s) for x in k['po_letech'].values())]
        T.append((naz, ['rok', *sl_, 'použitelné v přehledu'], [[r, *(x[co].get(s, 0) for s in sl_), x['pouzitelna_' + co]] for r, x in k['po_letech'].items()]))
        fm = ['XML', 'PDF s textem', 'sken (OCR)']; T.append((f'Formát přečtených {"výsledovek" if co == "vysledovka" else "rozvah"}', ['rok', *fm], [[r, *(x['format_' + ('vysledovky' if co == 'vysledovka' else 'rozvahy')].get(s, 0) for s in fm)] for r, x in k['po_letech'].items()]))
    T.append(('Proč chybí výsledovka', ['důvod', 'firem'], [list(x) for x in k['duvody_bez_vysledovky'].items()]))
    T.append(('Z kolika firem jsou tržby a marže', ['kde firma skončila', 'firem'], [*map(list, k['prurez_rozpis'].items()), ['celkem', k['firem']]]))
    T.append(('Firmy podle tržeb', ['tržby', 'firem'], [list(x) for x in t['pasma'].items()]))
    T.append(('Marže podle velikosti', ['tržby', *HL], [[a, *radek_stat(s, pc)] for a, s in m['podle_velikosti'].items()]))
    T.append(('Marže podle kraje', ['kraj', *HL], [[a, *radek_stat(s, pc)] for a, s in m['podle_kraje'].items()]))
    if m['panel']['firem'] >= p['min_n']: T.append(('Stejné firmy v čase', ['rok', 'n', 'medián marže', 'medián tržeb'], [[r, s['n'], pc(s['median']), mil(m['panel']['trzby'][r]['median'])] for r, s in m['panel']['marze'].items()]))
    if 'mzda' in S: T.append(('Marže po mzdě majitele', ['tržby', 'n', 'vykázaná', 'po jedné mzdě', 'po mzdě všech majitelů'], [[a, x['vykazana']['n'], *(pc(x[c]['median']) if 'median' in x[c] else 'málo firem' for c in ('vykazana', 'po_jedne', 'po_vsech'))] for a, x in S['mzda']['podle_velikosti'].items()]))
    if 'vlastnici' in S:
        v = S['vlastnici']; T.append(('Věk nejstaršího majitele', ['věk', 'firem'], [list(x) for x in v['vek_pasma'].items()]))
        T.append(('Marže a tržby podle věku majitele', ['nejstarší majitel', *HL, 'medián tržeb'], [[a, *radek_stat(x['marze'], pc), mil(x['trzby'].get('median'))] for a, x in v['podle_veku'].items()]))
        T.append(('Změny vlastníků podle let', ['rok', 'firem na začátku roku', 'přibyl nový člověk', 'přibyla firma', 'vyměnili se všichni vlastníci'], [[str(r) + (' (neúplný)' if x['neuplny'] else ''), x['firem'], x['novy_clovek'], x['nova_firma'], x['vymena_vsech']] for r, x in v['zmeny'].items()]))
    d = S['financovani']
    if d['s_rozpisem'] >= p['min_n']: T.append(('Kdo firmy financuje', ['věřitel', 'firem s rozpisem', 'z toho má takový závazek', 'medián podílu na závazcích'], [[ZDROJE[k], d['s_rozpisem'], x['firem']['pocet'], pc(x['podil'].get('median'))] for k, x in d['zdroje'].items()]))
    c = S['kandidati']; T.append(('Výběr kandidátů', ['krok', 'firem', 'z toho v dalším kroku nejde posoudit'], [[n, x, c['nejde_posoudit'].get(c['kroky'][i + 1][0], '') if i + 1 < len(c['kroky']) else ''] for i, (n, x) in enumerate(c['kroky'])]))
    T.append(('Citlivost výběru', ['změna jedné podmínky', 'firem'], [[x['zmena'], x['firem']] for x in c['citlivost']]))
    if c['priznaky']: T.append(('Co u kandidátů prověřit', ['příznak', 'firem'], [list(x) for x in c['priznaky'].items()]))
    return T


def zprava(S, p, T, grafy, log):
    k, t, m, r, c = S['pokryti'], S['trzby'], S['marze'], S['rozvaha'], S['kandidati']; mn = p['min_n']; tab = {n: (h, rr) for n, h, rr in T}; o = []; w = o.append
    def tb(n):
        if n not in tab or not tab[n][1]: return
        h, rr = tab[n]; w(f'\n**{n}**\n'); w('| ' + ' | '.join(map(str, h)) + ' |'); w('|' + '---|' * len(h)); [w('| ' + ' | '.join(map(str, x)) + ' |') for x in rr]; w('')
    def gr(n):
        if n in grafy: w(f'\n![{n}]({grafy[n]})\n')
    n = t['prurez']['n']; vz = p.get('vzorek_z'); w(f"# Přehled {'vzorku firem z oboru' if vz else 'oboru'}: {p['obor'] or 'NACE ' + p['nace']}\n")
    w(f"NACE {p['nace']}, závěrky za roky {p['roky'][0]}–{p['roky'][1]}, zpracováno {date.today().isoformat()}. Zdroj čísel: účetní závěrky ze Sbírky listin (Ministerstvo spravedlnosti), seznam firem: Registr ekonomických subjektů (ČSÚ)" + (', vlastníci: veřejný rejstřík přes ARES (Ministerstvo financí)' if 'vlastnici' in S else '') + '.\n')
    w('## Shrnutí\n'); w((f"- **Jde o vzorek:** {k['firem']} firem z {p['vzorek_z']} v oboru" if vz else f"- V oboru je {k['firem']} firem") + f", existuje jich {k['existujicich']}. Čitelnou výsledovku má {k['s_vysledovkou']} z nich.")
    w(f"- Medián tržeb: {rozp(t['prurez'], mil)}."); w(f"- Medián EBITDA marže: {rozp(m['vykazana'], pc)}.")
    if 'mzda' in S and 'median' in S['mzda']['po_jedne']: w(f"- Po odečtení jedné tržní mzdy majitele klesne medián marže z {pc(S['mzda']['vykazana']['median'])} na {pc(S['mzda']['po_jedne']['median'])} (n = {S['mzda']['n']}, jen firmy vlastněné lidmi).")
    if 'vlastnici' in S and S['vlastnici']['vek_n'] >= mn: v = S['vlastnici']; w(f"- Nejstaršímu majiteli je aspoň 60 let v {v['vek_nad']['60']} z {v['vek_n']} firem ({pc(v['vek_nad']['60'] / v['vek_n'])}).")
    w(f"- Zadané podmínky pro kandidáty splňuje {c['kroky'][-1][1]} firem.\n")
    w('## Pokrytí dat\n'); w(f"Závěrku má {k['se_zaverkou']} z {k['existujicich']} existujících firem. Čitelnou výsledovku má {k['s_vysledovkou']} a rozvahu {k['s_rozvahou']}. Celkem je to {k['vysledovek_firma_rok']} výsledovek a {k['rozvah_firma_rok']} rozvah (firma × rok)." + (f" Staženo bylo {k['stazenych_souboru']} souborů, výkazy se hledaly nebo našly v {k['zdrojovych_souboru']} z nich." if k.get('stazenych_souboru') else ''))
    a, b = k['aktiva_s_vysledovkou'], k['aktiva_bez_vysledovky']
    if 'median' in a and 'median' in b: w(f"Firmy bez výsledovky mají medián aktiv {mil(b['median'])} (n = {b['n']}), firmy s výsledovkou {mil(a['median'])} (n = {a['n']}). Čísla z výsledovek proto platí jen pro firmy, které je zveřejnily.")
    w(f"Hodnoty s nízkou jistotou se nepoužívají (vynecháno {k['nizka_jistota_vynechano']} výsledovek)."); w('Firmy, které za daný rok závěrku nemají, v tabulce podle roku nejsou.'); tb('Výsledovky podle roku'); tb('Formát přečtených výsledovek'); tb('Proč chybí výsledovka'); gr('pokryti')
    w('## Tržby\n'); w(f"Průřez bere u každé firmy poslední rok od {p['prurez_od']} s tržbami aspoň {mil(p['prurez_trzby_min'])}. Pod touto hranicí zůstalo {t['vynechano_malych']} firem, z toho {t['z_toho_bez_trzeb']} bez tržeb. Tržby = řádky I + II výsledovky.\n\nV průřezu je {n} z {k['firem']} firem, {k['firem'] - n} chybí. Malé firmy výsledovku často nezveřejňují, takže tržby a marže platí jen pro ty, které ji mají. Kde je u čísla menší n než {n}, zbylým firmám chybí potřebný řádek nebo dost let."); tb('Z kolika firem jsou tržby a marže'); w('')
    w(f"- Medián: {rozp(t['prurez'], mil)}.")
    for x, y in t['koncentrace'].items(): w(f"- {x} největších firem má {pc(y)} tržeb všech {t['prurez'].get('n')} firem v průřezu. Není to podíl na celém trhu.")
    w(f"- Roční růst tržeb za 2–3 roky (nominální, včetně inflace): {rozp(t['rust'], pc)}. Rostlo {dil(t['rostoucich'])}."); w(f"- Přes polovinu tržeb z prodeje zboží: {dil(t['zbozi_nad_polovinu'])}."); tb('Firmy podle tržeb'); gr('trzby')
    w('## EBITDA marže\n'); w('**Jak se počítá.** EBITDA = provozní výsledek + odpisy (řádek E.1). Zkrácený výkaz E.1 neukazuje, pak se bere celý řádek E' + f" ({m['odpisy_z_celeho_E']} z {n} firem). Marže = EBITDA / (I + II). Nájem a operativní leasing jsou podle českých pravidel v nákladech, takže marže vychází níž než u firem podle IFRS 16.\n")
    w(f"- Medián: {rozp(m['vykazana'], pc)}. Zápornou má {dil(m['zaporna'])}, aspoň 20 % má {dil(m['nad_20'])}."); w(f"- Medián EBITDA: {rozp(m['ebitda'], mil)}."); q = m['normalizace']
    if 'median' in q['vykazana']: w(f"- Normalizovaná EBITDA (bez zisku z prodeje majetku a bez rezerv: − (III.1 − F.1) + F.4) jde spočítat u {q['n']} z {n} firem ({q['z_xml']} z nich podalo výkaz v XML, není to náhodný výběr). Medián u nich: vykázaná {pc(q['vykazana']['median'])}, normalizovaná {pc(q['normalizovana']['median'])}. O víc než 2 p. b. se liší {dil(q['zmena_nad_2pb'])}.")
    z = m['prodej_materialu']; w(f"- Některé firmy účtují prodej materiálu nebo zboží do řádku III.2, mimo tržby, a marže jim pak vychází vysoká. Řádek je známý u {z['znamo']} firem a u {z['nad_10']} z nich přesahuje 10 % tržeb." + (f" Medián marže u firem se známým řádkem: {pc(z['marze_vykazana']['median'])}, po přičtení III.2 k tržbám {pc(z['marze_s_materialem']['median'])}." if 'median' in z['marze_vykazana'] and 'median' in z['marze_s_materialem'] else ''))
    w(f"- Osobní náklady / tržby: {rozp(m['osobni_podil'], pc)}."); gr('marze'); x = m['prodej_majetku']; w(f"- Prodej dlouhodobého majetku nebo nemovitostí (III.1) není v tržbách. U {x['vyrazeno']} firem přesahuje 10 % tržeb a jejich marže se do mediánů nepočítá. Řádek je známý u {x['znamo']} z {n} firem" + (f", u dalších {x['neznamy_nad_10']} jsou ostatní výnosy (III.) nad 10 % tržeb a jejich rozpis chybí, marže tam může být zkreslená" if x['neznamy_nad_10'] else '') + '.'); tb('Marže podle velikosti'); tb('Marže podle kraje'); w('Když se 95% intervaly dvou skupin překrývají, rozdíl mediánů nejde brát jako doložený.\n')
    pa = m['panel']
    if 'Stejné firmy v čase' in tab: w(f"Vývoj v čase je jen z {pa['firem']} firem, které mají výsledovku za všechny roky {pa['roky'][0]}–{pa['roky'][1]}. Firmy, které skončily nebo přestaly výsledovku zveřejňovat, v něm nejsou."); tb('Stejné firmy v čase'); gr('panel')
    else: w(f"Vývoj v čase na stejných firmách nejde ukázat, všechny roky má jen {pa['firem']} firem.\n")
    w('## Mzda majitele\n')
    if 'mzda' in S:
        x = S['mzda']; w(f"Majitel malé firmy si často místo tržní mzdy bere zisk a EBITDA pak vypadá lépe. Kupující by za jeho práci musel platit. Odečtený náklad: {cs(x['vstup']['hruba_mesicne'], 0)} Kč hrubého měsíčně plus odvody {pc(x['vstup']['odvody'])}, ročně {mil(x['rocni_naklad'])}. Zdroj mzdy: {x['vstup']['zdroj']}{', k ' + x['vstup']['k_datu'] if x['vstup'].get('k_datu') else ''}.\n")
        w('Je to horní mez opravy: část majitelů už mzdu v nákladech má a z výkazů to poznat nejde. Stejná mzda se použila pro všechny roky průřezu.'); tb('Marže po mzdě majitele')
    else: w('Nespočítáno. V parametrech chybí tržní mzda pro tento obor a její zdroj.\n')
    w('## Vlastníci\n')
    if 'vlastnici' in S:
        v = S['vlastnici']; w('- Současní vlastníci existujících firem: ' + ', '.join(f'{a} {b}' for a, b in v['typ'].items()) + f". Celkem {v['vlastniku_lidi']} lidí a {v['vlastniku_firem']} firem.")
        w(f"- Víc než jednu firmu v oboru má {v['vlastniku_s_vice']} vlastníků, tři a víc {v['vlastniku_s_3']}. Společným vlastníkem je propojeno {v['firem_ve_skupine']} firem do {v['skupin']} skupin, největší má {v['nejvetsi_skupina']} firem.")
        if v['vek_n'] >= mn: w(f"- Věk nejstaršího majitele k roku {v['vek_k_roku']} (rok minus rok narození) je známý u {v['vek_n']} z {v['firem']} existujících firem, medián {cs(v['vek_median'], 0)} let. " + ', '.join(f"{h}+: {b} firem ({pc(b / v['vek_n'])})" for h, b in v['vek_nad'].items()) + '.')
        sk = v['ve_skupine']; w(f"- Medián marže: samostatné firmy {rozp(sk['samostatné'], pc)}, firmy ve skupině {rozp(sk['ve skupině'], pc)}."); gr('vek'); tb('Marže a tržby podle věku majitele'); tb('Změny vlastníků podle let')
        w('Změny jsou počty firem. Nový vlastník se počítá, jen když přibyl víc než 120 dní po vzniku firmy. Prodej, dědictví, převod v rodině a převod do vlastního holdingu se z rejstříku odlišit nedají, takže to nejsou počty prodejů. U akciových společností je vlastník vidět, jen když je jediný.\n')
    else: w('Nezjištěno, vlastníci nejsou na vstupu (viz `vlastnici.py`).\n')
    w('## Rozvaha a dluh\n'); w(f"Poslední rozvaha každé firmy od roku {p['prurez_od']} (n = {r['n']}, {r['chybi']} firem ji nemá nebo se nepřečetla).\n"); w(f"- Vlastní kapitál / aktiva: {rozp(r['vk_aktiva'], pc)}. Záporný vlastní kapitál má {dil(r['zaporny_vk'])}."); w(f"- Cizí zdroje / aktiva: {rozp(r['cizi_aktiva'], pc)}.")
    w(f"- Kapitálová náročnost: stálá aktiva / tržby {rozp(r['stala_trzby'], pc)}, odpisy / tržby {rozp(r['odpisy_trzby'], pc)}."); w(f"- Peníze / tržby: {rozp(r['penize_trzby'], pc)}.")
    w(f"- Bankovní úvěry ukazuje jen podrobná rozvaha, tady {r['uver_vykazan']} z {r['n']} firem. Úvěr z nich má {dil(r['s_uverem'])}, víc peněz než úvěrů {dil(r['vic_penez_nez_uveru'])}. Čistý dluh / EBITDA (jen kladná EBITDA): {rozp(r['cisty_dluh_ebitda'], cs)}. U ostatních firem se o úvěrech nedá říct nic. Z těch {r['uver_vykazan']} rozvah je {r['uver_z_xml']} z podání v XML, není to tedy náhodný výběr z oboru. Rozvaha s prázdným řádkem úvěrů se nepočítá jako nula, takže skutečný podíl firem s úvěrem může být nižší.\n")
    d = S['financovani']; w('### Kdo firmy financuje\n')
    if d['s_rozpisem'] >= mn:
        w(f"Úplný rozpis závazků má {d['s_rozpisem']} z {d['rozvah']} firem ({d['z_xml']} z podání v XML, není to náhodný výběr), {d['bez_zavazku']} firem závazky nemá a u ostatních věřitele poznat nejde."); tb('Kdo firmy financuje')
        w(f"- Půjčku od spřízněné firmy nebo společníka má {dil(d['skupina'])}."); w(f"- Vlastní kapitál / aktiva: {rozp(d['vk_aktiva'], pc)}. Spolu s půjčkami od skupiny a společníků: {rozp(d['vk_a_skupina_aktiva'], pc)}.\n")
    else: w(f"Úplný rozpis závazků má jen {d['s_rozpisem']} z {d['rozvah']} firem, na závěr o oboru je to málo. Čísla po firmách jsou v `souhrn.csv`.\n")
    w('## Kandidáti pro PE a M&A\n'); w(f"Prahy byly zapsány {p['zapsano']}" + (". Tohle je první zaznamenaný běh. " if log[0] == 0 else ". Od prvního zaznamenaného běhu se nezměnily. " if not log[1] else f". **Od prvního běhu se {log[1]}× změnily, takže výběr nejde označit za předem daný.** ") + (p['trychtyr'].get('zduvodneni') or ''))
    w('Firma, u které podmínku nejde posoudit, výběrem neprojde. Neznamená to, že ji nesplnila.'); tb('Výběr kandidátů'); gr('trychtyr')
    if c['kroky'][-1][1] >= mn: w(f"Vybrané firmy: medián tržeb {mil(c['trzby'].get('median'))}, marže {pc(c['marze'].get('median'))}, roční růst {pc(c['rust'].get('median'))}." + (f" Mimo skupiny a firemní vlastníky je jich {c['mimo_skupiny']}." if c['mimo_skupiny'] is not None else ''))
    tb('Citlivost výběru'); tb('Co u kandidátů prověřit'); w('Jmenný seznam je v `INTERNI_firmy.csv`. Je jen pro vlastní práci.\n')
    w('## Omezení\n')
    for x in ('Výsledovku část malých firem zveřejnit nemusí. Čísla neplatí pro celý obor, jen pro firmy, které ji zveřejnily a jejichž výkaz se podařilo přečíst.', 'Živnostníci účetní závěrky nezveřejňují a v přehledu nejsou.', 'Firma je v oboru podle hlavní činnosti v registru. Některé dělají ve skutečnosti něco jiného a některé z oboru jsou zapsané jinde.',
              'Průřez skládá různé roky podle toho, co má která firma naposledy.', 'Účetní závěrka neukáže, jestli chce majitel prodat, kolik platí za nájem sám sobě, jednorázové náklady v F.5 ani závislost na jednom člověku.', 'Souvislosti v tabulkách nejsou příčiny.',
              'Ceny prodaných firem v datech nejsou, takže z přehledu nejde odvodit ocenění.'): w('- ' + x)
    if p.get('poznamky_k_oboru'): w('\n## Co doplňuje obor\n'); [w('- ' + x) for x in p['poznamky_k_oboru']]
    return '\n'.join(o) + '\n'


def stazeno(slozky, icos):
    """Počet stažených listin firem oboru (<složka>/sl/<IČO>/*), None = složka tu není."""
    for s in slozky:
        s = s and os.path.join(s, 'sl')
        if s and os.path.isdir(s): return sum(sum(not x.lower().endswith(('.json', '.txt', '.tmp')) for x in os.listdir(os.path.join(s, i))) for i in icos if os.path.isdir(os.path.join(s, i)))


def bunka(x):
    """Text „10,4 %“ a „6,9 mil. Kč“ → (číslo, formát), aby se s ním v Excelu dalo počítat."""
    for konec, delit, fmt in ((' %', 100, '0.0%'), (' mil. Kč', 1, '#,##0.0" mil. Kč"')):
        if isinstance(x, str) and x.endswith(konec):
            try: return float(x[:-len(konec)].replace('\u00a0', '').replace('−', '-').replace(',', '.')) / delit, fmt
            except ValueError: pass
    return x, None


def excel(cesta, T):
    from openpyxl import Workbook; from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook(); wb.remove(wb.active)
    for n, h, rr in T:
        s = wb.create_sheet(n[:31]); s.append([n]); s['A1'].font = Font(bold=True, size=13); s.append([]); s.append(h)
        for c in s[3]: c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='1F3A5F'); c.alignment = Alignment(wrap_text=True, vertical='center')
        for x in rr:
            s.append([bunka(y)[0] for y in x])
            for c, y in zip(s[s.max_row], x):
                if bunka(y)[1]: c.number_format = bunka(y)[1]
        for i, c in enumerate(s[3]): s.column_dimensions[c.column_letter].width = min(60, max(13, max((len(str(x[i])) for x in rr), default=0) + 2))
        s.sheet_view.showGridLines = False
    wb.save(cesta)


def interni(cesta, F, K, p):
    vybrane = {f['ico'] for f in K}; cols = ['ico', 'firma', 'kraj', 'vybrana', 'posledni_rok', 'trzby_tis', 'marze_median', 'rust_rocne', 'zadluzeni', *(f'podminka_{k}' for k in V_.KRIT), 'priznaky', 'zdroj']; sl = {True: 'ano', False: 'ne', None: 'nelze posoudit'}
    with open(cesta, 'w', encoding='utf-8-sig', newline='') as h:
        w = csv.writer(h, delimiter=';'); w.writerow(cols); x = lambda v, d=4: '' if v is None else str(round(v, d)).replace('.', ',')
        for f in sorted((f for f in F.values() if f['u']['posledni'] and not f['zanikla']), key=lambda f: (f['ico'] not in vybrane, -f['u']['trzby'])):
            u = f['u']; ps = V_.posud(u, p['trychtyr']); v = f['vzz'][u['posledni']]
            w.writerow([f['ico'], f['nazev'], f['kraj'], 'ano' if f['ico'] in vybrane else '', u['posledni'], x(u['trzby']), x(u['marze_med']), x(u['rust']), x(u['zadluzeni']), *(sl[ps[k]] if k in ps else 'nepoužito' for k in V_.KRIT), ' | '.join(f['priznaky']), ' + '.join(v['zdroje'])])


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    a = argparse.ArgumentParser(); [a.add_argument('--' + x) for x in ('vzor', 'obor', 'nace', 'data', 'firmy', 'parametry', 'vystup', 'res', 'vlastnici', 'listiny')]; a.add_argument('--bez-grafu', action='store_true'); a = a.parse_args(argv)
    if a.vzor:
        if os.path.exists(a.vzor): raise SystemExit(f'{a.vzor} už existuje, nepřepisuji')
        json.dump(vzor(a.obor or '', a.nace or ''), open(a.vzor, 'w', encoding='utf-8'), ensure_ascii=False, indent=1); print('Vzor parametrů:', a.vzor); return 0
    chybi = [x for x in ('data', 'firmy', 'parametry', 'vystup') if not getattr(a, x)]
    if chybi: raise SystemExit('Chybí ' + ', '.join('--' + x for x in chybi))
    p = json.load(open(a.parametry, encoding='utf-8')); z = vzor(); nezname = set(p) - set(z) | set(p.get('trychtyr', {})) - set(z['trychtyr'])
    if nezname: raise SystemExit(f'Neznámé parametry: {sorted(nezname)}')
    p = {**z, **p}; p['trychtyr'] = {**{k: None for k in z['trychtyr']}, **p['trychtyr']}; os.makedirs(a.vystup, exist_ok=True)
    for k in ('let_min', 'od', 'posledni_min'): p['trychtyr'][k] = p['trychtyr'][k] or z['trychtyr'][k]
    p['priznaky'] = {**z['priznaky'], **(p['priznaky'] or {})}; firmy, val, upl, cizi = V_.nacti(a.data, a.firmy, a.res)
    if cizi: print(f'Pozor: {cizi} IČO z dat není v seznamu firem, vynechávám je')
    if not firmy or not upl: raise SystemExit('Žádná data: seznam firem nebo úplnost je prázdná')
    if not p['vzorek_z']: p['vzorek_z'] = next((int(f['vzorek_z']) for f in firmy.values() if f.get('vzorek_z')), None)
    vl = V_.nacti_vlastniky(a.vlastnici)
    if vl is not None and set(firmy) - set(vl): raise SystemExit(f'U {len(set(firmy) - set(vl))} firem chybí vlastníci, nejdřív dokonči vlastnici.py')
    S, F, K = V_.prehled(firmy, val, upl, vl, p); S['pokryti']['stazenych_souboru'] = stazeno([a.listiny, os.path.join(a.data, 'data'), a.data], firmy); log = prahy(p, a.vystup); T = tabulky(S, p); g = {}
    if not a.bez_grafu: import grafy; g = grafy.kresli(S, p, a.vystup)
    json.dump(dict(parametry=p, vysledky=S), open(os.path.join(a.vystup, 'prehled.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    text = zprava(S, p, T, g, log); open(os.path.join(a.vystup, 'prehled.md'), 'w', encoding='utf-8').write(text); excel(os.path.join(a.vystup, 'prehled_tabulky.xlsx'), T); interni(os.path.join(a.vystup, 'INTERNI_firmy.csv'), F, K, p)
    print(text.split('## Pokrytí')[0]); print('Hotovo:', a.vystup); return 0


if __name__ == '__main__': raise SystemExit(main())

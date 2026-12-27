"""Šablony výkazů (vyhláška 500/2002 ve znění od 2016) jako DATA: čísla řádků, popisky, identity (strom součtů).

Identity jsou ověřené na ~3 000 XML Finanční správy (2026-12-20):
  rozvaha  UA 1 = 2+3+37+74 (2984/2984), UD 1 = 2+24+64 (2984/2984), UD 24 = 25+30 (2951/2951)
  VZZ      30 = 1+2-3-7-8-9-14+20-24 (1384/1385; C „Aktivace (-)“ se v praxi vykazuje s oběma znaménky),
           49 = 30+48, 53 = 49-50, 55 = 53-54, 3 = 4+5+6, 9 = 10+11 (všechny ≥ 99,9 %).
Identity rozpadu (3 = 4+5+6 …) platí jen když jsou vykázané podřádky (plný rozsah) – validace je bere jako
„kontrola provedena“ jen tehdy.
"""

# Klíčové řádky VZZ (druhové členění) – zkratka → číslo řádku vzoru
VZZ_RADKY = {
    'I': 1,      # Tržby z prodeje výrobků a služeb
    'II': 2,     # Tržby za prodej zboží
    'A': 3,      # Výkonová spotřeba
    'A1': 4, 'A2': 5, 'A3': 6,
    'B': 7,      # Změna stavu zásob vlastní činnosti (+/-)
    'C': 8,      # Aktivace (-)
    'D': 9,      # Osobní náklady
    'D1': 10, 'D2': 11,
    'E': 14,     # Úpravy hodnot v provozní oblasti
    'E1': 15,    # Úpravy hodnot DNM a DHM
    'III': 20,   # Ostatní provozní výnosy
    'F': 24,     # Ostatní provozní náklady
    'P': 30,     # Provozní výsledek hospodaření
    'FIN': 48,   # Finanční výsledek hospodaření
    'PRED': 49,  # VH před zdaněním
    'DAN': 50,
    'PO': 53,    # VH po zdanění
    'ROZD': 54,  # Převod podílu na VH společníkům (+/-)
    'VH': 55,    # VH za účetní období
}
VZZ_POPIS = {'I': 'Tržby z prodeje výrobků a služeb', 'II': 'Tržby za prodej zboží', 'A': 'Výkonová spotřeba',
             'B': 'Změna stavu zásob vlastní činnosti', 'C': 'Aktivace', 'D': 'Osobní náklady',
             'E': 'Úpravy hodnot v provozní oblasti', 'E1': 'Úpravy hodnot DNM a DHM', 'III': 'Ostatní provozní výnosy',
             'F': 'Ostatní provozní náklady', 'P': 'Provozní výsledek hospodaření', 'FIN': 'Finanční výsledek hospodaření',
             'PRED': 'VH před zdaněním', 'DAN': 'Daň z příjmů', 'PO': 'VH po zdanění', 'VH': 'VH za účetní období',
             'A1': 'Prodané zboží', 'A2': 'Spotřeba materiálu a energie', 'A3': 'Služby', 'D1': 'Mzdové náklady',
             'D2': 'Náklady na sociální zabezpečení', 'ROZD': 'Převod podílu na VH společníkům'}

# VZZ v účelovém členění (XML VetaUE, řádky 1–34). Výsledkové řádky mají stejné klíče jako druhové členění (P, FIN, PRED,
# DAN, PO, ROZD, VH = stejný význam); položky, které v druhovém členění nejsou, mají předponu U_ (I účelového členění =
# tržby z výrobků, zboží i služeb = I + II druhového, proto vlastní klíč). Ostatní řádky klíč UE<n>.
VZZ_U_RADKY = {'U_I': 1, 'U_A': 2, 'U_HRUBY': 3, 'U_B': 4, 'U_C': 5, 'U_II': 6, 'U_D': 7, 'P': 8,
               'FIN': 26, 'PRED': 27, 'DAN': 28, 'PO': 31, 'ROZD': 32, 'VH': 33, 'U_OBRAT': 34}
VZZ_U_POPIS = {'U_I': 'Tržby z prodeje výrobků, zboží a služeb', 'U_A': 'Náklady vynaložené na prodej (vč. úprav hodnot)',
               'U_HRUBY': 'Hrubý zisk nebo ztráta', 'U_B': 'Odbytové náklady', 'U_C': 'Správní náklady',
               'U_II': 'Ostatní provozní výnosy', 'U_D': 'Ostatní provozní náklady', 'U_OBRAT': 'Čistý obrat za účetní období',
               'UE9': 'Výnosy z dlouhodobého finančního majetku – podíly', 'UE10': 'Výnosy z podílů – ovládaná nebo ovládající osoba',
               'UE11': 'Ostatní výnosy z podílů', 'UE12': 'Náklady vynaložené na prodané podíly',
               'UE13': 'Výnosy z ostatního dlouhodobého finančního majetku', 'UE14': 'Výnosy z ostatního DFM – ovládaná nebo ovládající osoba',
               'UE15': 'Ostatní výnosy z ostatního DFM', 'UE16': 'Náklady související s ostatním DFM',
               'UE17': 'Výnosové úroky a podobné výnosy', 'UE18': 'Výnosové úroky – ovládaná nebo ovládající osoba',
               'UE19': 'Ostatní výnosové úroky a podobné výnosy', 'UE20': 'Úpravy hodnot a rezervy ve finanční oblasti',
               'UE21': 'Nákladové úroky a podobné náklady', 'UE22': 'Nákladové úroky – ovládaná nebo ovládající osoba',
               'UE23': 'Ostatní nákladové úroky a podobné náklady', 'UE24': 'Ostatní finanční výnosy',
               'UE25': 'Ostatní finanční náklady', 'UE29': 'Daň z příjmů splatná', 'UE30': 'Daň z příjmů odložená'}
VZZ_POPIS.update(VZZ_U_POPIS)
# hlavní identity účelového členění (úplný strom: strom_xml.STROM_UE): provozní VH, hrubý zisk, VH před zdaněním, po zdanění, za období
VZZ_U_IDENTITY = [(8, {3: 1, 4: -1, 5: -1, 6: 1, 7: -1}), (3, {1: 1, 2: -1}), (27, {8: 1, 26: 1}), (31, {27: 1, 28: -1}),
                  (33, {31: 1, 32: -1})]

# Identita: (výsledný řádek, {řádek: znaménko}). C (ř. 8) má volné znaménko → řeší validace.
VZZ_IDENTITY = [
    (30, {1: 1, 2: 1, 3: -1, 7: -1, 8: -1, 9: -1, 14: -1, 20: 1, 24: -1}),
    (49, {30: 1, 48: 1}),
    (53, {49: 1, 50: -1}),
    (55, {53: 1, 54: -1}),
    (3, {4: 1, 5: 1, 6: 1}),
    (9, {10: 1, 11: 1}),
]
VZZ_C_VOLNE_ZNAMENKO = 8

# Rozvaha – aktiva (UA, netto) a pasiva (UD)
ROZ_A = {'AKT': 1, 'A_POHL_ZK': 2, 'B_STALA': 3, 'B_DNM': 4, 'B_DHM': 14, 'B_DFM': 27, 'C_OBEZNA': 37, 'ZASOBY': 38,
         'POHLEDAVKY': 46, 'POHL_DL': 47, 'POHL_KR': 57, 'KFM': 68, 'PENIZE': 71, 'D_CAS_ROZL': 74}
# VH běžného období = UD 22 (ne 21): ověřeno 866/866 XML, UD 22 = VZZ 55 (2026-12-22; řádek 21 byl chybně mapovaný)
ROZ_P = {'PAS': 1, 'VK': 2, 'ZK': 3, 'AZIO_KF': 7, 'FONDY_ZISK': 15, 'VH_MIN': 18, 'VH_BEZ': 22, 'ZALOHY_PODIL': 23,
         'CIZ': 24, 'REZ': 25, 'ZAV': 30, 'ZAV_DL': 31, 'ZAV_KR': 46, 'CAS_ROZL_P': 64}
ROZ_POPIS = {'AKT': 'Aktiva celkem', 'PAS': 'Pasiva celkem', 'VK': 'Vlastní kapitál', 'CIZ': 'Cizí zdroje',
             'ZAV': 'Závazky', 'REZ': 'Rezervy', 'B_STALA': 'Stálá aktiva', 'C_OBEZNA': 'Oběžná aktiva',
             'A_POHL_ZK': 'Pohledávky za upsaný ZK', 'D_CAS_ROZL': 'Časové rozlišení aktiv',
             'CAS_ROZL_P': 'Časové rozlišení pasiv', 'B_DNM': 'Dlouhodobý nehmotný majetek', 'B_DHM': 'Dlouhodobý hmotný majetek',
             'B_DFM': 'Dlouhodobý finanční majetek', 'ZASOBY': 'Zásoby', 'POHLEDAVKY': 'Pohledávky', 'POHL_DL': 'Dlouhodobé pohledávky',
             'POHL_KR': 'Krátkodobé pohledávky', 'KFM': 'Krátkodobý finanční majetek', 'PENIZE': 'Peněžní prostředky',
             'ZK': 'Základní kapitál', 'AZIO_KF': 'Ážio a kapitálové fondy', 'FONDY_ZISK': 'Fondy ze zisku',
             'VH_MIN': 'VH minulých let', 'VH_BEZ': 'VH běžného účetního období', 'ZALOHY_PODIL': 'Rozhodnuto o zálohách na podíl',
             'ZAV_DL': 'Dlouhodobé závazky', 'ZAV_KR': 'Krátkodobé závazky'}

# Strom součtů pro vydání dalších řádků z PDF (klíče balíčku; ověřeno na XML, viz postup_plna_sire.md).
# (součet, [složky]) – složka bez popisku na straně = 0 a nevydá se.
STROM_ROZ = [('AKT', ['A_POHL_ZK', 'B_STALA', 'C_OBEZNA', 'D_CAS_ROZL']), ('B_STALA', ['B_DNM', 'B_DHM', 'B_DFM']),
             ('C_OBEZNA', ['ZASOBY', 'POHLEDAVKY', 'KFM', 'PENIZE']), ('POHLEDAVKY', ['POHL_DL', 'POHL_KR', 'POHL_CAS']),
             ('PAS', ['VK', 'CIZ', 'CAS_ROZL_P']), ('VK', ['ZK', 'AZIO_KF', 'FONDY_ZISK', 'VH_MIN', 'VH_BEZ', 'ZALOHY_PODIL']),
             ('CIZ', ['REZ', 'ZAV']), ('ZAV', ['ZAV_DL', 'ZAV_KR', 'ZAV_CAS'])]
STROM_VZZ = [('PRED', ['P', 'FIN']), ('PO', ['PRED', '-DAN']), ('VH', ['PO', '-ROZD']), ('A', ['A1', 'A2', 'A3']), ('D', ['D1', 'D2'])]
ROZ_IDENTITY = [
    ('UA', 1, {2: 1, 3: 1, 37: 1, 74: 1}),
    ('UD', 1, {2: 1, 24: 1, 64: 1}),
    ('UD', 24, {25: 1, 30: 1}),
]

TOLERANCE = 2  # zaokrouhlení ve výkazech ±1–2 (chyba 17)

# Typy šablon, které balíček rozpozná (třídění). Čte zatím jen 'podnikatel_2016'; ostatní → „nepřečteno – šablona X“.
SABLONY = ['podnikatel_2016', 'podnikatel_pred_2016', 'neziskova_504', 'banka', 'pojistovna', 'konsolidace',
           'ifrs', 'ucelove_cleneni', 'opis_dp', 'jina']

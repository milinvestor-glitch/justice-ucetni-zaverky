---
name: justice-ucetni-zaverky
description: Vytáhne čísla z účetních závěrek českých firem ze Sbírky listin (justice.cz) – výsledovku a rozvahu po řádcích, u každého čísla zdroj (soubor, strana, metoda) a jistotu, plus přehled chybějících let. Listiny dodá uživatel do složky na disku, skill nic nestahuje. Z výstupu za celý obor (NACE) sestaví přehled oboru (pokrytí, tržby, EBITDA marže, zadlužení, vlastníci, kandidáti pro PE a M&A). Použij, když uživatel zadá IČO nebo obor (NACE) a chce finanční data firem, závěrky, tržby, EBITDA, dataset pro screening, valuaci nebo buy-and-build, nebo kontrolu, které roky chybí. Stačí jedna věta, např. „závěrky pro IČO 11111119“ nebo „finance firem v NACE 750 za 2020–2024“.
---

# Účetní závěrky ze Sbírky listin

> **Skill nic nestahuje.** Listiny si uživatel stáhne sám z veřejného rejstříku a uloží do složky podle oddílu 2. Když je nemá, řekni mu, které
> firmy a roky chybí a kam soubory uložit. Automaticky je nestahuj ani jiným nástrojem, robots.txt rejstříku to zakazuje.

Vše dělá jeden příkaz: načtení listin, čtení, kontrola součtů, CSV. Skripty se spouštějí, nečtou se.

`<KOREN>` = složka s `actor_main.py` a `justice_ucetni/`: složka tohoto souboru. Skript volej plnou cestou a bez `python -I` (s `-I` nenajde balíček).

## 1. Zadání
Když chybí IČO i obor, nic nespouštěj a zeptej se: „Chceš konkrétní firmy (napiš IČO), nebo celé odvětví (napiš obor nebo kód NACE)?“
IČO ani obor si nikdy nedomýšlej. Když uživatel napíše jen název firmy, požádej o její IČO.

Když je IČO nebo obor známý, doplň výchozí hodnoty, napiš je jedním řádkem a spusť:
- **roky:** posledních 5 ukončených; rok = rok KONCE účetního období (období 1. 4. 2020 – 31. 3. 2021 = rok 2021),
- **režim:** `standard`,
- **výstup:** nová podsložka `zaverky_<datum>_<IČO nebo NACE>` v pracovní složce uživatele.

Obor jen slovy („veteriny“) převeď na kód **CZ-NACE 2025** a řekni, který jsi použil. Kódy se od staršího třídění liší: developerské činnosti jsou 68.12, dřív 41.10. Když uživatel zadá starý kód, najdi nový, nebo přidej `--nace-stare`.

## 2. Spuštění
```
python "<KOREN>/actor_main.py" --kontrola
python "<KOREN>/actor_main.py" --ico 11111119 22222227 --od 2020 --do 2024 --data "<složka s listinami>" --vystup "<dir>"
python "<KOREN>/actor_main.py" --nace 750 --od 2020 --do 2024 --seznam
python "<KOREN>/actor_main.py" --nace 750 --od 2020 --do 2024 --limit 20 --data "<složka s listinami>" --vystup "<dir>"
```
1. `--kontrola` spusť v nové session jako první: vypíše, co na počítači chybí. Bez Tesseractu a jeho modelů se `standard` odmítne spustit.
   S `--data "<dir>"` vypíše i to, kolik listin ve složce je a které soubory se nepřečtou a proč.
2. U NACE nejdřív `--seznam` (počet firem a odhad času, nic nestahuje; prohledání seznamu firem trvá asi půl minuty).
3. Běh spusť na pozadí. `standard` trvá průměrně asi 2 minuty na firmu a rok (XML sekundy, PDF déle, nejvíc skeny). Na vytíženém počítači to v testu bylo průměrně 7 minut a nejvýš 19.
4. Přerušený nebo zastavený běh dodělá **stejný příkaz se stejnou `--vystup`**; hotové firmy přeskočí.

### Složka s listinami
Každá firma má vlastní složku pojmenovanou IČO na 8 číslic (i s nulami na začátku), soubory leží přímo v ní:
```
<data>/sl/11111119/2023_1_vykazy.pdf
<data>/sl/11111119/2023_1_data.xml
<data>/sl/11111119/2024 účetní závěrka.pdf
```
- **Typ:** PDF, XML (závěrka z Finanční správy) nebo ZIP s nimi. Word, obrázky a jiné typy se nečtou.
- **Název** začíná rokem závěrky (rok konce účetního období), dál může být cokoli. Bez roku na začátku stačí jediný rok kdekoli v názvu, který není součástí data; u XML se rok vezme z obsahu. Název jako `PRILOHA9-12-2025.PDF` nese datum podání, ne rok závěrky, a soubor se nepřečte.
- **Víc souborů jedné listiny** spojí stejný začátek `<rok>_<číslo>_`, jako `2023_1_` v příkladu. Hodí se to, když má listina XML i PDF.
- **Výroční zpráva:** některé firmy podávají závěrku jen jako listinu „výroční zpráva“. Když za rok chybí „účetní závěrka“, vezmi tuhle.
- **Další rok:** přidej i závěrku za rok po posledním požadovaném. Její sloupec minulého období čísla ověří a případně opraví.

`index.json` není potřeba. Když ho složka má, platí jen soubory v něm uvedené:
```
{"docs": [{"rok": 2023, "popis": "účetní závěrka [2023]", "datum": "30.6.2024", "soubory": ["vykazy.pdf", "data.xml"]}],
 "vsechny_roky": [2021, 2023]}
```
Povinné je `rok` (číslo) a `soubory` (názvy v téže složce). `popis` a `datum` podání (`d.m.rrrr`) jsou nepovinné: popis a datum pomáhají poznat jiný konec období a listinu bez výsledovky, podle data se pozná novější verze XML za týž rok. `vsechny_roky` jsou roky všech závěrek firmy ve Sbírce listin. Vyplň je, jen když seznam znáš celý, jinak pole vynech. Program podle něj rozlišuje, co ve Sbírce není a co jen chybí ve složce.

**Tesseract:** když `--kontrola` hlásí chybějící jazykové modely, nestačí samotný program. Patří sem:
| Soubor | Odkud | Kam |
|---|---|---|
| `ces.traineddata` | github.com/tesseract-ocr/tessdata_best | `<KOREN>/data/tessdata/` |
| `ces.traineddata` | github.com/tesseract-ocr/tessdata_fast | `<KOREN>/data/tessdata_fast/` |
| `osd.traineddata` | github.com/tesseract-ocr/tessdata_fast | do obou složek |

Oba soubory `ces` se jmenují stejně, ale liší se. Jiné složky nastaví proměnné `JU_TESSDATA` (best) a `JU_TESSDATA_FAST` (fast), jinou cestu k programu `JU_TESSERACT`. Složku s modely RapidOCR nastaví `JU_RAPID_MODELY`; bez ní si je RapidOCR při prvním použití stáhne samo. Před stažením se zeptej uživatele.

### Přepínače
| Přepínač | Význam |
|---|---|
| `--mode fast / standard / audited` | viz režimy níže |
| `--limit N` | u NACE jen náhodný vzorek N firem (pevný seed) |
| `--nace-stare` | kód je ze starého třídění (sloupec `NACE` místo `NACE2025`) |
| `--nace-neuplne` | přidá firmy, u kterých RES zná jen kratší kód (`68`), ze kterého obor nejde určit; jinak se jen vypíše jejich počet |
| `--data <dir>` | složka s listinami (`<dir>/sl/<IČO>`), výchozí `<vystup>/data` |
| `--ocr-cache <dir>` | sdílená OCR cache mezi běhy, výchozí `<vystup>/ocr` |
| `--res <res_data.csv>` | seznam firem ČSÚ (RES), nutný jen pro NACE; `--kontrola` napíše, odkud ho stáhnout (asi 550 MB, zeptej se) |

Celý obor o stovkách firem (firmy bez listin jsou v `nestazeno.jsonl`): `python "<KOREN>/justice_ucetni/velky_beh.py" --nace 750 --od 2018 --do 2025 --procesy 4 --vystup <dir>`
(4 firmy souběžně, vždy `standard`; listiny čte jen z `<dir>/data/sl/<IČO>`, přepínač `--data` nemá, takže listiny musí ležet tam), na konci tentýž skript s `--report <dir>` vytvoří CSV a `report.md`.

Kód ukončení: 0 = hotovo, 1 = nic ke zpracování nebo chybí nástroj, 2 = chybné zadání: špatný či chybějící přepínač nebo chybějící seznam RES (výpis „error:“, nic neběželo).

Když do složky firmy přibudou soubory, zopakuj příkaz s novou `--vystup` a přidej `--ocr-cache` předchozího běhu, ať se skeny nečtou znovu.

## 3. Režimy a kaskáda
Další úroveň čte jen to, co předchozí nepřečetla nebo co neprošlo kontrolou součtů.

| Úroveň | fast | standard | audited |
|---|---|---|---|
| 1. XML Finanční správy | ano | ano | ano |
| 2. textová vrstva PDF | ano | ano | ano |
| 3. OCR skenů: Tesseract fast → Tesseract best → RapidOCR (jen obrázkové strany) | – | ano | ano |
| 4. `vision_fronta.csv` = seznam výkazů pro vision | – | – | ano |

`audited` sám žádný model nevolá a nic nestojí, jen vypíše frontu.

**Vision je placené a posílá strany listin poskytovateli modelu.** Spusť ho jen po výslovném souhlasu uživatele v téže
konverzaci, když předtím řekneš počet stran, model a odhad ceny. Klíč API si uživatel nastaví sám do prostředí. Jde to jen
přes adaptér v `justice_ucetni/vision.py`: `uloha(pdf, strany, 'vzz' | 'rozv', out_dir)` →
`cti_vision(uloha, AnthropicAdapter('<přesné ID modelu>'), ico=...)`. Čísla ber jen se stavem `ok` (součty počítá skript);
jako ověřená je označ až při shodě dvou nezávislých čtení (`shoda_dvou_cteni`). Do CSV se vision výsledky samy nezapisují.

## 4. Výstup
| Soubor | Obsah |
|---|---|
| `souhrn.csv` | IČO × rok: hlavní ukazatele, u každého jistota, soubor a strana nebo důvod, proč číslo chybí; sloupce níže |
| `radky.csv` | všechny přečtené řádky výkazů včetně podrobných (zásoby, závazky z obchodních vztahů, čistý obrat …): hodnota v tis. Kč, zdroj, soubor, strana, metoda, jistota, kontroly, poznámka; `varianta = nepřečteno` = řádek je v dokumentu vyplněný, ale nepřečetl se (důvod v poznámce) |
| `uplnost.csv` | stav každého zvoleného roku zvlášť pro VZZ a rozvahu = přehled chybějících let; `radky_vzz` a `radky_roz` = kolik vyplněných řádků se přečetlo (např. 38/41); `neprectene_soubory` = soubory, které nejde otevřít (typicky příloha ve Wordu), s důvodem |
| `chyby.csv` | firmy, které se nepodařilo zpracovat, neplatná IČO a soubory ve složce firmy, které se nečetly |
| `firmy.csv` | jen NACE: vybrané firmy z RES |

**Formát těchto CSV:** oddělovač `;`, kódování UTF-8 s BOM, desetinná tečka. Částky jsou celá čísla v tis. Kč. V Pythonu `csv.DictReader(open(f, encoding='utf-8-sig'), delimiter=';')`; IČO čti jako text, jinak zmizí nuly na začátku.

**Sloupce `souhrn.csv`** (jen jednotlivé závěrky; prázdno = číslo není):
| Sloupec | Obsah |
|---|---|
| `ico`, `rok` | rok = rok konce účetního období |
| `trzby` | I + II; v účelovém členění tržby celkem. Chybí-li ve výkazu řádek II, jen I |
| `provozni_vh` | provozní výsledek hospodaření |
| `odpisy` | E.1 (úpravy hodnot dlouhodobého majetku); když řádek chybí, E celkem s poznámkou |
| `ebitda` | `provozni_vh` + `odpisy` |
| `vh_pred_zdanenim`, `cisty_zisk` | výsledek před zdaněním a za účetní období |
| `aktiva`, `stala_aktiva`, `obezna_aktiva`, `penezni_prostredky` | rozvaha, netto |
| `vlastni_kapital`, `zakladni_kapital`, `cizi_zdroje`, `zavazky` | rozvaha, pasiva |
| `prodej_majetku` | III.1, tržby z prodeje dlouhodobého majetku; nejsou v `trzby` |
| `nakladove_uroky` | nákladové úroky celkem |
| `bankovni_uvery`, `zavazky_spriznene`, `zavazky_spolecnici`, `prijate_zalohy` | dlouhodobé + krátkodobé závazky k bankám, ovládající osobě a podniku s podstatným vlivem, společníkům, přijaté zálohy. Prázdné = rozvaha věřitele neukazuje (zkrácený výkaz), není to nula |
| `<ukazatel>_jistota` | u každého ukazatele výš; u součtu platí nejnižší ze složek |
| `ebitda_marze` | `ebitda` / `trzby` jako podíl: `0.3528` = 35,28 % |
| `zdroj_vzz`, `zdroj_roz` | metoda, soubor a strana, ze které je většina řádků výkazu (XML strany nemá), nebo stav z `uplnost.csv` |
| `poznamka` | odchylky ve výpočtu, rozpory a důvody, proč se vlastní závěrka nepřečetla |
| `zdroj_odlisny` | ukazatele, jejichž číslo je odjinud než ze `zdroj_vzz` / `zdroj_roz`, a odkud. **U zdroje čísla se dívej nejdřív sem.** |

Konsolidované závěrky v souhrnu nejsou. `konsolidace = 1` v `uplnost.csv` znamená, že za rok existují; čísla jsou v `radky.csv` s `entita = konsolidovaná`.

Stavy v `uplnost.csv`:
- `přečteno – <zdroj>`; „(minulé období výkazu t+1)“ = číslo je ze srovnávacího sloupce další závěrky; „minulé období závěrky … nepřevzato: …“ = proč se z ní rok doplnit nepodařilo,
- `nepřečteno – <důvod>`: listina existuje, ale číslo není (nečitelný sken, nesedí součty, XHTML/iXBRL, nelze určit období),
- `nestaženo – <důvod>`: soubor není ve složce. Neznamená to, že závěrka neexistuje, u ručně uložené složky to program nepozná,
- `VZZ nepodána`, `žádná závěrka za tento rok ve Sbírce listin`, `bez dokumentu za tento rok`: ve sbírce není (první jen podle seznamu listin v `index.json`, „nepodána“ podle souborů ve složce; u ruční složky ověř, že je listina celá).

Jistota: `vysoka` (potvrzeno druhým zdrojem nebo úplnými součty), `stredni`, `nizka` (rozpor, před použitím ověřit).

**ROZPOR** v `poznamka` (souhrn) nebo `kontroly` (radky) = dva výkazy uvádějí pro stejný řádek a rok jiné číslo, nebo si výkaz sám odporuje. Text říká, které číslo platí a proč. Druhé číslo je v `radky.csv` pod stejným `ico`, `rok` a `klic` s jinou `varianta`: „původní (před opravou)“ = nahrazené novější závěrkou, „nepoužitá oprava (výkaz t+1)“ = číslo z další závěrky, které se nepřevzalo, „starší verze“ = dřívější podání za týž rok.
**ROZPOR VH**: rozvaha a výsledovka roku jsou z různých závěrek a uvádějí jiný výsledek hospodaření. Obě čísla mají jistotu `nizka`, text jmenuje oba soubory. Nepočítej z nich ROE ani jiný ukazatel, který oba výkazy spojuje, dokud je neověříš.
**Rok** = rok, ve kterém účetní období končí: závěrka k 31. 3. 2026 je rok 2026, i když ji rejstřík vede jako [2025].
Jistota `nizka` u vedlejší varianty se týká odloženého čísla, ne toho vydaného. Rozhoduje jistota u `varianta = hlavní`.

Jistota není záruka: i číslo s jistotou `vysoka` může být chybné. Na čem závisí rozhodnutí, ověř v uvedeném souboru a na straně.

## 5. Co říct uživateli
1. Tabulku hlavních čísel ze `souhrn.csv` (víc než 10 firem: jen shrnutí a cesta k souborům) s jednotkou tis. Kč.
2. Které roky chybí a proč, podle `uplnost.csv`.
3. Čemu nevěřit, v tomto pořadí a vždy se souborem a stranou:
   - ukazatele s jistotou `nizka` v `souhrn.csv`,
   - `poznamka` se slovy ROZPOR, SKOK nebo NEVĚROHODNÉ: řekni obě čísla a které platí,
   - `poznamka` „MARŽE ZKRESLENÁ“: firma prodala majetek nebo nemovitosti mimo tržby (řádek III.1), `ebitda_marze` nepoužívej ani do průměrů,
   - `poznamka` „VLASTNÍ VÝKAZ ROKU“: číslo je jen z další závěrky, s vlastní se neporovnalo,
   - řádky `varianta = nepřečteno` v `radky.csv`: ve výkazu jsou vyplněné, ale nepřečetly se.
   Když nic z toho není, napiš, že program rozpor nenašel, ne že jsou čísla bez chyby.

Pravidla: prázdné číslo není nula a nedopočítává se. Do součtů a přehledů ber z `radky.csv` jen `varianta = hlavní`. Konsolidovaná závěrka je jiná entita, nemíchat s jednotlivou.
Novější závěrka opravuje starší; původní číslo je v `radky.csv` jako jiná `varianta`. Když účetní období nebylo roční (třeba 18 měsíců), minulý sloupec se jako předchozí rok nepoužije. Závěrka s chybným rokem v hlavičce se zařadí podle návaznosti na ostatní roky (varianta „nepoužité podání (chybný rok v hlavičce)“ + text v `kontroly`). Řádek, který se z opravy nepřečetl, se převezme z původní závěrky (nízká jistota, soubor původní závěrky), jen když se jeho součet opravou nezměnil; jinak je „nepřečteno“ a původní číslo stojí v poznámce.

## 6. Kdy se zeptat
- Pro zadanou firmu nejsou listiny ve složce: řekni to a napiš, kam je uložit. Sám je nestahuj.
- NACE vrátí přes 50 firem: řekni počet a odhad času, nabídni `--limit`.
- Cokoli placeného (vision) a stahování seznamu RES.

## 7. Omezení
- **Záměna firmy:** závěrku jiné firmy uloženou omylem do složky program nemusí poznat. XML Finanční správy IČO neobsahuje, takže cizí čísla vyjdou i s jistotou `vysoka` a bez varování. U PDF kontrola chybí, když IČO nejde na stránce přečíst (třeba číslice v rámečcích). Když soubory dodal uživatel, připomeň mu to.
- Výsledovku v účelovém členění čte jen z XML. Z PDF ji nepřečte a ve výstupu může být zavádějící důvod „nesedí identita“.
- Závěrečný řádek běhu nemusí upozornit, že je některý výkaz neúplný. Rozhoduje `uplnost.csv` a prázdná pole v `souhrn.csv`.
- XHTML/iXBRL závěrky (velké emise, ESEF) se nečtou.
- Rok bez vlastní závěrky může mít čísla ze srovnávacího sloupce další závěrky, vždy je to označené.
- Banky a pojišťovny: výsledovka má jinou šablonu a nečte se („nepřečteno – šablona“), z rozvahy jen součty.

## 8. Přehled oboru

Použij, když uživatel zadá obor (NACE) a chce o něm přehled: marže, tržby, vlastníky, zadlužení nebo kandidáty pro PE a M&A. Čísla počítá skript. Nepočítej je sám a nedoplňuj z paměti.

**1. Závěrky.** Musí být hotový výstup oboru (`radky`, `uplnost`, `firmy.csv`), viz spuštění pro NACE. Vzorek z `--limit` přehled označí sám. U vlastního výběru firem napiš do parametru `vzorek_z`, kolik firem má celý obor.

**2. Parametry, ještě před prvním během.**
```
python "<KOREN>/prehled_oboru/prehled.py" --vzor "<dir>/parametry_prehledu.json" --obor "Veterinární činnosti" --nace 75
```
- `roky`: první a poslední rok běhu z kroku 1. Podle nich uprav i `prurez_od`, `od` a `posledni_min`, když běh nekončí minulým rokem.
- `trychtyr`: prahy pro kandidáty. Navrhni je podle toho, co uživatel hledá, důvod napiš do `zduvodneni` a řekni mu je dřív, než uvidí výsledky. `null` = podmínka se nepoužije. Skript si prahy při každém běhu zapisuje a změnu ve zprávě přizná.
- `mzda_majitele`: tržní hrubá měsíční mzda člověka, který by majitele nahradil. Zeptej se uživatele, nebo ji dohledej v ISPV (Informační systém o průměrném výdělku, ispv.cz) podle profese. Vyplň `zdroj` a `k_datu`. Když ji nenajdeš, nech `null` a část se vynechá. Mzdu z jiného oboru nepoužívej.
- `znacky_siti`: názvy řetězců v oboru, pokud je znáš ze zdroje.
- `pasma_mil`: hranice velikosti v mil. Kč. Výchozí 1, 10, 30 a 100 sedí na malé služby, u výroby nebo obchodu je zvyš.

**3. Vlastníci** (veřejné API ARES, 4 dotazy za sekundu, asi 4 minuty na 1 000 firem, přerušený běh naváže):
```
python "<KOREN>/prehled_oboru/vlastnici.py" --firmy "<dir>/firmy.csv" --vystup "<dir>/vlastnici"
```
Ukládá jen klíč osoby, rok narození a data zápisů. Jména nikde nevypisuj a vlastníky ber jen odsud, ne ze stránek rejstříku. Po dokončení nabídni smazání složky `vlastnici`.

**4. Přehled:**
```
python "<KOREN>/prehled_oboru/prehled.py" --data "<výstup oboru>" --firmy "<dir>/firmy.csv" --res "<res_data.csv>" --vlastnici "<dir>/vlastnici" --parametry "<dir>/parametry_prehledu.json" --vystup "<dir>/prehled"
```
Bez `--res` chybí kraje, bez `--vlastnici` část o vlastnících. Potřebuje balíčky `matplotlib` a `openpyxl`. Když listiny neleží v `<výstup oboru>/data`, přidej `--listiny "<složka se sl/>"`, jinak se neukáže počet stažených souborů.

| Soubor | Obsah | Zveřejnit |
|---|---|---|
| `prehled.md` | celá zpráva i s metodikou a omezeními | po kontrole ano |
| `prehled_tabulky.xlsx`, `graf_*.png`, `prehled.json` | tabulky, grafy a všechna čísla | po kontrole ano |
| `INTERNI_firmy.csv` | jmenný seznam s podmínkami, příznaky a zdrojem | ne |

Skupiny pod `min_n` firem skript vypíše jen jako „málo firem“. Hranici nesnižuj, z malé skupiny by šla poznat konkrétní firma.

**5. Kontrola, než výsledek předáš.**
- Přečti `prehled.md` a podívej se na grafy.
- V `INTERNI_firmy.csv` otevři zdrojové stránky u 5 vybraných firem a porovnej tržby a provozní výsledek. Napiš uživateli, kolik jich sedělo.
- Největší firmy v oboru prověř podle činnosti. Jeden velkoobchod může mít většinu tržeb oboru, který s ním jinak nesouvisí.
- Firmy s prodejem majetku (III.1) nad 10 % tržeb do mediánu marže nejdou, jejich počet řekni. U developerů a pronajímatelů jich bývá víc.
- Marži nad 50 % nebo hodně příznaků „velké ostatní výnosy“ prověř v závěrce, tržby bývají v řádku III.

**6. Co uživateli říct**, v tomto pořadí a u každého čísla s počtem firem:
1. pokrytí: kolik firem v oboru je, kolik má závěrku a kolik čitelnou výsledovku,
2. tržby a EBITDA marže: medián a kvartily, ne průměr, a jednou větou, jak se marže počítá,
3. marže po mzdě majitele, označená jako horní mez opravy,
4. vlastníci a podíl majitelů 60+,
5. zadlužení a kdo firmy financuje (banky, skupina, společníci, zálohy), jen když je rozpis závazků aspoň u `min_n` firem,
6. kandidáti: počet, prahy a jak se počet mění s prahy; jména jen v interním souboru,
7. co z dat vyvodit nejde.

**7. Co dohledat k oboru** (do `poznamky_k_oboru`, ke každé větě zdroj a datum; co nenajdeš, vynech):
- kdo obor platí a kdo určuje ceny (pojišťovny, stát, regulace),
- povolení a kvalifikace: smí firmu vlastnit někdo mimo profesi,
- kolik lidí podniká jako živnostníci, protože v závěrkách nejsou (ČSÚ, profesní komora),
- počet provozoven z oborového registru, ceníky z webů, počet pracovníků,
- řetězce a dosavadní převzetí v Česku a v zahraničí.

Cituj původního vlastníka dat, ne článek, který je převzal.

**Netvrď:**
- že jde o celý trh: výsledovku řada malých firem nezveřejňuje,
- že se skupiny liší, když se jejich 95% intervaly mediánu překrývají,
- že jeden údaj způsobuje druhý,
- že nový vlastník znamená prodej: může jít o dědictví, rodinu nebo vlastní holding,
- že majitel 60+ chce prodat,
- kolik firma stojí: ceny transakcí v datech nejsou.

## 9. Pro vývoj
Testy na umělých datech, bez sítě: `python -m pytest` v `<KOREN>`. Pro složku s už staženými daty existuje i
`python -m justice_ucetni <koren_dat> <vystup> --ico … --tesseract <cache>` (spouštět z `<KOREN>`).

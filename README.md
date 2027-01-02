# justice-ucetni-zaverky

Skill pro Claude a samostatný program v Pythonu. Z účetních závěrek českých firem ve Sbírce listin přečte výsledovku a rozvahu po řádcích. U každého čísla uvede soubor, stranu, způsob čtení a jistotu. Z výstupu za celý obor umí sestavit přehled: pokrytí, tržby, EBITDA marže, zadlužení a vlastníky.

Čte XML Finanční správy, PDF s textem i skeny. Číslo, které nejde přečíst nebo ověřit, zůstane prázdné a výstup uvede důvod.

## Listiny si dodáš sám

Program nic nestahuje. Závěrky si najdeš ve Sbírce listin veřejného rejstříku (portál justice.cz, hledání podle IČO) a uložíš je na disk. Listiny pro vývoj a měření se stáhly automaticky, u měření pomalu a s denním limitem. Veřejná verze stahovač neobsahuje, protože ho robots.txt rejstříku zakazuje.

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
- **Další rok:** přidej i závěrku za rok po posledním požadovaném. Její sloupec minulého období čísla ověří a případně opraví.

`index.json` není potřeba. Když ho složka má, platí jen soubory v něm uvedené:
```
{"docs": [{"rok": 2023, "popis": "účetní závěrka [2023]", "datum": "30.6.2024", "soubory": ["vykazy.pdf", "data.xml"]}],
 "vsechny_roky": [2021, 2023]}
```
Povinné je `rok` (číslo) a `soubory` (názvy v téže složce). `popis` a `datum` podání (`d.m.rrrr`) jsou nepovinné: popis a datum pomáhají poznat jiný konec období a listinu bez výsledovky, podle data se pozná novější verze XML za týž rok. `vsechny_roky` jsou roky všech závěrek firmy ve Sbírce listin. Vyplň je, jen když seznam znáš celý, jinak pole vynech. Program podle něj rozlišuje, co ve Sbírce není a co jen chybí ve složce.

Co se z ní přečte a co ne, ukáže `python actor_main.py --kontrola --data <data>`. Nečtené soubory jsou i ve výstupu v `chyby.csv`. Rok, ke kterému ve složce nic není, má v `uplnost.csv` stav „nestaženo – ve složce firmy není soubor za tento rok“. Program v takovém případě neví, jestli závěrka ve Sbírce je.

## Instalace

Python 3.13 (na jiné verzi netestováno), potom:

```
pip install -r requirements.txt
python actor_main.py --kontrola
```

Druhý příkaz vypíše, co na počítači chybí. Nic z následující tabulky není součástí této složky.

| Co | K čemu | Licence |
|---|---|---|
| [Poppler](https://poppler.freedesktop.org/) | text a obrázky z PDF, nutné vždy | GPL |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | čtení skenů | Apache-2.0 |
| modely `ces` a `osd` z [tessdata_best](https://github.com/tesseract-ocr/tessdata_best) a [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) | čeština pro Tesseract | Apache-2.0 |
| [RapidOCR](https://github.com/RapidAI/RapidOCR), modely z [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | třetí pokus u skenů, nepovinné; modely si stáhne při prvním použití | Apache-2.0 |
| onnxruntime | běh modelů RapidOCR | MIT |
| Pillow | práce s obrázky | MIT-CMU |
| matplotlib | grafy v přehledu oboru | vlastní licence odvozená od PSF |
| openpyxl | tabulky v přehledu oboru | MIT |
| pytest | testy | MIT |
| anthropic | jen placené čtení modelem, nepovinné, v `requirements.txt` není | viz balíček |

Poppler program jen spouští jako samostatný příkaz. Hledá ho v `JU_POPPLER`, potom v `PATH` a na Windows mezi balíčky WinGet. `pdftotext`, který se instaluje s Gitem pro Windows, nestačí, protože kazí češtinu.

Modely Tesseractu patří do `data/tessdata/` (`ces.traineddata` z tessdata_best a `osd.traineddata` z tessdata_fast) a `data/tessdata_fast/` (`ces.traineddata` a `osd.traineddata` z tessdata_fast). Jiné umístění nastaví `JU_TESSDATA`, `JU_TESSDATA_FAST` a `JU_TESSERACT`, složku s modely RapidOCR `JU_RAPID_MODELY`.

Pro práci s celým oborem je potřeba seznam firem `res_data.csv` z [otevřených dat ČSÚ](https://opendata.csu.gov.cz/soubory/od/od_org03/res_data.csv) (asi 550 MB). Patří do `data/`, jinam přes `--res` nebo `JU_RES`.

## Použití

Jako skill: celou složku zkopíruj mezi skilly Claude Code (`~/.claude/skills/`) a napiš například „závěrky pro IČO 11111119 za 2020–2024“. Postup pro model je v `SKILL.md`.

Z příkazové řádky (IČO v příkladech jsou vymyšlená):

```
python actor_main.py --ico 11111119 22222227 --od 2020 --do 2024 --data <data> --vystup <složka>
python actor_main.py --nace 750 --od 2020 --do 2024 --seznam
python justice_ucetni/velky_beh.py --nace 750 --od 2018 --do 2025 --vystup <složka>
```

Kód oboru se zadává podle CZ-NACE 2025, starší třídění zapne `--nace-stare`.

Výstupem jsou `souhrn.csv` (hlavní ukazatele), `radky.csv` (všechny řádky se zdrojem) a `uplnost.csv` (co se přečetlo, co chybí a proč). Hodnoty jsou v tisících Kč, `ebitda_marze` je podíl (0.35 = 35 %) a EBITDA = provozní výsledek + odpisy (E.1). CSV mají oddělovač `;`, kódování UTF-8 s BOM a desetinnou tečku. Popis sloupců, variant a jistot je v `SKILL.md`, oddíl 4.

## Přesnost

Parser se měřil třikrát: 27. 12. 2026 na náhodných firmách ze všech oborů, 29.–31. 12. 2026 na pekárnách a 2. 1. 2027 na firmách z oboru elektro, voda a topení. Vždy na firmách, které předtím neviděl.

**Předchozí zveřejněná verze (31. 12. 2026) měla vážnou chybu.** Když výsledovka uvádí vedle názvu řádku čísla účtů, třeba „Tržby za prodej zboží (účty 604)“, mohla vydat číslo účtu jako částku, tedy tržby 604, a ostatní roky posunout. Je to opravené. **Pokud máš výstupy z dřívější verze, spusť je znovu,** nebo v nich aspoň hledej tržby 601, 602 a 604.

### Test na oboru elektro, voda a topení (2. 1. 2027)

Nejnovější měření, kód čtení je stejný jako v této složce. Náhodně bylo vylosováno 100 firem (CZ-NACE 2025 43.21 a 43.22), hodnotilo se 42 z nich, které podaly tutéž závěrku jako PDF i XML. Parser dostal jen PDF, správné hodnoty jsou z XML. Pravidla vznikla před stažením a podle těchto firem se nic neopravovalo.

Firmy s XML mívají PDF s textem. Skeny jsou proto umělé: stránky se převedly na obrázek, mírně pootočily a zhoršily.

| | nenulových hodnot běžného roku | nevydáno | špatně nebo navíc |
|---|---|---|---|
| PDF s textem, předchozí verze | 2 355 | 14 (0,6 %) | 0 |
| **PDF s textem, tato verze** | **2 355** | **6 (0,3 %)** | **0** |
| umělé skeny, předchozí verze | 1 687 | 113 (6,7 %) | 18 |
| **umělé skeny, tato verze** | **1 687** | **30 (1,8 %)** | **2** |

- Chyby se počítají ze sloupců běžného i minulého roku, nevydané hodnoty jen z běžného.
- Obě chyby této verze jsou z jednoho výkazu: časové rozlišení aktiv se vydalo správně a ještě jednou na prázdném řádku, s nízkou jistotou.
- Skutečné skeny bývají horší než umělé, s razítky a rukou psanými čísly. Firma se 100 a více zaměstnanci je mezi 42 hodnocenými jen jedna.

### Test na dalších 137 pekárnách (31. 12. 2026)

Firmy, které podaly aspoň jednu závěrku za roky 2019–2025, u každé jeden náhodně vybraný rok. Podle těchto firem se před měřením nic neopravovalo.

| | nenulových hodnot | špatně přečteno | nevydáno |
|---|---|---|---|
| 55 firem, srovnání s XML | 1 116 | 0 | 55 (4,9 %) |
| 82 firem jen s PDF, srovnání s předem uloženým opisem | 2 172 | 0 | 148 (6,8 %) |
| **celkem 137 firem** | **3 288** | **0** | **203 (6,2 %)** |

- Dvě hodnoty se od opisu liší o 1 tisíc Kč kvůli zaokrouhlení přesné poloviny. Jedna neshoda byla překlep v opisu, součty ve výkazu potvrdily číslo parseru a opis se opravil.
- Opis z PDF dělal jazykový model a člověk ho nekontroloval.
- Měřila se verze těsně před zveřejněnou 31. 12. 2026. Po měření přibylo pět oprav, zčásti podle týchž firem. S nimi je nevydáno 132 hodnot (4,0 %) a špatná žádná, to už ale není nezávislý výsledek.

**Verze zveřejněná 30. 12. 2026 měla dvě vážné chyby.** Našly se na jiných 54 pekárnách, které podaly jen PDF, u dvou z nich:

- Výkaz „v celých korunách“ (i „zaokrouhleno na celé koruny“) vydala jako tisíce, tedy čísla tisíckrát větší.
- Na druhé straně jedné rozvahy vzala sloupec minulého roku.

Obě jsou opravené od 31. 12. 2026. Výstupy ze starší verze spusť znovu, hlavně u malých firem, které podávají jen PDF.

### Test na pekárnách (30. 12. 2026)

Výrobci pečiva (CZ-NACE 10.71), jen s.r.o. a a.s. se známým počtem zaměstnanců. U každé firmy jeden náhodně vybraný rok. Počítají se nenulové hodnoty.

| | 20 firem, PDF i XML | 63 firem, jen PDF proti XML téže firmy |
|---|---|---|
| nenulových hodnot | 1 071 | 2 696 |
| správně | 993 | 2 510 |
| zkomolené nebo vymyšlené číslo | 0 | 0 |
| správné číslo na nesprávném řádku | 1 | 2 |
| nevydáno | 58 (5,4 %) | 125 (4,6 %) |

Zbytek do celku jsou hodnoty, které firma změnila v závěrce za další rok. Parser pak vydá novější číslo a původní uloží jako jinou variantu.

Celkem jsou to 3 chyby na zhruba 3 500 vydaných hodnot. S 95% jistotou podíl chyb nepřesahuje asi 1 ze 400. Tato mez bere hodnoty jako nezávislé, hodnoty jedné firmy na sobě ale závisí.

**Tyto výsledky platí pro verze kódu, které na těch firmách běžely, ne přesně pro tuto.** Všechny tři chyby se potom opravily, spolu s častými příčinami nevydaných hodnot. Po opravách mají tytéž firmy 0 špatných hodnot a 2,6 % nevydaných. To už není nezávislý výsledek, protože se opravovalo i podle nich.

Slabiny testu:

- Srovnávací hodnoty z PDF četl jazykový model z obrázků stran dřív, než na firmách běžel parser. Hlavní hodnoty potom prošel člověk, podrobné řádky ne.
- Firmy, které podávají i XML, mívají čitelnější PDF. Druhý sloupec je proto nejspíš o něco lepší než běžný stav.
- Všechno jsou pekárny, u jiných oborů může výsledek vyjít jinak.

### Test na náhodných firmách (27. 12. 2026)

Zbytek oddílu Přesnost platí pro verzi parseru `9439dcb`. Kód v této složce je novější. Kontrola na stejných listinách nenašla proti verzi z 29. 12. žádné nové špatné číslo ani pokles pokrytí. Je to kontrola, že opravy nic nepokazily, ne nové nezávislé měření.

### Změny od tohoto měření

- Pozná sloupec s čísly účtů a nevydá ho za částky.
- Když na skenu chybí sloupec minulého roku nebo nesedí součty, zkusí další program na čtení skenů a výsledek přijme, jen když souhlasí hlavní čísla.
- Nečitelnou daň dopočítá, když ostatní čísla kolem sedí přesně, a označí ji jako dopočtenou.
- Pozná výkaz v celých korunách a převede ho na tisíce.
- Sloupec běžného a minulého roku na dalších stranách rozvahy ověří podle strany, kde je jistý.
- Přečte malé výsledovky s několika vyplněnými řádky bez čísel řádků.
- Když skener uložil k výsledovce text bez čísel, přečte stranu z obrázku.
- Řádky se stejným názvem (třeba dlouhodobé a krátkodobé pohledávky z obchodních vztahů) rozliší podle vytištěného označení.
- Přečte výkaz s řádky v náhodném pořadí a název rozdělený na dva řádky. Chybějící součtový řádek už nezahodí sousední hodnoty.
- Razítko auditorské firmy s jejím IČO už neznamená, že výkaz patří jiné firmě.
- Čáru tabulky ze skenu už nevydá za číslici bez potvrzení druhým čtením nebo přesným součtem.
- Firmy oboru se vybírají podle CZ-NACE 2025. Dřív program hledal kód ve sloupci se starým tříděním a u změněných kódů (třeba 68.12) vybral jiné firmy.
- Když účetní období v PDF netrvalo rok, minulý sloupec se nevydává za předchozí rok.
- U firem s hospodářským rokem bere program konec období i z popisu a data listin v `index.json`, když se na něm shodují aspoň dva roky. Rok závěrky pak nezávisí na tom, které roky si vybereš.
- Když rozvaha a výsledovka téhož roku uvádějí jiný výsledek hospodaření, dostanou obě čísla nízkou jistotu a poznámku „ROZPOR VH“.
- `souhrn.csv` má nové sloupce: prodej majetku, nákladové úroky, úvěry, závazky ke skupině a společníkům, přijaté zálohy. Zkreslenou EBITDA marži označí poznámka.
- Soubor zařazený k jinému roku je v `uplnost.csv` vidět i u roku, pod kterým byl podaný.

### Jak se měřilo

Náhodně bylo vylosováno 70 firem ze 666 881 firem všech oborů. Závěrku za roky 2018–2025 jich mělo ve Sbírce listin 52, 13 nemělo žádnou a 5 jen za jiné roky. U každé z těch 52 se hodnotil jeden náhodně vybraný rok. Pravidla vznikla před losem, verze parseru se zmrazila před stažením listin a čtení závěrek bylo uložené dřív, než parser na vzorku běžel. Podle chyb nalezených na tomto vzorku se parser neopravoval.

**Srovnávací hodnoty z PDF četl jazykový model** z obrázků stránek, ne člověk. Model dělal i kontrolu výsledku. Hodnoty z XML četl samostatný skript. Druhé čtení jiným modelem proběhlo jen na čtyřech závěrkách, v 261 nenulových hodnotách nebyl rozdíl. Po porovnání se žádná srovnávací hodnota neopravovala.

### Spolehlivost

| | špatně | podíl | 95% interval |
|---|---|---|---|
| nenulové hodnoty | 2 z 1 389 | 0,14 % | 0,02–0,52 % |
| **firmy s aspoň jednou chybou** | **2 z 50** | **4,0 %** | **0,5–13,7 %** |

Hodnoty jedné firmy na sobě závisí, opatrnější je proto číslo po firmách. Interval pro hodnoty závislost nezohledňuje. Do počtu 50 firem patří ty, u kterých parser vydal aspoň jedno číslo.

Obě chyby:

- Na skenu přečetl parser u časového rozlišení aktiv 1 místo 0.
- U ostatních finančních výnosů ponechal číslo z vlastní závěrky (140), i když firma částku v další závěrce přesunula do jiného řádku. Vlastní závěrka se přečetla správně, platí ale novější číslo.

| Jistota ve výstupu | špatně ze všech vydaných hodnot včetně nul |
|---|---|
| `vysoka` | 0 z 1 350 (horní mez 0,27 %) |
| `stredni` | 2 ze 768 (0,26 %) |
| `nizka` | 0 z 59 (malý počet, nic nedokládá) |

### Pokrytí

Parser vydal 1 347 z 1 484 vyplněných nenulových hodnot (90,8 %). U PDF jsou mezery časté, hlavně u skenů.

| Zdroj | vydáno | špatné hodnoty | firmy s chybou |
|---|---|---|---|
| XML | 515 z 515 (100 %) | 1 z 515 | 1 z 20 |
| PDF s textem | 516 z 578 (89,3 %) | 0 z 544 | 0 z 18 |
| sken | 316 z 391 (80,8 %) | 1 z 330 | 1 z 11 |

Chybějících 137 hodnot je v 9 výkazech 7 firem. Pět výkazů se nepřečetlo vůbec, hlavně kvůli nejasným jednotkám nebo nesedícím součtům, a výstup u nich uvádí důvod. Žádný existující výkaz ve vzorku parser neoznačil jako nepodaný.

**Na co výstup neupozorní:** když má firma výsledovku v účelovém členění a další závěrka ji uvádí v druhovém, parser vydá druhové řádky z další závěrky. Řádky účelového členění pak chybí bez důvodu (2 výsledovky, 26 hodnot).

### Čas

Všech 70 firem trvalo 2 hodiny a 11 minut na jednom počítači s 8 vlákny, 4 procesy souběžně a s prázdnou pamětí OCR, bez stahování. Skeny četl Tesseract s modelem fast, potom Tesseract s modelem best a nakonec RapidOCR ve variantě `m2000`, tedy výchozí režim `standard`. Pro jinou variantu výsledky neplatí.

### Předchozí měření

Starší verze `6725214` měla na jiných 120 náhodných firmách 15 špatných z 2 170 nenulových hodnot (0,69 %), chybu u 3 z 83 firem (3,6 %) a pokrytí 97,5 %. Vzorky jsou z různých firem, rozdíl mezi nimi proto není čistě vliv úprav parseru.

## Omezení

- Program se může splést. Hodnoty s jistotou `nizka` a řádky s poznámkou „ROZPOR“ před použitím ověř v uvedeném souboru a na uvedené straně.
- **Záměna firmy:** závěrku jiné firmy uloženou omylem do složky program nemusí poznat. XML Finanční správy IČO neobsahuje, takže cizí čísla vyjdou i s jistotou `vysoka` a bez varování. U PDF kontrola chybí, když IČO nejde na stránce přečíst (třeba číslice v rámečcích). Před spuštěním zkontroluj, že soubory patří firmě, podle které je složka pojmenovaná.
- Čte výkazy podnikatelů podle vyhlášky 500/2002 Sb. Banky a pojišťovny mají jinou výsledovku a ta se nečte.
- Výsledovku v účelovém členění čte jen z XML. Z PDF ji nepřečte a ve výstupu může být zavádějící důvod „nesedí identita“.
- Závěrečný řádek běhu nemusí upozornit, že je některý výkaz neúplný. Rozhoduje `uplnost.csv` a prázdná pole v `souhrn.csv`.
- Závěrky ve formátu XHTML/iXBRL a staré soubory Office (`.ole`) neumí otevřít. Které to jsou, vypíše v `uplnost.csv`, sloupec `neprectene_soubory`.
- Řada malých firem výsledovku nezveřejňuje. Přehled oboru proto neplatí pro celý trh.
- Skeny jsou pomalé, na běžném počítači desítky sekund na stranu. Firma se 180 naskenovanými stranami trvala skoro 3 hodiny, když vedle ní běželo osm dalších.
- Když ve výkazu nesedí součet s podřádky, podrobné řádky se nevydají („řádek nepřečten – součet s podřádky nesedí“), i když jsou čitelné. Chyba může být ve výkazu samotném.
- Některé skeny, výkazy na barevném podkladu a graficky upravené výroční zprávy nepřečte.
- Vlastníci v přehledu oboru se berou z veřejného API ARES. Ukládá se zástupný klíč osoby, rok narození a data zápisů, ne jména. Po dokončení přehledu tu složku smaž.
- Není to účetní, daňové ani investiční poradenství.

## Testy

```
python -m pytest
```

Testy běží na umělých datech a bez sítě. Čísla „katalog N“, „chyba N“, „nález N“ a „příklad“ v komentářích odkazují na interní seznam chyb a skutečné výkazy, které součástí složky nejsou.

## Licence

MIT, viz `LICENSE`.

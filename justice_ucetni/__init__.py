"""justice_ucetni – extrakce a audit účetních závěrek ze Sbírky listin (justice.cz) pro libovolné odvětví.

Moduly: sablony (řádky a identity), pdf (poppler), text (řádky, čísla, kvalita textu), ocr (zdroje OCR, otáčení),
trideni (typ dokumentu, vrstvy, šablona, jednotky), cteni (čtečky), dokument (kaskáda text → OCR), xml_fs,
jednotky, validace, pipeline (výběr, návaznost, statusy), vystup, listiny (co je na disku a co se vezme), vstupy (složky s podáními), vision (úlohy pro LLM).
"""
__version__ = '0.1.0'

# VLC sa uglovima (DVD multi-angle) za Mac i Windows

Zvanični VLC ne može da menja ugao kamere (angle) na DVD-u tokom puštanja:
ima samo podešavanje "DVD angle" koje se nikad ne primeni, a stavka
*Navigation › DVD Menu › Angle* samo otvori meni diska.

Ova verzija je zasnovana na VLC-u 3.0 i dodaje promenu ugla i poboljšanja DVD navigacije (`patches/`).

| Taster | Šta radi |
|---|---|
| **U** | sledeći ugao (1 → 2 → 3 → 1), na ekranu piše `Angle 2/3` |

U je taster koji VLC inače ne koristi ni na Macu ni na Windows-u; svi ostali
tasteri su isti kao u običnom VLC-u. Taster se menja u *Preferences › Hotkeys*
(„Next DVD angle“). Podešavanje *DVD angle* (Preferences › Show All ›
Input/Codecs › Access modules › DVD with menus) sada stvarno bira početni ugao.

## DVD meniji

DVD-Video ISO možeš otvoriti kao običan fajl. Prepoznavanje podržava i slike
diska koje imaju samo UDF. Za disk ili ISO možeš izabrati i *Media › Open Disc › DVD*.
U Windows verziji VLC može da otvori `VIDEO_TS` i preko privremeno montiranog
ISO-a kada direktno čitanje slike diska ne uspe. Ako taj pristup nije dostupan,
u Exploreru možeš montirati ISO i u VLC-u izabrati montirani DVD uređaj.

Podešavanje *Start directly in menu* u modulu *DVD with menus* uključeno je
podrazumevano. VLC pokušava da preskoči uvod i otvori glavni meni. Ako početni
meni bez dugmadi traži dugo zadržavanje slike, VLC pokušava da otvori drugi
glavni meni diska. Isključi podešavanje ako želiš da odgledaš autorski uvod.
Dugmad i isticanje u meniju rade i kada je obična traka titlova isključena.

## Instalacija

Otvori **Releases** (desno na stranici) i skini zip:

- **mac-apple-silicon** — Mac sa M čipom. Raspakuj i prevuci **VLC Angle.app** u
  Applications (može da stoji pored običnog VLC-a). Aplikacija nije potpisana kod
  Apple-a, pa je prvi put dozvoli u *System Settings › Privacy & Security ›
  Open Anyway*, ili u Terminalu:
  `xattr -dr com.apple.quarantine "/Applications/VLC Angle.app"`
- **windows-64bit** — raspakuj bilo gde, pokreni `vlc.exe` iz tog foldera i
  otvori ISO iz njegovog menija *Media*.

## Kako se pravi

GitHub Actions (`.github/workflows/build.yml`) skine VLC sa
github.com/videolan/vlc, primeni zakrpe i sastavi Mac i Windows verziju.
Probni paketi iz pull requesta dostupni su u odeljku *Artifacts* tog builda.
Nova verzija VLC-a: *Actions › VLC sa uglovima › Run workflow* i upiši tag (npr. `3.0.24`).

Licenca: GPLv2 / LGPLv2.1, kao VLC.

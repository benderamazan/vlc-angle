# VLC sa uglovima (DVD multi-angle) za Mac i Windows

Zvanični VLC ne može da menja ugao kamere (angle) na DVD-u tokom puštanja:
ima samo podešavanje "DVD angle" koje se nikad ne primeni, a stavka
*Navigation › DVD Menu › Angle* samo otvori meni diska.

Ova verzija je zvanični VLC 3.0 + mala izmena (`patches/`):

| Taster | Šta radi |
|---|---|
| **U** | sledeći ugao (1 → 2 → 3 → 1), na ekranu piše `Angle 2/3` |

U je taster koji VLC inače ne koristi ni na Macu ni na Windows-u; svi ostali
tasteri su isti kao u običnom VLC-u. Taster se menja u *Preferences › Hotkeys*
(„Next DVD angle“). Podešavanje *DVD angle* (Preferences › Show All ›
Input/Codecs › Access modules › DVD with menus) sada stvarno bira početni ugao.

## Instalacija

Otvori **Releases** (desno na stranici) i skini zip:

- **mac-apple-silicon** — Mac sa M čipom. Raspakuj i prevuci **VLC Angle.app** u
  Applications (može da stoji pored običnog VLC-a). Aplikacija nije potpisana kod
  Apple-a, pa je prvi put dozvoli u *System Settings › Privacy & Security ›
  Open Anyway*, ili u Terminalu:
  `xattr -dr com.apple.quarantine "/Applications/VLC Angle.app"`
- **windows-64bit** — raspakuj bilo gde i pokreni `vlc.exe` iz foldera.

## Kako se pravi

GitHub Actions (`.github/workflows/build.yml`) skine VLC sa
github.com/videolan/vlc, primeni zakrpu i sastavi Mac i Windows verziju.
Nova verzija VLC-a: *Actions › VLC sa uglovima › Run workflow* i upiši tag (npr. `3.0.24`).

Licenca: GPLv2 / LGPLv2.1, kao VLC.

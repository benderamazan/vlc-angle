# VLC sa uglovima (DVD multi-angle) za Mac

Zvanični VLC ne može da menja ugao kamere (angle) na DVD-u tokom puštanja:
ima samo podešavanje "DVD angle" koje se nikad ne primeni, a stavka
*Navigation › DVD Menu › Angle* samo otvori meni diska.

Ova verzija je zvanični VLC 3.0 + mala izmena (`patches/`):

| Taster | Šta radi |
|---|---|
| **A** | sledeći ugao (1 → 2 → 3 → 1), na ekranu piše `Angle 2/3` |
| **Option + A** | odnos stranica slike (aspect ratio) — ranije je bio na A |

Taster se menja u *VLC › Settings › Hotkeys* („Next DVD angle“).
Podešavanje *DVD angle* (Preferences › Show All › Input/Codecs › Access modules ›
DVD with menus) sada stvarno bira početni ugao.

## Instalacija

1. Otvori **Releases** (desno na stranici) i skini zip:
   - `apple-silicon` — Mac sa M1/M2/M3/M4… čipom
   - `intel` — stariji Intel Mac
2. Raspakuj i prevuci **VLC Angle.app** u Applications (može da stoji pored običnog VLC-a).
3. Aplikacija nije potpisana kod Apple-a. Prvi put:
   *System Settings › Privacy & Security* › dole **Open Anyway**,
   ili u Terminalu:
   ```
   xattr -dr com.apple.quarantine "/Applications/VLC Angle.app"
   ```

## Kako se pravi

GitHub Actions (`.github/workflows/build-macos.yml`) skine VLC sa
github.com/videolan/vlc, primeni zakrpu i sastavi VLC.app za oba procesora.
Nova verzija VLC-a: *Actions › VLC sa uglovima › Run workflow* i upiši tag (npr. `3.0.24`).

Licenca: GPLv2 / LGPLv2.1, kao VLC.

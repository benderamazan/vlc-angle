# VLC sa uglovima (DVD multi-angle) za Mac i Windows

Zvanični VLC ne može da menja ugao kamere (angle) na DVD-u tokom puštanja:
ima samo podešavanje "DVD angle" koje se nikad ne primeni, a stavka
*Navigation › DVD Menu › Angle* samo otvori meni diska.

Ova verzija je zasnovana na VLC-u 3.0 i dodaje promenu ugla i poboljšanja DVD navigacije (`patches/`).

| Sistem | Taster za sledeći ugao |
|---|---|
| Windows | **3** |
| macOS | **U** |

Na DVD-u sa više kamera svaki pritisak bira sledeći ugao u krug (1 → 2 → 3 → 1).
Na ekranu se pri promeni prikazuje, na primer, `Angle 2/3`.
Na Windowsu dva brza pritiska na **3** pomeraju izbor za dva ugla.
Točkić ne menja ugao. Preslikavanje slike na DVD-u je isključeno.

Početni ugao biraš u *Preferences › Show All › Input/Codecs › Access modules › DVD with menus › DVD angle*.

## Pokretanje na Windowsu

Raspakuj kompletan ZIP u nov folder i pokreni `vlc.exe`. Sačuvaj i `plugins/plugins.dat`.
To je indeks dodataka koji omogućava da se njihove biblioteke učitaju tek kad zatrebaju.
Ako program za raspakivanje promeni datume fajlova ili obrišeš indeks, prvi start može trajati duže.
Plejer obnavlja indeks u svom folderu kada ima dozvolu za upis. Postavke i sačuvane pozicije klipova ostaju odvojene.

## Komande za Windows

Dok video ide u prozoru ili preko celog ekrana, drži taster i okreni točkić miša.
Dva brza pritiska istog tastera poništavaju samo njegov efekat.
Red za **3** u sledećoj tabeli važi samo za obične video-fajlove.

| Taster | Skrol gore | Skrol dole | Dva pritiska |
|---|---|---|---|
| **Ctrl** ili **R** | 90° udesno | 90° ulevo | Vrati početnu rotaciju |
| **3** | Obrni gore i dole | Obrni levo i desno | Poništi oba preslikavanja |
| **2** | +0,25 EV | −0,25 EV | Vrati ekspoziciju na 0 EV |

Dvaput brzo pritisni i otpusti **Shift** za izlaz iz plejera. Za reset rotacije
pritisni i otpusti **Ctrl** dvaput. Razmak između otpuštanja može biti do 550 ms.
Kombinacije sa drugim tasterima, točkićem i prevlačenjem ne računaju se kao pritisci.

**Q** ili srednje dugme miša uključuje Ultra. Dva brza pritiska uključuju Ultra+.
Ponovnim pritiskom gasiš efekat. Na Direct3D 11 i Direct3D 9 filter ublažava
šum i nazubljene ivice. WinGDI koristi jednostavnije skaliranje i ublažava šum
na 32-bitnom prikazu do 2.073.600 piksela. Za ekspoziciju koristi Direct3D 11
sa hardverskim prikazom titlova. Za reset ekspozicije radi i **Alt+0**.
Komande su dostupne i iz menija *Video*. Na donjoj traci, desno od dugmeta za ponavljanje,
klikni na fotoaparat da sačuvaš trenutni kadar. Format i odredište biraš u
*Tools › Preferences › Video › Video snapshots*.

Podešavanja ostaju kad se klip ponavlja. Sledeći klip kreće bez efekata.
Na DVD-u se primenjuju tokom naslova, dok se meni prikazuje u izvornom položaju.
Naziv klipa se podrazumevano vidi dve sekunde samo pri otvaranju.

**←** i **→** listaju lokalne video-fajlove u krug. Redosled je po imenu kada
pokreneš plejer. Na donjoj traci možeš da izabereš sortiranje po datumu izmene.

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

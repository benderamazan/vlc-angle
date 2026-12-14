# VLC Angle za Apple Silicon

Ovo je probna verzija za macOS na procesorima porodice M. Ciljna arhitektura je arm64. Windows izdanje se gradi odvojeno.

## Preuzimanje

Na stranici [Apple Silicon player](https://github.com/benderamazan/vlc-angle/actions/workflows/mac-preview.yml) otvori poslednje uspešno izvršavanje. U odeljku **Artifacts** preuzmi **mac-faststart**. Raspakuj obe ZIP arhive u Finderu. Zatvori prethodni plejer i prevuci **VLC Angle.app** u Applications. Paket ima lokalni ad hoc potpis i nema Apple notarizaciju.

**mac-cross** je međukorak napravljen na Intel Macu. Na Apple Siliconu ugrađeni VLC pravi indeks dodataka pre završnog potpisivanja. Indeks koristi relativne putanje, pa se cela aplikacija može premestiti. Paket zadržava redovnu proveru izmenjenih dodataka. Posle raspakivanja testovi proveravaju potpis, spisak modula, DVD meni, reprodukciju i vreme do pojave prozora bez snimka. Merenje na virtuelnim Mac računarima ne simulira duže mirovanje diska.

## Komande u prozoru i preko celog ekrana

Pri pokretanju je za obične lokalne snimke uključen **Repeat One**. Plejer ponavlja samo trenutni klip. Ako promeniš režim, izbor važi do izlaska iz aplikacije. Za DVD i ISO automatsko ponavljanje se isključuje. Kada se vratiš na običan snimak, vraća se tvoj izbor.

Za komande mišem ili trackpadom drži pokazivač na videu. Za skrol na trackpadu koristi dva prsta. Za označavanje oblasti drži Shift, klikni i povuci. Za pomeranje uvećanog kadra koristi taster Control (⌃). Kad koristiš ćirilični raspored, fizički tasteri Q, E i R zadržavaju funkcije iz tabele.

| Komanda | Radnja |
| --- | --- |
| Klik na sliku / dvoklik | Pauza ili nastavak / ceo ekran |
| ← / → | Prethodni ili sledeći snimak u folderu, u krug |
| A–Z / Date | Ime ili datum poslednje izmene, od najstarijeg. Pri svakom startu se bira ime. |
| Skrol ili E / Shift + E | Frejm napred ili nazad. Inercija na trackpadu se ignoriše. |
| Shift + povlačenje | Zumiraj označenu oblast. Ceo izbor ostaje u kadru. |
| Control + povlačenje | Pomeri uvećanu sliku |
| 1 | Prvi pritisak prikazuje 100% oko kursora u fizičkim pikselima. Sledeći uklapa ceo video. |
| Control + skrol ili R + skrol | Rotiraj po 90°. Dvaput Control ili R vraća početni položaj. |
| 2 + skrol | Ekspozicija u koracima od 0,25 EV. Dvaput 2 vraća nulu. |
| 3 + skrol u fajlu | Gore obrće sliku vertikalno, dole horizontalno. Dvaput 3 vraća sliku. |
| 3 tokom DVD naslova | Sledeći ugao, bez skrola, ako disk ima više uglova |
| Q ili srednji klik | Jednom Ultra, dvaput brzo Ultra+, sledeći pritisak isključuje efekat |
| Dvaput brzo Shift ili Esc | Zatvori aplikaciju tokom gledanja |

Za izlaz pomoću miša u G HUB-u dodeli bočnom tasteru **Keys → Left Shift**. Dva kratka pritiska u razmaku do 0,45 sekundi zatvaraju plejer. Klik levim tasterom, označavanje oblasti i skrol prekidaju tu komandu.

U celom ekranu pomeri pokazivač u donja 24 pt da bi se pojavili traka i zvuk. Na DVD-u postoji i dugme za glavni meni. U DVD meniju pritisak na dugme odmah bira stavku. Za ulazak ili izlazak iz celog ekrana dvoklikni na deo slike van dugmadi ili na crnu marginu. Drugi klik na dugmetu se ignoriše kako se komanda ne bi ponovila na sledećem ekranu. Strelice i Enter i dalje služe za izbor stavki.

Zum, položaj, rotacija i filteri ostaju pri ponavljanju istog snimka. Novi snimak kreće bez efekata. Plejer pamti do 2.048 nedovršenih lokalnih fajlova kada je uključena istorija. Kad za klip još nema pozicije ili zapis ima neispravnu vrednost, sledeće čuvanje upisuje novu poziciju uz očuvanje ostale istorije. Ranije sačuvana VLC podešavanja mogu imati prednost nad novim podrazumevanim vrednostima.

Ako pritisneš **1** blizu ivice, plejer pomeri kadar do kraja slike bez otvaranja dodatnog praznog prostora. Ako je kursor u crnoj margini ili van prozora, koristi sredinu trenutno vidljivog dela. Ponovni pritisak zadržava rotaciju, ekspoziciju i Ultra režim.

Za lokalne H.264 klipove (avc1/avc3) do 921.600 piksela i 60 fps, plejer pri automatskom izboru daje prednost softverskom dekoderu. Već tokom reprodukcije pamti do 64 frejma, ukupno do 64 MiB, za skrol unazad i Shift + E. Za ostale formate softverski dekoder pri kretanju po frejmovima čuva do osam slika uz ograničenje od 192 MiB. Broj zavisi od formata i rezolucije. VideoToolbox koristi sopstvene bafere. Pri skoku van sačuvanih frejmova plejer može ponovo da dekodira deo klipa od prethodnog ključnog frejma.

## Lokalna kompilacija i provere

Za lokalnu kompilaciju potrebni su Apple Silicon Mac, Xcode sa izabranim alatima, Git, Python 3 i Homebrew sa paketima pkgconf i zstd. Iz raspakovanog projekta pokreni sledeću komandu.

```bash
bash Build-Apple-Silicon.command
```

Skripta preuzima VLC 3.0.24 i odgovarajuće VideoLAN biblioteke, primenjuje zakrpe i upisuje ZIP u novi podfolder pored skripte. Proverava arhitekturu i potpis, zatim izbor dugmadi DVD menija, pokretanje naslova, povratak u meni i frejmove testnog H.264 snimka promenljive brzine. Ako Mac ne nudi ubrzani OpenGL, plejer pokušava da prikaže sliku softverski. Na virtuelnom Macu test proverava i prvi iscrtani frejm. Samo ako nema dostupnog OpenGL konteksta ili ekrana, test koristi pomoćni izlaz bez prikaza.

Vremena u testu predstavljaju dolazak dekodiranog frejma u memoriju. Za poređenje brzine na stvarnom ekranu koristi iste izvorne snimke na obe platforme. Posebno proveri HEVC sa dugim razmakom između ključnih frejmova, ProRes 422, portretni snimak na Retina ekranu i 8K uz uključeni i isključeni Ultra+.

## Ograničenja

- DVD čuva najviše 15 prethodnih frejmova. U samom meniju nema kretanja po frejmovima.
- Provera obuhvata DVD-Video slike sa UDF i sa ISO 9660 sistemom datoteka. Ako čitanje preko UDF-a ne uspe, plejer traži VIDEO_TS u lokalnom ISO fajlu i čita ga bez montiranja i raspakivanja. Za ovaj način čitanja delovi istog DVD naslova u više VOB fajlova moraju da budu uzastopno zapisani na disku.
- Efekti su namenjeni standardnom ravnom videu. Za 360° i poseban XYZ12 prikaz zadržan je postojeći način iscrtavanja.

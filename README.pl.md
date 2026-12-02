# WX3in1 pod Linuksem — konfigurator wiersza poleceń i notatki z inżynierii wstecznej

Digipeater APRS / stacja meteorologiczna [Microsat WX3in1](http://www.microsat.com.pl/) —
Mini, Plus 1.0 i Plus 2.0 — jest konfigurowany narzędziami dostępnymi wyłącznie pod
Windows („WX3in1 Mini Configurator”, „WX3in1 Plus Configurator”). Niniejszy projekt to
**linuksowy odpowiednik CLI** (`wx3in1ctl.py`, wyłącznie biblioteka standardowa Pythona 3,
bezpośredni dostęp do `/dev/hidraw`) wraz z kompletnymi notatkami z inżynierii wstecznej
protokołu, firmware’u i konfiguracji, zweryfikowanymi na rzeczywistym sprzęcie.

Wszystko, co poniżej, uzyskano przez analizę statyczną `WX3in1 Mini Configurator.exe`
v1.21 (pefile + capstone), a następnie **potwierdzono na rzeczywistym urządzeniu**.
Narzędzia obsługują również starszy **WX3in1 Plus 1.0** (firmware v1.41) — sekcja
o kompatybilności pod koniec.

## Użycie

```
python3 wx3in1ctl.py scan                      # listuje urządzenia WX3in1
python3 wx3in1ctl.py read -o cfg.bin --verify  # odczyt EEPROM konfiguracji (6144 B Mini / 2048 B Plus 1.0)
python3 wx3in1ctl.py write cfg.bin --verify    # zapis z powrotem (suma kontrolna nagłówka poprawiana automatycznie)
python3 wx3in1ctl.py fwver                     # wersja firmware (tylko tryb konfiguracji)
python3 wx3in1ctl.py upload fw.hash            # flash firmware (strony 0xFE)
python3 wx3in1ctl.py dump cfg.bin --strings    # pola w formie czytelnej
python3 wx3in1ctl.py raw 0xfb 0                # wysyła dowolne polecenie surowe
python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe"  # wyciąga firmware z pliku EXE
python3 wx3in1cfg_gen.py -b base.bin -o new.bin ...          # generuje blob konfiguracji z opcji
```

### Generowanie bloba konfiguracji

Zacznij od bloba odczytanego z urządzenia (wszystkie pola spoza listy pozostają nienaruszone):

```
python3 wx3in1ctl.py read -o base.bin
python3 wx3in1cfg_gen.py -b base.bin -o new.bin \
    --callsign F1ABC --lat 49.1458 --lon -0.2265 \
    --passcode 12345 --dhcp
python3 wx3in1ctl.py write new.bin --verify
```

`--lat/--lon` akceptują stopnie dziesiętne (konwertowane automatycznie) lub natywny
format APRS `DDMM.MM` (`4908.75N`). `--static --ip A --gw B --mask C --dns D` przełącza
na statyczne IP zamiast `--dhcp`. Suma kontrolna nagłówka jest przeliczana automatycznie.
SSID nie jest obsługiwany (ustaw go w interfejsie WWW) — jego offset w blobie nie jest
potwierdzony.

Dostęp do urządzenia bez roota (uprawnienia ACL są tracone przy każdym podłączeniu USB):

```
sudo setfacl -m u:<użytkownik>:rw /dev/hidrawN
```

**Tryb konfiguracji** = kabel USB już podłączony **w momencie włączania zasilania**
(miga dioda PC/PACKET). Urządzenie nie działa normalnie, dopóki podłączony jest USB.
Odłącz USB i zrestartuj zasilanie, aby wrócić do normalnej pracy.

## Protokół USB-HID (zweryfikowany na Mini i Plus 1.0)

- USB: Mini `0483:A04B` „Microsat WX3in1 Mini Digipeater”, Plus 1.0 `0483:A04C`,
  Plus 2.0 `0483:A124`. Raporty HID 64-bajtowe, bez report ID.
- EEPROM konfiguracji = strony 32-bajtowe: Mini 192 strony = 6144 bajtów,
  Plus 1.0 64 strony = 2048 bajtów.

| Operacja | Żądanie | Odpowiedź |
|---|---|---|
| Odczyt strony | `0xFC, strona u16le` | `0xFC, strona u16le, 32 bajty, suma u16le tych 32 bajtów` |
| Zapis strony | `0xFD, strona u16le, 32 bajty, suma u16le` | ACK `0xFD` w bajcie 0 |
| Zapis flash firmware | `0xFE, strona u16le, 32 bajty, suma u16le` | ACK `0xFE` |
| Wersja firmware | `0xFB` | `0xFB, u32le wersja×100` (tryb konfiguracji → `121` = v1.21) |

## Firmware (Mini)

Od wersji v1.11 firmware jest **wbudowany w plik EXE konfiguratora** jako zasób
RT_RCDATA `#1` (219 136 bajtów = 6848 stron po 32). Wyodrębnij go dołączonym narzędziem
(biblioteka standardowa, sprawdza wynik urzędowym md5):

```
python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe"
# -> wx3in1mini_fw_v1.21.hash (219136 bajtów, md5 27ff070b616c50f2e2aff4e0e3ce17e7)
```

Przesyłanie = surowy zapis stron 0..6847 poleceniem `0xFE`, **bez transformacji i bez
komendy finalizującej**. Maksymalny rozmiar 0x3C000 (240 KiB). Blob jest zaszyfrowany;
tylko urządzenie potrafi go zastosować.

Urządzenia nie da się „zbrykować” (instrukcja §10.3): tryb konfiguracji USB oraz
odczyt/zapis stron przeżywają nieudane wgranie, więc poprawny ponowny przesył zawsze
naprawia.

## Struktura bloba konfiguracji — Mini (6144 bajty)

- **Bajty 0..1 = suma kontrolna: zwykła suma (u16le) bajtów 4..6144.** Nieaktualna suma
  powoduje odrzucenie konfiguracji przy starcie: **migają wszystkie diody**. Każdy blob
  poprawiany ręcznie musi ją przeliczyć ponownie (`_fixsum()` w wx3in1ctl.py robi to
  automatycznie przy `write`).
- Wersja pod offsetem 6 (`v1.21`); musi odpowiadać wersji firmware, inaczej
  **migają wszystkie diody** (instrukcja §10.3).
- Znane pola (offsety w bajtach): wersja fw 6, znak wywoławczy 14 i 106, szerokość
  geograficzna 29, długość geograficzna 38, path 53, passcode APRS-IS 123,
  serwer APRS-IS 140, NTP 501, blok sieciowy 528-552 (bajt trybu @533:
  **0 = statyczne IP, 1 = DHCP**; IP @534, brama @538, maska @542, DNS @546 — ignorowane
  w trybie DHCP), użytkownik/hasło/port telnet i WWW od 1668.
- Frazy path dla poszczególnych komunikatów powtarzają się co ~116 bajtów od 556.
- Pozycja GPS: łańcuchy ASCII w formacie APRS `DDMM.MM` pod offsetami 29 (szerokość,
  np. `4908.75N`) i 38 (długość, np. `00013.59E`). Stopnie dziesiętne nie działają:
  kropka musi oddzielać minuty od ich setnych (`49.1458°` → `4908.75N`, inaczej
  urządzenie odczytuje cyfry ponownie i zwraca wartość ×100).

## Diagnostyka diod LED (obserwowano na Mini)

| Stan diod | Znaczenie |
|---|---|
| Zielona, powolne miganie | praca normalna |
| Wszystkie diody migają | konfiguracja odrzucona: niezgodność wersji fw/konfiguracji lub nieaktualna suma nagłówka |
| Tylko czerwona Power, nic więcej, brak enumeracji USB | usterka sprzętowa (zasilanie / bateria RTC w zwarciu) — najpierw sprawdź szynę 3,3 V |

## Studium przypadku: „niewidzialne urządzenie” po konfiguracji fabrycznej (Mini)

Konfiguracja fabryczna zawiera statyczne `192.168.2.2/24`, *ale* bajt trybu @533 = 1 =
**DHCP**, więc w sieci `192.168.1.0/24` urządzenie po prostu bierze adres DHCP i znajduje
się je na liście DHCP routera / przez `nmap -sn` (nazwa mDNS `wx3in1mini`). Pola
statyczne to mylące tropy, dopóki @533 nie ustawiono na 0. Działanie zweryfikowane:
ping + telnet (port 23) + WWW (port 80).

## Kompatybilność z WX3in1 Plus 1.0

Zweryfikowano na rzeczywistym WX3in1 **Plus 1.0** z firmware **v1.41** (ostatnia
oficjalna wersja, 2013). To wycofany Plus 1.0, *nie* nowszy Plus 2.0.

- W trybie konfiguracji urządzenie zgłasza się jako USB `0483:A04C` „Microsat WX3in1
  Digipeater (HID Bootloader)”; `scan`/`read`/`write`/`fwver` działają bez zmian
  (wykrywanie automatyczne). Egzemplarze sprzed stycznia 2013 zgłaszają się jako modem
  szeregowy CDC-ACM — nieobsługiwane przez te narzędzia.
- Protokół HID jest identyczny bajt po bajcie. Zweryfikowano na urządzeniu: `0xFC`,
  `0xFD`, `0xFB`. Flash (`0xFE`) nietestowany na Plus — i niepotrzebny: oficjalny pakiet
  v1.41 zawiera firmware już w postaci jawnej jako `wx3in1plus_firmware_v141.hash`
  (155 648 bajtów, md5 `064df124585fcf030e6f690128fa88f5`), bez wydobywania z EXE.
- EEPROM konfiguracji ma **2048 bajtów** (64 strony; poza jej końcem urządzenie odpowiada
  `0xAA`, a `read` sam się zatrzymuje). Zasada sumy kontrolnej nagłówka jest identyczna,
  a `wx3in1cfg_gen.py` sam rozpoznaje rozmiar bloba.
- Wspólne offsety pól: znak wywoławczy 14/106, szerokość 29, długość 38, passcode
  APRS-IS 123, serwer APRS-IS 140. Główne różnice: Plus 1.0 **nie ma DHCP** (tylko
  statyczne IP), a blok sieciowy jest przesunięty o bajt: IP @533, brama @537, maska
  @541, DNS @545. `--dhcp` jest odrzucany dla blobów 2048-bajtowych;
  `--ip/--gw/--mask/--dns` działają. Offsety haseł WWW/telnet są inne (nie zmapowane).
- Interfejs administracji WWW różni się od Mini: odpowiadają tylko `/` i `/radio.shtml`.
- Zweryfikowano pełny łańcuch: poprawione statyczne IP generatorem, zapis przez USB,
  restart bez USB → urządzenie startuje i działa normalnie (ping + telnet :23 +
  WWW :80 dostępne).
- **WX3in1 Plus 2.0** (USB `0483:A124`, firmware wbudowany w EXE konfiguratora jak
  w Mini) wygląda na tę samą konstrukcję, ale nie był tu testowany.

🇬🇧 [English version](README.md) · 🇫🇷 [Version française](README.fr.md)

## Pliki

| Plik | Opis |
|---|---|
| `wx3in1ctl.py` | narzędzie CLI |
| `wx3in1fw_extract.py` | wydobywa firmware z oficjalnego EXE konfiguratora |
| `wx3in1cfg_gen.py` | generuje blob konfiguracji z opcji CLI (suma kontrolna automatycznie) |
| `config_example.bin` | zanonimizowany przykład konfiguracji 6144 B (fikcyjny znak wywoławczy i hasła) |

Binaria producenta (EXE konfiguratora, instrukcje, bloby firmware `.hash`) są © Microsat
i nie są tu redystrybuowane — pobierz je ze strony Microsat i przepuść przez
`wx3in1fw_extract.py` (md5 referencyjny w sekcji Firmware).

## Podziękowania

Podziękowania dla firmy Microsat (projekt: Mateusz Płociński SQ3PLX) za jakość tego
dobrze zaprojektowanego i długo wspieranego urządzenia. Oficjalna strona produktu
WX3in1 Mini:
https://microsat.com.pl/product_info.php?products_id=62

## Kwestie prawne

Projekt nieoficjalny, niepowiązany z firmą Microsat. Microsat jest znakiem towarowym
swojego właściciela.

Kod źródłowy i dokumentacja w tym repozytorium są na licencji MIT
(zobacz [LICENSE](LICENSE)). Pliki własnościowe Microsat (EXE konfiguratora,
podręczniki, bloby firmware `.hash`) nie są objęte tą licencją.

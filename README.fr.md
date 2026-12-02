# WX3in1 sous Linux — configurateur en ligne de commande & notes de rétro-ingénierie

Le digipeater APRS / station météo [Microsat WX3in1](http://www.microsat.com.pl/) —
Mini, Plus 1.0 et Plus 2.0 — se configure avec des outils Windows uniquement
(« WX3in1 Mini Configurator », « WX3in1 Plus Configurator »). Ce projet
est un **équivalent en ligne de commande pour Linux** (`wx3in1ctl.py`, bibliothèque
standard Python 3 uniquement, accès direct à `/dev/hidraw`), accompagné de notes
complètes de rétro-ingénierie sur le protocole, le firmware et la configuration,
validées sur matériel réel.

Tout ce qui suit a été obtenu par analyse statique de `WX3in1 Mini Configurator.exe`
v1.21 (pefile + capstone), puis **vérifié sur un appareil réel**. Les outils supportent
aussi le plus ancien **WX3in1 Plus 1.0** — voir la section compatibilité en fin de page.

## Utilisation

```
python3 wx3in1ctl.py scan                      # liste les appareils WX3in1
python3 wx3in1ctl.py read -o cfg.bin --verify  # lit l'EEPROM config (6144 o Mini / 2048 o Plus 1.0)
python3 wx3in1ctl.py write cfg.bin --verify    # les réécrit (checksum d'en-tête corrigé automatiquement)
python3 wx3in1ctl.py fwver                     # version du firmware (mode config uniquement)
python3 wx3in1ctl.py upload fw.hash            # flash du firmware (pages 0xFE)
python3 wx3in1ctl.py dump cfg.bin --strings    # champs lisibles
python3 wx3in1ctl.py raw 0xfb 0                # envoie n'importe quelle commande brute
python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe"  # extrait le firmware de l'EXE
python3 wx3in1cfg_gen.py -b base.bin -o new.bin ...          # génère un blob de config
```

### Générer un blob de configuration

Partez d'un blob lu sur l'appareil (tous les champs non listés restent intacts) :

```
python3 wx3in1ctl.py read -o base.bin
python3 wx3in1cfg_gen.py -b base.bin -o new.bin \
    --callsign F1ABC --lat 49.1458 --lon -0.2265 \
    --passcode 12345 --dhcp
python3 wx3in1ctl.py write new.bin --verify
```

`--lat/--lon` acceptent les degrés décimaux (convertis automatiquement) ou le format
APRS natif `DDMM.MM` (`4908.75N`). `--static --ip A --gw B --mask C --dns D` bascule
en IP statique au lieu de `--dhcp`. Le checksum d'en-tête est recalculé automatiquement.
Le SSID n'est pas couvert (à régler dans l'interface WWW) ; son offset dans le blob
n'est pas confirmé.

Accès à l'appareil sans root (l'ACL est perdue à chaque rebranchement USB) :

```
sudo setfacl -m u:<utilisateur>:rw /dev/hidrawN
```

**Mode config** = câble USB déjà branché **à la mise sous tension** (LED PC/PACKET
clignote). L'appareil ne fonctionne pas normalement tant que l'USB est branché.
Débranchez l'USB et redémarrez pour revenir au fonctionnement normal.

## Protocole USB-HID (vérifié sur Mini et Plus 1.0)

- USB : Mini `0483:A04B` « Microsat WX3in1 Mini Digipeater », Plus 1.0 `0483:A04C`,
  Plus 2.0 `0483:A124`. Rapports HID de 64 octets, sans report ID.
- EEPROM de configuration = pages de 32 octets : Mini 192 pages = 6144 octets, Plus 1.0 64 pages = 2048 octets.

| Opération | Requête | Réponse |
|---|---|---|
| Lecture de page | `0xFC, page u16le` | `0xFC, page u16le, 32 octets, somme u16le des 32 octets` |
| Écriture de page | `0xFD, page u16le, 32 octets, somme u16le` | ACK `0xFD` en octet 0 |
| Écriture flash firmware | `0xFE, page u16le, 32 octets, somme u16le` | ACK `0xFE` |
| Version firmware | `0xFB` | `0xFB, u32le version×100` (mode config → `121` = v1.21) |

## Firmware (Mini)

Depuis la v1.11, le firmware est **embarqué dans l'EXE du configurateur** : ressource
RT_RCDATA nommée `#1` (219 136 octets = 6848 pages de 32). Extrayez-le avec l'outil
inclus (bibliothèque standard uniquement, vérifie le résultat contre les md5 officiels) :

```
python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe"
# -> wx3in1mini_fw_v1.21.hash (219136 octets, md5 27ff070b616c50f2e2aff4e0e3ce17e7)
```

L'upload = écriture brute des pages 0..6847 en `0xFE`, **sans transformation ni commande
de finalisation**. Taille maximale 0x3C000 (240 Kio). Le blob est chiffré ; seul
l'appareil sait l'appliquer.

L'appareil ne peut pas être briqué (manuel §10.3) : le mode config USB et la lecture/
écriture de pages survivent à une application défaillante ; un re-upload correct répare toujours.

## Structure du blob de configuration — Mini (6144 octets)

- **Octets 0..1 = checksum : somme simple (u16le) des octets 4..6144.** Un checksum périmé
  fait rejeter la configuration au démarrage : **toutes les LED clignotent**. Tout blob
  modifié à la main doit le recalculer (`_fixsum()` dans wx3in1ctl.py le fait
  automatiquement avant `write`).
- Chaîne de version à l'offset 6 (`v1.21`) ; elle doit correspondre à la version du firmware,
  sinon **toutes les LED clignotent** (manuel §10.3).
- Champs connus (offsets en octets) : version fw 6, indicatif 14 & 106, latitude 29, longitude 38,
  chemin 53, passcode APRS-IS 123, serveur APRS-IS 140, NTP 501, bloc réseau 528-552
  (octet de mode @533 : **0 = IP statique, 1 = DHCP** ; IP @534, passerelle @538, masque
  @542, DNS @546 — ignorés en mode DHCP), utilisateur/mot de passe/port telnet et WWW à partir de 1668.
- Les chaînes de chemin par message se répètent tous les ~116 octets à partir de 556.
- Position GPS : chaînes ASCII au format APRS `DDMM.MM` aux offsets 29 (latitude, ex.
  `4908.75N`) et 38 (longitude, ex. `00013.59E`). Les degrés décimaux ne fonctionnent pas :
  le point doit séparer les minutes de leurs centièmes (`49.1458°` → `4908.75N`, sinon
  l'appareil réinterprète les chiffres et renvoie une valeur ×100).

## Diagnostic par les LED (observé sur Mini)

| État des LED | Signification |
|---|---|
| Verte, clignotement lent | fonctionnement normal |
| Toutes les LED clignotent | config rejetée : version fw/config incohérente ou checksum d'en-tête périmé |
| Rouge Power seule, rien d'autre, aucune énumération USB | matériel (alimentation / pile RTC en court-circuit) — vérifier d'abord le 3,3 V |

## Étude de cas : « appareil invisible » avec la config d'usine (Mini)

La configuration d'usine contient une IP statique `192.168.2.2/24`, *mais* l'octet de mode
@533 vaut 1 = **DHCP** : sur un LAN en `192.168.1.0/24`, l'appareil prend donc simplement
un bail DHCP et se retrouve dans la liste du routeur / via `nmap -sn` (nom mDNS
`wx3in1mini`). Les champs statiques sont des leurres tant que @533 vaut 1. Vérifié
fonctionnel : ping + telnet (port 23) + WWW (port 80).

## Compatibilité WX3in1 Plus 1.0

Vérifié sur un vrai WX3in1 **Plus 1.0** avec le firmware **v1.41** (dernière version
officielle, 2013). Il s'agit du Plus 1.0 discontinued, *pas* du Plus 2.0 plus récent.

- En mode config, l'appareil s'énumère en USB `0483:A04C` « Microsat WX3in1 Digipeater
  (HID Bootloader) » ; `scan`/`read`/`write`/`fwver` fonctionnent sans changement
  (détection automatique). Les exemplaires vendus avant janvier 2013 s'énumèrent en
  modem série CDC-ACM — non pris en charge par ces outils.
- Le protocole HID est identique octet pour octet. Vérifié sur l'appareil : `0xFC`,
  `0xFD`, `0xFB`. Le flash (`0xFE`) n'a pas été testé sur le Plus — et est inutile :
  le package officiel v1.41 fournit déjà le firmware en clair
  (`wx3in1plus_firmware_v141.hash`, 155 648 o, md5 `064df124585fcf030e6f690128fa88f5`),
  sans extraction depuis l'EXE.
- L'EEPROM de configuration fait **2048 octets** (64 pages ; au-delà l'appareil répond
  `0xAA` et `read` s'arrête tout seul). La règle de checksum d'en-tête est identique et
  `wx3in1cfg_gen.py` détecte la taille du blob tout seul.
- Offsets de champs communs : indicatif 14/106, latitude 29, longitude 38, passcode
  APRS-IS 123, serveur APRS-IS 140. Différences notables : le Plus 1.0 n'a **pas de
  DHCP** (IP statique uniquement) et son bloc réseau est décalé d'un octet : IP @533,
  passerelle @537, masque @541, DNS @545. `--dhcp` est refusé sur les blobs de 2048 o ;
  `--ip/--gw/--mask/--dns` fonctionnent. Les offsets des mots de passe WWW/telnet
  diffèrent (non cartographiés).
- Son interface d'administration WWW diffère de celle du Mini : seules `/` et
  `/radio.shtml` répondent.
- Chaîne complète vérifiée : IP statique corrigée avec le générateur, écriture par USB,
  redémarrage sans USB → l'appareil démarre et fonctionne normalement (ping + telnet :23
  + WWW :80 accessibles).
- Le **WX3in1 Plus 2.0** (USB `0483:A124`, firmware embarqué dans son EXE comme celui du
  Mini) semble de même conception mais n'a pas été testé ici.

🇬🇧 [English version](README.md) · 🇵🇱 [Wersja polska](README.pl.md)

## Fichiers

| Fichier | Description |
|---|---|
| `wx3in1ctl.py` | l'outil en ligne de commande |
| `wx3in1fw_extract.py` | extrait le firmware de l'EXE officiel du configurateur |
| `wx3in1cfg_gen.py` | génère un blob de config depuis des options CLI (checksum automatique) |
| `config_example.bin` | exemple anonymisé de config (6144 o, indicatif et mots de passe fictifs) |

Les binaires propriétaires (EXE du configurateur, manuels, blobs firmware `.hash`) sont
© Microsat et ne sont pas redistribués ici — téléchargez-les sur le site de Microsat et
passez-les dans `wx3in1fw_extract.py` (md5 de référence dans la section Firmware).

## Remerciements

Merci à Microsat (conception : Mateusz Płociński SQ3PLX) pour la qualité de cet
appareil bien conçu et durablement soutenu. Page officielle du WX3in1 Mini :
https://microsat.com.pl/product_info.php?products_id=62

## Mentions légales

Projet non officiel, sans lien avec Microsat. Microsat est une marque de son propriétaire.

Le code source et la documentation de ce dépôt sont sous licence MIT
(voir [LICENSE](LICENSE)). Les fichiers propriétaires de Microsat (EXE du
configurateur, manuels, blobs firmware `.hash`) ne sont pas couverts par
cette licence.

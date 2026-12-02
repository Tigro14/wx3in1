# WX3in1 Mini sous Linux — configurateur en ligne de commande & notes de rétro-ingénierie

Le digipeater APRS / station météo [Microsat WX3in1 Mini](http://www.microsat.com.pl/)
se configure avec un outil Windows uniquement (« WX3in1 Mini Configurator »). Ce projet
est un **équivalent en ligne de commande pour Linux** (`wx3in1ctl.py`, bibliothèque
standard Python 3 uniquement, accès direct à `/dev/hidraw`), accompagné de notes
complètes de rétro-ingénierie sur le protocole, le firmware et la configuration,
validées sur matériel réel.

Tout ce qui suit a été obtenu par analyse statique de `WX3in1 Mini Configurator.exe`
v1.21 (pefile + capstone), puis **vérifié sur un appareil réel**.

## Utilisation

```
python3 wx3in1ctl.py scan                      # liste les appareils WX3in1
python3 wx3in1ctl.py read -o cfg.bin --verify  # lit les 6144 octets d'EEPROM config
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

## Protocole USB-HID

- USB `0483:A04B` « Microsat WX3in1 Mini Digipeater ». Rapports HID de 64 octets, sans report ID.
- EEPROM de configuration = 192 pages × 32 octets = 6144 octets.

| Opération | Requête | Réponse |
|---|---|---|
| Lecture de page | `0xFC, page u16le` | `0xFC, page u16le, 32 octets, somme u16le des 32 octets` |
| Écriture de page | `0xFD, page u16le, 32 octets, somme u16le` | ACK `0xFD` en octet 0 |
| Écriture flash firmware | `0xFE, page u16le, 32 octets, somme u16le` | ACK `0xFE` |
| Version firmware | `0xFB` | `0xFB, u32le version×100` (mode config → `121` = v1.21) |

## Firmware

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

## Structure du blob de configuration (6144 octets)

- **Octets 0..1 = checksum : somme simple (u16le) des octets 4..6144.** Un checksum périmé
  fait rejeter la configuration au démarrage : **toutes les LED clignotent**. Tout blob
  modifié à la main doit le recalculer (`_fixsum()` dans wx3in1ctl.py le fait
  automatiquement avant `write`).
- Chaîne de version page 6 (`v1.21`) ; elle doit correspondre à la version du firmware,
  sinon **toutes les LED clignotent** (manuel §10.3).
- Champs connus : page 6 version fw, pages 14 & 106 indicatif, p28 latitude, p38 longitude,
  p53 chemin, p123 passcode APRS-IS, p140 serveur APRS-IS, p501 NTP, p528-552 bloc réseau
  (octet de mode @533 : **0 = IP statique, 1 = DHCP** ; IP @534, passerelle @538, masque
  @542, DNS @546 — ignorés en mode DHCP), p1668+ utilisateur/mot de passe/port telnet et WWW.
- Les chaînes de chemin par message se répètent tous les ~116 octets à partir de 556.
- Position GPS : chaînes ASCII au format APRS `DDMM.MM` aux offsets 29 (latitude, ex.
  `4908.75N`) et 38 (longitude, ex. `00013.59E`). Les degrés décimaux ne fonctionnent pas :
  le point doit séparer les minutes de leurs centièmes (`49.1458°` → `4908.75N`, sinon
  l'appareil réinterprète les chiffres et renvoie une valeur ×100).

## Diagnostic par les LED

| État des LED | Signification |
|---|---|
| Verte, clignotement lent | fonctionnement normal |
| Toutes les LED clignotent | config rejetée : version fw/config incohérente ou checksum d'en-tête périmé |
| Rouge Power seule, rien d'autre, aucune énumération USB | matériel (alimentation / pile RTC en court-circuit) — vérifier d'abord le 3,3 V |

## Étude de cas : « appareil invisible » avec la config d'usine

La configuration d'usine contient une IP statique `192.168.2.2/24`, *mais* l'octet de mode
@533 vaut 1 = **DHCP** : sur un LAN en `192.168.1.0/24`, l'appareil prend donc simplement
un bail DHCP et se retrouve dans la liste du routeur / via `nmap -sn` (nom mDNS
`wx3in1mini`). Les champs statiques sont des leurres tant que @533 vaut 1. Vérifié
fonctionnel : ping + telnet (port 23) + WWW (port 80).

## Fichiers

| Fichier | Description |
|---|---|
| `wx3in1ctl.py` | l'outil en ligne de commande |
| `wx3in1fw_extract.py` | extrait le firmware de l'EXE officiel du configurateur |
| `wx3in1cfg_gen.py` | génère un blob de config depuis des options CLI (checksum automatique) |
| `config_example.bin` | exemple anonymisé de config (6144 o, indicatif et mots de passe fictifs) |
| `NOTES.md` | journal de debug complet (FR), y compris les phases ratées |

Les binaires propriétaires (EXE du configurateur, manuels, blobs firmware `.hash`) sont
© Microsat et ne sont pas redistribués ici — téléchargez-les sur le site de Microsat et
passez-les dans `wx3in1fw_extract.py` (md5 de référence dans la section Firmware).

## Remerciements

Merci à Microsat (conception : Mateusz Płociński SQ3PLX) pour la qualité de cet
appareil bien conçu et durablement soutenu. Page officielle du WX3in1 Mini :
https://microsat.com.pl/product_info.php?products_id=62

## Mentions légales

Projet non officiel, sans lien avec Microsat. Microsat est une marque de son propriétaire.

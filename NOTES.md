# WX3in1 Mini sous Linux — notes de projet (2026-12-01)

## Outil Linux : `wx3in1ctl.py` (Python 3 stdlib, /dev/hidraw, aucune dépendance)

Protocole USB-HID inversé depuis « WX3in1 Mini Configurator.exe » v1.21 (Borland C++Builder,
analyse statique pefile+capstone), **validé sur le device réel**.

- Device : VID:PID `0483:A04B`, « Microsat WX3in1 Mini Digipeater », `/dev/hidrawN` selon le branchement.
- Trames : 64 octets, pas de report ID (le EXE Windows utilise 65 octets avec un 0x00 leading ; hidraw s'en charge).
- Pages : 192 pages × 32 o = 6144 o d'EEPROM config.

| Opération | Requête | Réponse |
|---|---|---|
| Lire page | `0xFC, page u16le` | `0xFC, page u16le, 32 octets, somme u16le des 32 octets` |
| Écrire page | `0xFD, page u16le, 32 octets, somme u16le` | ACK `0xFD` en byte 0 |
| Écrire flash (firmware) | `0xFE, page u16le, 32 octets, somme u16le` | ACK `0xFE` |
| Info/version firmware | `0xFB` | `0xFB, u32le version×100` (bootloader/mode config uniquement → 121 = v1.21) |

Commandes CLI : `scan`, `read [-o f] [--verify]`, `write f [--verify]`, `dump`, `put`, `puti`, `raw`,
`fwver`, `upload f.hash`, `selftest`.

Accès sans root : `sudo setfacl -m u:<user>:rw /dev/hidrawN` (reperdu à chaque rebranchement USB ;
la règle udev `TAG+="uaccess"` n'a pas fonctionlé ici).

## Firmware

- Le firmware est **embarqué dans l'EXE** du configurateur (depuis v1.11) : ressource RT_RCDATA
  nommée `#1`, 219 136 o (6848 pages de 32). Extraite → `wx3in1mini_fw_v1.21.hash`.
- Upload = écriture brute page 0..6847 en 0xFE, **sans transformation ni commande de finalisation**
  (revu octet par octet dans le désassemblage : fonction page-writer `0x4432f0`, boucle `0x442e6c`,
  FindResourceA(hInst, #1, RT_RCDATA)). Max 0x3C000 o (240 Ko) sinon « Firmware file too long ».
- **Test réel effectué** : `upload wx3in1mini_fw_v1.21.hash` → 6848 pages ACKées,
  « Firmware upgrade success », device redémarré et ré-énuméré USB à 20:23:22 (`dmesg`).
  Config d'origine (v1.21, compatible) conservée, backup : `device_cfg.bin` (6144 o).

## Épilogue panne (2 déc.)

- Cause de la panne totale du 1er déc : **alimentation** (réinit de l'alim → device revenu).
  3,3 V présents, CR2032 hors de cause.
- Device revenu en mode config, config relue **identique au backup** (cmp OK).
- Séquence §10.3 rejouée proprement : `write device_cfg.bin` (verify OK) puis `upload` (6848 ACK).
- `0xFB` en mode config : **121 (v1.21) avant tout flash** → `0x0802245E` après le 1er flash,
  **inchangé** après le 2e (valeur stable, probablement adresse de crash de l'appli enregistrée,
  ou champ d'état — plus « 121 »). 0xFC/0xFD/0xFE marchent toujours.
- 1er upload : device rebooté seul (dmesg 20:23:21→20:23:22). 2e upload : pas de reboot
  (image déjà appliquée, device qui détecte « identique »).
- Mode normal SANS USB : LED Status éteinte, lien Ethernet up (PHY OK) mais **aucune trame**
  (pas d'ARP/DHCP vus, MAC STMicro `00:04:4b` absente du /24), telnet/ping morts.
  → l'application boot partiellement (PHY initialisé) puis se plante avant réseau/LED status.
- Le `.hash` est chiffré (pas de strings lisibles) — pas de diff possible avec un .ruf clair-terrain;
  seul le device sait l'appliquer.
- À faire : capture tcpdump (ARP/DHCP 30 s) pour confirmer app plantée ; si plantée → tester
  firmware **v1.20** (zip configurateur v1.20 site Microsat) avec config v1.20 correspondante.

## Cause probable trouvée (2 déc., ~02:00)

- Le `.hash` uploadé (20:29) était **mal extrait** : identique au RT_RCDATA #1 décalé de
  **0x60 octets** (commence à raw 0x13fab0 au lieu de 0x13fa50, même taille 219136, préfixe commun = 0).
  Les 2 uploads contenaient donc une image chiffrée décalée → flash écrit avec des pages
  valides en forme mais fausses en contenu → app plantée au boot (LED status éteinte, 0 trame réseau).
- Extraction **correcte** refaite proprement depuis le zip officiel v1.21 (md5 zip identique) :
  `wx3in1mini_fw_v1.21.hash` md5 `27ff070b…` (l'ancien est sauvegardé en `.BAD-shifted`).
- Fallback dispo : `wx3in1mini_fw_v1.20.hash` md5 `bec5596d…` (extrait du zip v1.20, même recette correcte).
- Le device ne peut pas être « bricked » (manuel §10.3) : re-upload avec le bon fichier doit réparer.

## Panne en cours (à résoudre)

Après l'upload, l'appareil ne redémarre plus : **LED Power rouge seule**, toutes les autres LEDs
éteintes (y compris link Ethernet), **plus aucune énumération USB** sur 3 cycles froids
(`dmesg -w` : rien, `lsusb` : pas de 0483), plus de réponse réseau
(`192.168.1.46`, MAC STMicro `00:04:4b` : ping/telnet/HTTP morts).

Hypothèses, dans l'ordre :
1. **Régulateur 3,3 V mort ou court-circuit** (pile CR2032 RTC en court qui tire le 3,3 V) —
   le 13,8 V arrive (Power OK) mais MCU ne démarre pas du tout.
2. Coïncidence hardware : le device fonctionnait encore après le flash (ré-énumération 20:23,
   HID vivant, a répondu à nos requêtes 0xFB).
3. Flash firmware suspecté mais **le byte-stream était identique au configurateur officiel** ;
   le manuel §10.3 dit qu'on ne peut pas bricker (« try again »), et une erreur de version
   config/fw fait clignoter **toutes** les LEDs (pas notre cas).

### À faire
1. Retirer la **CR2032**, attendre ~1 min, re-alimenter sans pile → si ça repart : pile en court, la remplacer.
2. Multimètre : tension de sortie du régulateur 3,3 V (ou broche VDD du STM32) → doit lire ~3,3 V.
   - 3,3 V absent/effondré → régulateur / court-circuit, réparable.
   - 3,3 V OK mais rien ne démarre → MCU bloqué ; **pas de header JTAG/SWD sur la carte**
     (seul jumper interne 2 broches = diviseur audio 1:10, cf. manuel). Récupération difficile :
     test points BOOT0/SWD sur le STM32 lui-même (boîtier LQFP) + ST-Link/OpenOCD.
3. Après réparation : réécrire la config (`write device_cfg.bin`) — le manuel §10.3 exige de
   ré-uploader la config après un flash firmware, ce qui n'a pas été fait après l'upload.

### Diagnostic APRS (au cas où)
- `l F1XXX 24` sur france.aprs2.net:14580 : 0 paquet en 24 h (mais pas de référence avant le flash).
- Historique `dmesg` : énumérations 19:32:31 (mode config) → 20:23:22 (reboot post-upload, HID vivant,
  0xFB répondait un nombre louche ≈ `0x0802235E`, probablement l'application, pas le mode config)
  → débranché 20:36:12 → plus rien depuis.

## Faits utiles pour la suite / RE

- Manuel : mode config = détection USB **à la mise sous tension** (LED PC/PACKET clignote) ;
  l'appareil ne fonctionne pas normalement câble USB branché. §12 : màj firmware à distance par
  telnet `update enable` + TFTP PUT `.ruf` + `update burn` (le .ruf n'est fabriqué que par le
  configurateur Windows ; le sample du zip est un placeholder texte).
- Blob config (6144 o) — champs connus : p6 version fw, p14 & p106 callsign, p28 lat, p38 lon,
  p53 chemin, p123 passcode APRS-IS, p140 serveur, p501 NTP, p1668+ telnet/WWW ; chemins par
  message répétés tous les ~116 o depuis 556.
- Outils RE dans `/tmp/opencode/wx3in1/` : `venv/` (pefile+capstone), `disasm_fw.txt`
  (upload firmware), `disasm_hid.txt` (lecture/écriture config), `exe_strings.txt`, `manual.txt`,
  l'EXE v1.21 dans `wx3in1mini_configurator_v121/`.
- pefile : ressource leaf → `st.OffsetToData`/`st.Size` ; RT_RCDATA #1 = firmware.

## Résolution (2 déc., ~02:30)

- Le `.hash` du 1er déc était **mal extrait** : identique au RT_RCDATA #1 mais décalé de **0x60 o**
  (commençait à raw 0x13fab0 au lieu de 0x13fa50). Image chiffrée décalée flashée → app morte.
  Fichiers corrigés (recette propre depuis zips officiels) : `wx3in1mini_fw_v1.21.hash`
  md5 `27ff070b…`, `wx3in1mini_fw_v1.20.hash` md5 `bec5596d…` ; fautif gardé en `.BAD-shifted`.
- Re-flash v1.21 corrigé → `0xFB` = 121 de nouveau (valeur corrompue disparue). LED verte
  clignotement lent = comportement NORMAL. Test v1.20 : toutes LEDs = mismatch config/fw
  (manuel §10.3) ; patch chaîne `v1.20` seul ne suffit pas → rester en v1.21.
- VRAI problème réseau résiduel : la config d'origine a une **IP statique 192.168.2.2 /
  passerelle 192.168.2.1** (blob 534/538/546) alors que le LAN est en 192.168.1.x → device
  invisible (l'ARP ne traverse pas les routeurs ; trafic device = UDP hors filtre tcpdump).
- Nouveau sous-cli : `writenet device_cfg.bin` patch IP 534→192.168.1.46, gw/dns 538/546→192.168.1.1,
  écrit + vérifie. Fait : upload v1.21 corrigé + `writenet` OK, attente redémarrage normal.

## Checksum interne du blob config (2 déc.)

- **Trouvé** : bytes[0:2] du blob = **somme simple (u16le) des bytes 4..6144**. Vérifié :
  config d'origine valide exactement ; blob patché-IP sans correction = somme fausse → toutes
  LEDs clignotent (rejet config). C'est pour ça que le patch `v1.20` seul avait échoué aussi ?
  Non — là c'était mismatch de version §10.3 ; ici c'était le header.
- `wx3in1ctl.py` : `_fixsum()` recalcule le header avant `write` et `writenet` (no-op si déjà valide).
- Blob prêt à réécrire : `device_cfg_v121net_fixed.bin` (IP 192.168.1.46, header `a8db`, valide).
- Prochaine étape : mode config (USB branché à la mise sous tension) + `setfacl`, puis
  `python3 wx3in1ctl.py write device_cfg_v121net_fixed.bin --verify`, débrancher USB, re-alimenter,
  puis `ping 192.168.1.46` / telnet 23 (pass `secret`) / WWW.

## RÉSOLUTION FINALE (2 déc., ~02:20)

- `write device_cfg_v121net_fixed.bin --verify` OK, redémarrage normal (LED verte lente).
- **L'appareil est en ligne : `192.168.1.11`** (baux DHCP du routeur, hostname `wx3in1mini`,
  MAC masquée ; la MAC `00:04:4b` des notes était une fausse piste).
- Explication : octet 533 de la config = 1 = **"DHCP"** dans le configurateur (combo 0="Static IP",
  1="DHCP") → l'IP statique de la config est ignorée, l'appareil prenait un bail tout seul.
  192.168.1.44 = autre machine (igate-f1xxx-111), pas le WX3in1.
- Services vérifiés depuis le PC : ping OK, telnet 23 OUVERT, WWW 80 OUVERT (401 = login normal).
- Rien à re-configurer côté IP. Optionnel : réservation DHCP `.11` sur le routeur pour fixe l'IP.

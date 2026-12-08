# Goodix 27c6:5125 pour Debian

Portage Debian du pilote [sorguido/goodix-27c6-5125](https://github.com/sorguido/goodix-27c6-5125)
(v3.0.1, conçu pour Fedora KDE), pour le lecteur d'empreintes USB Goodix
`27c6:5125` des Huawei MatePad / MateBook (firmware `GF_ST411SEC_APP_12509` ou
`GF_ST411SEC_APP_12508`).

Le code du pilote, la libfprint et le moteur biométrique ChicagoHS viennent
du dépôt amont (sous-module `upstream/`, épinglé sur le tag `v3.0.1`). Le build
en fait une copie et lui applique les correctifs de `packaging/patches/` ; le
sous-module n'est jamais modifié. L'intégration système est adaptée à Debian,
et le tout est livré sous forme de paquet `.deb`.

## Correctifs appliqués au pilote amont

| Patch | Problème | Effet |
| --- | --- | --- |
| `0001-bound-finger-release-tail.patch` | Après la capture, le pilote attend sans limite l'événement « doigt retiré » (`IRQ 0x0200`). S'il n'arrive pas, `fprintd-enroll` reste bloqué après la vérification de doublon, et seul l'arrêt de fprintd permet de reprendre la main. | La séquence de retrait est bornée à 8 s. Au-delà, l'action échoue proprement (`TIMED_OUT`) et la suivante démarre normalement. Des lignes `GOODIX_RELEASE` tracent la séquence pour identifier l'événement manquant. |
| `0002-bound-enrollment-contact-and-trace-steps.patch` | Pendant l'enrôlement, rien ne borne la séquence qui suit chaque pose du doigt (image, balayage auxiliaire, retrait, réarmement), et presque rien n'en est journalisé. Si une étape n'arrive pas, l'enrôlement se fige entre deux étapes, sans message. | Chaque contact est borné à 8 s à partir de la pose du doigt. Au-delà, l'enrôlement échoue proprement (`TIMED_OUT`, avec l'étape attendue). Des lignes `GOODIX_ENROLL_STEP` tracent chaque étape. |
| `0003-probe-touch-state-when-finger-up-is-missing.patch` | Le capteur ne signale le retrait (`IRQ 0x0200`) que si le doigt part **après** l'armement de la commande `0x34`. Avec un appui bref, le doigt est déjà parti et rien n'est jamais signalé : c'est la cause des blocages bornés par les deux correctifs précédents. | Tant que le retrait est attendu, le pilote relit l'état tactile toutes les 400 ms (commande `0x36`, réponse `IRQ 0x0100`). Aucun canal touché : le doigt est considéré comme retiré et la suite s'enchaîne. Canaux touchés : l'attente continue. Un `IRQ 0x0200` normal reste accepté à tout moment. |

## Différences avec l'amont

| Amont (Fedora) | Ce portage (Debian) |
| --- | --- |
| RPM + Goodix Manager, `dnf`, contrôles `rpm -q` | Paquet `.deb` construit avec `dpkg-deb`, dépendances calculées par `dpkg-shlibdeps` |
| Bibliothèque privée dans `/usr/local/lib64/goodix-27c6-5125` | `/usr/lib/x86_64-linux-gnu/goodix-27c6-5125` (propriété du paquet) |
| Drop-in `/etc/systemd/system/fprintd.service.d/` | Drop-in `/usr/lib/systemd/system/fprintd.service.d/90-goodix-27c6-5125.conf` (même contenu : `LD_LIBRARY_PATH`) |
| SELinux Enforcing obligatoire, `restorecon`/`semanage` | Sans objet (pas de profil AppArmor pour fprintd sur Debian) |
| Sélecteur PAM pour Plasma Login | Profil Debian standard de `libpam-fprintd` : `pam-auth-update --enable fprintd` |
| Contrôle d'ABI à l'installation | Même contrôle dans le `postinst`, **et** relancé par un trigger dpkg à chaque mise à jour de `fprintd` |
| `goodix-uninstall` / `goodix-force-remove` | `apt remove goodix-27c6-5125` |

Ce qui est identique : la libfprint système (`libfprint-2-2`) n'est pas
touchée, et seul `fprintd` charge la bibliothèque Goodix. L'état d'appairage
est rangé dans `/var/lib/fprint/goodix-5125-state-v2` (root, mode 0700) et
n'est jamais supprimé. Le lecteur s'initialise et s'appaire seul au premier
usage, sans fichier Windows.

## 1. Construire le paquet

Sur Debian 13 (trixie), ce PC ou la MatePad elle-même :

```sh
sudo apt install build-essential meson ninja-build pkgconf libglib2.0-dev \
    libgusb-dev libusb-1.0-0-dev libssl-dev dpkg-dev fprintd git
./build-deb.sh                  # -> dist/goodix-27c6-5125_3.0.1-5~debian13_amd64.deb
tests/run-offline-tests.sh      # optionnel : tests hors-ligne (sans lecteur)
```

Le build se fait en utilisateur normal. Il n'accède pas à l'USB et n'installe
rien. Le `.deb` produit vise **Debian 13 amd64**. Pour une autre version ou une
autre architecture, lancez le build directement sur la MatePad.

> N'installez pas le paquet sur un PC sans lecteur Goodix : `fprintd` n'y
> verrait plus que ce pilote et ignorerait les autres lecteurs.

## 2. Installer sur la MatePad

Un paquet déjà construit pour Debian 13 amd64 est joint à chaque
[version publiée](https://github.com/morpheus302/goodix-27c6-5125-debian/releases),
avec l'archive complète de ses sources. GitHub remplace le `~` du nom de
fichier par un point : adaptez le nom dans la commande ci-dessous.

Copiez le `.deb` (clé USB, `scp`…), puis :

```sh
sudo apt install ./goodix-27c6-5125_3.0.1-5~debian13_amd64.deb
sudo goodix-5125-check          # diagnostic en lecture seule, doit finir par GOODIX_CHECK=PASS
```

## 3. Enregistrer un doigt

```sh
fprintd-enroll                  # premier usage : initialise et appaire le lecteur
fprintd-verify
```

**Après l'invite, attendez 1 à 2 secondes avant de poser le doigt.** Pendant
ce temps, le pilote mesure le capteur à vide. Un doigt posé trop tôt fait
échouer l'action (`phase=FDT_IRQ100_x expected=BASELINE_IRQ0100` ou
`phase=FDT_82` dans le journal ; voir le ticket amont #59). C'est aussi vrai
entre la vérification de doublon et l'enrôlement : levez le doigt, attendez,
puis reposez-le.

La **première** action initialise le lecteur. Le pilote lit d'abord le
capteur, puis fait **une seule** écriture d'appairage. Ce premier passage est
plus lent que les suivants. **Ne coupez pas l'alimentation et n'interrompez
pas la commande pendant ce temps.** L'enrôlement demande 12 étapes, et le
capteur peut demander de repositionner le doigt.

Vous pouvez aussi enrôler depuis l'interface graphique :
- GNOME : *Paramètres → Système → Utilisateurs → Connexion par empreinte* ;
- KDE : *Configuration du système → Utilisateurs*.

## 4. Utiliser l'empreinte pour s'authentifier

```sh
sudo pam-auth-update --enable fprintd
```

Ce profil Debian active l'empreinte pour la connexion, `sudo`, polkit et le
déverrouillage d'écran. Le mot de passe reste toujours accepté en secours.
Pour revenir en arrière : `sudo pam-auth-update --disable fprintd`.

## Double démarrage avec Windows

Le capteur ne garde qu'un seul appairage actif à la fois. Chaque système le
reprend en faisant une écriture contrôlée. Sous Linux, le pilote réutilise
toujours la même clé, qui est stockée dans `goodix-5125-state-v2`. L'amont a
observé des allers-retours Windows/Linux qui fonctionnent, mais sur un seul
lecteur. Précautions à prendre :

- **Ne pas interrompre la première action d'empreinte après un retour de
  Windows**, puisque c'est à ce moment-là que le pilote écrit dans le capteur.
- Enregistrer ses doigts **sur chaque système** : les bases d'empreintes de
  Windows Hello et de Linux sont séparées.
- Désactiver le *Démarrage rapide* de Windows. C'est une précaution classique
  en double démarrage.
- Éviter les mises à jour du pilote ou du firmware Goodix côté Windows. Le
  pilote Linux ne reconnaît que les firmwares APP12509 et APP12508 : avec un
  autre, il refuserait le capteur.
- **Ne jamais supprimer** `/var/lib/fprint/goodix-5125-state-v2/`, et ne
  jamais le joindre à un rapport de bug : il contient la clé Linux.

## Dépannage

```sh
sudo goodix-5125-check
journalctl -u fprintd -b -o short-precise | grep -E 'GOODIX_|error|overheating'
lsusb -d 27c6:                  # le lecteur doit apparaître en 27c6:5125
```

Lignes `GOODIX_RELEASE` (vérification et identification : séquence de retrait
du doigt après la capture) : `arm34` (détection armée, avec les canaux
touchés), `ack34`, `irq` (retrait reçu), `complete`. Si le retrait tarde :
`probe36` (relecture de l'état tactile envoyée), puis `probe result=finger-up`
(doigt déjà parti, la suite s'enchaîne), `result=still-down` (doigt encore
posé, avec les canaux touchés) ou `result=irq-during-probe` (le retrait est
arrivé pendant la relecture). En cas de blocage, `timeout phase=…` indique
l'étape où l'événement attendu n'est jamais arrivé.

Lignes `GOODIX_ENROLL_STEP` (enrôlement : une ligne par étape acceptée) :

- `contact=` numéro de la pose du doigt, `step=` étape qui vient d'être
  acceptée, `next=` étape attendue ensuite ;
- `flags=` canaux tactiles signalés par le capteur (`IRQ2` : doigt posé,
  `IRQ0100` : doigt encore présent pendant le balayage auxiliaire, `IRQ0200` :
  doigt retiré) ;
- `stages=` / `retries=` étapes validées et poses rejetées, `elapsed_ms=` temps
  écoulé depuis la pose du doigt ;
- `step=PROBE_36` : le retrait tarde, le pilote relit l'état tactile. Ensuite
  `PROBE_FINGER_UP` (doigt déjà parti : l'étape se termine), `PROBE_STILL_DOWN`
  (doigt encore posé, `flags=` donne les canaux), `PROBE_INCONCLUSIVE` (mesure
  inexploitable, l'attente continue), `PROBE_IRQ0200` (le retrait est arrivé
  pendant la relecture) ou `PROBE_LATE_IRQ0200` (retrait tardif, ignoré) ;
- `step=TIMEOUT` : le contact n'a pas abouti en 8 s ; `next=` donne l'étape qui
  n'est jamais arrivée. La ligne `GOODIX_ENROLL_WATCHDOG` qui suit ajoute
  l'état de libfprint et les transferts USB en cours.

- *« Device disabled to prevent overheating »* : c'est la protection thermique
  de libfprint, qui s'active après de nombreuses tentatives à la suite.
  Laissez le lecteur au repos quelques minutes.

- *fprintd utilise la libfprint système* : `sudo systemctl daemon-reload && sudo systemctl stop fprintd`,
  puis réessayez (fprintd redémarre à la demande).
- *Avertissement d'ABI après une mise à jour de fprintd* : reconstruisez le
  paquet (`./build-deb.sh`) et réinstallez-le.
- *État ambigu ou appairage interrompu* : le pilote préfère s'arrêter plutôt
  que de réécrire au hasard. Ne tentez pas de « réinitialiser » le capteur ;
  consultez la section 20 de `upstream/TECHNICAL_MANUAL.md`.

## Désinstaller

```sh
sudo apt remove goodix-27c6-5125
```

`fprintd` revient alors à la libfprint système. Si l'empreinte était activée
dans PAM, l'authentification passe directement au mot de passe. L'état
d'appairage et les empreintes enregistrées (`/var/lib/fprint/`) sont
conservés, même avec `purge`.

## Mettre à jour le pilote amont

```sh
git -C upstream fetch --tags && git -C upstream checkout vX.Y.Z
rm -f dist/*.deb && ./build-deb.sh && tests/run-offline-tests.sh
```

## Structure

```
build-deb.sh              point d'entrée du build
packaging/build_deb.py    builder Debian (réutilise production/build-public.py de l'amont)
packaging/*.in            control, postinst, postrm, drop-in systemd, goodix-5125-check
packaging/triggers        re-vérification d'ABI à chaque mise à jour de fprintd
packaging/patches/        correctifs appliqués au pilote amont (ordre alphabétique)
packaging/make-source-archive.sh  archive complète des sources (ce dépôt + amont épinglé)
tests/run-offline-tests.sh  suites de tests hors-ligne de l'amont, sur l'arbre patché
upstream/                 sous-module sorguido/goodix-27c6-5125 @ v3.0.1
LICENSE, LICENSES/        textes de la GPL-2.0 et de la LGPL-2.1
```

## Licence

- Les fichiers écrits pour ce portage (scripts de build, d'empaquetage et de
  test) sont sous GPL-2.0-or-later : voir `LICENSE`.
- Les correctifs de `packaging/patches/` modifient des fichiers amont sous
  LGPL-2.1-or-later et suivent cette licence : voir
  `LICENSES/LGPL-2.1-or-later.txt`.
- La bibliothèque du paquet `.deb` est une œuvre combinée sous
  GPL-3.0-or-later, et chaque fichier source garde sa propre licence (voir
  `upstream/docs/LICENSING_AND_PROVENANCE.md`). Les sources complètes de
  chaque paquet publié sont jointes à la version correspondante ; l'archive
  est produite par `packaging/make-source-archive.sh` et se construit sans
  git.

# Simulation autonome de trois cryptomonnaies

**SIMULATION — AUCUN ARGENT RÉEL**

Deux expériences séparées suivent Bitcoin/EUR, Ethereum/EUR et Solana/EUR,
avec 100,00 EUR fictifs par actif dans chaque expérience. Python standard et SQLite, sans Codex,
modèle d'IA, clé de trading, connexion de portefeuille ou envoi d'ordre.

Cette version prospective observe les prix au moment des passages ; elle
ne remplit aucune transaction à une ouverture passée. Les hypothèses,
limites de risque et conditions de fraîcheur sont dans la
[fiche figée](docs/SEMAINE_PROTOCOLE_v1.md).

## Expérience active par cycles, démarrée le 11 décembre

Trois premiers achats fictifs ont été enregistrés et sauvegardés le 11 décembre
à 15:48 Paris : un achat de Bitcoin, un d'Ethereum et un de Solana, chacun
avec 0,02 EUR de frais. [Exécution vérifiée](https://github.com/mbagentia/simlab-crypto-7jours/actions/runs/48806351654).

Les [règles des cycles](docs/CYCLES_PROTOCOLE_v1.md) prévoient une entrée toutes
les six heures et une sortie après quatre heures ou sur stop observé, avec les
mêmes frais et limites de risque pour les trois actifs. Cette expérience possède
ses propres 100 EUR par actif, son gel et son historique dans `remote_cycles`.
Sa fin reste le 16 décembre à 21:27:48 Paris. La semaine initiale continue
séparément dans `remote_state`.

Consulter le **[rapport actif](remote_cycles/report.md)**, les
[transactions détaillées](remote_cycles/transactions.json) et le
[diagnostic des achats et comptes](remote_cycles/monitoring.md).
Les passages externes traitent les deux expériences et sauvegardent leurs états.
Les gains latents, frais et slippage sont distingués ; aucun ordre réel n'est envoyé.

## État du suivi initial au 11 décembre 2026

Le déclencheur externe gratuit cron-job.org est **activé et vérifié**. Les deux
passages programmés du 11 décembre à 15:07 et 15:22 Paris ont réussi, avec
nouvelles observations pour Bitcoin, Ethereum et Solana et deux sauvegardes
distinctes. Voir les [preuves de fonctionnement](docs/REPARATION_PLANIFICATION.md).

L'historique reste **incomplet** à cause des interruptions antérieures du
calendrier GitHub. Celui-ci a été retiré ; aucun portefeuille n'a été réinitialisé.

Le [diagnostic de collecte et de décisions](remote_state/monitoring.md) est
désormais généré après chaque passage. Il distingue le résultat du portefeuille
de la variation du prix du marché, et affiche les dernières collectes et les
raisons observables d'attente. Sa date doit être vérifiée : un ancien rapport
« ok » ne prouve pas une collecte actuelle.

Le manifeste initial décrit le paquet publié le 9 décembre ; les ajouts de
diagnostic et de planification du 11 décembre sont conservés dans l'historique
Git. Les cinq fichiers du moteur, de la configuration et du protocole gelés
restent inchangés.

## Configuration du déploiement

Ce dépôt doit rester **public** et utiliser uniquement le runner standard
GitHub `ubuntu-24.04`. Le workflow refuse les dépôts privés. Le code,
les observations et les résultats enregistrés seront publics.

L'expérience est déjà initialisée du 9 au 16 décembre 2026 à 21:27:48 Paris.
Les deux expériences sont maintenant initialisées. Utiliser **tick** pour reprendre
et **status** pour consulter ; conserver les
portefeuilles et leur échéance. Le [guide initial](docs/GITHUB_SEMAINE.md) reste
disponible comme référence. Le déclencheur externe utilise un jeton limité au
seul dépôt, Actions en lecture/écriture et métadonnées en lecture, expirant le
17 décembre. Le secret reste dans l'interface privée de cron-job.org.
Le calendrier externe expire le 16 décembre à 22:00 Paris.

Les passages sont programmés aux minutes 7, 22, 37 et 52 de chaque heure jusqu'à
la fin de l'expérience, même si votre ordinateur est éteint. cron-job.org et
GitHub peuvent subir des retards ou des pannes : **la ponctualité absolue n'est
pas garantie**. Les stops
sont observés aux passages ; les interruptions et positions éventuellement
non liquidées sont signalées. Aucun résultat n'autorise un passage au réel.

## Commandes locales facultatives

Python 3.10+ et sa bibliothèque standard suffisent ; aucune installation de
dépendance ni clé personnelle n'est nécessaire.

```bash
python3 -m unittest discover -s tests -p 'test_week.py' -v
python3 -m simlab.week status --directory remote_state
```

Le statut de la semaine se trouve dans `remote_state/status.json`, le rapport
dans `remote_state/report.md` et l'état durable dans `remote_state/week.sqlite`.
Ne pas modifier le code, la configuration ou le protocole pendant une
expérience : l'empreinte figée bloque tout changement silencieux.

À l'échéance, le workflow conserve le résultat et se désactive. Ne pas effacer
les traces pour relancer une semaine ; créer une nouvelle expérience distincte.

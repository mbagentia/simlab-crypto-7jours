# Simulation autonome de trois cryptomonnaies

**SIMULATION — AUCUN ARGENT RÉEL**

Trois portefeuilles indépendants : Bitcoin/EUR, Ethereum/EUR et Solana/EUR,
chacun avec 100,00 EUR fictifs. Python standard et SQLite, sans Codex,
modèle d'IA, clé de trading, connexion de portefeuille ou envoi d'ordre.

Cette version prospective observe les prix au moment des passages ; elle
ne remplit aucune transaction à une ouverture passée. Les hypothèses,
limites de risque et conditions de fraîcheur sont dans la
[fiche figée](docs/SEMAINE_PROTOCOLE_v1.md).

## État du suivi au 11 décembre 2026

Le suivi est **incomplet** : le calendrier GitHub n'a pas tenu la cadence prévue.
Une reprise manuelle a actualisé les trois actifs sans réinitialiser les
portefeuilles. Le déclencheur externe gratuit est préparé ; sa connexion et sa
validation restent nécessaires. Voir [le constat et la réparation](docs/REPARATION_PLANIFICATION.md).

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
Utiliser **tick** pour reprendre et **status** pour consulter ; conserver les
portefeuilles et leur échéance. Le [guide initial](docs/GITHUB_SEMAINE.md) reste
disponible comme référence. Le nouveau déclencheur externe nécessite un accès
GitHub limité, configuré uniquement dans son interface privée.

Les passages sont programmés toutes les quinze minutes pendant sept jours,
même si votre ordinateur est éteint. GitHub peut retarder ou supprimer un
passage : **ce n'est pas un fonctionnement ininterrompu garanti**. Les stops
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

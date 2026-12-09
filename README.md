# Simulation autonome de trois cryptomonnaies

**SIMULATION — AUCUN ARGENT RÉEL**

Trois portefeuilles indépendants : Bitcoin/EUR, Ethereum/EUR et Solana/EUR,
chacun avec 100,00 EUR fictifs. Python standard et SQLite, sans Codex,
modèle d'IA, clé de trading, connexion de portefeuille ou envoi d'ordre.

Cette version prospective observe les prix au moment des passages ; elle
ne remplit aucune transaction à une ouverture passée. Les hypothèses,
limites de risque et conditions de fraîcheur sont dans la
[fiche figée](docs/SEMAINE_PROTOCOLE_v1.md).

## Avant le démarrage

Ce dépôt doit rester **public** et utiliser uniquement le runner standard
GitHub `ubuntu-24.04`. Le workflow refuse les dépôts privés. Le code,
les observations et les résultats enregistrés seront publics.

La publication seule ne démarre pas la semaine. Lire
[le guide d'activation et les limites](docs/GITHUB_SEMAINE.md), puis lancer
manuellement **Actions → Simulation fictive pendant sept jours → Run workflow → init**.
Vérifier que l'initialisation a réussi et que `remote_state/status.json`
contient un départ et une fin. Aucun secret supplémentaire n'est requis.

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

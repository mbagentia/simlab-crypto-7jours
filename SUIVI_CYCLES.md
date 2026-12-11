# Cycles actifs — SIMULATION — AUCUN ARGENT RÉEL

Expérience séparée démarrée le **11 décembre 2026 à 15:48:41, heure de Paris**, avec 100 EUR fictifs indépendants pour Bitcoin, Ethereum et Solana. Fin commune le **16 décembre 2026 à 21:27:48 Paris**.

Le [lancement GitHub](https://github.com/mbagentia/simlab-crypto-7jours/actions/runs/48806351654) a réussi : les trois achats ont été enregistrés à 15:48:43, 15:48:44 et 15:48:46 Paris. Le diagnostic indépendant est `ok` : frais, slippage, stop, taille, risque, comptabilité et exports concordent.

| Actif | Quantité achetée | Notionnel hors frais | Frais d'achat | Liquidités après achat |
| --- | ---: | ---: | ---: | ---: |
| Bitcoin | 0,00044752 BTC | 19,02 EUR | 0,02 EUR | 80,96 EUR |
| Ethereum | 0,01446000 ETH | 19,02 EUR | 0,02 EUR | 80,96 EUR |
| Solana | 0,36363636 SOL | 18,95 EUR | 0,02 EUR | 81,03 EUR |

Ces montants sont arrondis pour lecture. Les [transactions exactes](https://github.com/mbagentia/simlab-crypto-7jours/blob/main/remote_cycles/transactions.json) conservent les prix, quantités, frais, slippage et horodatages. Aucune vente n'avait encore eu lieu lors de cette première vérification ; les positions ouvertes ne constituent pas des gains réalisés.

Les [règles figées](docs/CYCLES_PROTOCOLE_v1.md) prévoient un créneau d'achat toutes les six heures, une sortie au premier passage après quatre heures ou sur stop observé, sous les limites de risque. Les premières sorties de durée deviennent éligibles vers **19:48:43–19:48:46 Paris**, donc au passage de **19:52** si le calendrier et les données le permettent ; le stop ou une limite de risque peut faire sortir plus tôt. Le prochain créneau d'achat commence à **21:48:41 Paris**.

Le workflow commun traite `remote_state` (ancienne expérience) et `remote_cycles` (nouvelle expérience), avec un verrou et des sauvegardes communes. L'ancien gel est préservé ; les portefeuilles et journaux restent séparés. Le calendrier cron-job.org existant déclenche `tick` aux minutes 7, 22, 37 et 52, gratuitement et indépendamment de l'ordinateur personnel. Il expire le 16 décembre à 22:00 Paris ; le jeton limité expire le 17 décembre.

Suivre le [rapport actif](https://github.com/mbagentia/simlab-crypto-7jours/blob/main/remote_cycles/report.md), le [diagnostic actif](https://github.com/mbagentia/simlab-crypto-7jours/blob/main/remote_cycles/monitoring.md) et le [statut actif](https://github.com/mbagentia/simlab-crypto-7jours/blob/main/remote_cycles/status.json). Les frais et le slippage sont déjà compris dans le résultat net.

Identifiant : `cycles_83dbc0cda241d67e60ceca88a695560ae915ade33887c60070fc877280881f25`. Les 62 tests ciblés passent. La [preuve d'activation locale](artefacts/cycles-activation-20261211/verification.json) et le [manifeste des sources](artefacts/cycles-activation-20261211/source-manifest.json) conservent les contrôles. Les sources publiées ont été relues égales aux sources testées avant le premier gel.

Le [passage automatique de 15:52 Paris](https://github.com/mbagentia/simlab-crypto-7jours/actions/runs/48807053903) a confirmé la reprise des deux expériences : nouvelles observations pour les trois actifs, toujours un achat et zéro vente chacun, aucune transaction en double, diagnostic `ok` et [sauvegarde distincte](https://github.com/mbagentia/simlab-crypto-7jours/commit/89a8b2c791dd2921dacdc711b1d0625365c352fc). L'historique cron-job.org indique le créneau prévu à 15:52:00, exécuté à 15:52:13 avec HTTP 204.

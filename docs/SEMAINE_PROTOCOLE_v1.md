# Suivi prospectif v1 — SIMULATION — AUCUN ARGENT RÉEL

Trois expériences indépendantes : Bitcoin/EUR, Ethereum/EUR et Solana/EUR. Chacune démarre avec exactement 100 EUR fictifs en liquidités, aucune position ni apport, aucun emprunt et une position maximum. Les frais, tick et pas de quantité sont les mêmes hypothèses que la référence historique v1.1 ; ils ne sont pas des contraintes vérifiées d'une place.

## Durée et autonomie

La durée est fixée à sept jours UTC exacts après l'initialisation réussie. `python -m simlab.week init --directory ...` initialise explicitement, `tick` réalise un passage, `status` exporte le constat. Répéter `init` ne réinitialise pas le capital et ne prolonge pas l'échéance. Le programme peut être lancé par un ordonnanceur sur un serveur distant sans Codex ni IA. L'hébergement doit être identifié et autorisé séparément ; aucun serveur, publication ou calendrier n'est créé par ces commandes.

Le suivi comporte des passages programmés, pas une exécution ininterrompue garantie. Pour GitHub Actions, une cadence indicative de quinze minutes est acceptable pour ce test exploratoire mais les retards et passages manqués rendent le suivi incomplet. Les stops ne sont observés qu'au moment des passages ; le franchissement puis retour entre deux passages peut ne jamais être détecté. « Sans stop » ne désactive ni stop de protection, ni limite de risque, ni échéance de sept jours.

Le départ est l'heure de réception du dernier des trois jeux de données de préparation validés. Si une préparation échoue, aucune expérience ni aucun portefeuille partiel n'est créé ; les observations d'échec peuvent rester dans une base sans ligne d'expérience. Le marqueur d'initialisation est `freeze.json`, jamais la seule présence de `week.sqlite`. Une initialisation réessayée répare un export interrompu à partir du gel SQLite sans remettre les capitaux à zéro.

## Règles de stratégie et modèle prospectif distinct

Croisement quotidien SMA20/SMA50 sur les clôtures disponibles : entrée haussière, sortie baissière, stop fixe 5 % sous la clôture du signal, durée maximale 20 journées. Pas d'entrée le jour d'une vente dans un même passage. Préparation avec au moins 51 clôtures consécutives. À l'initialisation, aucune entrée sur un ancien signal ; seules les nouvelles clôtures après le départ peuvent déclencher une entrée.

Cette version prospective est distincte du backtest. Elle simule les transactions au dernier prix public réellement observé après réception du signal, avec les mêmes frais/slippage/arrondis. Aucun remplissage rétroactif à une ouverture passée. La fenêtre d'entrée expire 30 minutes après la clôture quotidienne ; un signal découvert plus tard est enregistré comme expiré. Le stop est vérifié à chaque observation fraîche et exécuté au prix observé, pas au niveau idéal du stop.

Le dimensionnement réutilise le moteur : exposition maximum 25 % de la valeur courante, perte estimée au stop frais aller-retour inclus maximum 1 %, quantité arrondie vers le bas et minimum notionnel 5 EUR. Frais 0,1 % par opération, aucun frais fixe, slippage 0,05 %. À chaque nouvelle clôture observée, le sommet et le drawdown de clôture sont calculés ; drawdown >=10 % arrête définitivement les nouvelles entrées et liquide la position au prix observé. Dépassement d'exposition ou de perte estimée au stop entraîne aussi une liquidation au prix observé. Les seuils ne garantissent pas la perte maximale.

## Données, fraîcheur et incidents

GET publics uniquement sur `https://data-api.binance.vision`, endpoints `/api/v3/time`, `/api/v3/klines` et `/api/v3/aggTrades`. Aucun compte, clé, wallet, signature ou endpoint d'ordre. Référence : [documentation officielle Market Data Only](https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md).

Pour chaque observation, la réponse brute, l'actif, l'heure de marché et l'heure de réception sont conservés dans SQLite. Le prix est issu du dernier trade public dont l'horodatage ne doit pas dépasser 120 secondes d'âge ni être plus de cinq secondes dans le futur ; les horloges serveur et locale ne doivent pas différer de plus de 30 secondes. Les bougies complètes sont chronologiques, quotidiennes UTC, sans trou, finies et cohérentes OHLCV ; la dernière clôture doit être celle de la veille UTC. La bougie en cours est exclue des décisions.

Une absence de prix frais, une erreur réseau, un trou ou une contradiction bloque les décisions de l'actif concerné. Le portefeuille est conservé sans transaction inventée et le suivi est marqué incomplet. Une interruption d'observation de plus d'une heure est aussi signalée. Aucun achat rétroactif de rattrapage ni reconstitution supposée d'un stop pendant une interruption.

Une décision quotidienne attend un prix de marché daté au moins à la clôture du signal, y compris pour les sorties de risque ou de durée. L'état détenu à la clôture est valorisé avant toute vente au prix reçu plus tard. Une erreur pendant une décision restaure l'état de cet actif et ses événements, sans affecter les autres expériences. `tick` conserve le constat des erreurs de collecte, puis retourne le code 3 si ce passage est dégradé ; l'ordonnanceur peut donc signaler l'échec et continuer lors du passage suivant. Les erreurs générales/prérequis retournent 2 ; un passage réussi retourne 0.

## Échéance, persistance et audit

À partir de l'échéance, aucun nouvel achat. Une position restante peut être liquidée au premier prix frais reçu dans les 30 minutes suivant l'échéance, avec son heure de réception réelle. Ce décalage administratif est visible ; aucun prix n'est attribué artificiellement à l'échéance. Au-delà de cette fenêtre, la position reste explicitement non liquidée, le statut devient `completed_incomplete` et aucune nouvelle donnée n'est sollicitée. Une position marquée au dernier prix connu n'est pas présentée comme du cash final réalisé. Un statut terminal reste terminal et ne prolonge pas l'expérience.

État, observations et événements sont enregistrés atomiquement dans SQLite. Les trois portefeuilles n'échangent pas de fonds. Le gel conserve le protocole, les paramètres, les empreintes des fichiers nécessaires et leurs copies ; une modification de code/configuration/protocole bloque une expérience existante au lieu de changer ses règles. Le répertoire contient `freeze.json`, `week.sqlite`, `status.json`, `state.json`, `events.jsonl` et `report.md`.

Les archives historiques antérieures servant à la préparation sont récupérées aujourd'hui : aucune preuve de disponibilité historique point-in-time n'en est déduite. Pour les décisions prospectives, la réception effective est conservée. Sept jours et d'éventuelles zéro transaction constituent un constat technique et exploratoire, pas une validation statistique de rentabilité.

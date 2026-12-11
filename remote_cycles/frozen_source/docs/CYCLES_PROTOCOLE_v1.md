# Cycles programmés v1 — SIMULATION — AUCUN ARGENT RÉEL

## Expérience distincte autorisée

Trois portefeuilles indépendants : Bitcoin/EUR (BTCEUR), Ethereum/EUR (ETHEUR) et Solana/EUR (SOLEUR), chacun avec exactement 100 EUR fictifs initiaux. Aucun apport, emprunt, levier, vente à découvert, compte de trading, ordre réel ou service payant. Cette expérience ne modifie ni les soldes, ni les règles, ni les fichiers gelés de la première semaine SMA20/SMA50. Son dossier distant est `remote_cycles`, avec sa propre base SQLite, ses journaux et son gel.

Les paramètres sont fixés avant les premiers achats. Aucun choix n'est optimisé à partir des performances. L'objectif est de comparer une exposition répétée aux trois marchés, coûts inclus, et non de prétendre prédire les meilleurs moments d'achat. Plus de transactions ne garantit aucun bénéfice.

## Horloge commune et échéance

`init` valide les données publiques des trois actifs avant de créer les trois capitaux ensemble. Le départ commun est la réception du dernier jeu validé. `init` ne déclenche aucun achat ; `tick` recueille de nouvelles observations pour décider. Répéter `init` conserve l'expérience sans remise à zéro.

La fin est absolue : **16 décembre 2026 à 21:27:48.892379, Europe/Paris**, soit `2026-12-16T20:27:48.892379+00:00`. Ce n'est pas une nouvelle durée de sept jours. Le calendrier externe existant expire à 22:00 Paris ce jour-là ; le jeton limité expire le 17 décembre.

Les créneaux commencent au départ commun, puis toutes les six heures. L'entrée du créneau zéro peut avoir lieu dès le premier `tick` après `init`. Chaque actif peut acheter une seule fois par créneau, à condition d'être à plat et de ne pas être arrêté. L'entrée doit être observée dans les trente minutes suivant le début du créneau. Aucun créneau passé n'est exécuté rétroactivement, aucun achat n'est permis après la fin et aucun nouveau cycle ne démarre lorsqu'il reste moins de quatre heures avant la fin. Un incident ou une limite de risque peut empêcher un achat.

Les passages sont programmés toutes les quinze minutes. Les heures de réception et de marché sont enregistrées ; une entrée utilise le dernier prix frais effectivement reçu au moment de sa décision, jamais une ouverture passée inventée. Les prix de marché peuvent précéder de quelques secondes la réception, dans la limite de fraîcheur de 120 secondes. Cette convention est un modèle d'exécution fictif, pas une preuve d'exécution réelle à ce prix.

## Entrées, sorties et risques

Le prix d'achat simulé est le prix observé augmenté du slippage et arrondi au tick supérieur. Le stop fixe est placé 5 % sous ce prix d'achat, arrondi au tick inférieur. Le dimensionnement impose simultanément une exposition au prix d'achat de 25 % au plus de la valeur courante, une dépense avec frais couverte par les liquidités, et une perte estimée au stop avec frais aller-retour de 1 % au plus de la valeur courante. Le risque de 1 % sert au dimensionnement à l'entrée ; un stop n'est pas une garantie de prix ni de perte maximale.

La vente intervient au premier passage recevant un prix frais daté au moins quatre heures après l'achat, ou avant si le prix observé touche le stop. Le prix de vente est toujours le prix observé dégradé du slippage, même s'il est passé sous le stop. Il n'y a pas d'objectif de gain. Aucun rachat n'a lieu après une vente dans le même passage, ni dans un créneau déjà acheté. Une vente de protection immédiatement après un achat reste possible si les coûts font franchir le seuil d'arrêt ; l'invariant est un achat maximum par créneau.

À chaque observation, la valeur du portefeuille, son sommet et son drawdown sont recalculés. Une baisse d'au moins 10 % depuis le sommet arrête définitivement les nouvelles entrées et liquide la position dès qu'un prix valide est disponible. Une exposition dépassant 25 % provoque également une liquidation complète. L'augmentation de l'écart au stop liée à une hausse du prix ne provoque pas de sortie supplémentaire. Priorité des sorties : arrêt de drawdown, stop observé, plafond d'exposition, durée ; à l'échéance, liquidation administrative. Les contrôles sont aussi actualisés après les frais d'une opération. Si les coûts d'un achat font eux-mêmes franchir le seuil de drawdown, la position est aussitôt revendue au prix frais déjà reçu, avec les deux opérations et leurs frais enregistrés. Les stops ne sont pas surveillés entre les passages et peuvent être franchis sans observation.

## Coûts et données

Hypothèses communes aux trois actifs : frais de 0,1 % par achat et par vente, aucun frais fixe, arrondi au centime supérieur à chaque opération ; slippage de 0,05 % par côté ; tick de 0,01 EUR, pas de quantité de 0,00000001 et minimum notionnel de 5 EUR. Ces contraintes sont hypothétiques et ne représentent pas des tarifs ou des lots vérifiés de Binance ou GMGN. Le coût de slippage rapporté inclut l'arrondi au tick. Les frais et le slippage sont déjà déduits du résultat net et ne doivent pas en être retranchés une seconde fois.

Le client public existant est réutilisé : uniquement des GET vers `https://data-api.binance.vision`, endpoints `time`, `klines` et `aggTrades`, sans clé. Sa validation de fraîcheur, d'horloge et de cohérence est conservée. Les bougies quotidiennes sont contrôlées pour la qualité du flux mais ne produisent aucun signal d'entrée dans cette stratégie. Les réponses brutes sont conservées dans SQLite. Une cotation ancienne ou future, une erreur réseau ou une anomalie bloque les décisions de l'actif, sans prix ni transaction inventés. Une interruption de plus d'une heure et tout créneau manqué sont consignés. Une décision échouée restaure l'état et les événements de l'actif ; les données et le constat d'échec restent conservés.

## Fin, persistance et comparaison

À l'échéance, aucun nouvel achat. Une position restante peut être liquidée au premier prix frais de marché daté au moins à l'échéance, reçu dans les trente minutes suivantes. Si une liquidation échoue, elle est réessayée aux passages suivants dans cette fenêtre. Au-delà, la position reste explicitement non liquidée et le suivi devient `completed_incomplete`, sans récupération de prix supplémentaire. Un état terminal ne peut ni redémarrer ni prolonger la période.

SQLite est l'état durable atomique. Les exports `freeze.json`, `state.json`, `status.json`, `events.jsonl`, `transactions.json` et `report.md` sont reconstruisibles. Le gel comprend ce protocole, la configuration, le module cycles et ses dépendances. Toute modification de ces fichiers bloque l'expérience existante plutôt que de changer silencieusement les règles.

Le rapport distingue valeur totale, liquidités, position ouverte, résultat net marqué, résultat réalisé des ventes et résultat latent de la position restante (frais d'entrée inclus, sans inventer des frais de vente futurs). Il présente frais, slippage, achats, ventes, opérations totales et allers-retours clôturés, ainsi que l'exposition et les incidents. Les trois actifs ont les mêmes règles et le même départ/fin ; les nombres d'opérations peuvent diverger en cas d'incident ou d'arrêt de risque. Une position ouverte n'est pas présentée comme un résultat réalisé. La référence cash reste 100 EUR. Cette courte période exploratoire ne prouve aucune rentabilité future.

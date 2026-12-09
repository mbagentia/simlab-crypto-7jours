# Semaine autonome sur GitHub — SIMULATION — AUCUN ARGENT RÉEL

Le programme Python peut fonctionner sans Codex, sans ordinateur personnel allumé et sans modèle d'IA. Le paquet préparé vise un **nouveau dépôt GitHub public** et des passages programmés toutes les quinze minutes pendant sept jours. La semaine commence seulement après une initialisation manuelle réussie ; elle n'est pas déjà en cours.

## Fonctionnement prévu

Trois portefeuilles indépendants démarrent chacun avec **100,00 EUR fictifs** : Bitcoin/EUR, Ethereum/EUR et Solana/EUR. Les limites de risque restent actives. Les règles prospectives, la réception des prix et les limites d'exécution sont décrites dans [la fiche de semaine](SEMAINE_PROTOCOLE_v1.md).

Le workflow `.github/workflows/simulation-week.yml` se déclenche aux minutes 7, 22, 37 et 52 de chaque heure UTC. Chaque passage démarre Python, relit la base SQLite conservée dans `remote_state/`, reçoit des données publiques, applique les règles et sauvegarde le nouvel état dans le dépôt. Le programme ne reste pas en mémoire entre deux passages. Une panne de votre ordinateur n'interrompt pas ce mécanisme distant.

Le dossier d'état, les observations, les tickets fictifs et les résultats sont **publics**, comme le code. Il ne contient aucun accès à un compte de trading. Le seul jeton employé par le workflow est le jeton automatique fourni par GitHub pour sauvegarder les résultats et désactiver son propre workflow. Aucune clé personnelle ou clé de trading ne doit être ajoutée.

## Gratuité et limites

[GitHub indique que ses runners standards sont gratuits pour les dépôts publics](https://docs.github.com/en/actions/concepts/billing-and-usage). Le workflow sélectionne exclusivement le runner standard `ubuntu-24.04` et refuse de démarrer son job si le dépôt est privé. Il n'installe aucun service payant, ne publie aucun package facturable et n'utilise aucun modèle d'IA. Le coût d'un autre type de runner ou d'un dépôt privé n'est pas présumé gratuit.

Ce fonctionnement est **périodique, pas continu**. [GitHub peut retarder ou supprimer des passages programmés](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). Un stop peut donc être constaté plus tard et à un prix moins favorable. Les trous et retards sont consignés ; le programme ne simule pas après coup une transaction qui aurait prétendument été réalisée pendant une interruption. Une semaine peut finir sans transaction, avec un résultat incomplet ou sans conclusion économique.

Les prix publics viennent du domaine Binance consacré aux [données de marché sans authentification](https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md). L'accès depuis un runner GitHub dépend de la région et de la disponibilité de la source. Une indisponibilité bloque les décisions concernées. Aucun mécanisme ne contourne une restriction d'accès.

## Publication et activation

1. Examiner `deploy/simlab-public.manifest.json` et `deploy/simlab-public.zip` ; autoriser la publication de ce contenu dans un nouveau dépôt public.
2. Créer le dépôt, y déposer le contenu du ZIP sur sa branche principale et autoriser les workflows GitHub Actions. Aucun secret supplémentaire n'est requis.
3. Dans **Actions → Simulation fictive pendant sept jours → Run workflow**, sélectionner **init**. L'initialisation refuse d'écraser une semaine existante. Si l'accès aux trois flux échoue, ne pas annoncer un démarrage réussi.
4. Vérifier la première exécution, la présence du dossier `remote_state/`, le statut, l'heure de départ et la date de fin. Les prochaines exécutions utilisent **tick** automatiquement. **status** permet seulement de lire l'état.

Sans état initialisé, un passage programmé ne commence ni collecte ni portefeuille. La concurrence du workflow est sérialisée : deux passages ne doivent pas modifier la même base en parallèle. Le checkout vise la dernière version de la branche principale, y compris les résultats sauvegardés par le passage précédent.

Le paquet épingle `actions/checkout` à la révision officielle [`3d3c42e5aac5ba805825da76410c181273ba90b1` (v7.0.1)](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1). Aucune action tierce supplémentaire n'est nécessaire.

## Fin de semaine et incidents

L'échéance est fixée au démarrage à sept jours, sans remise à zéro lors des redémarrages. Le premier passage atteignant l'échéance produit le statut terminal, conserve les résultats puis désactive la planification. Si la dernière valorisation ou liquidation n'est pas possible dans la fenêtre prévue, le rapport le dit ; une position n'est pas vendue rétroactivement à un prix inventé.

Une erreur réseau peut être enregistrée et un passage ultérieur reprendre l'état conservé. En revanche, si le `git push` de cet état échoue, le workflow tente de se désactiver et signale une erreur : l'état calculé localement sur ce runner n'est pas tenu pour durable. Il faut examiner ce passage avant toute réactivation. Aucun force-push, fusion automatique d'états ou réinitialisation de portefeuille n'est effectué.

La désactivation dépend elle aussi de l'API GitHub. Si elle échoue, le runner voit le statut terminal lors des passages suivants et ne poursuit pas l'expérience ; GitHub affiche l'erreur de désactivation. L'opérateur peut toujours utiliser **Disable workflow**. Relancer une nouvelle semaine exige une nouvelle expérience distincte et ne doit pas effacer l'ancienne.

Les données, coûts, pas, prix simulés et latences restent des hypothèses ou observations de simulation. Aucun résultat n'autorise une négociation réelle.

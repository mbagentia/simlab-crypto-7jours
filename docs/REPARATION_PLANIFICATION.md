# Réparation de la planification — SIMULATION — AUCUN ARGENT RÉEL

## Constat du 11 décembre 2026

Lors du contrôle initial du 11 décembre, le workflow GitHub était actif et les quatre exécutions observées avaient réussi, mais seuls deux passages automatiques avaient eu lieu depuis le lancement : le 10 décembre à 10:00 et le 11 décembre à 03:33, heure de Paris. Les interruptions sont conservées dans l'expérience. Son historique est incomplet ; une réparation ne rend pas les observations manquées disponibles.

Le moteur, ses cinq fichiers gelés, l'identifiant d'expérience, les portefeuilles et l'échéance du 16 décembre à 21:27:48 Paris sont conservés. Le rapport d'exploitation ajouté lit SQLite en mode lecture seule et peut publier uniquement ses nouveaux fichiers de diagnostic.

## Déclencheur externe activé et vérifié

Le job cron-job.org **9058274** a été créé et activé le 11 décembre 2026. Il appelle l'opération `tick` du workflow existant aux minutes 7, 22, 37 et 52 de chaque heure, dans le fuseau Europe/Paris. Les calculs et la sauvegarde restent sur le runner GitHub standard du dépôt public. L'ordinateur personnel et Codex ne participent pas aux passages.

Le premier passage programmé à **15:07:00 Paris le 11 décembre** a été exécuté à **15:07:11**, avec un retard affiché de 11,3 secondes et une réponse HTTP **204**. Le [run GitHub 48798933135](https://github.com/mbagentia/simlab-crypto-7jours/actions/runs/48798933135), job `150031422932`, a réussi : passage à `2026-12-11T14:07:19.521096+00:00`, une nouvelle observation pour chaque actif (7 → 8), diagnostic `ok`, aucune erreur de collecte courante et [sauvegarde distincte](https://github.com/mbagentia/simlab-crypto-7jours/commit/64636daeabef207b9e9ddb2640c632c28e89ca3a).

Le second passage programmé à **15:22:00 Paris** a été exécuté à **15:22:13**, avec un retard affiché de 13,32 secondes, une durée de requête de 2,41 secondes et une réponse HTTP **204**. Le [run GitHub 48801602524](https://github.com/mbagentia/simlab-crypto-7jours/actions/runs/48801602524), job `150040801384`, a réussi : passage à `2026-12-11T14:22:23.041925+00:00`, une nouvelle observation pour chaque actif (8 → 9), diagnostic `ok`, aucune anomalie courante et cinq contrôles de persistance réussis. Le [commit de sauvegarde 5b7f07b](https://github.com/mbagentia/simlab-crypto-7jours/commit/5b7f07be4127896dd47dd5eeff1ad8d15dce7769) a été poussé à `14:22:29.939 UTC`.

Ces deux passages sont réellement programmés, sans lancement manuel : les créneaux sont espacés de **900 secondes**, et les heures d'exécution affichées de **902 secondes (15 min 02 s)**. L'[historique privé du planificateur](https://console.cron-job.org/jobs/9058274/history) a été rapproché des deux runs et des deux sauvegardes. Le second run utilise déjà la version sans calendrier interne GitHub. La cadence est donc vérifiée sur ces deux passages, sans garantie de ponctualité future.

L'audit indépendant confirme le même gel, le même identifiant d'expérience, le même début et la même échéance, ainsi que des interruptions historiques strictement conservées. Les prix du second passage sont horodatés à `14:22:23.224 UTC` pour Bitcoin, `14:22:07.670 UTC` pour Ethereum et `14:22:23.873 UTC` pour Solana ; les trois comptabilités concordent avec les événements. La [preuve détaillée](../artefacts/repair-20261211/external-scheduler-verification.json) est conservée dans le dossier du correctif et publiée dans le dépôt.

La configuration sans secret est dans `deploy/cron-job.template.json`. Le modèle reste désactivé par défaut ; le job enregistré dans le service est activé. Sa date d'expiration est le **16 décembre 2026 à 22:00 Paris**, après la fenêtre administrative de clôture. L'échéance scientifique de l'expérience reste inchangée.

L'opérateur s'est authentifié et a autorisé l'accès limité. Le jeton créé est limité au seul dépôt `mbagentia/simlab-crypto-7jours`, permission de dépôt **Actions : lecture et écriture**, métadonnées en lecture automatiquement accordées, sans accès d'écriture aux fichiers ni à d'autres dépôts. Son expiration est le **17 décembre 2026**. Il est enregistré uniquement dans le champ privé Authorization du service ; sa valeur n'est publiée dans aucun document. Ce jeton permet de déclencher ou gérer les Actions de ce dépôt ; il ne donne aucun accès à un compte de trading.

Après ce premier passage externe réussi, la section `schedule` du calendrier GitHub a été retirée dans le [commit 58b7126](https://github.com/mbagentia/simlab-crypto-7jours/commit/58b71261fddf99f461438b2673eb3925a66b71f4), pour éviter deux calendriers concurrents. Le workflow reste actif avec `workflow_dispatch`, la sérialisation des écritures, l'arrêt final et toutes ses étapes de sauvegarde et de contrôle.

## Vérification de bout en bout effectuée

1. Propriétaire, dépôt unique, permissions limitées et expiration du jeton vérifiés avant son enregistrement privé.
2. Job activé avec calendrier et expiration vérifiés dans cron-job.org.
3. Réponses HTTP 204 rapprochées des runs GitHub réussis, des collectes des trois actifs et de leurs commits.
4. Deux passages réellement programmés observés sur deux créneaux espacés de quinze minutes, avec deux sauvegardes distinctes et de nouveaux prix horodatés pour BTC, ETH et SOL.
5. Absence de réinitialisation du gel ou des portefeuilles, conservation des interruptions et concordance de la comptabilité vérifiées.
6. Identifiant du job, horaires prévus/réels, runs et commits consignés. Le rapport d'exploitation distingue collecte et décisions observables, y compris l'attente de signal.

## Résultats et limites

La stratégie reste un croisement quotidien SMA20/SMA50. Une collecte toutes les quinze minutes ne déclenche pas nécessairement une transaction ; le diagnostic distingue collecte, mouvement du prix et résultat du portefeuille. Une variation du marché n'est pas un gain réalisé par la simulation. Les signaux hors délai ne sont pas exécutés rétroactivement.

Au second passage vérifié, les trois portefeuilles conservent chacun **100 EUR fictifs**, avec **0 EUR de gain/perte, 0 EUR de frais et 0 opération**. Aucune transaction n'a été forcée pour produire un résultat. Le statut global reste `quality_incomplete=true` à cause des interruptions antérieures.

[cron-job.org annonce un service gratuit](https://cron-job.org/en/) et prend en charge les requêtes POST, les en-têtes et l'expiration du calendrier. Sa [FAQ](https://cron-job.org/en/faq/) n'offre pas de garantie de ponctualité. Les files d'attente et la disponibilité GitHub restent également une dépendance. La réparation doit donc être validée par les horaires constatés, sans promettre une absence absolue de panne.

[GitHub documente la gratuité des runners standards des dépôts publics](https://docs.github.com/en/actions/concepts/billing-and-usage), les [déclenchements externes](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) et les [retards possibles du calendrier interne](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). Aucun abonnement, runner payant ou dépense n'est autorisé.


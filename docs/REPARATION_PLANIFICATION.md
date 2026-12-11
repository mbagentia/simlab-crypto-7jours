# Réparation de la planification — SIMULATION — AUCUN ARGENT RÉEL

## Constat du 11 décembre 2026

Le workflow GitHub est actif et les quatre exécutions observées ont réussi, mais seuls deux passages automatiques ont eu lieu depuis le lancement : le 10 décembre à 10:00 et le 11 décembre à 03:33, heure de Paris. Les interruptions sont conservées dans l'expérience. Son historique est incomplet ; une réparation ne rend pas les observations manquées disponibles.

Le moteur, ses cinq fichiers gelés, l'identifiant d'expérience, les portefeuilles et l'échéance du 16 décembre à 21:27:48 Paris sont conservés. Le rapport d'exploitation ajouté lit SQLite en mode lecture seule et peut publier uniquement ses nouveaux fichiers de diagnostic.

## Correction préparée

Un déclencheur cron-job.org doit appeler l'opération `tick` du workflow existant aux minutes 7, 22, 37 et 52 de chaque heure. Les calculs et la sauvegarde restent sur le runner GitHub standard du dépôt public. L'ordinateur personnel et Codex ne participent pas aux passages.

La configuration sans secret est dans `deploy/cron-job.template.json`. Elle est désactivée par défaut : un modèle prêt n'est pas une planification activée. La date d'expiration est le 16 décembre 2026 à 22:00 Paris, après la fenêtre administrative de clôture. L'échéance scientifique de l'expérience reste inchangée.

L'accès au nouveau service doit être authentifié par l'opérateur. Le déclencheur nécessite un jeton GitHub finement limité au seul dépôt `mbagentia/simlab-crypto-7jours`, permission de dépôt **Actions : lecture et écriture**, métadonnées en lecture automatiquement accordées, sans accès d'écriture aux fichiers ni à d'autres dépôts. Expiration recommandée : 17 décembre 2026. Le jeton est à saisir uniquement dans le champ privé Authorization du service. Il ne doit apparaître ni dans le dépôt, ni dans les journaux, ni dans le chat. Ce jeton permet de déclencher ou gérer les Actions de ce dépôt ; il ne donne aucun accès à un compte de trading.

Le calendrier GitHub existant reste disponible pendant la préparation. Après vérification du déclencheur externe, retirer seulement la section `schedule` du YAML pour éviter deux calendriers concurrents ; conserver `workflow_dispatch`, la sérialisation des écritures, l'arrêt final et la sauvegarde après chaque passage. Ne pas désactiver tout le workflow, car le déclencheur externe en a besoin.

## Vérification de bout en bout

1. Vérifier le propriétaire, le dépôt et les droits limités avant d'enregistrer le jeton dans le service externe.
2. Créer le job avec le modèle, remplacer le marqueur de secret dans l'interface privée et vérifier l'expiration ainsi que les prochains horaires.
3. Exécuter un test du déclencheur. Une réponse HTTP réussie de GitHub signifie seulement que la demande a été acceptée ; vérifier ensuite le run, la collecte des trois actifs et le commit de l'état.
4. Observer deux passages réellement programmés, espacés de quinze minutes, avec deux sauvegardes distinctes et de nouveaux prix horodatés pour BTC, ETH et SOL. Ne pas confondre deux lancements manuels avec cette preuve.
5. Vérifier que les portefeuilles et le gel n'ont pas été réinitialisés, que les interruptions passées restent visibles et que les achats/ventes concordent avec les événements.
6. Consigner l'identifiant du job externe, les heures prévues/réelles, les liens des runs et les commits. Le rapport d'exploitation doit afficher la collecte et les décisions observables, y compris l'attente de signal.

## Résultats et limites

La stratégie reste un croisement quotidien SMA20/SMA50. Une collecte toutes les quinze minutes ne déclenche pas nécessairement une transaction ; le diagnostic distingue collecte, mouvement du prix et résultat du portefeuille. Une variation du marché n'est pas un gain réalisé par la simulation. Les signaux hors délai ne sont pas exécutés rétroactivement.

[cron-job.org annonce un service gratuit](https://cron-job.org/en/) et prend en charge les requêtes POST, les en-têtes et l'expiration du calendrier. Sa [FAQ](https://cron-job.org/en/faq/) n'offre pas de garantie de ponctualité. Les files d'attente et la disponibilité GitHub restent également une dépendance. La réparation doit donc être validée par les horaires constatés, sans promettre une absence absolue de panne.

[GitHub documente la gratuité des runners standards des dépôts publics](https://docs.github.com/en/actions/concepts/billing-and-usage), les [déclenchements externes](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) et les [retards possibles du calendrier interne](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). Aucun abonnement, runner payant ou dépense n'est autorisé.

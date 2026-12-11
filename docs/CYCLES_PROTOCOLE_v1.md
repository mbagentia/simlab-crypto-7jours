# Cycles programm�s v1 � SIMULATION � AUCUN ARGENT R�EL

## Exp�rience distincte autoris�e

Trois portefeuilles ind�pendants : Bitcoin/EUR (BTCEUR), Ethereum/EUR (ETHEUR) et Solana/EUR (SOLEUR), chacun avec exactement 100 EUR fictifs initiaux. Aucun apport, emprunt, levier, vente � d�couvert, compte de trading, ordre r�el ou service payant. Cette exp�rience ne modifie ni les soldes, ni les r�gles, ni les fichiers gel�s de la premi�re semaine SMA20/SMA50. Son dossier distant est `remote_cycles`, avec sa propre base SQLite, ses journaux et son gel.

Les param�tres sont fix�s avant les premiers achats. Aucun choix n'est optimis� � partir des performances. L'objectif est de comparer une exposition r�p�t�e aux trois march�s, co�ts inclus, et non de pr�tendre pr�dire les meilleurs moments d'achat. Plus de transactions ne garantit aucun b�n�fice.

## Horloge commune et �ch�ance

`init` valide les donn�es publiques des trois actifs avant de cr�er les trois capitaux ensemble. Le d�part commun est la r�ception du dernier jeu valid�. `init` ne d�clenche aucun achat ; `tick` recueille de nouvelles observations pour d�cider. R�p�ter `init` conserve l'exp�rience sans remise � z�ro.

La fin est absolue : **16 d�cembre 2026 � 21:27:48.892379, Europe/Paris**, soit `2026-12-16T20:27:48.892379+00:00`. Ce n'est pas une nouvelle dur�e de sept jours. Le calendrier externe existant expire � 22:00 Paris ce jour-l� ; le jeton limit� expire le 17 d�cembre.

Les cr�neaux commencent au d�part commun, puis toutes les six heures. L'entr�e du cr�neau z�ro peut avoir lieu d�s le premier `tick` apr�s `init`. Chaque actif peut acheter une seule fois par cr�neau, � condition d'�tre � plat et de ne pas �tre arr�t�. L'entr�e doit �tre observ�e dans les trente minutes suivant le d�but du cr�neau. Aucun cr�neau pass� n'est ex�cut� r�troactivement, aucun achat n'est permis apr�s la fin et aucun nouveau cycle ne d�marre lorsqu'il reste moins de quatre heures avant la fin. Un incident ou une limite de risque peut emp�cher un achat.

Les passages sont programm�s toutes les quinze minutes. Les heures de r�ception et de march� sont enregistr�es ; une entr�e utilise le dernier prix frais effectivement re�u au moment de sa d�cision, jamais une ouverture pass�e invent�e. Les prix de march� peuvent pr�c�der de quelques secondes la r�ception, dans la limite de fra�cheur de 120 secondes. Cette convention est un mod�le d'ex�cution fictif, pas une preuve d'ex�cution r�elle � ce prix.

## Entr�es, sorties et risques

Le prix d'achat simul� est le prix observ� augment� du slippage et arrondi au tick sup�rieur. Le stop fixe est plac� 5 % sous ce prix d'achat, arrondi au tick inf�rieur. Le dimensionnement impose simultan�ment une exposition au prix d'achat de 25 % au plus de la valeur courante, une d�pense avec frais couverte par les liquidit�s, et une perte estim�e au stop avec frais aller-retour de 1 % au plus de la valeur courante. Le risque de 1 % sert au dimensionnement � l'entr�e ; un stop n'est pas une garantie de prix ni de perte maximale.

La vente intervient au premier passage recevant un prix frais dat� au moins quatre heures apr�s l'achat, ou avant si le prix observ� touche le stop. Le prix de vente est toujours le prix observ� d�grad� du slippage, m�me s'il est pass� sous le stop. Il n'y a pas d'objectif de gain. Aucun rachat n'a lieu apr�s une vente dans le m�me passage, ni dans un cr�neau d�j� achet�. Une vente de protection imm�diatement apr�s un achat reste possible si les co�ts font franchir le seuil d'arr�t ; l'invariant est un achat maximum par cr�neau.

� chaque observation, la valeur du portefeuille, son sommet et son drawdown sont recalcul�s. Une baisse d'au moins 10 % depuis le sommet arr�te d�finitivement les nouvelles entr�es et liquide la position d�s qu'un prix valide est disponible. Une exposition d�passant 25 % provoque �galement une liquidation compl�te. L'augmentation de l'�cart au stop li�e � une hausse du prix ne provoque pas de sortie suppl�mentaire. Priorit� des sorties : arr�t de drawdown, stop observ�, plafond d'exposition, dur�e ; � l'�ch�ance, liquidation administrative. Les contr�les sont aussi actualis�s apr�s les frais d'une op�ration. Si les co�ts d'un achat font eux-m�mes franchir le seuil de drawdown, la position est aussit�t revendue au prix frais d�j� re�u, avec les deux op�rations et leurs frais enregistr�s. Les stops ne sont pas surveill�s entre les passages et peuvent �tre franchis sans observation.

## Co�ts et donn�es

Hypoth�ses communes aux trois actifs : frais de 0,1 % par achat et par vente, aucun frais fixe, arrondi au centime sup�rieur � chaque op�ration ; slippage de 0,05 % par c�t� ; tick de 0,01 EUR, pas de quantit� de 0,00000001 et minimum notionnel de 5 EUR. Ces contraintes sont hypoth�tiques et ne repr�sentent pas des tarifs ou des lots v�rifi�s de Binance ou GMGN. Le co�t de slippage rapport� inclut l'arrondi au tick. Les frais et le slippage sont d�j� d�duits du r�sultat net et ne doivent pas en �tre retranch�s une seconde fois.

Le client public existant est r�utilis� : uniquement des GET vers `https://data-api.binance.vision`, endpoints `time`, `klines` et `aggTrades`, sans cl�. Sa validation de fra�cheur, d'horloge et de coh�rence est conserv�e. Les bougies quotidiennes sont contr�l�es pour la qualit� du flux mais ne produisent aucun signal d'entr�e dans cette strat�gie. Les r�ponses brutes sont conserv�es dans SQLite. Une cotation ancienne ou future, une erreur r�seau ou une anomalie bloque les d�cisions de l'actif, sans prix ni transaction invent�s. Une interruption de plus d'une heure et tout cr�neau manqu� sont consign�s. Une d�cision �chou�e restaure l'�tat et les �v�nements de l'actif ; les donn�es et le constat d'�chec restent conserv�s.

## Fin, persistance et comparaison

� l'�ch�ance, aucun nouvel achat. Une position restante peut �tre liquid�e au premier prix frais de march� dat� au moins � l'�ch�ance, re�u dans les trente minutes suivantes. Si une liquidation �choue, elle est r�essay�e aux passages suivants dans cette fen�tre. Au-del�, la position reste explicitement non liquid�e et le suivi devient `completed_incomplete`, sans r�cup�ration de prix suppl�mentaire. Un �tat terminal ne peut ni red�marrer ni prolonger la p�riode.

SQLite est l'�tat durable atomique. Les exports `freeze.json`, `state.json`, `status.json`, `events.jsonl`, `transactions.json` et `report.md` sont reconstruisibles. Le gel comprend ce protocole, la configuration, le module cycles et ses d�pendances. Toute modification de ces fichiers bloque l'exp�rience existante plut�t que de changer silencieusement les r�gles.

Le rapport distingue valeur totale, liquidit�s, position ouverte, r�sultat net marqu�, r�sultat r�alis� des ventes et r�sultat latent de la position restante (frais d'entr�e inclus, sans inventer des frais de vente futurs). Il pr�sente frais, slippage, achats, ventes, op�rations totales et allers-retours cl�tur�s, ainsi que l'exposition et les incidents. Les trois actifs ont les m�mes r�gles et le m�me d�part/fin ; les nombres d'op�rations peuvent diverger en cas d'incident ou d'arr�t de risque. Une position ouverte n'est pas pr�sent�e comme un r�sultat r�alis�. La r�f�rence cash reste 100 EUR. Cette courte p�riode exploratoire ne prouve aucune rentabilit� future.

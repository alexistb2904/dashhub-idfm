# Île-de-France Mobilités · DashHub

Retrouve tes prochains métros, RER, trains, trams ou bus sur un Nest Hub, un téléphone ou tout écran DashHub. Les départs et l’info trafic sont deux widgets séparés. Le projet est indépendant d’Île-de-France Mobilités.

## Installer et configurer

1. Il te faut **DashHub 0.3.3 ou ultérieur**. Télécharge ce dépôt en ZIP et importe-le via **Éditeur → Extensions → Installer depuis un ZIP**. Tu peux aussi copier son contenu dans un dossier `idfm` sous `extensions` dans les données de DashHub, puis redémarrer.
2. Crée un compte sur [PRIM](https://prim.iledefrance-mobilites.fr/) et génère ta clé API. Active l’extension **Île-de-France Mobilités** et colle la clé dans ses réglages sur ton PC, pas dans GitHub.
3. **Châtelet** est prérempli comme exemple (`STIF:StopArea:SP:42587:`). Pour un autre arrêt, retrouve son identifiant `MonitoringRef` dans le [périmètre des données temps réel PRIM](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/perimetre-des-donnees-tr-disponibles-plateforme-idfm) : une zone d’arrêt (`STIF:StopArea:SP:…:`) ou un quai (`STIF:StopPoint:Q:…:`). Tu peux renommer et configurer jusqu’à trois favoris.
4. Si tu veux filtrer la ligne ou afficher son info trafic, saisis sa référence PRIM (`STIF:Line::C…:`). Pour ne garder qu’une direction, indique tout ou partie du terminus.
5. Ajoute **Prochains départs** ou **Info trafic** à ta page, puis choisis le favori du widget. Les notifications de nouvelles perturbations sont désactivées par défaut. Si tu les actives, les messages présents au démarrage ne déclenchent pas de notification.

## Données et fonctionnement

- [Prochains passages (StopMonitoring)](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_unitaire) et [messages par ligne (GeneralMessage)](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-info_trafic). Source : Île-de-France Mobilités / PRIM, [Licence Mobilité](https://prim.iledefrance-mobilites.fr/fr/licence).
- Pas de demande d’accès à ta position et pas de service DashHub supplémentaire. La clé reste dans les réglages du PC et n’est transmise qu’à PRIM, par HTTPS.
- Le PC interroge PRIM au plus toutes les 5 minutes par arrêt ou ligne, uniquement quand DashHub a un écran connecté. Les écrans partagent le cache ; le compteur est calculé dans le widget. Avec trois favoris différents, le rythme maximal en fonctionnement continu est d’environ 864 requêtes par jour et par API, hors redémarrages et changements de configuration. Le quota par défaut est de 1 000/jour par API. En cas de refus temporaire, les dernières données restent brièvement visibles, puis sont masquées. Les horaires théoriques sont signalés ; les départs annulés sont exclus.
- Tout le réseau n’est pas couvert, selon l’arrêt et l’opérateur. Un départ annoncé reste une estimation : consulte l’information officielle si nécessaire.
- Exemple d’automatisation : surveille `idfm.slots.1.disrupted` pour ton premier favori ou lis `idfm.slots.1.minutes` pour le prochain départ. Sans mesure fraîche, `minutes` vaut `null`. Les alertes ne fonctionnent pas PC éteint ou sans écran DashHub connecté.

## Développement

```sh
python -m pip install aiohttp
python -m unittest discover -s tests -v
node --check widget.js
python scripts/build_zip.py
```

Pas de dépendance à installer dans l’extension : elle utilise le client HTTP déjà fourni par DashHub. Les tests simulent PRIM ; pour tester les départs réels, configure ta propre clé. Le test local de packaging peut utiliser le validateur d’archives du core DashHub.

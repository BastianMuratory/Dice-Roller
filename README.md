# Dés JDR : Alien et Donjons & Dragons (Flask + Cloudflare)

Une appli de dés pour jouer à plusieurs, hébergée sur ton ordinateur. Tes potes ouvrent un simple lien : pas de compte à créer.

Deux jeux au choix, sur un écran d'accueil au premier lancement :

- **Alien** : dés de base et de stress, jet forcé, panique, ressources, stats, D6 rapide et détecteur de mouvement piloté par le MJ.
- **Donjons & Dragons** : dés d4, d6, d8, d10, d12 et d20 à combiner, modificateur, avantage ou désavantage sur les d20, 20 et 1 naturels mis en avant, stats et D20 rapide.

La table virtuelle est commune aux deux jeux. Le bouton « Changer de jeu », en haut de la page, ramène à l'écran d'accueil.

## Contenu

- `app.py` : le serveur Flask. Il garde le détecteur et la table, vérifie le mot de passe MJ et contrôle chaque jet reçu.
- `static/index.html` : la page que voient les joueurs.
- `requirements.txt` : les dépendances (Flask et Waitress).

Les dés sont lancés sur le téléphone de chaque joueur. Le serveur partage seulement les résultats.

## 1. Installer (une seule fois)

Il te faut Python 3.9 ou plus récent.

Dans un terminal, ouvert dans ce dossier :

```
# Windows
py -m pip install -r requirements.txt

# Mac / Linux
python3 -m pip install -r requirements.txt
```

Installe aussi `cloudflared`, l'outil de Cloudflare qui crée le lien public :

```
# Windows
winget install --id Cloudflare.cloudflared

# Mac
brew install cloudflared
```

Sous Linux, prends le paquet de ta distribution sur la page de téléchargement de Cloudflare.

## 2. Lancer le serveur

```
# Windows
py app.py

# Mac / Linux
python3 app.py
```

Le terminal affiche l'adresse locale (http://localhost:8000) et le **mot de passe MJ**.

Au premier lancement, le mot de passe est créé au hasard et enregistré dans `mot_de_passe_mj.txt`. Pour le changer, modifie ce fichier puis relance le serveur. Tu peux aussi le définir avec la variable d'environnement `MJ_PASSWORD`. Prends un mot de passe propre au jeu, jamais un mot de passe que tu utilises ailleurs.

## 3. Créer le lien pour Discord

Ouvre un **deuxième** terminal, laisse le premier tourner, puis tape :

```
cloudflared tunnel --url http://localhost:8000
```

Au bout de quelques secondes, une adresse en `https://….trycloudflare.com` s'affiche. Colle-la dans Discord.

Pour que tes potes arrivent directement dans le bon jeu, sans passer par l'écran d'accueil, ajoute `?jeu=dnd` ou `?jeu=alien` à la fin du lien. Par exemple : `https://exemple.trycloudflare.com/?jeu=dnd`.

À savoir :

- Le lien change à chaque fois que tu relances `cloudflared`.
- Les deux terminaux doivent rester ouverts pendant toute la partie, et l'ordinateur ne doit pas se mettre en veille.
- Ce lien gratuit n'a aucune garantie de disponibilité. Pour un lien fixe, il faut un compte Cloudflare, un nom de domaine et un tunnel nommé.

## Utilisation pendant la partie

- **Joueurs** : onglet « Table virtuelle », ils choisissent un pseudo et rejoignent. Tous leurs jets apparaissent en direct chez tout le monde, avec environ 1,5 seconde de délai. Leur place est gardée sur leur téléphone, même après un rechargement.
- **MJ** : bouton « Accès MJ » en bas de la page, puis ton mot de passe. Le bouton « Vider la table » apparaît alors dans l'onglet Table virtuelle, et en mode Alien tu règles aussi le nombre de points du détecteur. Après un redémarrage du serveur, il faut te reconnecter.
- **Mode D&D** : touche les dés pour les ajouter à ta réserve (touche une pastille comme « 2d6 ✕ » pour en retirer un), règle le modificateur et l'avantage, puis « Lancer ». Le total s'affiche en grand, et les d20 écartés par l'avantage ou le désavantage restent visibles en grisé.

## Données

Tout est enregistré dans `donnees.json`, ce qui permet au serveur de redémarrer sans rien perdre. Pour repartir de zéro (table, pseudos et détecteur), arrête le serveur et supprime ce fichier.

## Sécurité

N'importe qui ayant le lien peut rejoindre la table. Seul le mot de passe MJ permet de changer le détecteur ou de vider la table. Chaque joueur reçoit une clé secrète gardée sur son téléphone, donc personne ne peut poster à sa place. Le serveur n'écoute que ton ordinateur (127.0.0.1) : il n'est joignable de l'extérieur qu'à travers `cloudflared`.

## Réglages

- Autre port : variable `PORT`, par exemple `PORT=8080`. Pense à changer aussi le port dans la commande `cloudflared`.
- Ouvrir le serveur sur ton réseau local sans Cloudflare : variable `HOST=0.0.0.0`.

# KIZ MEDIA SERVER

Serveur API de KIZ MEDIA. Il reçoit les vidéos, audios et images publiés par l'application administrateur, conserve les fichiers et fournit le catalogue et les téléchargements à l'application utilisateur.

## 1. Fichiers du dépôt GitHub

Déposer ces fichiers à la racine du dépôt `KIZ-MEDIA-SERVER` :
- `main.py`
- `requirements.txt`
- `render.yaml`
- `.gitignore`

## 2. Déploiement Render

Le fichier `render.yaml` configure :
- le service web `kiz-media-server`;
- le démarrage de FastAPI;
- un disque persistant monté sur `/data`;
- la variable `DATA_DIR=/data`;
- le contrôle de santé `/api/health`.

Dans Render, créer un nouveau Blueprint à partir du dépôt GitHub, ou créer un Web Service Python en reprenant les commandes du fichier.

Définir obligatoirement la variable secrète `ADMIN_PASSWORD` dans Render avec un mot de passe long et unique. Ne pas utiliser ni publier le mot de passe dans le code.

**Note sur les coûts :** le disque persistant Render et le type d'instance qui l'accompagne peuvent être payants. Vérifier les tarifs actuels de Render avant de valider le déploiement. Ce projet n'utilise pas de fournisseur externe de stockage objet, mais le serveur doit rester hébergé et accessible sur Internet.

## 3. Vérifier le serveur

Après le déploiement, ouvrir :
- `/` pour voir le statut général;
- `/api/health` pour vérifier l'API et la base de données;
- `/docs` pour essayer les routes API.

## 4. Routes principales

- `POST /api/admin/login` : vérifier le mot de passe administrateur (formulaire `password`).
- `POST /api/admin/publications` : publier un fichier. En-tête `Authorization: Bearer <ADMIN_PASSWORD>`. Champs formulaire : `title`, `description`, `category`, `media_type` (`Vidéo`, `Audio` ou `Image`), `file`.
- `GET /api/publications` : obtenir le catalogue. Filtres facultatifs : `media_type`, `category`, `search`.
- `GET /api/publications/{id}/download` : télécharger le fichier et incrémenter le compteur.
- `DELETE /api/admin/publications/{id}` : supprimer une publication, avec le même en-tête administrateur.

## 5. Important

- Les fichiers sont conservés dans `/data/media` et les métadonnées dans `/data/kiz_media.sqlite3`.
- Le disque doit rester monté sur `/data` lors des déploiements.
- La limite de téléversement par défaut est de 500 Mo (`MAX_UPLOAD_MB`).
- Les formats acceptés sont MP4/WebM/MOV pour vidéo, MP3/WAV/OGG/AAC/FLAC pour audio, JPG/PNG/WebP/GIF pour image.
- Le serveur ne remplace pas l'application Android : il fournit uniquement l'API.
- Avant une mise en production publique, il faudra renforcer la gestion des sessions administrateur, ajouter des sauvegardes et envisager des limites de débit.

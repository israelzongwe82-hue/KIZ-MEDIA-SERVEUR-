KIZ MEDIA SERVER - VERSION LIENS EXTERNES

1. Remplacer main.py à la racine du dépôt GitHub par le fichier fourni.
2. Dans Render > Environment, conserver ADMIN_PASSWORD et ajouter :
   GITHUB_REPOSITORY = israelzongwe82-hue/KIZ-MEDIA-SERVEUR-
   GITHUB_BRANCH = main
   CATALOG_PATH = publications.json
   GITHUB_TOKEN = votre jeton GitHub personnel (ne le partagez jamais).
3. Le jeton doit être un Fine-grained personal access token limité à ce dépôt,
   avec la permission Repository permissions > Contents: Read and write.
4. Ne pas ajouter de disque persistant. Le catalogue publications.json sera conservé
   dans le dépôt GitHub. Les fichiers vidéo/audio/image restent hébergés à l'adresse
   Internet indiquée par l'administrateur : ils ne sont pas téléversés sur Render.
5. Après le redéploiement, tester /api/health puis /docs.

Format attendu pour publier : title, description, category, media_type (Vidéo/Audio/Image), url.
Le lien doit être accessible publiquement en HTTPS de préférence et pointer vers le média.

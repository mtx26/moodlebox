# Moodlebox

Projet de conteneur autonome pour importer les échéances Moodle UMONS dans [Tempo](https://github.com/mtx26/Tempo). Dépôt de préparation. Aucun programme, conteneur, accès Moodle ou déploiement actif.

## Parcours prévu

Moodle UMONS → Moodlebox sur le serveur personnel → API Tempo → liste de tâches Home Assistant → écran de la chambre. [Coachbox](https://github.com/mtx26/coachbox) sert de référence pour l’architecture. Les cours fixes restent dans le calendrier universitaire. Une échéance de remise délimite un travail flexible. Seules les séances que Tempo planifie apparaissent au planning.

## Contrat envisagé

- Lecture seule des devoirs et tests avec date limite. Croiser la chronologie Moodle avec le détail du devoir et le statut individuel de remise. Respecter les dérogations. Un brouillon reste à faire. Ne jamais déposer de fichier, modifier une note ou importer des conversations.
- Une activité par paire stable source `moodle` et identifiant externe composé du site logique, du type et de l’identifiant du module. Exclure les données personnelles de cette clé. Conserver la clé lors des reports.
- Réutiliser `POST /v1/operations/create_event` avec `kind: task`. Préserver l’instant exact par `window_end` avec décalage. Réserver `deadline` aux échéances exprimées en jours. Ne pas inventer une durée de travail. Ne pas confondre date de remise et fermeture tardive des dépôts.
- Attendre le contrat de [Tempo #23](https://github.com/mtx26/Tempo/issues/23) pour les permissions, la clôture après remise et la précision d’affichage dans Home Assistant. Ne jamais utiliser un jeton administrateur ou le jeton du coach.
- Distinguer une source inaccessible, une activité disparue et une annulation explicite. Une réponse vide ou partielle ne supprime rien. Conserver les ajustements manuels et le travail accompli.

## Mise en service future

Commencer avec des données synthétiques, puis un aperçu en lecture seule et une comparaison manuelle. Prévoir une image légère non privilégiée, un état persistant minimal, une seule réplique, des secrets montés séparément et un suivi des erreurs sans contenu scolaire. Aucune exposition publique. Le raccordement au serveur et la première écriture dans Tempo feront partie d’une étape ultérieure.

# moodlebox — instructions de développement

Réponds toujours en français. Le code et ses commentaires sont en anglais.

- Projet personnel, mono-utilisateur : simplicité et maintenabilité d'abord. Pas de garde-fou,
  d'abstraction, de réglage ni de mécanisme de secours disproportionné ; pas de besoin
  hypothétique. Préfère les capacités natives des dépendances.
- moodlebox affiche des remises et envoie chacune à Tempo comme tâche (source `moodle`) ; il
  ne planifie aucun travail et ne supprime jamais rien dans Tempo (pas de `delete_event`).
- Moodle en lecture seule : seules des fonctions de lecture du service web sont appelées,
  jamais de remise, d'envoi ni de marque « vu ». Une remise absente d'une lecture n'est jamais
  supprimée ; « rendu » se vérifie activité par activité, jamais par la liste « à faire ».
- Aucun secret dans le dépôt, les journaux ou l'image ; secrets Docker seulement.
- Validation : `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy src tests`,
  `uv run pytest -q`. Les tests simulent Moodle, jamais de service réel.
- L'image est construite par la CI, pas en local. README à jour quand la configuration ou
  l'exploitation change.

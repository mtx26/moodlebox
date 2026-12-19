# Moodlebox

Service personnel qui lit mes remises Moodle (devoirs et tests) et les **affiche** : chaque
remise à l'heure exacte dans Home Assistant (et donc sur la tablette), et pour Lia, l'assistant
de la maison, qui peut répondre à « Que dois-je rendre cette semaine ? ». Une remise rendue
disparaît des choses à rendre.

Chaque remise est aussi une **tâche de Tempo** (décision du 19/12, mtx26/moodlebox#1) : Tempo la
garde sans la planifier tant que l'utilisateur n'a pas donné d'estimation, et la termine quand
elle est rendue. moodlebox lui-même ne planifie aucun travail.

```
Moodle ──▶ moodlebox ──┬─▶ flux ICS « Remises Moodle » ──▶ HA (Remote Calendar) ──▶ tablette
                       ├─▶ MCP ──┬─▶ Lia
                       │         └─▶ porte MCP de la maison ──▶ claude.ai
                       └─▶ Tempo (une tâche par remise)
```

## Fonctionnement

Une synchronisation au démarrage puis toutes les 15 minutes (`python -m moodlebox`), par le
service web de Moodle (`/webservice/rest/server.php`, jeton de l'utilisateur), en **lecture
seule** : moodlebox n'appelle que `core_webservice_get_site_info`,
`core_enrol_get_users_courses`, `core_course_get_contents`, `mod_assign_get_submission_status`
et `mod_quiz_get_user_attempts`. Il ne rend, n'enregistre ni ne marque jamais rien.

1. **Remises.** Les devoirs (`assign`) et les tests (`quiz`) que l'utilisateur peut ouvrir,
   dans tous ses cours visibles (y compris ceux que Moodle classe « passés » : un cours peut
   garder une remise à venir). Une activité sans date de remise n'est pas une remise ; les
   autres activités (sondages, choix, forums…) ne sont pas lues.
2. **Heure exacte.** La date de l'activité telle que la page du cours la donne à
   l'utilisateur (`core_course_get_contents`, « À rendre » d'un devoir, « Fermeture » d'un
   test) : les dérogations de l'utilisateur ou de son groupe sont déjà appliquées. La
   prolongation individuelle d'un devoir (`extensionduedate`) la remplace. Moodle donne
   toujours une heure : chaque remise est un événement à son heure (jamais une journée
   entière).
3. **Rendu ou non, vérifié pour chaque activité.** Un devoir est rendu quand sa remise (celle
   du groupe, pour un devoir de groupe) a l'état `submitted` ; un brouillon, une remise rouverte
   ou rien ne le sont pas. Un test est rendu quand l'une de ses tentatives est terminée
   (`finished` ou `submitted`) ; une tentative en cours ou abandonnée ne compte pas. Sortir de
   la liste « à faire » de Moodle n'est **jamais** pris pour une remise rendue. Une remise
   rouverte par l'enseignant revient.
4. **État.** Un fichier JSON (`MOODLEBOX_STATE_FILE`, `/state/state.json`), réécrit en entier
   puis renommé. La lecture se fait en entier ou pas du tout : une erreur de Moodle (jeton
   refusé, site injoignable, une activité qui refuse la lecture) arrête la synchronisation
   sans rien changer. Une remise absente d'une lecture n'est **jamais supprimée** : elle garde
   ce que Moodle en a dit la dernière fois (activité masquée, cours quitté…). Seules les
   remises des 30 derniers jours et à venir sont lues et gardées : une remise sort de l'état
   30 jours après son heure. L'état garde aussi, par remise, la dernière tâche à laquelle
   Tempo a répondu (« Vers Tempo »).

## Flux ICS « Remises Moodle »

`GET /calendar/<jeton du calendrier>.ics` (port 8000) : un événement par remise **non rendue**
(en retard comprise, jusqu'à 30 jours après son heure), identifiant stable `moodle:<cmid>`
(le `id` de `mod/<type>/view.php?id=…`), à l'heure de remise (début = fin, comme l'export de
Moodle ; temps laissé libre : `TRANSP:TRANSPARENT`). Titre de l'événement : le titre de la
remise ; description : « Devoir » ou « Test », le cours et le lien Moodle. Une remise rendue
sort du flux.

Une application de calendrier ne peut pas envoyer d'en-tête : l'URL porte le secret
`moodlebox_calendar_token` (comparé en temps constant ; un mauvais jeton reçoit 404).

**Home Assistant.** Intégration *Remote Calendar* avec cette URL, p. ex.
`http://<hôte>:<port publié>/calendar/<jeton>.ics`. Remote Calendar ne relit le flux qu'une
fois par jour : pour qu'une remise rendue disparaisse vite, une automatisation peut appeler
`homeassistant.update_entity` sur le calendrier (toutes les 15 minutes, par exemple).

## Lia et claude.ai

Avec le secret `moodlebox_lia_token`, moodlebox sert un serveur MCP à Lia
([maison](https://github.com/mtx26/maison)) sur le port 8000 (`/mcp`, Streamable HTTP, jeton
`Bearer`). Avec le secret `moodlebox_claude_token`, le même serveur sert claude.ai à travers la
porte MCP de la maison, qui présente l'outil sous le nom `moodlebox_moodle_deadlines`. Chaque
client a son propre jeton ; tout autre jeton reçoit 401. Un outil, sur l'état de la dernière
synchronisation (aucun appel à Moodle) :

- `moodle_deadlines` : les remises par heure, **non rendues** par défaut, à partir
  d'aujourd'hui. Filtres facultatifs : `start` et `end` (premier et dernier jour de remise,
  inclus, jours de `MOODLEBOX_TIMEZONE` ; une remise en retard a un jour passé), `course` et
  `title` (un extrait du nom du cours ou du titre, sans tenir compte des accents ni des
  majuscules), `include_submitted` (aussi les remises rendues). Chaque remise : `id`
  (`moodle:<cmid>`), `title`, `course`, `type` (`devoir` ou `test`), `due` (date-heure locale
  avec son décalage), `submitted`, `url` ; et `synced_at`, la dernière lecture de Moodle.

Côté Lia : `LIA_SERVERS` reçoit `"moodlebox": "http://moodlebox:8000/mcp"` (nom du service
dans le réseau partagé) et le jeton va dans son secret `lia_moodlebox_token`, monté chez
moodlebox sous le nom `moodlebox_lia_token`. Côté porte MCP : le secret
`moodlebox_claude_token` y est monté sous le nom `claude_moodlebox_token`. Sans aucun de ces
secrets, `/mcp` refuse tout.

## Vers Tempo

Avec le secret `moodlebox_tempo_token`, après chaque synchronisation réussie, moodlebox envoie
à Tempo (0.22.0 ou plus) chaque remise comme **tâche** :
`POST <MOODLEBOX_TEMPO_URL>/v1/operations/create_event`, jeton `Bearer` (celui que Tempo lit
dans son secret `tempo_moodlebox_token` : il n'ouvre que les éléments de la source `moodle`).

| Champ | Valeur |
|---|---|
| `source`, `external_id` | `moodle`, `moodle:<cmid>` : Tempo met à jour la même tâche à chaque envoi, sans doublon. |
| `kind` | `task`. |
| `title` | `<cours> : <titre de la remise>` (300 caractères au plus). |
| `window_end` | L'heure exacte de remise (délai individuel compris) : Tempo ne planifie rien après. Le champ `deadline` de Tempo n'est qu'un jour. |
| `splittable` | Oui pour un devoir, non pour un test (fait d'une traite). |
| `notes` | « Devoir » ou « Test », le cours et le lien Moodle. |
| `completed` | `true` une fois rendue : Tempo termine la tâche, même sans estimation. |
| `window_start` | Une fois rendue seulement : une minute avant l'heure de remise. Sans lui, Tempo fait commencer le travail au moment de l'envoi et refuse une remise lue rendue après son heure (« échéance avant le début du travail »). |

Pas de durée : Tempo garde la tâche **sans la planifier** (`to_confirm`) jusqu'à ce que
l'utilisateur donne une estimation (à Lia). Une tâche que l'utilisateur a modifiée ou terminée
n'est jamais écrasée : Tempo fait d'une nouvelle version une proposition.

- **Seulement ce qui a changé.** Une remise n'est renvoyée que si sa tâche diffère de la
  dernière à laquelle Tempo a répondu (nouvelle, déplacée, rendue, renommée) ; après la perte de
  l'état, tout est renvoyé et Tempo met à jour en place.
- **Jamais de suppression.** Une remise absente d'une lecture n'est ni retirée de Tempo ni
  marquée faite (pas de `delete_event`).
- **Remise déjà passée.** Tempo refuse une tâche ouverte dont l'heure est passée : une remise
  passée qu'il n'a jamais eue n'est pas envoyée. Une remise qu'il a eue et qui est lue rendue
  après son heure (rendue dans le dernier quart d'heure, ou en retard, ou Moodle ou Tempo
  indisponible autour de l'heure) est envoyée avec `window_start` : Tempo la termine.
- **Tempo injoignable** (réseau, statut d'erreur, jeton refusé) : la suite attend la
  synchronisation suivante ; le flux et le serveur MCP n'en dépendent pas.
- **Refus** (422) : journalisé avec la raison de Tempo, pas renvoyé tant que la remise ne
  change pas.

Sans le secret, rien n'est envoyé (une ligne au démarrage) et le reste fonctionne comme avant.

## Surveillance

`GET /health` (port 8000, sans jeton, sans appel extérieur) : `200 {"status": "ok",
"problem": null}` quand la dernière synchronisation est passée, sinon `503` avec la raison en
français : « Moodle est injoignable (HTTP 503). », « Moodle refuse le jeton (invalidtoken) : il
est invalide ou a expiré. », « Moodle a refusé la lecture (…). », ou « Aucune synchronisation
terminée depuis plus de 30 minutes. ». Fait pour une sonde HTTP d'Uptime Kuma qui attend 200.

Le corps porte aussi `tempo` (`null` sans le secret `moodlebox_tempo_token`) : `synced`, la fin
du dernier passage où Tempo a reçu tout ce qui avait changé (un refus compris), `error` et
`error_at`, la dernière erreur en français (« Envoi à Tempo impossible (HTTP 503) : nouvel essai
au prochain passage. », « Tempo a refusé moodle:<cmid> : <raison> »), gardée après un passage
réussi. Tempo ne change pas le statut HTTP.

## Configuration

Variables d'environnement (préfixe `MOODLEBOX_`) ; les secrets sont des secrets Docker montés
dans `/run/secrets/<nom>`.

| Variable / secret | Rôle |
|---|---|
| `MOODLEBOX_MOODLE_URL` | Adresse du site Moodle, p. ex. `https://moodle.example.org`. |
| secret `moodlebox_moodle_token` | Jeton du service web de l'utilisateur (service de l'application mobile, comme celui de moodle-mcp). moodlebox n'appelle que les fonctions de lecture ci-dessus. |
| secret `moodlebox_calendar_token` | Segment secret de l'URL du flux, aléatoire et long (p. ex. `openssl rand -hex 32`). Doit différer des jetons des clients MCP. |
| secret `moodlebox_lia_token` | Facultatif : jeton de Lia (son secret `lia_moodlebox_token`) ; réglé, moodlebox sert Lia. |
| secret `moodlebox_claude_token` | Facultatif : jeton de claude.ai, présenté par la porte MCP de la maison (son secret `claude_moodlebox_token`) ; réglé, moodlebox sert claude.ai. Doit différer de celui de Lia. |
| secret `moodlebox_tempo_token` | Facultatif : jeton de moodlebox pour Tempo (le secret `tempo_moodlebox_token` de Tempo) ; réglé, chaque remise est envoyée à Tempo (« Vers Tempo »). |
| `MOODLEBOX_TEMPO_URL` | API de Tempo (`http://api:8000` par défaut, nom du service dans le réseau partagé). |
| `MOODLEBOX_TIMEZONE` | Fuseau des jours de Lia (`Europe/Brussels` par défaut). |
| `MOODLEBOX_STATE_FILE` | Fichier d'état (`/state/state.json` par défaut). |

Un réglage obligatoire manquant ou invalide (jeton du calendrier vide ou égal à celui d'un
client MCP, deux clients MCP avec le même jeton) arrête le service au démarrage en le nommant.

## Exploitation

- Image `ghcr.io/mtx26/moodlebox`, construite et publiée par la CI (`.github/workflows/ci.yml`)
  après les contrôles, sur `main` (`latest`, `sha-<court>`) et sur une étiquette `vX.Y.Z`
  (version `X.Y.Z`, vérifiée contre `pyproject.toml`). Utilisateur non root (uid 10004), prévue
  pour une racine en lecture seule : seul le volume `/state` est écrit (`read_only: true`, un
  volume nommé sur `/state`, un tmpfs sur `/tmp`).
- Réseau : sortie Internet vers Moodle ; avec Tempo, un réseau partagé avec son service `api`.
  Port 8000 : `/health` pour la sonde, le flux pour Home Assistant, `/mcp` pour Lia et la porte
  MCP.
- Déploiement : un service dans une pile Portainer avec l'image épinglée sur une version, les
  variables `MOODLEBOX_*`, les secrets Docker ci-dessus et le volume `/state`.
- Journaux : une ligne par synchronisation (nombre de remises, nombre à rendre) et par
  changement (`moodle:<cmid>` nouvelle, rendue, plus rendue, déplacée) ; une par envoi à Tempo
  (`moodle:<cmid>` et la réponse de Tempo : `created`, `updated`, `unchanged`, `proposed`,
  `completed`, ou le refus) ; jamais un jeton.
- Tout relire : arrêter le service et supprimer le fichier d'état (les remises absentes de
  Moodle sont alors oubliées ; tout est renvoyé à Tempo, qui met à jour en place).

## Développement

Python 3.13 et [uv](https://docs.astral.sh/uv/) :

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src tests
uv run pytest -q
```

Les tests n'appellent aucun service réel : Moodle et Tempo sont simulés (`httpx2.MockTransport`).

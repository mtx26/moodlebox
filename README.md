# Moodlebox

Service personnel qui lit mes remises Moodle (devoirs et tests) et les **affiche** : chaque
remise à l'heure exacte dans Home Assistant (et donc sur la tablette), et pour Lia, l'assistant
de la maison, qui peut répondre à « Que dois-je rendre cette semaine ? ». Une remise rendue
disparaît des choses à rendre.

moodlebox ne planifie aucun travail : une remise ne réserve pas de temps, ce n'est pas une
séance. **Tempo n'est pas concerné** (décision du 19/12) : moodlebox ne lui envoie rien.

```
Moodle ──▶ moodlebox ──┬─▶ flux ICS « Remises Moodle » ──▶ HA (Remote Calendar) ──▶ tablette
                       └─▶ MCP ──┬─▶ Lia
                                 └─▶ porte MCP de la maison ──▶ claude.ai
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
   30 jours après son heure.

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

## Surveillance

`GET /health` (port 8000, sans jeton, sans appel extérieur) : `200 {"status": "ok",
"problem": null}` quand la dernière synchronisation est passée, sinon `503` avec la raison en
français : « Moodle est injoignable (HTTP 503). », « Moodle refuse le jeton (invalidtoken) : il
est invalide ou a expiré. », « Moodle a refusé la lecture (…). », ou « Aucune synchronisation
terminée depuis plus de 30 minutes. ». Fait pour une sonde HTTP d'Uptime Kuma qui attend 200.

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
- Réseau : sortie Internet vers Moodle. Port 8000 : `/health` pour la sonde, le flux pour Home
  Assistant, `/mcp` pour Lia et la porte MCP.
- Déploiement : un service dans une pile Portainer avec l'image épinglée sur une version, les
  variables `MOODLEBOX_*`, les secrets Docker ci-dessus et le volume `/state`.
- Journaux : une ligne par synchronisation (nombre de remises, nombre à rendre) et par
  changement (`moodle:<cmid>` nouvelle, rendue, plus rendue, déplacée) ; jamais le jeton.
- Tout relire : arrêter le service et supprimer le fichier d'état (les remises absentes de
  Moodle sont alors oubliées).

## Développement

Python 3.13 et [uv](https://docs.astral.sh/uv/) :

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src tests
uv run pytest -q
```

Les tests n'appellent aucun service réel : Moodle est simulé (`httpx2.MockTransport`).

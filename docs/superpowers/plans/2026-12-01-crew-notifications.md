# Crew Notifications Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Web Push notifications built on a topic model, plus installing eucstats as an app.
This plan ships three crew topics:
- someone joins;
- someone asks to join;
- squares taken.

**Architecture:**
- **Storage:** devices subscribe to topics (`push_subscriptions` + `push_topics`, in the
  dataset DB).
- **Sending:** a code registry maps each topic to its recipients and text.
  `push.publish(db, topic, event)` renders the message per device and puts it on an
  in-process queue. One daemon thread sends with `pywebpush`.
- **Triggers:** crew joins and requests come from `services/crews.py`. Squares taken comes
  from the existing `flips` step at the end of `territory.rebuild()`.
- **Page:** a manifest and a root service worker make the site installable and receive the
  pushes. One dialog (`web/static/notify.js`) is opened from the gear menu and from a bell in
  My Crew.

**Tech Stack:**
- FastAPI, SQLAlchemy and SQLite;
- `pywebpush` (VAPID);
- vanilla JS, a service worker and the Web App Manifest;
- pytest and Playwright.

**Spec:** `docs/superpowers/specs/2026-12-01-crew-notifications-design.md`. Read it first.
Mockups: the throwaway `web/static/spike_notify.js`, which Task 1 deletes. A copy is kept
outside the repo at `D:\eucstats-backups\spike_notify.js.txt` as a visual reference.

## Global Constraints

- The public repo must not leak anything:
  - the VAPID private key lives only in `DATA_DIR/vapid.json` and is never logged or
    committed;
  - push endpoints and rider ids never appear in `health.log`.
- Text riders see is added only to `EN` in `web/i18n.py`, then translated into the other 18
  locales with the `localize-eucstats-public` workflow and stamped with
  `python scripts/stamp_i18n.py`. Never hand-edit `web/i18n_data.py`.
- No em dashes in any string a rider sees, in any locale (`tests/test_no_em_dashes.py`
  guards this).
- Sending must never block a request, an upload or a redraw. Triggers only enqueue, and every
  trigger is wrapped so it can never raise into its caller.
- No permission prompt unless the rider pressed "Turn on".
- Kill switch `push.enabled` (admin). It defaults to off, and the code must read it that way
  on a fresh database. When it is off:
  - nothing is sent;
  - `/api/v1/push/state` reports `enabled:false`;
  - the Notifications row and every bell are hidden.

  Install (the manifest, `/sw.js` and the "Home screen" row) is **not** behind it.
- Squares-taken quiet period: `LOST_QUIET_S = 6 * 3600`. Losses during the quiet period are
  added up, never dropped.
- The squares-taken tiles are capped at 300 per alert.
- A subscription is deleted after a 404 or 410 from the push service, or after 5 failures in
  a row.
- VAPID claim subject: `https://eucstats.ried.no` (never an email address).
- Buttons in the dialog use `crewacts` + `crewbtn`, and its switches use the pink `--sec`
  colour.
- The gear rows are labelled:
  - **Home screen**, with the button **Install as app**;
  - **Notifications**, with the button **Manage**.
- Notification bodies (English source):
  - `{name} joined the crew. You are {n} riders now.`
  - `{name} asks to join. Tap to let them in.`
  - `{crew} took {n} of your squares.`
  - `{crew} and others took {n} of your squares.`

  The title is always the crew's name. `{name}` is `Rider.display_name`.
- Tests run with `.venv/Scripts/python -m pytest -q -p no:cacheprovider <files>`. The full
  suite takes about 9 minutes, so run it in the background.

## Review Focus

1. **A rider gets their own event.** The joiner must not be told "X joined"; it goes to the
   other members only. Test in Task 4.
2. **The same device appears twice.** Subscribing again from the same browser (same
   endpoint) must update the row, not duplicate it or raise. Test in Task 3.
3. **Signed out, but still subscribed.** Every way a session can end must drop the crew
   topics: `/crews/signout`, `revoke_all`, the 90-day expiry inside `pairing.session()`, and
   `pairing.sweep()`. Test in Task 3.
4. **A redraw with no previous snapshot** (first redraw after deploy, or after a dataset
   switch) must send no squares-taken alert at all. Test in Task 5.
5. **Changing language after subscribing.** The alert must come in the language the device
   last told the server. Re-subscribing with a new `lang` updates the row. Test in Task 3.

---

### Task 1: Storage, keys and the dependency

**Files:**
- Delete: `web/static/spike_notify.js`, and the `<!-- SPIKE: do not commit -->` script tag in
  `web/public.py`.
- Modify: `models.py`. Add `PushSubscription` and `PushTopic` after `WebSession`.
- Modify: `requirements.txt`. Add `pywebpush`, with a version picked and pinned at
  implementation time. Check `pip install --dry-run pywebpush`. If it pulls in `aiohttp`,
  pin the last release that does not, or note the dependency weight in the commit.
- Create: `services/push_keys.py`.
- Test: `tests/test_push_store.py`.

**Interfaces:**
- Produces:
  - `models.PushSubscription`, table `push_subscriptions`:
    - `endpoint` String, primary key;
    - `p256dh` String;
    - `auth` String;
    - `lang` String, default `"en"`;
    - `session_id` String, nullable, indexed;
    - `store_id` String, nullable, indexed;
    - `created_at` DateTime;
    - `last_ok_at` DateTime;
    - `fail_count` Integer, default 0.
  - `models.PushTopic`, table `push_topics`:
    - `endpoint` String, foreign key to `push_subscriptions.endpoint`, primary key;
    - `topic` String, primary key.
  - `push_keys.public_key() -> str`: the urlsafe-base64 uncompressed P-256 public key that
    browsers take as `applicationServerKey`.
  - `push_keys.private_key_pem() -> str`.

  The keys are created on first call in `config.DATA_DIR / "vapid.json"`, with mode 0600
  where the OS supports it, and are stable afterwards.

- [ ] **Step 1: Write failing tests**
  - `test_keys_are_made_once_and_kept`: call `public_key()` twice and get the same value. The
    value is 87 characters of urlsafe base64 and decodes to 65 bytes starting with `0x04`.
    `vapid.json` exists in `DATA_DIR`.
  - `test_tables_exist_after_init_db(db)`: one `PushSubscription` and one `PushTopic` row
    round-trip.
- [ ] **Step 2: Run and see them fail.** `.venv/Scripts/python -m pytest -q -p no:cacheprovider tests/test_push_store.py`
- [ ] **Step 3: Implement.** Use the `cryptography` EC P-256 API, which `pywebpush` already
  needs. No extra column migration is needed, because these are new tables and `create_all`
  makes them.
- [ ] **Step 4: Run the tests and see them pass.** Install the requirement first:
  `.venv/Scripts/python -m pip install pywebpush==<pinned>`.
- [ ] **Step 5: Commit.** For example: "Push storage: devices, the topics they follow, and
  this server's own key".

### Task 2: Topic registry, publish, and the sender

**Files:**
- Create: `services/push.py`.
- Modify: `services/settings.py`. Add `get_push(db) -> {"enabled": bool}` and
  `set_push(db, enabled: bool)`, stored like the other settings, with a default of `False`.
- Modify: `services/health.py` `heartbeat()`. Append `push.drain_stats()` when it is not
  None, in the same style as the `httpstats` block.
- Test: `tests/test_push.py`.

**Interfaces:**
- Produces:
  - `Topic` (a dataclass) with these fields:
    - `id: str`;
    - `label_key: str` (an i18n key);
    - `section: str` (`"crew"` for now);
    - `needs_pass: bool`;
    - `roles: tuple[str, ...] | None` (`None` means any role);
    - `recipients: Callable[[Session, dict], list[str]]`, which returns the store_ids for an
      event;
    - `render: Callable[[dict, str], tuple[str, str]]`, which takes the event and a language
      and returns (title, body);
    - `url: Callable[[dict], str]`, the path a tap opens.
  - `REGISTRY: dict[str, Topic]`. Task 4 and Task 5 fill in the three crew topics, and this
    task registers them with stub functions.
  - `topics_for(db, store_id: str | None) -> list[Topic]`: the topics this reader may follow.
    `needs_pass` topics are left out when `store_id` is None. Topics with `roles` are left out
    unless the rider is an active member with one of those roles.
  - `publish(db, topic_id: str, event: dict) -> int`. It returns the number of messages
    queued, and it returns 0 straight away when `get_push(db)["enabled"]` is False.
    - Recipients are the subscriptions that follow `topic_id`, whose `store_id` is in
      `recipients(db, event)`. Public topics, added later, will have `recipients` return
      `None` to mean every follower.
    - The payload is JSON: `{"title", "body", "url", "tag": topic_id}`, rendered with the
      subscription's `lang` through `web.i18n` (`EN` plus `locale_table(lang)` as fallback).
  - `forget(db, endpoint: str) -> None`: deletes the subscription and its topics.
  - `drop_session(db, session_id: str) -> None`: for every subscription with that
    `session_id`, deletes its `needs_pass` topics and clears `session_id` and `store_id`.
    Subscriptions left with no topics are deleted.
  - `drain_stats() -> str | None`, for example `"push  sent=3 failed=0 removed=1 subs=12"`.
    It returns None when nothing was sent, failed or removed since the last call.
  - `_send_one(sub_row_dict, payload: str) -> int`, the HTTP status. It is the only place
    that calls `pywebpush.webpush`, and tests monkeypatch it.
  - The sender: a `queue.SimpleQueue` and one daemon thread, started lazily on the first
    `publish`. The thread opens its own `SessionLocal()` to record outcomes:
    - 201 or 2xx sets `last_ok_at` and resets `fail_count` to 0;
    - 404 or 410 calls `forget`;
    - anything else increments `fail_count`, and at 5 calls `forget`.

    `push.SYNC = False` is a module flag that tests set to True, so sending happens inline.

- [ ] **Step 1: Write failing tests.** Monkeypatch `push._send_one` to record calls and
  return a configurable status. Set `push.SYNC = True` and `settings.set_push(db, True)`.
  - `test_publish_is_silent_when_switched_off`: with `set_push(db, False)`, `publish` returns
    0 and `_send_one` is never called.
  - `test_only_followers_of_the_topic_get_it`: two subscriptions for the same rider, only one
    following `crew:join`, so exactly one is sent.
  - `test_text_is_in_the_devices_language`: a subscription with `lang="de"` gets the German
    body when `locale_table("de")` has the key, and the English body when it does not. Use a
    temporary key injected into the tables via monkeypatch.
  - `test_gone_endpoint_is_forgotten`: status 410 deletes the subscription and its topics.
  - `test_five_failures_in_a_row_forget_it`: status 500 five times deletes it, and four
    failures followed by 201 keep it with `fail_count == 0`.
  - `test_drop_session_keeps_public_topics`: a subscription following `crew:join` and a fake
    public topic registered in the test (`needs_pass=False`). `drop_session` leaves only the
    public topic, clears `store_id`, and keeps the row. With no public topic, the row is
    gone.
  - `test_drain_stats_counts_and_resets`.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement as specified above.** Every public function catches and logs its
  own exceptions, except `publish`'s own argument errors, which are bugs.
- [ ] **Step 4: Run and see them pass,** together with `tests/test_health.py`.
- [ ] **Step 5: Commit.**

### Task 3: The device API, and sessions ending

**Files:**
- Create: `web/push_api.py`, with `router = APIRouter(prefix="/api/v1/push")`. Include it in
  `main.py` next to `crews_router`.
- Modify: `services/pairing.py`. Call `push.drop_session(db, sid)`:
  - in `revoke()`;
  - for each session in `revoke_all()`;
  - in the two `db.delete(ws)` branches of `session()`;
  - for each expired session in `sweep()`.

  Each call is wrapped in try/except, and import `push` inside the function to avoid an
  import cycle.
- Modify: `web/admin_crews.py`. Add a "Send notifications" checkbox to the Crews admin
  settings form, saved with `settings.set_push`, plus a line showing the device count
  (`db.query(PushSubscription).count()`).
- Test: `tests/test_push_http.py`.

**Interfaces:**
- Consumes: `push.topics_for`, `push.forget`, `push_keys.public_key`, and `_me()` from
  `web/crews_api.py` (import it, or copy the two lines).
- Produces these routes:
  - `GET /key` returns `{"key": str}`.
  - `POST /state`, with the body `{"endpoint": str | null}`, returns:
    `{"enabled": bool, "signed_in": bool, "known": bool, "following": [topic ids],
    "topics": [{"id", "label_key", "section"}]}`. `topics` is `topics_for(db, me)`, so
    `crew:request` only appears for leaders and officers. It is a POST so the endpoint URL
    never sits in a query string.
  - `POST /subscribe`, with the body `{"subscription": {endpoint, keys:{p256dh, auth}},
    "lang": str, "topics": [ids]}`.
    - It upserts by endpoint and replaces the device's topic set with the requested topics
      that are also in `topics_for(db, me)`. Unknown or forbidden ids are dropped silently.
    - It sets `session_id` and `store_id` from the crew session when there is one.
    - It returns the state payload.
    - It returns 403 `{"code": "push_disabled"}` when the switch is off.
    - The endpoint must start with `https://` and be at most 1024 characters, otherwise 422.
  - `POST /unsubscribe`, with the body `{"endpoint"}`, calls `forget` and returns
    `{"ok": true}`.
  - Rate limit: `subscribe` and `state` at 30 a minute per IP, using `services/ratelimit`
    the way the crews API does.

- [ ] **Step 1: Write failing tests.** Use the `client` fixture pattern from
  `tests/test_crews_http.py`, and a signed-in session made with `pairing.start` plus
  `pairing.confirm`, then poll so the cookie is set.
  - `test_signed_out_state_offers_no_crew_topics`.
  - `test_member_sees_join_and_lost_but_not_request`, and
    `test_leader_and_officer_also_see_request`.
  - `test_subscribe_twice_is_one_row_with_the_new_language`. This covers Review Focus 2
    and 5.
  - `test_forbidden_topic_is_dropped` (a member asking for `crew:request`).
  - `test_subscribe_refused_while_switched_off`.
  - `test_every_way_a_session_ends_drops_crew_topics`, parametrised over the following.
    After each one, the device follows no `crew:*` topic. This covers Review Focus 3.
    - `/crews/signout`;
    - `pairing.revoke_all`;
    - an aged `last_used` passed through `pairing.session()`;
    - an aged `last_used` passed through `pairing.sweep()`.
  - `test_admin_switch_saves` (follow `tests/test_admin_crews.py` for the admin login
    helper).
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run and see them pass,** together with `tests/test_pairing.py` and
  `tests/test_crews_http.py`.
- [ ] **Step 5: Commit.**

### Task 4: Join and request alerts

**Files:**
- Modify: `services/crews.py`:
  - `join()`: after `db.commit()`, call `_notify_join(db, clan, store_id)` when the status is
    `"active"`, and `_notify_request(db, clan, store_id)` when it is `"pending"`.
  - `decide()`: after the commit, when `accept`, call `_notify_join`.
  - Both helpers are wrapped in try/except and call `push.publish`.
- Modify: `services/push.py`. Replace the stubs for `crew:join` and `crew:request` with real
  ones.
- Modify: `web/i18n.py` `EN`. Add `push.crew.join.body`, `push.crew.request.body` and the
  dialog labels `push.topic.crew_join`, `push.topic.crew_request` and `push.topic.crew_lost`.
  The English text is in the spec and the Global Constraints.
- Test: `tests/test_push_crew.py`.

**Interfaces:**
- The event shape is `{"clan_id", "slug", "crew", "store_id" (the rider it is about),
  "name" (their display_name), "n" (active members after the change)}`.
- Recipients:
  - `crew:join`: active members of `clan_id`, excluding `event["store_id"]`;
  - `crew:request`: active members whose role is `leader` or `officer`.
- Tap URLs:
  - `crew:join`: `/#crews/mine/rider/<public_id>`, using the rider's `public_id` handle,
    never the store_id;
  - `crew:request`: `/#crews/mine/requests`.

- [ ] **Step 1: Write failing tests** with `_send_one` recorded, `SYNC = True` and the switch
  on.
  - `test_open_join_tells_the_others_not_the_joiner`. This covers Review Focus 1.
  - `test_request_goes_to_leader_and_officers_only`.
  - `test_letting_someone_in_tells_the_members`.
  - `test_declining_sends_nothing`.
  - `test_a_failing_sender_never_breaks_join`: `publish` is monkeypatched to raise, and
    `join` still commits and returns the member.
  - `test_tap_url_never_contains_a_store_id`.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run and see them pass,** together with `tests/test_crews.py`.
- [ ] **Step 5: Commit.**

### Task 5: Squares taken, from rides only, at most every 6 hours

**Files:**
- Modify: `services/territory.py` `rebuild()`. Next to the `flips` loop, also build
  `lost_tiles: dict[str, dict[str, list[str]]]`, mapping each loser to a dict of winners and
  the tiles each winner took. After the existing `telegram.check_crew_events` call, add a
  wrapped call `push.crew_squares_lost(db, acc, lost_tiles)`.
- Modify: `services/push.py`. Add `crew_squares_lost()`, the `crew:lost` topic and the alert
  storage.
- Modify: `web/push_api.py`. Add `GET /alert/{alert_id}`, which returns
  `{"crew": str, "slug": str, "tiles": [str]}`, or 404.
- Modify: `web/i18n.py` `EN`. Add `push.crew.lost.body` and `push.crew.lost.body.others`.
- Test: `tests/test_push_lost.py`.

**Interfaces:**
- `crew_squares_lost(db, acc: dict, lost_tiles: dict) -> int` returns the number of alerts
  published.
- State lives in `app_meta`, accessed with `settings.get_meta` / `set_meta`:
  - `push_members_snapshot` is a JSON object mapping each `store_id` to its `clan_id`, for
    active members. It is rewritten at the end of every call.
  - `push_lost_state` is a JSON object keyed by the losing `clan_id`. Each value is
    `{"last_sent": epoch, "pending": {winner_clan_id: n}, "tiles": [..]}`.
  - `push_alert:<id>` holds `{"crew", "slug", "tiles"}`. Only the newest 50 alert ids are
    kept, and older keys are deleted.
- **Rides only.** Load `prev = push_members_snapshot`. If there is none, write the snapshot
  and return 0; this covers Review Focus 4.
  - A **mover** is a store_id whose crew in `prev` differs from its current crew, including
    joining or leaving.
  - For each `(loser, winner, tile)`: skip it if any mover is in `acc[tile][winner][1]` (the
    set of riders), or any mover whose `prev` crew is `loser` rode `tile` (appears in any
    `acc[tile][*][1]`).
  - Only the tiles that remain count.
- **Throttle.** Add the counts to `pending` and append the tiles to `tiles`, capped at 300.
  If `now - last_sent >= LOST_QUIET_S`, publish one `crew:lost` event, then reset `pending`
  and `tiles` and set `last_sent`. A crew that has never sent counts as `last_sent = 0`.
- **Event and text.** The event is `{"clan_id", "slug", "crew" (the loser's name), "taker"
  (the name of the winner with the largest pending count), "others" (bool), "n" (the total),
  "alert_id"}`. The tap URL is `/#crews/lost/<alert_id>`. The recipients are the loser's
  active members.

- [ ] **Step 1: Write failing tests.** Build `acc` and `lost_tiles` by hand, with no full
  rebuild, except for one integration test.
  - `test_first_call_only_takes_a_snapshot`.
  - `test_ridden_loss_alerts_with_count_and_taker`.
  - `test_loss_from_a_rider_switching_crews_is_ignored`.
  - `test_second_loss_inside_six_hours_waits_and_is_added`: freeze time with monkeypatch on
    `push._now`. Two losses at t=0 and t=1h produce one alert. A third at t=6h01 produces an
    alert whose `n` is the sum of the second and third.
  - `test_two_takers_say_and_others`.
  - `test_alert_tiles_fetchable_and_capped_at_300` (over HTTP).
  - `test_rebuild_survives_a_failing_push`: an integration test that seeds two crews the way
    `tests/test_crews.py` does, monkeypatches `push.crew_squares_lost` to raise, and checks
    that `rebuild()` still returns its report.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.** Add `_now()` in `push.py`, returning `time.time()`, so tests can
  monkeypatch it.
- [ ] **Step 4: Run and see them pass,** together with every `tests/test_crews*.py` file
  except `test_crews_browser.py`.
- [ ] **Step 5: Commit.**

### Task 6: Installable app: manifest, service worker, icons

**Files:**
- Create: `web/static/icons/icon-192.png`, `icon-512.png`, `icon-maskable-512.png` (logo on
  the site's dark background, with 20% safe padding) and `apple-touch-icon-180.png`. Generate
  them from `web/static/logo.png` with a small addition to `scripts/gen_logo.py`, and commit
  the PNGs.
- Create: `web/static/sw.js`, served at the root path.
- Modify: `web/public.py`:
  - routes `GET /sw.js` (from `web/static/sw.js`, `Content-Type: text/javascript`,
    `Cache-Control: no-cache`, `Service-Worker-Allowed: /`);
  - route `GET /manifest.webmanifest` (`application/manifest+json`);
  - in the page `<head>`: `<link rel="manifest">`,
    `<link rel="apple-touch-icon" href="/static/icons/apple-touch-icon-180.png">`,
    `<meta name="theme-color">` and `<meta name="apple-mobile-web-app-capable"
    content="yes">`.
- Test: `tests/test_pwa.py`.

**Interfaces:**
- The manifest:
  - `name: "EUC Stats"`, `short_name: "EUC Stats"`;
  - `start_url: "/?source=app"`, `scope: "/"`, `display: "standalone"`;
  - `background_color` and `theme_color` set to the site's dark background value from the
    `:root` tokens in `web/public.py`;
  - `icons`: the three PNGs, with `purpose` set correctly on each.
- `sw.js` handles these events:
  - `install`: `skipWaiting()`.
  - `activate`: `clients.claim()`.
  - `push`: parse JSON and `showNotification(title, {body, icon:
    "/static/icons/icon-192.png", badge, tag, data:{url}})`.
  - `notificationclick`: close the notification. Then `clients.matchAll({type:"window",
    includeUncontrolled:true})`. If a client is on this origin, `focus()` it and
    `postMessage({type:"open", url})`, falling back to `navigate(url)`. Otherwise
    `openWindow(url)`.
  - No `fetch` handler and no caching (offline use is a non-goal).
- Page registration lives in Task 7's `notify.js`: `navigator.serviceWorker.register("/sw.js")`
  on load, whenever `"serviceWorker" in navigator`.

- [ ] **Step 1: Write failing tests**:
  - `test_manifest_is_valid_json_with_standalone_and_icons`;
  - `test_icons_exist_with_their_sizes` (open them with PIL);
  - `test_sw_served_at_root_with_scope_header_and_no_cache`;
  - `test_page_head_links_manifest_and_touch_icon`;
  - `test_sw_has_no_fetch_handler` (a string check).
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run and see them pass,** together with `tests/test_public_render.py`.
- [ ] **Step 5: Commit.**

### Task 7: Gear rows, the dialog, the My Crew bell, and where a tap goes

**Files:**
- Create: `web/static/notify.js`, loaded after `crews.js` with the same `?v=__ASSETV__`
  stamp. It exposes `window.EUCNotify = {open(section?: string), install(), routeTap(url)}`.
- Create: `web/static/notify.css`, or append to `crews.css`, using the spike's styles as the
  reference: switches in `--sec`, steps cards, and `.spk-*` renamed to `.ntf-*`.
- Modify: `web/public.py` `setupCfg()` `render()`. After the intro row, add a divider and the
  following rows (calling `window.EUCNotify`):
  - `<div class="crow"><span>${t("cfg.home")}</span><button class="cbtn" id="instbtn">${t("cfg.install")}</button></div>`.
    Leave this row out when running standalone, or when the browser can't install: no
    `beforeinstallprompt` was captured, and the device is not iOS Safari.
  - `<div class="crow"><span>${t("cfg.notif")}</span><button class="cbtn" id="ntfbtn">${t("cfg.manage")}</button></div>`.
    Show it only when `window.__PUSH__` is true. The server injects `window.__PUSH__` from
    `settings.get_push(db)["enabled"]` next to `window.__CFG__`.
- Modify: `web/static/crews.js`. In the My Crew summary (`details.crewmine-wrap > summary`),
  append a bell button `.ntfbell` when `window.__PUSH__` is true. Clicking it calls
  `preventDefault()`, `stopPropagation()` and `EUCNotify.open("crew")`. Its `aria-label` and
  `title` are `t("push.bell")`.
- Modify: `web/i18n.py` `EN`, with keys for:
  - the gear rows: `cfg.home`, `cfg.install`, `cfg.notif`, `cfg.manage`;
  - the dialog title: `push.title`;
  - the sign-in step: `push.signin.h`, `push.signin.p`, `push.signin.btn`;
  - the iOS steps: `push.ios.h`, `push.ios.1`, `push.ios.2`, `push.ios.3`, plus
    `push.ios.signin`, "In the installed copy, sign in to Crews again with the code shown
    there";
  - the blocked step: `push.blocked.h`, `push.blocked.p`;
  - the buttons and notes: `push.on`, `push.off`, `push.note.ask`, `push.note.device`;
  - the quiet-period note: `push.lost.sub`, "At most one alert every 6 hours";
  - the request note: `push.request.sub`;
  - the install dialog: `push.install.h`, `push.install.android`, `push.install.ios`;
  - the bell: `push.bell`.

  The English wording is the spike's wording, without "Mock only" text.
- Test: `tests/test_notify_browser.py`. Follow the setup in `tests/test_crews_browser.py`:
  its live server fixture, a signed-in leader, and `push` switched on.

**Interfaces:**
- **The dialog's state** is worked out every time it opens, in this order:
  1. `!("PushManager" in window)` and iOS but not standalone: the iOS steps.
  2. Not signed in (`/state` `signed_in:false`), and no public topics: the sign-in step,
     whose button opens `#crews`. If `known` is true and `following` is not empty, also show
     **Turn off**.
  3. `Notification.permission === "denied"`: the blocked step, with the switches disabled.
  4. Otherwise the switches, from `/state` `topics`, with the requested section's topics
     first. If `known` and `following` is not empty, show the device note and **Turn off**;
     otherwise the ask note and **Turn on**.
- **Turn on:**
  1. `Notification.requestPermission()`;
  2. `registration.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:<key
     from /key>})`;
  3. `POST /subscribe` with the ticked topics and `LANG`.

  Toggling a switch while already on re-POSTs `/subscribe`. **Turn off** calls
  `subscription.unsubscribe()` and then `POST /unsubscribe`.
- **Install:** capture `beforeinstallprompt` on load. `install()` calls `prompt()` when it
  was captured, and otherwise opens the install dialog with the iOS steps.
- **`routeTap(url)`** handles both `navigator.serviceWorker` `message` events of type
  `"open"` and the page loading with one of these hashes:
  - `#crews/mine/requests`: open Crews, open `details.crewmine-wrap`, and scroll the
    `#crewwhywait` or the requests block into view.
  - `#crews/mine/rider/<handle>`: open Crews and My Crew, then find the roster row whose
    `data-handle` or `id` matches (`crewcrow` rows already carry the handle as `c.id`). Add a
    `.ntfhi` class for 4 s and scroll it into view.
  - `#crews/lost/<id>`: `GET /api/v1/push/alert/<id>`. Fit the map to the tiles' bounds and
    draw them as an outline layer `ntf-lost`, using the `--sec` colour and a 2 px line, with
    a small label naming the taker. The layer is removed on the next map click or after
    20 s.

  Whatever `crews.js` hash routing already exists must still work. Read its `openFromHash`
  before adding routes, and add these as more cases there if that is simpler.

- [ ] **Step 1: Write failing browser tests:**
  - `test_gear_has_home_screen_and_notifications_rows` (labels and buttons; no on/off text);
  - `test_bell_in_my_crew_opens_the_dialog_with_crew_switches`;
  - `test_member_does_not_see_request_switch`;
  - `test_rows_and_bell_hidden_when_switched_off`;
  - `test_lost_tap_outlines_the_tiles`: seed an alert via `settings.set_meta`, load
    `/#crews/lost/<id>`, and assert that the `ntf-lost` source has N features;
  - `test_rider_tap_highlights_the_row`.

  Permission prompts can't be granted headless without a context permission. Grant
  `notifications` in the Playwright context, and stub `pushManager.subscribe` with an init
  script that returns a fake subscription, so Turn on can be tested as far as the
  `/subscribe` POST.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run and see them pass.** Check by eye at 390×844 and 1280×800, comparing with
  the spike screenshots in `.playwright-mcp/spk-*.png`. Hit-test the bell with
  `elementFromPoint`; it must not cover the summary's expand area.
- [ ] **Step 5: Commit.**

### Task 8: Translations

**Files:**
- Modify: `web/i18n_data.py`, regenerated only by the workflow.
- Run: `python scripts/stamp_i18n.py`.

- [ ] **Step 1:** List every key added in Tasks 4, 5 and 7, and run the
  `localize-eucstats-public` workflow for those keys across the 18 locales. Use the
  eucplanet `strings.xml` terminology for crew, square and notification.
- [ ] **Step 2:** Run `.venv/Scripts/python -m pytest -q -p no:cacheprovider tests/test_no_em_dashes.py tests/test_i18n_stamp.py tests/test_i18n_voice.py tests/test_i18n_person.py tests/test_crews_i18n_calls.py`.
  Expected: PASS.
- [ ] **Step 3:** Check for clipping with Playwright: the gear rows and the dialog at
  390 px in `de`, `ru`, `pl` and `fr`. The left column is 90 px, and "Notifications" is the
  longest label there.
- [ ] **Step 4:** Commit.

### Task 9: Dev rollout and the end-to-end check

**Files:**
- Droplet only, not in the repo: in `/opt/eucstats-dev/ops_pull_prod.py`, after the
  `src.backup(dst)` copy, add a line that empties `push_subscriptions` and `push_topics` on
  the dev DB when the tables exist. Show Erwin the diff in the hand-off.

- [ ] **Step 1:** Run the full suite in the background and wait for it to finish:
  `.venv/Scripts/python -m pytest -q -p no:cacheprovider`. Expected: everything passes
  except the known flaky
  `test_crews_browser.py::test_the_name_in_the_popup_opens_that_crews_own_row`, which should
  pass on a re-run.
- [ ] **Step 2:** Push to `dev` and deploy dev:
  `ssh -i ~/.ssh/eucstats_droplet -o BatchMode=yes root@64.227.89.199 '/opt/eucstats-dev/deploy.sh'`.
  Confirm that `pywebpush` installed with `pip install --no-cache-dir`.
- [ ] **Step 3:** Edit `ops_pull_prod.py` on the droplet as above.
- [ ] **Step 4:** Turn on "Send notifications" on dev. This is in the admin UI and needs
  Erwin for the TOTP code.
- [ ] **Step 5:** Hand the manual check to Erwin as a checklist:
  - Android Chrome: install the app, turn on notifications, and have a second rider join,
    which sends `crew:join`.
  - Desktop Chrome or Edge: turn on, ask to join from a second rider in an approval crew, and
    check that the leader's alert opens the request.
  - iPhone with the EUC Planet TestFlight build: Add to Home Screen, sign in inside the
    installed copy with the typed code, and turn on.
  - Squares taken: on dev, run `scripts/sim_two_patches.py` or an equivalent rival ride, then
    trigger a rebuild, and check that one alert arrives and the tap outlines the tiles.
- [ ] **Step 6:** Prod only after Erwin's green flag, through `scripts/deploy.sh`. The switch
  stays off on prod until he turns it on.

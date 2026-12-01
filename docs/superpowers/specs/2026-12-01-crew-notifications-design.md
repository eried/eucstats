# Crew notifications and Home screen install

Date: 2026-12-01. Status: approved by Erwin, 2026-12-01.

## Why

Riders stop coming back. On 2026-12-01, 9 of 23 riders had been idle for a month, and Crews
had 6 members. The site only reaches a rider while they have it open. A crew is a team that
should notice when something happens to it. Three things happen without the members seeing
them:

- someone joins the crew;
- someone asks to join an approval crew, and nobody lets them in;
- another crew takes the crew's squares.

A notification on the phone or desktop when any of these happens is a reason to open the site
again, and it makes the crew feel alive.

**Success:** a rider in a crew can turn on alerts in under a minute, on Android, desktop and
iPhone. After that, the three events reach them with the site closed, and a tap takes them to
the right place.

## Goals

1. Real Web Push. Alerts arrive with the site closed.
2. eucstats can be installed as an app, which iPhone needs for push. Install is also useful
   on its own.
3. Three alerts, each with its own switch per device:
   - **Someone joins** (all active members). This covers open and invite joins, and a pending
     rider being let in.
   - **Someone asks to join** (leaders and officers only, since they can answer).
   - **Our squares are taken** (all active members). At most one alert per crew every
     6 hours.
4. A tap opens the right place (see "Where a tap goes").

## Non-goals

- Building alerts other than these three crew events (leaderboards, records, rides, the
  rider's own request being answered). The topic model below makes any of them a small
  addition later, but none are built now.
- Email, Telegram or in-app (EUC Planet) delivery.
- Offline use of the site. The service worker only handles push and the install requirement;
  it does not cache pages.
- An admin screen to send manual notifications.

## Anti-goals (it would be a failure even if it worked)

- **Noise.** If riders turn alerts off because there are too many, the feature has made
  things worse. This is why squares-lost is throttled and every alert has its own switch.
- **A third party seeing riders.** No OneSignal, Firebase SDK or tracking script. The
  browser vendors' push services (Google, Apple, Mozilla) only carry encrypted payloads.
- **A slower site.** Sending must never block a request, an upload or the map redraw.
- **Asking for permission out of the blue.** The browser's permission prompt only appears
  after the rider presses "Turn on". Nothing asks on page load.
- **Breaking the dataset manager or deploys.** The keys live outside the database and git
  (see Constraints).

## Constraints

- The stack stays as it is: FastAPI and SQLite on one gunicorn worker. No new service, queue
  or process.
- The repo is public. The VAPID private key lives in `data/` (gitignored), never in git or
  logs. Each instance (prod, dev, local) makes its own key pair on first use. Keep the keys
  outside the SQLite file, so a dataset switch does not break every subscription's signature.
- Text the rider sees goes through the i18n workflow: add the English text in `web/i18n.py`,
  regenerate, stamp. Do not hand-edit `i18n_data.py`. No em dashes in any locale. The
  notification text is rendered on the server in the language the device subscribed with.
- iPhone: push only works in the installed Home Screen copy (iOS 16.4+). The permission
  request must come from a button press inside that copy. The installed copy does **not**
  share cookies with Safari, so the rider signs in to Crews again inside it, using the
  typeable 6-character pairing code in EUC Planet (scanning a QR on the same phone is not
  possible). The dialog must say this. EUC Planet for iOS is in TestFlight (Erwin,
  2026-12-01), so this path is built fully now. The eucstats docs that say "iOS later" are out
  of date.
- The service worker has to be served from the site root (`/sw.js`) so its scope covers the
  whole site. `/static/` is not enough.
- Dev first, then prod only after Erwin approves. Prod deploys only through
  `scripts/deploy.sh`. Use `pip install --no-cache-dir` on the droplet.
- Mixed accents: Crews uses the pink `--sec` colour and the rest of the site uses blue. The
  dialog belongs to Crews, so it uses pink.

## Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **Standard Web Push run by eucstats** (VAPID, service worker, `pywebpush`) | About two days of work, plus one small dependency. Works on Chrome, Edge, Firefox, and installed iPhone apps. No third party. | **Chosen** |
| B | OneSignal or Firebase Cloud Messaging | Nicer dashboards, but rider devices and crews would go to a third party, the site would need their script, and there would be another account to look after. | Dropped |
| C | Only while a tab is open (Notification API driven by the existing 30 s poll) | Very small, but riders rarely keep the tab open, so it would almost never fire. | Dropped |
| D | Telegram or email | Not what was asked (browser notifications), and needs a second sign-up. | Dropped |

## What Erwin decided

These were settled in conversation, and a throwaway mock confirmed them
(`web/static/spike_notify.js`, not committed).

- **Real push**, and an **installable app** so iPhone can get it.
- **Gear menu** (`#cfg`, also the header gear on phones), two new rows at the bottom, after a
  divider:
  - left label **Home screen**, button **Install as app**;
  - left label **Notifications**, button **Manage**.
  The buttons use the existing `cbtn` style. The Notifications button never shows on/off; the
  dialog works out the real state.
- **A dialog, not inline switches in the gear menu.** The same dialog opens from the gear row
  and from a **bell button in the My Crew title row** (the `summary` of
  `details.crewmine-wrap`, at the right). Other sections may get the same shortcut later.
- **The dialog checks the real state every time it opens**: the browser permission
  (granted / denied / default), whether this device has a subscription, and whether the rider
  is signed in to Crews. It shows one of:
  - **Not signed in:** "Sign in to Crews first", with a button that opens Crews.
  - **iPhone or iPad Safari, not installed:** the Add to Home Screen steps (Share, Add to Home
    Screen, open from there). No switches. The dialog's close ✕ is enough, with no "Got it".
  - **Blocked:** how to allow notifications again (the lock icon by the address). The
    switches are shown but greyed out.
  - **Ready:** three switches, then "Your browser will ask once. Only for this device." and
    **Turn on**. When already on: "On for this device only. Your other phones and computers
    have their own switch." and **Turn off**.
  - A member who is not a leader or officer does not see "Someone asks to join".
- **Buttons use the existing `crewbtn` style** inside `crewacts`: compact and right-aligned on
  desktop. On phones (≤560 px) they stretch to full width, as every crew button already does.
- **"Squares taken": at most one alert per crew every 6 hours.**
- **Where a tap goes:**
  - *asks to join:* My Crew, opened, where the waiting rider's card already sits at the top,
    with Let in and Refuse;
  - *joins:* My Crew, with the new rider highlighted in the member list;
  - *squares taken:* the map zoomed to the squares just lost, with those squares highlighted
    (the same highlight as the popup's "Highlight squares"), and the taking crew named.
  If eucstats is already open in a tab or as the installed app, the tap focuses that window
  and sends it there instead of opening a new one.
- **Install as app:**
  - Android Chrome and desktop Chrome or Edge: the browser's own install prompt
    (`beforeinstallprompt`).
  - iPhone and iPad: the Add to Home Screen steps.
  - When the page is already running installed (`display-mode: standalone` or
    `navigator.standalone`), the Home screen row is hidden.

- **Squares taken counts rides only (Erwin).** Squares that change hands because a rider
  left or switched crews, taking their last 14 days of rides (`JOIN_BACKFILL_DAYS`) with them,
  never trigger the alert. The redraw has to tell these apart from ground won by riding. One
  way: compare against the previous redraw's per-crew membership, and leave out any flip
  where the winner's lead on that tile depends on rides by riders who moved since then. The
  builder chooses the method. The rule is that a membership change never produces a
  "took N of your squares" alert.

## Calls I made (Erwin can overrule)

- **Officers also get "asks to join"**, because they can let people in. This was stated
  during the conversation and not objected to.
- **The dialog switches are pink** (`--sec`) to match the Crews button, not the site's blue.
- **Wording of the alerts:** the title is the crew's name. The body is one of:
  - `Kari joined the crew. You are 10 riders now.`
  - `Ola asks to join. Tap to let them in.`
  - `Wheel Wolves took 4 of your squares.`

  Rider names are the public names the crew roster already shows, never anything more.
- **The joiner, the requester and the rider who was let in get nothing.** The only thing
  that could be added later is "You were let in to X".
- **Squares lost during the 6-hour quiet period are added up, not dropped.** The first
  redraw after the period ends sends one alert with the total, naming the crew that took the
  most (and "and others" if more than one crew took squares). Redraws run at least hourly, so
  the total arrives within about an hour of the window opening. Squares that go cold, with no
  new holder, are not "taken" and never alert, which matches the existing `flips` count.
- **Where things are stored: a topic model (Erwin, 2026-12-01).** Notifications are not
  hard-wired to the three crew alerts. Any kind of alert can be added later without changing
  the storage. These are the pieces:
  - `push_subscriptions` in the dataset DB, with one row per device:
    - endpoint (primary key), p256dh, auth;
    - language;
    - `session_id` and `store_id`, both nullable. They are only set when the device was
      signed in with the crew pass;
    - created_at, last_ok_at, fail_count.
  - `push_topics`, with one row per (endpoint, topic) the device follows. A topic is a string:
    - `crew:join`, `crew:request`, `crew:lost` now. They are relative to the rider's crew and
      worked out when sending.
    - Later topics might be `board:<metric>` (a new #1 on a leaderboard), `record:<kind>` and
      so on.
  - A **topic registry** in code. Each topic has:
    - its id;
    - an i18n label for the dialog;
    - whether it needs the crew pass;
    - optionally a role it needs (`crew:request` needs leader or officer);
    - the section it belongs to (crew, boards, ...);
    - a function that says who receives a given event.

    The dialog lists switches from the registry, so a new topic needs no new dialog code.
  - Senders call one entry point, for example `push.publish(topic, event)`. The registry turns
    that into recipients, renders the text in each device's language, and puts it on the queue.
  - A **section bell** opens the same dialog with that section's topics shown first. The
    My Crew bell is the first one; boards and others can add their own later.
  - Signing out removes the session link and every topic that needs the crew pass. Public
    topics stay, and a device with no topics left is deleted.
  - VAPID keys in `data/vapid.json`.
  - The per-crew squares-lost throttle state (last sent, pending counts, pending tiles) in
    `app_meta` via `settings.get_meta` / `set_meta`, the same way
    `telegram.check_crew_events` keeps its snapshot. Throttling is per topic, so other topics
    can set their own quiet period.

  A dataset switch therefore takes the subscriptions with it, which is right, because they
  belong to that dataset's riders.

  **Only the three crew topics are built now.** Public topics such as leaderboard alerts are a
  follow-up with their own short design: which boards, which events, and how noisy. The model
  supports them on day one: subscribing without the crew pass, and the dialog showing public
  switches to anyone.
- **Who receives** is decided when sending, not when subscribing. If a rider leaves a crew,
  the subscription stays, but they stop getting that crew's alerts. If they join another crew,
  that crew's alerts start without any action.
- **Signing out of Crews** in that browser deletes that device's subscription.
- **Delivery failures:**
  - a 404 or 410 from the push service deletes the subscription;
  - any other failure increments `fail_count`, and after 5 in a row the subscription is
    deleted.
- **Sending happens on a background thread** fed by a small in-process queue, so `join`,
  `decide` and the redraw only enqueue work. Losing queued alerts on a restart is acceptable.
- **Kill switch:** one admin toggle, "Send notifications". It defaults to **off on prod**
  until tested on dev. When it is off, the Notifications row and every section bell are
  hidden, and nothing is sent.
- **Crew topics belong to the crew-pass session.** When that session ends in any way
  (sign-out, the 90-day idle expiry, or an admin's `pairing.revoke_all`), the device loses its
  crew topics, and is deleted if nothing else is left. If the dialog finds this device still
  following crew topics while signed out (for example from before this rule), it offers
  **Turn off** as well as Sign in.
- **Dev never pushes to prod riders.** `ops_pull_prod.py` on the droplet copies only the
  database, so dev keeps its own VAPID key and pushes to prod's endpoints would just be
  refused. Even so, after a pull dev empties `push_subscriptions`. This is one line in that
  droplet-only script and is part of this work.
- **What a squares-taken tap shows.** Each alert carries a short id. The server keeps the
  tiles behind it (every square that added to the total, capped at 300) in `app_meta`. On a
  tap, the page fetches them by that id, zooms to them and outlines them, even if some have
  changed hands again since. This is a new outline layer, not the existing `shine`, which
  only lights squares a crew holds now. The push payload carries only the id.
- **Install is not behind the kill switch.** The manifest, `/sw.js`, the head tags and the
  "Home screen" row ship to everyone with the prod deploy, which Erwin approves anyway. The
  switch only gates the Notifications row, the bell and sending.
- **Health log:** the hourly heartbeat gains a `push  sent=N failed=N removed=N subs=N` line,
  only when something happened.
- **Icons:** 192 px, 512 px and a maskable 512 px PNG, made from `web/static/logo.png`
  (1024 px), plus a 180 px `apple-touch-icon`. The manifest's name is "EUC Stats", its theme
  colour is the site's dark background, and its display mode is `standalone`.

## Where it plugs into existing code

- **Joins and requests:**
  - `services/crews.py` `join()` enqueues "joins" (status `active`) or "asks to join"
    (status `pending`) after its commit;
  - `decide(accept=True)` enqueues "joins".
- **Squares taken:**
  - `services/territory.py` `rebuild()` already computes `flips[(loser, winner)] = count` from
    the previous map and the new one, and hands it to `telegram.check_crew_events(db, flips)`
    at the end.
  - Add a sibling call next to it, `push.crew_squares_lost(db, flips, lost_tiles)`, with the
    same rule: it never stops a redraw.
  - The rebuild needs to pass the tiles that changed hands per loser (not just counts), so a
    tap can zoom to them. Only the last batch of tiles per crew is kept.
- **Sign-in:**
  - `web/crews_api.py` `_require_session()` / `_me()` give the store_id for the subscribe
    endpoints;
  - the endpoints are `POST /api/v1/push/subscribe`, `POST /api/v1/push/unsubscribe` and
    `GET /api/v1/push/state` (whether this device's endpoint is known, and its switches);
  - the public key is served at `GET /api/v1/push/key`.
- **Page:**
  - the gear menu is built in `web/public.py` `setupCfg()`;
  - the modal is `window.openModal`;
  - the My Crew card is in `web/static/crews.js`.
  - The manifest link, `apple-touch-icon` and service worker registration go in the page
    `<head>` and script.
- **Root routes:** `/sw.js` and `/manifest.webmanifest`, served by the public router.

## Left to the builder

- The exact module layout, for example `services/push.py` for sending and the queue, and
  `web/push_api.py` for the routes.
- The hash or URL format a tap opens, and how crews.js reacts to it, as long as the three
  destinations above are reached.
- How the new rider is highlighted, and how long the highlight lasts.
- Picking the `pywebpush` version, and checking its dependency weight on the droplet. If it
  pulls in something heavy, a small hand-rolled sender on `cryptography` plus `httpx` (already
  a dependency) is fine.
- Tests:
  - unit tests for recipient choice, switch filtering, the 6-hour throttle with accumulation,
    and subscription clean-up on 410, with the sender mocked;
  - an HTTP test for the endpoints, including signed-out;
  - one browser test that opens the dialog from the bell and from the gear.
- Manual end-to-end check on dev with a real Android phone, a desktop browser and an iPhone
  Home Screen install.

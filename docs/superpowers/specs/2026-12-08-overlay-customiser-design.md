# Overlay customiser

Status: waiting for approval

## Why

Changing the overlay's look means hand-editing URL parameters, which is hard for non-technical
streamers. Give them a page with buttons, a slider and an instant preview.

## Approaches

- **Save to bot (chosen):** the page saves to the database and OBS picks it up. Set up OBS once, never
  edit the URL again. Costs a table and a save endpoint.
- **Copy a link:** the page builds a URL to paste into OBS. Less code, but re-pasting after each change
  is still fiddly.

## What the user sees

`/overlay` replies with the OBS link, as today, plus a **Customise** link
(`/overlay/<token>/customise`). It replaces the URL-parameter instructions in that reply.

The page works on PC and phone, and opens with the user's saved settings:

| Control | Choices | Default |
|---|---|---|
| Style | Classic / In-game HUD | Classic |
| Background opacity | Slider, 0-100% | 82% Classic, 68% HUD |
| Show points per race | On / off | On |

- The opacity follows the style's default until the user moves the slider.
- Changes show in the preview at once. OBS only changes after **Save**, within about 2 seconds.
- **Reset to defaults** resets the controls; Save applies it.
- If saving fails, the page says so and keeps the user's choices.
- A Grass / Snow / Night switch changes the preview's backdrop only. It isn't saved.

There is no "hide between mogis" control and no "preview as: between mogis" switch.

## How it works

- **Storage:** a new `overlay_settings` table, one row per `user_id`: `style`, `opacity` (empty means
  the style's default) and `show_points`. Keyed by user, so `/overlay reset:true` keeps the settings.
  Created with `CREATE TABLE IF NOT EXISTS`; no existing data changes.
- **Saving:** `PUT /overlay/<token>/settings` with JSON. Unknown tokens get 404; invalid values get 400
  and nothing is saved.
- **Reaching OBS:** `state.json` gains a `settings` object. The overlay applies it on every poll,
  separately from its "has the mogi changed?" check, so a save shows without a new race.
- **Preview:** the real overlay page in an iframe, in a preview mode that shows sample races and takes
  its settings from the customise page. One renderer, so it can't drift from OBS.

## URL parameters

Existing links keep working. A parameter in the URL overrides that saved setting.

- `newui`: missing means use the saved style (Classic if none). `newui=false` forces Classic.
  `newui=true` or a bare `?newui` forces HUD. Today `newui=false` wrongly turns HUD on.
- `points=off` and `opacity=N` work as today. `points=on` is added so a URL can override a saved "off".
- `idle=hide` still works for people already using it, documented in the README only.

## Security

The token stays the only access control, so anyone with the overlay link can also change its look;
`/overlay reset:true` covers a leak. The new page uses the same no-store, noindex and no-referrer headers.

## Tests and docs

- Tests: saving and loading, defaults, settings surviving a token reset, bad tokens and values,
  `settings` in `state.json`, and the new `/overlay` reply.
- Browser check: preview, save, a save reaching an open overlay, and each URL override.
- Update the README, `HELP_COMMANDS` and `CLAUDE.md`.

## Rollout

Deploy as usual. Each OBS source needs one refresh to load the new overlay code. People with old URL
parameters should switch to the plain link for those settings to follow the page.

## Not included

Custom colours, fonts, saved presets, and a login.

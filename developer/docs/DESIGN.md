# NOVA menu design notes (M-Film style, historical)

NOVA's own menu is implemented in `src/menu.c` (engine), `src/ui.c` (design tokens/springs), `src/can.c`
(film canisters), `src/filmdb.c` (shelf data, generated) and `src/assets.c` (fonts/icons, generated); content
lives in `src/pages.c`.

## Layout and navigation

- Tokens: 32-bit colour, amber accent, Barlow / Barlow Condensed and Noto fonts; fixed-point springs for list
  scrolling and highlight movement.
- Home: canister card with the film's strength strip + rows for Film Simulation, Live LUT, Video, Exposure &
  Focus, Overlays, Interface, Tools, About.
- Film shelf: stage, canisters, spring carousel, shelf tabs, loading animation; tapping a name/PLAY opens film
  detail (tone curve vs camera, colour chart, ratings, Load / Fine-tune).
- Settings pages: title + subtitle, 56 px rows, gliding highlight with amber bar, toggle / choice / slider /
  sub-page, preview card, caption, help line. A page's own side panel draws inside the preview card.
- Keys: U/D/L/R move, S = SET, B = Fn2 (back; closes on Home), H = half-press/close, P = DISP. peek; `M1`/`M0`
  touch/key input mode.
- Touch: whole row is the target; tap left/right half of a value to step, tap label for picker; sliders follow
  the finger; lists glide on release; shelf follows horizontal swipes.

## Not ported / removed

Darkroom, prints, roll counter dial, M-Film HUD, sample viewer have no NOVA equivalent. Duplicate camera options
(rule of thirds, peaking colour, WB shift, saturation, audio meters, ...) were removed from `pages.c` to save
space where the camera already provides them.

Build/test commands: [DEVELOPERS.md](../DEVELOPERS.md).

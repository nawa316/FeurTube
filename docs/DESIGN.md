# FeurTube Design System

FeurTube uses a monochrome dark visual language built directly in Kotlin view code (`MonochromeTokens.kt` and `ExpressiveSwitch.kt`).

## Palette

- `SURFACE`: `#0E0E0E` — Base page background and top/bottom chrome.
- `SURFACE_CONTAINER`: `#1B1B1B` — List rows and modal cards.
- `SURFACE_CONTAINER_HIGH`: `#262626` — Tonal pills, raised controls, timer pill.
- `ON_SURFACE`: `#F4F4F4` — Primary labels and glyphs.
- `ON_SURFACE_VARIANT`: `#ABABAB` — Secondary descriptions and section headers.
- `OUTLINE`: `#757575` — Unchecked control borders and thumbs.
- `OUTLINE_VARIANT`: `#3A3A3A` — Subtle 1dp dividers and card strokes.
- `PRIMARY`: `#FFFFFF` — Monochrome accent for filled buttons, active tab pills, and checked switches.
- `ON_PRIMARY`: `#101010` — Foreground text/icons on white accents.

## Layout & Geometry

- **Connected list groups**: `MonochromeTokens.sealGroup(...)` applies `24dp` outer corner radius, `4dp` inner joints, and `3dp` vertical spacing between rows with no hairline dividers.
- **Pill actions**: Equal-width `52dp`-minimum pill buttons pinned to the bottom of full-screen settings pages and modal cards.
- **Edge-to-edge safety**: System status bar, display cutout, and three-button/gesture navigation bar insets are handled dynamically via `WindowInsetsCompat`.

---
name: Subtle
description: Local live captions, translation, dictation and meeting notes; a companion that listens alongside you.
colors:
  raspberry-signal: "#e3477f"
  raspberry-signal-hover: "#f0618f"
  raspberry-signal-soft: "rgba(227, 71, 127, .14)"
  night-charcoal: "#1b1a19"
  sidebar-umber: "#161514"
  panel-charcoal: "#232220"
  raised-charcoal: "#2b2927"
  hairline: "#34312e"
  hairline-strong: "#45413d"
  paper: "#eeeae4"
  ash: "#a59f96"
  smoke: "#716b63"
  ok-green: "#5cc690"
  warn-coral: "#f07070"
  voice-blue: "#6aa8ff"
  voice-amber: "#f3b45a"
  voice-green: "#72d69e"
  voice-pink: "#f07ab3"
  me-violet: "#b48cff"
typography:
  headline:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "22px"
    fontWeight: 650
    lineHeight: 1.45
  title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.45
  transcript:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "19px"
    fontWeight: 400
    lineHeight: 1.4
  transcript-live:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 400
    lineHeight: 1.45
  summary:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
  body:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.45
  caption:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "12.5px"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.45
    letterSpacing: "0.6px"
  mono:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "12.5px"
    fontWeight: 400
rounded:
  xs: "4px"
  sm: "6px"
  md: "8px"
  lg: "10px"
  xl: "14px"
  pill: "999px"
components:
  button-record:
    backgroundColor: "{colors.raspberry-signal}"
    textColor: "#ffffff"
    typography: "{typography.body}"
    rounded: "{rounded.pill}"
    height: "36px"
    padding: "0 18px 0 14px"
  button-record-hover:
    backgroundColor: "{colors.raspberry-signal-hover}"
  button-record-on:
    backgroundColor: "{colors.raised-charcoal}"
    textColor: "{colors.paper}"
  button:
    backgroundColor: "{colors.panel-charcoal}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    height: "32px"
    padding: "0 13px"
  button-primary:
    backgroundColor: "{colors.raspberry-signal}"
    textColor: "#ffffff"
    rounded: "{rounded.md}"
    height: "32px"
    padding: "0 13px"
  button-primary-hover:
    backgroundColor: "{colors.raspberry-signal-hover}"
  input:
    backgroundColor: "{colors.panel-charcoal}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    height: "32px"
    padding: "0 28px 0 10px"
  search:
    backgroundColor: "{colors.panel-charcoal}"
    textColor: "{colors.paper}"
    rounded: "{rounded.lg}"
    height: "38px"
    padding: "0 12px 0 36px"
  nav-item:
    textColor: "{colors.ash}"
    rounded: "{rounded.md}"
    padding: "8px 10px"
  nav-item-active:
    backgroundColor: "{colors.raised-charcoal}"
    textColor: "{colors.paper}"
  toggle:
    backgroundColor: "{colors.hairline-strong}"
    rounded: "{rounded.pill}"
    width: "40px"
    height: "22px"
  toggle-on:
    backgroundColor: "{colors.raspberry-signal}"
  settings-group:
    backgroundColor: "{colors.panel-charcoal}"
    rounded: "{rounded.lg}"
    padding: "13px 16px"
  card:
    backgroundColor: "{colors.panel-charcoal}"
    rounded: "{rounded.xl}"
    padding: "20px"
  tag:
    textColor: "{colors.ash}"
    rounded: "{rounded.pill}"
    padding: "1px 7px"
  dictation-pill:
    backgroundColor: "{colors.night-charcoal}"
    textColor: "{colors.paper}"
    rounded: "{rounded.pill}"
    height: "40px"
    padding: "0 16px"
---

# Design System: Subtle

## Overview

**Creative North Star: "The Second Ear"**

Subtle listens alongside the user. It is soft, warm and always on in the background, and it speaks up only when it has something to say: a line someone just said, a translation, a note, a word pasted where the cursor was. The interface follows that role. Surfaces are a warm, low-lit charcoal. Chrome is small and quiet, at 11–14px in muted ash and smoke. The content is set large and calm: the translated line of a meeting is the biggest recurring text in the app. One colour, Raspberry Signal, means "listening, live, act here", and nothing decorative competes with it.

Controls are native and familiar, so Subtle should feel like part of the operating system rather than a branded skin:
- the system font (Segoe UI Variable on Windows, `system-ui` elsewhere);
- ordinary buttons, selects, toggles and a sidebar;
- 1px hairlines and modest radii.

The brand lives in the details:
- the raspberry signal;
- the round status dots that pulse while something is live;
- the four speaker hues;
- the dictation pill that floats over other apps without taking focus.

Depth comes from tone, not shadow.

The theme follows the system's light or dark setting (owner's decision). Only the dark theme exists today, and it is the reference: every token below is its dark value. The light theme still has to be designed.

Subtle never drifts into:
- gamer or neon RGB looks;
- SaaS dashboard looks: KPI cards, charts, marketing gradients, upsell banners;
- a busy pro-audio tool: dense meters, knobs, waveforms everywhere.

**Key Characteristics:**
- Warm charcoal surfaces in three tones, separated by 1px hairlines; flat at rest.
- One accent, Raspberry Signal, for live state, the primary action, focus, selection and progress.
- System typography; the transcript at 19px is the visual centre, chrome at 11–14px.
- Round dots as the status language, pulsing only while something is live.
- Four speaker hues plus a violet for "Me", each tied to a voice.
- Native-feeling controls: sidebar navigation, plain buttons, selects and toggles.

## Colors

A warm, near-neutral charcoal ground (hue around 70°, chroma under 0.01 in OKLCH), one raspberry signal, and a small set of categorical hues for voices and states.

### Primary
- **Raspberry Signal** (`raspberry-signal`).
  - It is the one signal colour. It fills:
    - the Record button while idle;
    - the pulsing recording dot in the sidebar;
    - the live-text dot;
    - the primary button;
    - toggles that are on;
    - the selected model's radio;
    - progress bars.
  - It also marks:
    - focus borders on inputs;
    - the active nav item's icon;
    - the notes icon;
    - the pill's microphone bars.
- **Raspberry Signal Hover** (`raspberry-signal-hover`): the hover state of anything filled with Raspberry Signal.
- **Raspberry Signal Soft** (`raspberry-signal-soft`, the signal at 14% alpha):
  - search-match highlights;
  - an active icon button's fill;
  - the flash on a transcript line reached from notes.

### Secondary
The voices: categorical hues that identify people in a transcript (the speaker's dot and name, and the 2px rule beside their lines at 45% mix).
- **Voice Blue** (`voice-blue`): speaker 1.
- **Voice Amber** (`voice-amber`): speaker 2. It is also the established "working" colour: busy status chips, notes being written, the dictation card while working, and due dates in notes.
- **Voice Green** (`voice-green`): speaker 3.
- **Voice Pink** (`voice-pink`): speaker 4.
- **Me Violet** (`me-violet`): the user's own lines (the microphone track).

### Tertiary
States.
- **OK Green** (`ok-green`): the ready dot in status chips.
- **Warn Coral** (`warn-coral`):
  - errors and their dots;
  - a failed toast's border;
  - the hover on destructive buttons and on term-remove crosses.

### Neutral
- **Night Charcoal** (`night-charcoal`): the window background, the toolbar, and the dictation pill's body (at 93% opacity).
- **Sidebar Umber** (`sidebar-umber`): the sidebar, a step darker than the page.
- **Panel Charcoal** (`panel-charcoal`):
  - every container: setting groups, list items, cards, inputs and the search field;
  - hover backgrounds in navigation.
- **Raised Charcoal** (`raised-charcoal`):
  - the active nav item and selected rows;
  - chips, `kbd` keys and `code`;
  - the floating "jump to latest" button and toasts.
- **Hairline** (`hairline`): 1px borders on containers, rows, toolbar and status bar; empty progress tracks.
- **Hairline Strong** (`hairline-strong`): borders on hover; tags, terms and timestamps; the toggle's off track.
- **Paper** (`paper`): primary text. It measures 14.5:1 on Night Charcoal.
- **Ash** (`ash`):
  - secondary text: descriptions, original-language lines, inactive nav, the status bar;
  - 6.6:1 on Night Charcoal.
- **Smoke** (`smoke`):
  - tertiary text: uppercase labels, timestamps, empty states, the live preview;
  - 3.3:1 on Night Charcoal and 3.0:1 on Panel Charcoal, which is below WCAG AA for body text.

### Named Rules
**The One Signal Rule.** Raspberry Signal means "live, act here, focused, selected or progressing". It never appears as decoration, as a large fill, or behind content. The logo gradient is the only place it mixes with other hues.

**The Voices Belong to People Rule.** Speaker hues identify voices. Voice Amber's second job as "working" is the one established exception; add no others.

**The Warm Ground Rule.** Neutrals stay warm: a hue near 70° with chroma under 0.01. They are never blue-grey and never pure grey.

## Typography

**Body Font:** Segoe UI Variable Text (with Segoe UI, `system-ui`, sans-serif).
**Label/Mono Font:** Cascadia Mono (with Consolas, monospace), for hotkeys, `code`, commands and `kbd`.

**Character:** the operating system's own voice. It is familiar, quiet and highly legible at small sizes, so the interface reads as part of the OS. Weight carries hierarchy (400 body, 550–650 emphasis) more than size jumps do.

### Hierarchy
- **Headline** (`headline`): page titles (Dictation, Files, History, Models, Settings, a meeting's title).
- **Title** (`title`): the dictation card's state line ("Listening", "Pasted").
  - Empty-state headings are a step smaller: 18px at weight 600.
- **Transcript** (`transcript`): the translated line, or the only line when nothing is translated. It is the largest recurring text in the app and the reason the window is open.
  - A translation still pending shows at 14px Smoke with a blinking ellipsis.
  - It keeps the same line box, so the layout does not jump when the translation arrives.
- **Transcript Live** (`transcript-live`): the live preview while someone speaks, italic, in Smoke, after a pulsing Raspberry dot.
- **Summary** (`summary`): the notes summary paragraph.
- **Body** (`body`): everything else at 14px, including controls.
  - The original-language line in the feed sits at 13.5px in Ash.
- **Caption** (`caption`): descriptions under settings and models, item metadata, notes timestamps.
  - The status bar and status chips use 12px.
- **Label** (`label`): section headers inside pages, field labels above selects, and table and notes section headers.
  - Uppercase, in Smoke.
  - Page section headers use 12px with the same treatment.

Times, durations, sizes and timers use `font-variant-numeric: tabular-nums`.

### Named Rules
**The Transcript Leads Rule.** On the meeting view, the transcript is the largest text on screen. Chrome stays between 11px and 14px, and a new element never outsizes the line being read.

**The Weight, Not Size Rule.** Emphasis inside chrome comes from weight (550–650) and Paper against Ash, not from extra size steps.

## Layout

**The shell.**
- **Columns.** A 208px sidebar (navigation, then status chips pinned to the bottom) and a fluid main area.
- **At 760px and below** the sidebar becomes a 64px icon rail: labels and status hide.
- **Main area.** It never scrolls as a whole. Each view scrolls its own feed or page.

**The meeting view** stacks four rows:
1. a toolbar: the Record pill, timer, language selects and icon buttons, with 14px × 18px padding;
2. an optional notes strip;
3. the feed, with 18px × 26px padding;
4. a 34px status bar.

**Pages** (Dictation, Files, History, Models, Settings, a meeting):
- **Size.** They are capped at 920px wide with 26px × 34px padding. At 560px and below the padding becomes 18px × 16px, and rows and list items wrap.
- **Lead paragraphs** stop at 680px.
- **Rhythm.**

  | Spacing | Where |
  |---|---|
  | 28px | above section headers |
  | 10px | between a header and its group |
  | 8px | between list items |
  | 13px × 16px | inside setting rows |
  | 6–10px | gaps inside controls |

- **Density** is medium. Setting rows are about 46px tall with text or a toggle and 58px with a 32px control. Controls are 32px (36px for Record, 38px for search).

**Feed lines.** A transcript entry is a speaker header followed by lines indented 16px, with a 2px rule on the left. Consecutive lines by the same speaker share one header.

## Elevation & Depth

Subtle is flat, layered by tone (owner's decision). At rest, depth comes from three surface tones and 1px hairlines:
- Night Charcoal for the ground;
- Panel Charcoal for containers;
- Raised Charcoal for the selected or active layer.

Hover raises a surface one tone or strengthens its hairline; it never adds a shadow. Shadows exist only for things that float above the page.

### Shadow Vocabulary
- **Float** (`box-shadow: 0 6px 20px rgba(0,0,0,.35)`): the "jump to latest" button over the feed.
- **Overlay** (`box-shadow: 0 10px 30px rgba(0,0,0,.4)`): toasts.
- **Inset ring** (`box-shadow: 0 0 0 1px var(--line-2) inset`): the Record button while recording, drawn as an outline instead of a fill.
- **Focus ring** (`box-shadow: 0 0 0 3px var(--panel-2), 0 0 0 4px var(--accent)`): a transcript line being corrected.

### Named Rules
**The Float-Only Shadow Rule.** A shadow means "this is above the page and will go away". Cards, groups, rows and the sidebar never cast one.

## Shapes

Modest, familiar corners:

| Radius | Used for |
|---|---|
| 4px | `code` and language tags |
| 6px | terms, grades, timestamps |
| 8px | buttons, inputs, nav items |
| 10px | setting groups, list items, search, toasts |
| 14px | the larger cards: dictation, notes, the file drop zone |

Things that represent a live state or a binary switch are full pills (999px):
- the Record button;
- toggles;
- tags;
- the "jump to latest" button;
- the dictation pill.

Circles are the status language. 7–10px dots stand for:
- ready, busy or failed in the status chips;
- recording in the sidebar;
- live text;
- a speaker;
- the dictation state.

They pulse (opacity to 35% and back over 0.7–1.4s) only while the thing they stand for is live.

Lines are 1px everywhere, except the 2px speaker rule and the 1.5px dashed border of the file drop zone. Icons are 18px stroke icons (1.8px stroke, round caps and joins, `currentColor`), 15–16px inside buttons and search.

## Components

### Buttons
Plain, familiar, quiet until hovered.
- **Shape:** 8px corners (`rounded.md`), 32px tall; 28px with 13px text when small.
- **Default:** Panel Charcoal with a Hairline Strong border and Paper text. On hover the border turns Ash.
- **Primary:** Raspberry Signal fill, white text, Raspberry Signal Hover on hover. One per view at most.
- **Danger:** a default button whose border and text turn Warn Coral on hover.
- **Icon button:** 34px square, Hairline border, Ash icon. Hover brings Paper and Hairline Strong. "On" shows a Raspberry icon and border over the soft fill.
- **Record** (signature):
  - Idle, it is a 36px Raspberry pill with a white dot and a 600-weight label. It presses to 97% scale.
  - While recording, it turns Raised Charcoal with an inset ring, and the dot becomes a 2px-cornered Raspberry square: the stop symbol.
- **Transitions:** 0.15s on background, colour and border.

### Toggles
- **Shape:** 40 × 22px pill with a 16px white knob.
- **State:** the track is Hairline Strong when off and Raspberry Signal when on. The knob slides 18px in 0.2s.

### Chips and Tags
- **Status chip:** a 7px dot plus 12px Ash text; the dot is Smoke, OK Green, Voice Amber (pulsing) or Warn Coral.
- **Tag:** 11px text in a pill with a Hairline Strong outline, Ash text, no fill.
- **Term:** a removable vocabulary word. Raised Charcoal, Hairline border, 6px corners, and a × that turns Warn Coral on hover.
- **Timestamp (`at`):** 11.5px tabular time on Raised Charcoal, 6px corners. On hover its border and text turn Raspberry Signal; clicking it seeks the recording.

### Cards / Containers
- **Corner Style:** 10px for groups and list items, 14px for the larger cards.
- **Background:** Panel Charcoal on Night Charcoal; Raised Charcoal for a selected row and for hover on links.
- **Shadow Strategy:** none (see Elevation & Depth).
- **Border:** a 1px Hairline; rows inside a group are divided by the same Hairline.
- **Internal Padding:** 13px × 16px for setting rows, 12px × 14px for list items, 20px for cards (notes: 15px × 18px).

### Inputs / Fields
- **Style:** 32px tall, Panel Charcoal, 1px Hairline, 8px corners, 10px left padding. Selects draw their own Ash chevron.
- **Hover / Focus:** the border goes to Hairline Strong on hover and to Raspberry Signal on focus. There is no glow and no outline.
- **Search:** 38px tall, 10px corners, a 16px Smoke magnifier inset 12px.
- **Field labels** sit above the control in the uppercase Label style.
- **Disabled:** 55% opacity.

### Navigation
- **Style:** a vertical sidebar list of 18px icons and 14px labels, 8px × 10px padding, 8px corners, with no dividers except one hairline between groups.
- **States:**
  - default is Ash with no fill;
  - hover is Panel Charcoal with Paper;
  - active is Raised Charcoal with Paper and a Raspberry icon;
  - a pulsing Raspberry dot at the right edge of "Meeting" while recording.
- **Narrow windows:** at 760px and below, an icon-only 64px rail.

### Transcript Line (signature)
- **Speaker header:** a 12px, 600-weight name in the speaker's hue, its 8px dot, and a tabular Smoke timestamp.
- **Lines:** a 2px rule in the speaker's hue at 45% mix.
- **Text:** the original at 13.5px Ash with a small outlined language code, then the translation in the Transcript style.
- **Correcting a line:** clicking the text makes it editable on Raised Charcoal with the focus ring. A suggested rule appears underneath as a small bordered strip with a ×.
- **New lines** rise 4px and fade in over 0.25s.

### Dictation Pill (signature)
A layered native window, not CSS.
- **Shape:** 40px tall, fully round. Night Charcoal at 93% opacity with a 12%-white hairline edge.
- **Text:** 14px Segoe UI in Paper, with timings after it in Ash.
- **Icon by state:**
  - listening: five Raspberry microphone bars, newest on the right;
  - working: three dots, one lit at a time;
  - done: a green tick;
  - error: an amber "!" disc.
- **Position:** bottom of the screen, over every app. It never takes focus and stays out of screen capture.

## Do's and Don'ts

### Do:
- **Do** take every colour from the CSS custom properties on `:root` in `subtle/web/style.css`. A new colour becomes a token there first, and it gets a light value once the light theme exists.
- **Do** write new UI against tokens only, so the light theme (owner's decision: follow the system) can be added by giving the tokens light values. Those values are not decided yet; the dark theme stays the reference until they are.
- **Do** keep the pill's colours equal to the tokens. `subtle/overlay.py` has drifted from them:

  | Pill colour | Pill value | Token value |
  |---|---|---|
  | text | #edebe8 | #eeeae4 |
  | dim | #a09c96 | #a59f96 |
  | green | #52c481 | #5cc690 |
  | amber | #f0aa3c | #f3b45a |

- **Do** move Me Violet into a `:root` token. It is hard-coded in `.sme` today.
- **Do** keep a pending translation in the same line box as the finished one, so lines don't jump.
- **Do** use `tabular-nums` for every time, duration, size and count.
- **Do** let labels grow. The interface is to be localized broadly, so buttons and nav items must hold 30–40% longer words without clipping or wrapping into two lines.
- **Do** honour reduced motion: `prefers-reduced-motion` turns off every animation and transition, as it does today.

### Don't:
- **Don't** use neon, glows or RGB gradients. The logo's conic gradient (Raspberry, violet #8a5cf6, Voice Blue) is the only gradient in the system.
- **Don't** add dashboard furniture: KPI cards, charts, marketing gradients or upsell banners inside the app.
- **Don't** add meters, knobs or waveforms beyond the pill's five microphone bars and the four-bar speed glyph on the Models page.
- **Don't** put a shadow on a resting card, group, row or the sidebar.
- **Don't** use Raspberry Signal as a large fill, a background behind text, or decoration.
- **Don't** make a pulse ambient. Pulsing means live right now (recording, listening, working); a static state never pulses.
- **Don't** use Smoke for text the user must read to act: it is 3.3:1 on Night Charcoal.
  - Instructions and errors use Ash or Paper.
- **Don't** add more white-on-Raspberry text. It measures 3.8:1, below WCAG AA's 4.5:1 for 14px text, on the Record and primary buttons today.
- **Don't** introduce blue-grey or pure-grey neutrals.

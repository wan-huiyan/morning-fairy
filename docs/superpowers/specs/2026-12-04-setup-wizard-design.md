# Setup wizard: your mascot walks you through connecting morning-fairy

Design, 4 December 2026. Status: approved in chat, waiting for review of this written version.

## Why

Setting up morning-fairy means connecting up to eight things in six different places: claude.ai connectors,
Tempo settings, Atlassian's token page, `~/.zshrc`, `clients.json` and the Chrome extension. Today the help is a long
README and `doctor.py`, which prints ok / warn / FIX lines in a terminal. New users give up before the first brief.

## What it is

A page, published as a claude.ai Artifact by the user's own Claude, where the mascot the user picks walks them
through the essentials one step at a time, checks each step for real, and then offers the optional parts as cards.

Decisions made while designing it:

| Question | Decision |
|---|---|
| Who it is for | Public plugin users. Each user's own Claude publishes their own copy, because an Artifact can only call the connectors of viewers in its owner's organisation. |
| How far it goes | Essentials up to a first brief, then optional parts as cards the user starts whenever they like. |
| How steps on the Mac are checked | Claude runs `doctor.py --json` and builds the result into the page; "Check again" asks Claude to re-run it. No desktop-app install. |
| Who guides | The user picks their mascot as step 1; that choice is saved as their brief's look. |
| How the page is made | A builder script, `digest/build_wizard.py`, which reuses the brief's own mascot drawing code. |

## Starting it

The user types `/morning-fairy setup` (or says "set up morning fairy"). Claude:

1. runs `python3 -I <skill>/digest/doctor.py --json` and keeps the result,
2. reads which claude.ai connectors this session has, and their display names (they differ between people:
   "Atlassian" or "Atlassian MCP"),
3. runs `build_wizard.py --doctor <result.json> --connectors <names.json> --out <scratch>/setup-wizard.html`,
4. publishes that file as an Artifact with the `mcp` and `db` capabilities (below), and opens it.

If the Artifact cannot be published (a plan without Artifacts, or the publish is refused), Claude says so and falls back
to today's route: `doctor.py` in the terminal and the README.

## Screens

1. **Hello, pick your mascot.** The drawn mascots (the ticket, Nib and Pip), shown live. (Line and eyes only shaped the fanfan animals, which every page has drawn in one fixed style since 1.18.0, so they are not offered.) The pick is
   saved to the page's store (below) and guides every later screen.
2. **Essentials, one step per screen**, with a five-stop progress trail the mascot walks along:
   1. **Data folder**: the `doctor.py` result; usually nothing to do.
   2. **Google Calendar**: live check.
   3. **Gmail**: live check.
   4. **Slack**: live check, with "Skip, I don't use Slack".
   5. **Your projects (`clients.json`)**: the `doctor.py` result; when missing, a short form on the page (a name and
      optional folder words per project) saved to the page's store, which "recheck my setup" turns into clients.json
      through `build_wizard.py save-projects`; or one sentence to say to Claude ("set up my projects").
      (Changed after the first real run, 4 Dec: the copy-a-file command was too hard.)
3. **Ready for the first brief.** A celebration and the one line to type: "make my first brief".
4. **Optional cards.** Tempo hours is a full card in the first version: the three tokens (shown as the hidden-paste
   command, then checked present or missing by `doctor.py`), the Atlassian connector check, and the
   `tempo_api` block in `clients.json`. Claude in Chrome, GitHub, Scout, Cloud spend and Start in Claude start as one
   screen each that explains the part and links to its README section.

Every screen has one or two sentences and one main button. Steps checked on the Mac show the result from when the
page was built, plus "Check again", which tells the user to say "recheck my setup" to Claude.

## Checks

**On the Mac.** `doctor.py --json` returns `{"ready", "checks": [{"group", "name", "status", "detail", "fix"}]}`
with status ok / warn / missing / off. Secrets are only ever reported present or missing; their values never reach
the page. `build_wizard.py` maps each check to its step and builds the result in as data.

**Connectors, live on the page.** One read-only call per connector; nothing is written or sent, and the page shows
only connected or not connected, never mail, events or messages:

| Connector | Call |
|---|---|
| Google Calendar | list calendars |
| Gmail | list labels |
| Slack | read the user's own profile |
| Atlassian (Tempo card) | list the sites it reaches; the site names are shown so the user sees the right ones are ticked |

The exact tool names and arguments are read from each connector's schema when the builder is written, never guessed.
The page declares only those tools.

| Outcome | What the mascot says |
|---|---|
| The call works | A tick; the step is done |
| The connector is not connected | "Connect it here", with the claude.ai steps drawn |
| The user declined the page's access | How to allow it, and a button that opens the page's permissions |
| Connected, but the call failed | The error in plain words, and "Check again" |

## Saved progress

The page keeps one record in its `db` store: the mascot pick and each step's state (done or skipped). It is the
user's own copy, so only they can read or change it. When the user says "recheck my setup", Claude reads that
record with ArtifactData, re-runs `doctor.py`, rebuilds the page and republishes it to the same address. Claude saves the
mascot pick to `look.json` through the same rules the brief uses (`serve.py`'s `clean_look`), never by writing
whatever the page sent.

## Look and motion

Drawn in the brief's garden world (changed after the first real run, 4 Dec: plain cards had lost the brief's charm):
paper background, ink-lined cards, the brief's display and handwriting fonts, and a hill whose path carries the five
steps as signposts up to "your brief"'s house. The sun rises with each step done; in dark mode it is a night garden
with stars and fireflies. Petals drift down the page and burst once at the end.

- The mascot is drawn by `build_digest.py`'s own mascot code, in the user's pick, with a mood for the moment: calm
  while reading, happy on a tick, a small worried look when a check fails.
- Each step has one small drawn scene: a calendar page, an envelope, a chat bubble, a folder, a plug and socket.
- Motion: the mascot walks along the trail to the next stop when a step is done; each scene draws itself in as its
  screen appears; a hop and a sparkle on a passed check; one bigger celebration at the end. With "reduce motion" on,
  nothing moves: screens swap and ticks appear. The `choreograph` skill guides the build of these moves.
- Light and dark, and phone width with no sideways scrolling.

## Pieces

| Piece | Does | Depends on |
|---|---|---|
| `digest/build_wizard.py` | Builds the self-contained page from the doctor result, the connector names and the mascot code | `build_digest.py` (mascot drawing), `doctor.py` output |
| The page's script | Runs the screens, the live connector checks, the store | the Artifact `mcp` and `db` capabilities |
| SKILL.md "Setup" section | Tells Claude the start, recheck and look-saving steps | the two above |
| README | One short "Set up with your mascot" section above the long manual setup | |

## Testing

- **Builder tests:** every essential step is on the page; the user's connector names are put in; text from
  `doctor.py` (a path, a fix line) cannot break the page's HTML or script; no secret value can appear.
- **Page tests**, with a stand-in for `claude.use("mcp")` and `claude.use("db")`: each of the four outcomes shows its
  message; the mascot pick and step states are saved; a missing store still lets the page work.
- **One real run** before calling it done: publish against the maintainer's own connectors, check it at phone and
  desktop width in light and dark, and keep the screenshots.

## Not in the first version

- A drawing of every screen of every outside service: those pages change their layout and the drawings go stale.
- Checking Claude in Chrome from the page: there is no clean way to see the extension.
- Full wizards for the optional parts other than Tempo hours.

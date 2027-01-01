# Workflow: ADG solar access from an Archicad model

Written for a practice that already follows an office Archicad manual (QA01) and its
Layer and Combo Matrix. **Almost nothing here is new convention.** The manual already
says where apartments live, what shades, and where a solar-access verdict is recorded;
this document connects those to the tool and names the four gaps that need filling.

---

## The idea

Three conventions carry everything the analysis needs.

| Question | Answered by | Source |
|---|---|---|
| Which apartments are being assessed? | `06 \| Zone.SEPP 65` zones | Layer matrix 87 — *"unit zone duplicate, used to schedule SEPP 65 + Diagrams"* |
| Which glazing counts as living-room? | `_L` suffix on the window/door ID | Office convention |
| Which is private open space? | `06 \| Zone.Balcony` zones | Layer matrix 85 |
| What casts shadow? | Building, plus `01 \| Floor Overhang.Shadow Calcs` and `03 \| Site Contexts.3D` | Layer matrix 13, 39 |
| Where on earth is it? | Project Location | — |
| Where does the answer go? | `Daylight` Y/N on the zone | Manual §5.10.2, p151 |

The last row is the important one. The manual already ends with a human ticking
`Daylight` = Y or N per apartment, which drives the graphic override that colours the
SEPP 65 diagram and fills the schedule. **This tool replaces the ticking, not the
drawing.** Everything downstream of that property is unchanged.

---

## Step 0 — four additions to the office template

Done once, not per project.

**1. An IFC translator named `Solar Study Export`.** The general-purpose translator is
wrong for this in both directions: the export used to build this workflow was 283 MB and
omitted Zones entirely, while carrying 1.7 million property values the tool never reads.
Settings are in [Step 2](#step-2--export).

**2. A layer combination `06 | SEPP 65 Export`.** Drives the translator's element filter.
Contents in Step 2.

**3. The `Sun Study` property group.** Created by `sun-study init-properties`, but adding
it to the template means every new project has the schedule columns already. Nine
properties: the measured hours, the verdict, and the provenance.

**4. `_L` written into the manual.** It is currently office knowledge, not documentation.
It is also the single convention that most changes the compliance percentage, so it
belongs in §5.10 beside the `Daylight` instruction.

> **`_L` marks habitable rooms — rooms that require sunlight — not living rooms
> specifically.** Confirmed by the practice. It is a room-level marker, unrelated to the
> unit-level `Liveable` and `Adaptable/Livable` properties, which record the accessible
> housing standard.
>
> **ADG 4A-1 is about living rooms**, so the two are not the same question. An apartment
> whose bedroom faces north and whose living room faces south passes on the bedroom's
> sun if they are pooled. Every run prints an openings-per-apartment spread for exactly
> this reason: one or two per apartment is a living-room set, three or four in a
> two-bedroom apartment is a habitable-room set. Narrowing to living rooms needs a
> second marker the model does not carry yet — see [D24](decisions.md).

---

## Step 1 — modelling checklist

Per project, all of it already in the manual except where noted.

- [ ] **Project Location** set to the real site coordinates and north.
      Exact arcminute values such as `-33° 52' 00"` are the Sydney preset, not a site.
      `archicad-info` now warns when both coordinates land on a whole arcminute; one
      real project was still pointing at the Sydney CBD preset, 11 km from its site.
- [ ] **Unit zones** on `06 | Zone.Units`, as usual.
- [ ] **SEPP 65 zones** on `06 | Zone.SEPP 65` — one per apartment, per the manual.
- [ ] **Zone Number = the unit number** on those SEPP 65 zones, and Zone Name = the type.
      *This is a change.* Today Zone Number holds the type (`2B`, `1B`), which means 60
      apartments share one label and a compliance schedule cannot be read by a human.
      The `Apartment ID` stamp field is also still at its `<Apartment ID>` default.
- [ ] **Balcony zones** on `06 | Zone.Balcony`.
- [ ] **`_L` suffix** on the ID of every living-room window and sliding door.
      Doors matter — in the reference model 110 of 252 livable openings were `SD2.x_L`
      sliding doors, which for an apartment is usually *the* living-room glazing.
- [ ] **Overhangs** modelled on `01 | Floor Overhang.Shadow Calcs`.
- [ ] **Context** on `Site Context.Buildings`.
- [ ] **Zones classified.** Any classification system will do; Archicad attaches custom
      properties through classification, so an unclassified zone silently refuses to
      accept a result.

---

## Step 2 — export

One IFC containing geometry **and** zones. Two separate exports cannot be combined —
the analysis needs the windows and the zones in the same coordinate system.

### Layer combination `06 | SEPP 65 Export`

| Include | Why |
|---|---|
| `01 \| Wall.External` | The facade, and the thing that shades it |
| `01 \| Floor.Structural`, `01 \| Floor.Finish` | Slabs and their edges |
| `01 \| Floor Overhang.Shadow Calcs` | Exists for exactly this |
| `01 \| Balustrade` | Solid balustrades shade the storey below |
| `01 \| Columns`, `01 \| Beams`, `01 \| Core`, `01 \| Roof.Structural` | Self-shading |
| `01 \| Wall.Unit Internal` | Cheap, and keeps space boundaries intact |
| `03 \| Site Contexts.3D` | Neighbouring buildings |
| `06 \| Zone.SEPP 65` | The apartments |
| `06 \| Zone.Balcony` | Private open space |

| Exclude | Why |
|---|---|
| **`13 \| HLinks.Unit Types`** | Masters are placed on the AHD level. They would export as real geometry at the datum, shading the building from below and inflating facade area. |
| `10 \| Calc.*` | GBA/GFA/NLA/Landscape/Storage zones would be counted as apartments |
| `06 \| Zone.Internal`, `06 \| Zone.Units` | Duplicate the SEPP 65 zones |
| `02 \| Furniture.*`, `02 \| Joinery` | Indoors, shades nothing |
| `05 \| Dims/Notes.*`, `00 \| *` | Annotation and working layers |

### Translator settings

| Setting | Value | Why |
|---|---|---|
| Elements to export | Filtered elements → `06 \| SEPP 65 Export` | |
| **IFC Space boundaries** | **On** | Maps each window to the room it serves. Without it the tool falls back to geometric containment, which is a guess. |
| Space containment | On | |
| Element Classifications | On | Carries the `Daylight` classification |
| **Properties to export** | **Element Parameters only** | `All properties` produced 1.7 M `IfcPropertySingleValue` entities and a 283 MB file. None are read. |
| Convert IFC Annotations / 2D elements | Off | Bulk, no geometry value |
| Convert 2D symbols of Doors and Windows | Off | As above |
| Convert Grid elements | Off | As above |
| IFC Model position | either | Survey Point and Project Origin both work; the tool reconciles them |
| Partial Structure Display | Entire Model | |

---

## Step 3 — run

If more than one Archicad is open, check which port your project is on first — each
instance gets its own, and the default 19723 belongs to whichever started first:

```powershell
sun-study archicad-ports
```

With the project open in Archicad and the Tapir add-on installed:

```powershell
uv run sun-study archicad-info --properties     # connection, zones per layer, names, classification
uv run sun-study init-properties                # once per project, or ships in the template

uv run sun-study archicad-run --timezone Australia/Sydney `
    --livable-suffix "_L" `
    --apartment-zone-layer "06 | Zone.SEPP 65" `
    --open-space-zone-layer "06 | Zone.Balcony" `
    --write --draw --sheet
```

**Check the zones-per-layer breakdown before trusting the layer names above.** A project
can carry apartments on `06 | Zone.SEPP 65`, a duplicate set on `06 | Zone.Units`, and
area take-off on `10 | Calc.*` — all of them Zones, and in one real file all named
`RESI`. `archicad-info` counts them per layer and warns when two `06 | Zone.*` layers
hold the same number, which is what a duplicated set looks like. Passing both would
count every apartment twice.

Where one layer carries dwellings *and* balconies — 15 units named `G08` beside 20
balconies named `BY`, which is the ordinary case — add `--apartment-zone-name` and
`--open-space-zone-name`. Without them every zone on the layer is an apartment, and a
balcony assessed as one is a flat with no living room: it fails, silently, and takes the
percentage down with it. The window offers both, read from the project.

`--livable-suffix` matches windows **and** doors, so balcony sliders count. The layer
names must be typed exactly as Archicad holds them — a filter that matches nothing stops
the run and prints the layers the file does contain, rather than reporting a building
with no apartments.

`--draw` puts the answer on the floor plan: one coloured fill per apartment, taken from
the Zone's own outline and placed on the Zone's own storey, plus a legend. It all goes on
one layer (`Solar | Sun Study.Results` by default), and re-running deletes the previous set
before drawing the new one.

`--layer-prefix` is the `Solar |` in that name, and leads every layer, layer combination,
surface, view and layout the run creates, so the output is filed where a reader expects
it; an office that numbers its layer groups gives its own number instead (D156). It is
also how a rerun finds its own sheets to replace, so a run given a different prefix from
the last one leaves the last one's behind to be deleted by hand, and an empty one is
refused rather than accepted.

Each tool has its own prefix by default, so the four drawings do not share a run of the
layer list (D93): the solar analysis `Solar |`, the shadow diagram `Shadow |`, the sun
views `Sun View |`, the site analysis `Site |` -- words rather than one office's numbers
(D156). `--layer-prefix` overrides whichever tool is being run, and the window has one
box per tool in General.

Each fill is drawn in its band's own colour (D189): the add-on's `CreateFills` gives a
fill a colour of its own, in the project's solid fill. An add-on too old for that draws
through Tapir's `CreateHatches`, which takes **pen indices** — so the run also reads the
project's pen table and finds each band the pen closest to its colour. Nothing to
configure, and the mapping is printed:

```
  the fills are drawn in the bands' own colours; the nearest of the project's 255 pens, ...
    0 hrs    rgb(20, 27, 112)  -> pen 91   exact
    2-3 hrs  rgb(79, 154, 30)  -> pen 94   close (off by 21)
```

**Read the labels.** `POOR MATCH` means the pen table has no pen near that colour, and
the band landed on whatever was least far away. A separate warning names any two bands
whose pens are near-identical in colour — different pen numbers, same look on paper, so
the boundary between them cannot be read. Override any band with `--pen`, repeatable,
applied after matching so the others keep their matches:

```powershell
--pen "2-3 hrs=42" --pen "5+ hrs=47"
```

An override naming a band that does not exist is an error, not a no-op — `--pen
"2-3 hours=42"`, with "hours" rather than "hrs", would otherwise draw the defaults and
look entirely correct.

Two limits it reports rather than hides: an apartment wrapping a lift core is drawn over
the void, because a hatch is a single contour; and curved zone edges become straight
segments between their nodes.

`--sheet` adds the last step of the manual's own sequence: a Layout carrying one Drawing
per storey that has fills, at 1:200. The Drawings are **linked**, so re-running the study
updates the plan and the sheet follows — the reason this goes through the View Map rather
than drawing into a worksheet directly, which Archicad's API cannot target anyway.
It never deletes: a re-run makes a new Layout rather than rebuilding one that may carry a
title block and a revision history. And it is never fatal — the fills are already in the
project, so a sheet that could not be made is reported and the run finishes.

`archicad-run` exports through the translator, reads the IFC, cross-checks the
georeferencing against Archicad's own answer, assesses, and writes back. Nothing is
printed before the cross-check passes, so a lost or re-interpreted north stops the run
rather than colouring a diagram wrongly.

For massing studies, before apartments exist, `sun-study massing` reports facade and
ground area banded by sunlight hours. That needs no zones and no `_L` — it is the metric
a massing optimisation maximises, and it is not the ADG criterion. The output says so.

---

## Step 4 — the result

Two things land on every SEPP 65 zone.

**`Daylight` = `Y` / `N`** — the existing property from manual §5.10.2. The graphic
override colours the diagram from it and the schedule template reads it. Nothing
downstream changes.

**The `Sun Study` group** — the audit trail, because a bare Y/N cannot be checked:

| Property | Example |
|---|---|
| Living Room Sunlight (h) | `2.35` |
| Private Open Space Sunlight (h) | `3.33` |
| Governing Sunlight (h) | `2.35` |
| Meets Minimum | `Yes` |
| No Direct Sunlight | `No` |
| Counted in Compliance | `Yes` |
| Sun Study Ruleset | `nsw_adg@1.0.0 / sydney_metro (2h cumulative)` |
| Sun Study Run | `2026-08-13 07:41 UTC` |

**Sun Study Run is the one to look at.** A value older than the last massing change is
stale, and a stale number looks exactly like a current one.

---

## Step 5 — before quoting a figure

- **Read the run header.** Site, north bearing, ruleset version, continuity setting and
  the `_L` interpretation are all echoed before any number.
- **Check the apartment count** against the accommodation schedule. If it disagrees, the
  layer combination is wrong.
- **Check `Sun Study Run`** against the date of the last design change.
- **Do not submit it.** This tool is for design iteration. A DA submission rests on a
  consultant's report, and the disclaimer prints on every run for that reason.

---

## Shadow diagrams

**Which route, since 25 October 2026 ([D144](decisions.md)).** A diagram
that involves the neighbours -- existing, future, the TOD and SEARs
envelopes, the proposal, each in its colour -- is the stacked 3D Documents
of `sun-study shadow-plans`, Archicad casting every shadow
([shadow-plans.md](shadow-plans.md)). The fills described below, Loriini's
own caster, are kept for one drawing: the designed building's own shadow at
every hour on one plan, `--shadow-all-hours-only`, drawn on the floor plan
with a view and a sheet and nothing per hour: each hour a drafting fill in the
`25 %` dots, red (or `--shadow-all-hours-colour blue`), on a transparent
background with no outline, labelled at its tip ([D145](decisions.md),
[D147](decisions.md)). Its sheet is fitted to the shadows
([D149](decisions.md)): the view covers them and 10 m round them, the scale
is the largest standard one at which that fits the sheet clear of the title
block (or `--drawing-scale`, if given), and the shadows' middle is the
sheet's.

A different study from the one above, sharing the export machinery and almost
nothing else. Settled against a real SSDA set on Crows Nest; see
[D78](decisions.md) for why each step is there.

**Once per project.** Make a view per legend row under one folder — the legend
is whatever the argument needs, six rows on one job and two on another — plus
one for the terrain. Put them in a Publisher Set publishing **IFC** to a
folder. Views rather than layers because a view carries its renovation filter,
and two scenarios can share layers and differ only by that.

Make a Fill Favorite with the contour off and the fill type you want. A
contour-less fill cannot be reached any other way.

**Every run.**

```
sun-study shadows --port 19723   --shadow-from-views <folder the Publisher Set wrote>   --shadow-date 06-21 --shadow-hour 9,10,11,12,13,14,15   --shadow-grid 1 --shadow-datum 91 --shadow-storey 6   --shadow-favourite "<your Fill Favorite>"   --shadow-terrain  "TERAIN"   --shadow-source   "EXISTING NEIGHBOURING BUILDINGS"   --shadow-source   "FUTURE NEIGHBOURING BUILDINGS"   --shadow-source   "EXISTING STRUCTURES WITHIN THE SITE"   --shadow-scenario "TOD - scenario 2"   --shadow-scenario "TOD + 20% - scenario 3"   --shadow-scenario "SEARS - scenario 5"   --shadow-scenario "Proposed"   --draw --sheet
```

Publish the set first; the run reads what Publisher wrote and does not export.
About twenty minutes to publish, seven to run.

The **Shadow diagram** page of `Loriini.exe` draws the diagram as stacked 3D
Documents, with Archicad's own shadows, one legend row to a set of layers
([`shadow-plans.md`](shadow-plans.md), [D144](decisions.md)). This route --
the fills -- is in the window only as its **Every hour on one drawing**
panel ([D160](decisions.md)): the same legend rows and one picker for the
ground, ticked out of the open project, and the design's shadow at every
hour drawn as fills on one plan, through `Loriini.CreateFills`; no Fill
Favorite is needed. It exports the add-on's own model (`--export native`),
so nothing is published first. What it cannot reproduce is a view that
differs by renovation filter: a massing separated that way has to go on its
own layer, or run from the command line with `--shadow-from-views` as above
([D113](decisions.md)).

`--shadow-source` is something that will be there and accumulates.
`--shadow-scenario` is something that might be, cast against every source and
against no other scenario, so two of them overlap — which is the comparison.
`--shadow-edge` is how close a drawn outline is brought to the true shadow
boundary, in metres; the edge is found by bisecting against the geometry rather
than followed along cell edges, so it runs at whatever angle the sun makes
instead of as a staircase. `0` draws on cell edges, which is what every version
before [D79](decisions.md) did. `--shadow-datum` is where ground is taken to be
beyond the survey, and
`--shadow-storey` is the storey the fills are drawn on, which is the site plan
rather than a datum storey: on this project storey 0 is `AHD` and GROUND is 6.

**Three lines of the output are worth reading every time.**

*`draped onto N terrain and M building triangles; X% ... left undrawn`* — the
share of the grid with no survey under it, which is drawn nowhere. A large
share is not an error, but it is how much of the sheet is missing.

*`drawing frame: rotated ... checked against N elements (typical miss ...)`* —
under a metre is bounding-box noise. A warning here means the fills are not on
the model, and nothing about the sheet will show it.

*`N solid(s) match no --shadow-source ... and cast nothing`* — listed by layer.
Interior fabric belongs in that list; a *context* layer in it is a legend row
that will be missing from the sheet.

**What will still be wrong, and only the model can fix it.** A massing that is
both future context and a scenario is tested against itself and reads as
nothing. An approved-but-unbuilt tower counted among the existing neighbours
dominates the baseline and absorbs the site's own shadow. Both are a view
showing more than its name says.

## Sun views

The solar penetration diagram: the model seen from the sun, so every pane the
sun reaches is a pane you can see. The office makes it by aiming the 3D window
by hand for each hour, which lands within a few tenths of a degree; this aims
it exactly, and each view carries Archicad's own sun for its instant. Needs
the Loriini add-on beside Tapir -- see [addon.md](addon.md) -- because the
projection is the one thing Tapir has no command for.

**Once per project.** Nothing. The override, the renovation filter and the
layer combination it starts from are all read off the project.

**Every run.** Click a floor plan tab first; the command refuses to move the
database under another window, because Archicad then refuses the projection.

```
sun-study sun-views --port 19724 --pen-set "00 FA Pens"
```

Or tick **Sun views** in the Loriini window, which has the same settings
on its own tab and runs this command.

What it makes, all under the tool's prefix:

| | |
|---|---|
| `Sun View \| Sun Views` | one view of the 3D window per hour, 9am to 3pm on the assessment day, aimed along the sun |
| `Sun View \| Sun View 21 Jun 09:00` ... | seven 3D Documents in the Project Map, each with its own projection and sun |
| `Sun View \| Sun View Documents` | a view of each document at 1:500 |
| `Sun View \| Sun Views 09:00-12:00`, `13:00-15:00` layouts | the documents on two sheets, a morning and an afternoon, on one grid (`--sheets two`) |
| `Sun View \| Sun Views` layer combination | `--base-combination`, or the plan as it stands, with every zone-carrying layer hidden |

Every view is pinned to the planned renovation filter, and to the graphic
override, model view options and pen set given -- none of them by default
(D156). Each of those is an option if a project differs; the date and hours come
from the ruleset's assessment window.

The drawings are placed by Tapir and then arranged by the add-on: a grid of
equal cells that keeps clear of the master's title block, each drawing's
origin at the centre of its cell and its frame clipped to the cell, so each
is a window around the building rather than the whole site. The content fills
the frame once Archicad has regenerated it, which happens when the layout is
next opened. `--scale`,
`--sheets`, `--title-block-mm` and `--title-foot-mm` change the size, the split and the strip
kept clear.

Two things to know. **Save before closing**: views, documents and combinations
made through the API are ordinary project changes, and an unsaved close loses
them. And **nothing here can be deleted or re-aimed by the tool** -- a second
run keeps what is already there under its names and fills only the gaps, so
to redo an hour, delete its view and document in the Navigator first.

## The sheets

Every solar tool deals its drawings onto layouts the same three ways, and
the choice is one word: `--sheets one`, `two` or `each` on `archicad-run`,
`massing`, `shadows` and `sun-views`, or the **Sheets** box in the
window's General tab, which sends the one choice to all four.

| mode | what it makes |
|---|---|
| `one` | every drawing of a set on one layout |
| `two` | the first half on one layout, the rest on a second, both on the same grid: seven is four and three with one cell empty, nine (8am to 4pm) is five and four |
| `each` | a layout per drawing, at full size |

The set is the instants of one tool: a day of shadow diagrams, the sun
views, the apartment plans at their times, each storey's communal plans
by the hour. Sheets are named for what is on them -- `Sun Views
09:00-12:00`, `Shadow Diagrams - JUNE 21 (2 of 2)`, `Sun Study 15:00` --
and a sheet whose name no longer matches is replaced on the next run.
On a sheet carrying several apartment-plan instants the figures tables
are stacked under a heading each. The command-line defaults are what
each tool did before: `two` for the shadow diagrams and the sun views,
`each` for the apartment plans, `one` for the communal plans.

## COS schedules

`massing --zone-table cos.xlsx` -- **Communal table** in the window's
Communal tab -- writes the schedule each communal open space carries on
its drawing: one table per Zone, headed `L2 COS SOLAR ANALYSIS`, with the
sunlit area and its percentage at every hour of the window, then the
Zone's own area and, with `--zone-hours`, the area reaching that minimum.

A run over several levels reports their *sum* everywhere else -- the
console, `--zone-csv`, the table on each storey's sheet. This is the one
output that splits them back out, by the Zone each sample was cut from,
and the tables add back up to the sum exactly.

On a day other than midwinter the day goes into the file name, so the
window's one-job-per-day runs leave one workbook each.

### The schedule on the COS sheet

`massing --zone-hourly --zone-schedule "Areas COS solar"` -- **Communal
schedule** in the window's Communal card -- puts the project's own schedule
on the hourly sheets in place of the drawn table, so the figures on the sheet
are Archicad's and stay live:

| Column | Where it comes from |
|---|---|
| Layer | the hour's layer, `Solar \| Sun Study Communal 09:00` -- sorts the rows |
| Time | `9 AM`, written onto every sunlit fill of the hour |
| Area | Archicad's own, summed over the fills (Σ in the scheme) |
| Percentage | `68.8%`, the hour's share, written onto the same fills |

The scheme lists Fills whose Element ID contains `in sun at`, on the storey
the sheet shows. Time and Percentage are **IFC properties** in the set
`Solar Analysis`: Archicad will not classify a Fill, so a custom property
cannot reach one, but an IFC property can, and that is also where a value
typed into a schedule cell lands. Every fill of an hour carries the same two
values, which is what lets the schedule merge them into one row.

Archicad's API cannot make or edit a schedule, so the scheme has to be in the
project: the office template carries it, and a project made from anything
else imports it once (Scheme Settings > Import). The run looks it up by name,
places the View Map's view of it by its top-left corner in the column beside
the title block, and deals the plans clear of that column. It goes on with
the plans, before the save, so a Teamwork project that refuses to save still
gets it.

The drawn table goes on instead, and the run says why, when the project has
no schedule by that name, when the values would not all land, and on
Archicad 29 and 30, which give an add-on no way to store an IFC property.

## The day

Every solar tool runs on the ruleset's day, 21 June, unless told
otherwise. `--date winter|equinox|summer` (or any `MM-DD`) on `run`,
`massing`, `archicad-run` and `sun-views` -- the **Day** box in the
window's General tab -- runs the same study on 21 September or 21
December. The figures are then not the ADG's criterion, and the run says
so in yellow; every layer, view, sheet and property it makes carries the
day (`Solar | Solar Analysis 21 Dec.Results`, the property group `Solar
Analysis 21 Dec`), so it stands beside the midwinter set rather than over
it. The shadow diagram keeps its own list of days (`--shadow-date`, all
three by default) and takes the same words.

## The angle off a wall

A wall counts as in sun only where the sun stands more than 5 degrees off
it, measured in plan -- the ruleset's `min_sun_angle_deg`, D199. The ADG
names no angle; 5 is the convention solar access studies use, because sun
along a wall does not get past a window's reveal. `--min-sun-angle 0` on
`run`, `massing` and `archicad-run` -- **Sun on a wall** in the solar
analysis card -- counts the sun until it is parallel to the wall, and the
run says so in yellow. Every result's header names the angle. Floors,
balconies, roofs and the ground are not walls and are lit whenever the sun
is on their side; the shadow plans are geometry and take no angle. It can
decide two hours on an east or west face: an east wall in Sydney at
midwinter loses the sun at 5 degrees about twenty minutes before the sun
goes behind it.

## Two hours or three

The ADG asks for 2 hours of midwinter sun in the Sydney Metropolitan Area
and the Newcastle and Wollongong local government areas, and 3 hours
everywhere else in NSW. `--area other` on `run`, `massing` and
`archicad-run` -- **ADG minimum** in the solar analysis card, 2 hours or 3
hours -- holds the apartments and the facade to the 3 (D209). Communal open
space is 2 hours wherever the site is, and the window does not send the
area to that study.

## Trees

Solar access is measured without vegetation (D10), and a run leaves out
what the model says is vegetation: an element typed so, or an object on a
layer named for trees or planting (D207). The line under the settings says
what was left out and from which layers, or that nothing was recognised --
in which case a tree modelled on some other layer casts a shadow, and the
layer wants renaming or hiding before the export.

## What this still needs

Honest status, so nobody plans around something that does not exist.

**Built** — `--livable-suffix` across windows and doors (D24), layer-based selection of
apartment zones, open-space zones and context (D25), zone-based private open space
gridded on the floor rather than the ceiling, and `archicad-info --properties`.

**Still to build:**

| | |
|---|---|
| Writing the existing `Daylight` property | Needs the exact group and property name from `archicad-info --properties`, run on a project built from the template. Guessing it would create a second column that looks right and drives nothing. |
| Curtain-wall glazing | See question 3 below — no proposal yet |

**Open questions for the practice:**

1. **What does `_L` mean** — living room, or habitable room? (Step 0.)
2. **Will SEPP 65 zones carry unit numbers?** Without them the Archicad schedule still
   works, but exported CSV/JSON cannot be read by a human.
3. **Curtain wall.** In the reference model the facade was 33 curtain walls and 5,553
   members against 219 windows, and the `_L` convention is not used on curtain wall
   panels. Where a living room is glazed by curtain wall rather than a window, there is
   currently no way to mark it.

**Not solvable by convention:** the tool measures geometric direct sunlight. It is not a
daylight, illuminance or energy model, and it does not replace a consultant.

## The sheets panel

The panel down the right of `Loriini.exe` is every layout the ticked studies
will make, dealt the way the **Sheets** row in General deals them -- by the
same `sheet_chunks` the run calls, so seven shadow hours are one thumbnail,
two, or seven as the row says, and the count on the strip is the count of
layouts. A sheet carrying several drawings shows them on the grid the run
will use, with the hour under each and a cell the run leaves empty drawn
empty. Each study is drawn from the fields it really reads: the shadow
diagrams from their own **Days** and **Hours**, the sun views from theirs,
the communal study's hourly set from every whole hour of its window. Point
at a sheet for the sun at every drawing on it. The title block carries the
scale each command places its drawings at, or "to fit" for the site sheet.
The site study's context model and future model are not sheets, so they
are drawn as the geometry -- ground, blocks, site, and the envelopes the
controls allow -- with no paper under them, and are not counted as sheets.
The facade study is the same: it colours the model in bands and makes no
layout, so the panel shows the banded building, one per day.

The hours are rows of buttons rather than boxes to type in: press the hours
a study draws, press the first and last hour of the communal window. A
settings file saved from the typed hours still loads, lights the buttons it
names, and is sent as saved.

The days are a box of their own, **Days studied**, on each page that runs
on a day: Solar analysis, Shadow diagram and Sun views each have one, with
the same three buttons -- midwinter, the equinox, midsummer -- and a
custom-day field for any other date, several with commas between. Each box
is read only by its own page, so the sun views can be lit for the equinox
while the apartments are assessed at midwinter alone. No year is asked:
every sun tool is run for 2024, and the year moves the sun by a fraction
of a degree.

The **Plans** row in Solar analysis says what the plans show, for the
apartments and the communal open space alike, either or both: *Sun at each
hour*, a plan per instant showing where the sun actually falls; and *Hours
on the floor*, the floor gridded and banded by its hours of sun over the
day. The **Apartments** box has a switch of its own, *Hours per apartment*:
each flat filled whole in the band of its hours with the figure written in.
On the command line the three are `--plan-instant`, `--plan-bands` and
`--draw` for `archicad-run`. For the communal plan *Hours on the floor*
sends `--zone-bands` to `massing` and *Sun at each hour* sends
`--zone-hourly`; `--no-zone-bands` with `--zone-hourly` draws the hourly
plans alone and still writes the areas sheet and the CSV.

## Presets

**Save preset…** writes every section -- the ticks, the fields, the open
section -- to a file you name; **Load preset…** reads one back, changing
only what the file names. It is the same JSON that **Save as default** keeps
in `%APPDATA%\Loriini\settings.json`, so one can be copied over the other:
a job's preset sent to the next desk, or a colleague's defaults saved out
as a preset. The open project has the last word after a load, exactly as it
does over the saved defaults -- a layer the project does not carry is
dropped and the log says so. A file that is not a preset is reported in the
log with the reason, not raised.

# The website: the front on the shop and the download

R7 was decided against on 29 September (nothing in selling Loriini needed a
site) and taken up again on 8 October: a practice looking for Loriini needs
one page that says what it makes, what it costs, where the download is, and
the terms and privacy pages Stripe asks a seller to link to. That is all the
site is. Buying still happens on Stripe's own pages, reached by the payment
links; the key still comes from the licence service
([`licence-service.md`](licence-service.md)).

It is a handful of static files and the current build, served by nginx, on
Fly.io beside the licence service, at `https://loriini.app` (and
`www.loriini.app`; the `loriini-site.fly.dev` address keeps working). No
cookies, no analytics, no third-party requests (the font is served from the
site itself), nothing to keep running; the one script moves the front's
birds, inline, talking to nothing.

## What is where

| | |
|---|---|
| `site/index.html` | The front, as the mock-up of 31 October 2026 (D166): the wordmark, large, at the top left, with three tabs beside its top -- How it works, Plans, Sign in -- and the picture the width of the page under it, on white; every page runs the same width, its margins a share of the window. Since D245 the picture shows what Loriini makes, one view after another, drawn in pixels on white as Archicad's 3D window shows a model: software boxes rasterised into a small canvas (three screen pixels a pixel, two on a phone, with a depth buffer) and scaled up whole, every edge where faces meet a black contour pixel. The buildings are Sydney's residential forms, their street fronts to the north: a mid-rise flat building as the Apartment Design Guide shapes it (balconies between blade walls, the top floor set back), a brick podium under a tower set 3 m in from its every edge (the tower upright and 12 to 16 storeys, the camera standing back for it: full-height fins on every face, windows in tall strips, no floor bands), a row of new three-storey townhouses (flat roofs with terraces, the upper floors cantilevered by turns over glazed ground floors), and a contemporary infill block (two flat-roofed volumes, brick and white render, slipped past each other either side of a glazed breezeway, balconies to the north, a roof garden); their walls carry windows by storey and bay. **Seven views** (solar access, site import, solar access plan, site analysis, communal open space, sun's eye, yield), drawn fine as a line drawing, a click or tap apart (the tabs under the picture jump to one; after 11 idle seconds the next comes by itself), the boxes of one view moving to their places in the next: *Solar access*, a residential building in Loriini's sun-hour band colours (from `src/sun_study/archicad/draw.py`), cast live by the pointer: each face takes a warm or cool band by how far it turns to the pointer's sun, and the lawn counts the shadows of six suns either side of it, a day's worth, each shadow a band cooler; *3D plan*, the fourth or fifth storey cut over the floors below it, walls black on top, with furniture, its floors only yellow where the pointer's sun falls through the windows and blue in shade; *Sun's eye*, the camera riding the sun's path, stopping on every hour from 9 to 3, a clock over it; *Site analysis*, a city block of nine lots in zone fills, streets with cars and people moving, the site outlined red and its building in colour; *Yield*, a four-storey podium and a tower 3 m in from its edges landing level by level in four colours (the ground floor, the rest of the podium, the tower, the top floor) while a schedule beside it adds up each part's gross floor area, the FSR and the apartments (above the shops) (a picture unit is 40 m, GFA 85 per cent of the plate, an apartment 90 m²; illustrative figures). Words over the picture name the view and its legend. **The pointer is the sun**, shown only as sparkles in the sun's yellows, never a disc: thick in a round heart and out along eight slowly turning rays, a flickering star (left alone, a larger one crossing the picture); the light comes from it (its bearing from where it stands over the model, its height from how high it is on the picture), and every shadow is a colour, never a darkening: bands in the solar view, blue elsewhere. A drag turns the model. A reader who asks for reduced motion gets the view standing and nothing moving by itself. The foot is one line: the small print with Terms of use on the left, the copyright from the middle. |
| `site/product.html`, `site/learn.html`, `site/download.html`, `site/price.html` | The tabs: what it makes, learn, try, buy (`works.html` sends on to learn). Contact lives in every footer. |
| `site/install.html` | Installing, on a page of its own, apart from the manual (*"instalation should be very separete issue"*): Windows/Mac steps, the key, updating. |
| `site/learn.html`, `site/learn.css`, `site/learn.js`, `site/learn/` | Learn, the manual (20 December 2026): one page, a contents column that follows the reader, a search box over every heading, setting, film step, part of the window and troubleshooting question (read from the page itself, so it never falls behind it; `#q=words` opens it with a search), it opens on the window itself, a tour with spots over `out/window-general.webp` (Sami: *"what i want at first to explain the program structure and layout"*; no step numbers anywhere, *"keep it simple"*), and the office tutorials of 14 to 18 December re-cut without captions, the licence line painted out as the original cuts did (`site/learn/*.mp4`, 1600 x 900, with a poster each). Each film's steps sit beside it as its chapters: a click seeks, the playing step is marked, films play silent while on screen unless paused. Clips of the three-volume sample say "Building design: Max Mohl" under them, never in the picture. Bump `?v=` on a film's src and poster when it is replaced. |
| `site/terms.html`, `site/privacy.html` | The licence terms and the privacy note, **drafts for a lawyer's hour** (licence-model.md §7). |
| `site/style.css` | The one stylesheet. One typeface in two weights (400, 600) and three sizes (`--s`, `--m`, `--l`) and nothing else; thin 1px lines, flat buttons, a white page. |
| `site/fonts/` | Inter, regular and semibold, Latin and Latin Extended, self-hosted, with its licence (SIL OFL 1.1). |
| `site/favicon.ico`, `site/icon-*.png`, `site/apple-touch-icon.png` | The application icon, the lorikeet over the black L on its orange tile (D151), written by `scripts/make_icon.py`. `icon-52.png`, the mark at double density, is not shown in the top bar, which carries the wordmark alone, as the front does (D173). |
| `site/wordmark.png` | The wordmark, the same file the program's tool bar wears (`assets/loriini-wordmark.png`, D165, D171, D173), large on the front and small in every other page's top bar where the name was written: the logo as supplied, letter for letter -- its own pixels, the edges taken at sub-pixel precision and the whole set at twice its size, with the L cut to the x-height and, over the three i's, a round dot, a square one and a round one, as drawn -- black on nothing. Not set in any font: the faces tried (D165, D168, D169) had the logo's widths but not its letters. |
| `site/lorikeet-sheet.png` | Not shown since D245, kept for the birds' return. Every pose of the front's birds on one sheet, at the bird's own pixels, shown at two picture units a pixel, facing right and mirrored for a bird going left: the perched bird, the six frames of the take-off from the crouch to the climb, the seven of the landing from the approach to the fold, and the nineteen of the turn from the perched bird to its mirror image (the turn back is the same frames reversed, so the page plays these, mirrored or not, for either turn). Written by `scripts/make_lorikeet_sheet.py` from `assets/lorikeet/` -- the perched drawing and the three animations supplied -- which also writes the page's table of where each cell is, where the artist placed it relative to the perched bird, and how long it holds. The page reads the sheet's pixels back for the birds' shadows, so the sheet is served from the site's own origin. Run the script when the artwork changes. |
| `site/demo-makes.mp4`, `site/demo-makes.png` | The animation on *What it makes* and its poster, from the engine's own run on the sample building; `site/demo.mp4` and `site/demo-poster.png`, the recording on *How it works*, once cut. See "The demo videos" below. |
| `site/promo.mp4`, `site/promo-poster.png` | The promo and its poster, on the front page under the picture. See "The demo videos" below. |
| `site/download/` | The current builds' zips, `Loriini_Win.zip` and `Loriini_Mac.zip`, put there at deploy time and never committed. nginx answers the Windows build's old name, `Loriini_AC26_Win.zip`, with a redirect to it, because that address is in the licence service's recall notice and in mail already sent. |
| `deploy/site/` | The Dockerfile, nginx's config, and `fly.toml` for the `loriini-site` app. |

## Before it goes live

What on the page was, or still is, a placeholder, each marked with an HTML
comment beside it:

1. ~~The payment links~~ Live since 10 October: Stripe's live payment links,
   made through the API with the product, the prices, the webhook destination
   (`https://licence.loriini.app/v1/stripe`) and the customer portal.
2. ~~The company's details~~ Filled in on 8 October: Žofia Kosová, trading as
   Loriini.app, IČO 19785283, DIČ CZ0154024321, as on the Stripe account.
3. **The prices** are the placeholders from licence-model.md §8, A$75 a seat
   a month and A$750 a year; change them with the Stripe prices.
4. ~~Sign in~~ Wired on 5 December 2026 (D235): the line under the prices
   and the clause in the terms go to the Stripe customer portal, where a
   subscriber changes the card and the seats, or cancels, and
   `loriini.app/manage` (with `/cancel`) goes on to it with a 302. Since
   20 December 2026 (D249) *Sign in* on every page is the account page,
   `site/account.html` at `loriini.app/account`, where a customer signs up
   or signs in with a password (D250), starts a trial or subscribes, and
   which links the portal by the same address. `account.html#try` and
   `#buy` open it with the trial's or the price's conditions over the form. The
   address in those places (`site/account.html`,
   `site/price.html` twice, `site/terms.html` and `deploy/site/default.conf`)
   is Stripe's own login link, `https://billing.stripe.com/p/login/5kQ4gz2Axh1L9EM6Okffy00`,
   put in on 12 December 2026 (Settings > Billing > Customer portal >
   *Portal link*; licence-service.md, "Stripe", step 4). If Stripe ever
   gives a new one, change all five; `tests/unit/test_site_portal.py` holds
   the four files to one address, and the *Website* workflow refuses to
   deploy while the old placeholder `REPLACE_WITH_THE_LOGIN_LINK` is there,
   then checks after a deploy that `/manage` goes on to Stripe and that
   `/account` serves the account page.

And the two drafts want a lawyer's hour before a practice is asked to accept
them.

## Deploying it

The *Website* workflow (`.github/workflows/site.yml`) puts the site up: it
runs itself on a push to `windows` that touches `site/`, `deploy/site/` or
itself, again whenever an *Archicad add-on* or *Archicad add-on (macOS)*
build on `windows` completes (so the download is the newest build as soon
as there is one, D172, D175), and from the Actions tab (*Run workflow*)
for anything else. It takes the current builds -- the `Loriini_Win`
artifact of the newest successful *Archicad add-on* run on `windows` and
the `Loriini_Mac` artifact of the newest successful *Archicad add-on
(macOS)* run there, each the program and one add-on per Archicad version
with the install note and the licence, or of the runs named when it is
started by hand. The Windows one it puts at `site/download/Loriini_Win.zip`
as GitHub serves it. The Mac one GitHub serves as a zip holding
`Loriini_Mac.zip`, ditto's zip of the folder, which keeps the program's
links and execute bits (macos.md); that inner zip it puts at
`site/download/Loriini_Mac.zip`. It writes each file's own facts in its
box under *Download* on the page with `scripts/site_download.py`, and
each build's version in `site/latest.json`, deploys with flyctl on Fly's
builder, checks the site serves both zips at the deployed sizes and the
`latest.json` it wrote, and, with the admin token at hand, tells the
licence service where the download page is. It needs one repository secret,
`FLY_API_TOKEN`, a deploy token for the app:

```
fly tokens create deploy -a loriini-site
```

By hand, from the repository's root, signed in to Fly: download each
artifact from its run's page, take `Loriini_Mac.zip` out of the Mac one,
then

```
python3 scripts/site_download.py site/download/Loriini_Win.zip
python3 scripts/site_download.py site/download/Loriini_Mac.zip
fly deploy . --config deploy/site/fly.toml --dockerfile deploy/site/Dockerfile --ha=false
```

The script reads the version, the day it was built and the Archicad
versions out of the zip's own install note and add-ons -- on a Mac, which
Macs as well, from the note's own line -- and the size and SHA-256 of the
file, and writes them in that build's box on the page, the other box
untouched; nothing about a build is typed by hand. It writes the build's
version into `site/latest.json` the same way, the other platform's entry
untouched. That file is how the program learns a newer version is out
(`sun_study.updates`, D198): it asks for `https://loriini.app/latest.json`
once a day, and when the version for its platform is higher than its own,
the window says so as it closes and names the new version in its menu.
Only a higher number counts, so a new version reaches people when
`__version__` goes up and the two builds are put on the site; builds of
the same number come and go without a word. The page in the
repository carries the figures of the build last put on it that way,
which is what a deploy from a checkout serves; the workflow writes the figures of the build it fetches and does
not commit them, so after a deploy from the Actions tab the page's figures
in the repository are a build behind until someone runs the script and
commits.

The first deploy made the app with `fly apps create loriini-site`. The
domain, `loriini.app`, is at Namecheap: A and AAAA records for `@` and `www`
point at the site's Fly addresses (`fly ips list --app loriini-site`), and
`licence` at the licence service's, with certificates from `fly certs add`.
The mailbox the keys come from, `sami@loriini.app`, is Namecheap's Private
Email (`mail.privateemail.com`, port 587, STARTTLS), set on the service with
`fly secrets set`.

Once the site serves the builds, tell the licence service where the
download page is, so a recall's notice can point there -- the page rather
than one platform's zip, now that there are two; the Windows zip's old
address, in notices already sent, still redirects. The workflow does this
itself when the `LORIINI_ADMIN_TOKEN` secret is set:

```
uv run python scripts/licence.py set download=https://loriini.app/download
```

## What it costs

A shared machine that stops when idle, started by the next visitor: cents a
month. The two downloads, some 190 MB, are inside the image, so a visitor's
download comes from the machine in Singapore through Fly's edge.

The site ran in Sydney until Fly closed that region to new machines in
December 2026 (its 2027 region consolidation keeps six regions, Singapore
the nearest). A deploy then failed for good, since every deploy relaunches
the machine, and the site went down with it. The workflow now destroys any
machine outside `primary_region` before it deploys, so the deploy makes a
fresh one there; by hand it is the same:

```
fly machines list -a loriini-site
fly machine destroy <id> -a loriini-site --force
```

## The demo videos

Two, made two ways (D190), and nothing in either is drawn by hand or
generated: the one is the engine's own run, the other the real window.

**What it makes: the animation.** `site/demo-makes.mp4`, fifteen seconds
at the head of the *What it makes* page, with `site/demo-makes.png` as its
poster: the sample building the repository is allowed to show, the sun
swept over it from 09:00 to 15:00 on 21 June, every face of the model
banded by its hours of sun, the ground grid the rays were cast from, and
the four apartments assessed. Three things make it:

| | |
|---|---|
| `scripts/demo_fixture.py` | Runs the engine on `tests/fixtures/sample_building.ifc` -- the massing study and the apartment study, as the command line runs them -- and writes `assets/demo/fixture.js`: the geometry; the skin of cells the model bands are drawn with, each with whether it saw the sun at each instant; the ground grid the same way; the sun's direction; each apartment's lit share instant by instant; the bands and the verdict. Committed, so the site deploys from a checkout. |
| `assets/demo/makes.html` | Draws that file: one SVG, built in painter's order from the north-east and recoloured by the clock, beside the table and the legend. `demo.seek(t)` puts it at any moment, which is how it is filmed; opened in a browser it plays once and rests on the verdict. |
| `scripts/demo_render.py` | Opens the page in a headless Chromium -- Playwright, the `demo` dependency group -- photographs it thirty times a second, and has ffmpeg make the video and the poster. `uv run --group demo playwright install chromium` once, or `--chromium` (or `LORIINI_CHROMIUM`) naming one the machine has. |

**How it works: the screen recording.** `site/demo.mp4`, cut by
`scripts/demo_cut.py` from raw clips in `assets/demo/captures/` (not
committed) as `assets/demo/works.yaml` says: which clip, from when to when,
how much faster than life, what the caption along its foot says, which
part of the frame. The clips come from two scripts:

- `scripts/demo_capture_window.py`, on any machine: the real window over a
  fake project -- the lists the window's tests feed it -- and a fake run
  that says what a run says, a line at a time, under the progress bar. It
  opens Site analysis, types an address, switches the panels on, presses
  Run and waits for Done, while ffmpeg records the window. On Linux it
  starts an Xvfb of its own, with Inter from `assets/fonts` served to it,
  so a runner can make the clip; on Windows it records the window off the
  screen, which is the window as the office sees it, and the one to
  publish. Needs a Python with tkinter (`.venv*` in `.gitignore`) and
  ffmpeg.
- `scripts/demo_capture_archicad.py`, on a workstation with Archicad open
  and the add-on loaded, the one part the cloud cannot make: for each
  study, ffmpeg records the screen while the study runs exactly as the
  command line runs it, then rests on the result. Minutes long; the cut
  list shows them faster. Its first run is also the manual checklist in
  `docs/archicad.md`.

**The copy, revised for selling (20 December 2026).** Sami asked for the
site read *"as the art director and marketing specialist. so the relevant
marketing is at the top. also be aware of AI language. make the text sound
natural"*. The front says what Loriini is in words, under the picture and
before the film (`section.say`: a heading, two sentences, Try and See what
it makes). Each page opens on what the visitor gains (fast, easy, time
saved), not on how it is built; file names, protocols and install detail
are off the pages. Try and Learn and What it makes end on the same two
buttons. The line about whom it was made for is gone from About us and
from every footer (*"not really the story we want to tell"*): the footer
says only who makes it.

**The front, built out (20 December 2026).** Sami: *"please look to the
similar projects, think big."* Archistar, TestFit and Giraffe all run the
same order down their front pages: a headline and what to do, proof, the
old way against the new, a block per feature with a film, three steps, the
audiences, questions, a closing call. The front now follows it with what
Loriini can honestly show (`section.more`): the old way beside the new,
five studies each with one clip from `site/clips/` and a link to its
sheets on the Product page, the three steps, seven questions, and the two
buttons again. No customer logos, quotes or counts: there are none to show
yet, and none are made up.

**The tabs, after Graphisoft's (20 December 2026).** Sami: *"if you look
to archicad, i think it should be somewhat similar in categories. buy,
try, about us to gain trust"*, then *"learn"*. Every page, the front too,
now carries: Product (`product.html`; the tab was "What it makes" and the file `makes.html` until Sami renamed both on 20 December, and `makes.html` sends on), Learn (`learn.html`: three plain steps, the time it saves, help;
not the technical install detail, which the download's own note carries:
*"no admin rights - these statements are not really important ... fast
easy analysis tool. saving time"*), About us
(`about.html`: who makes it, why, how it treats a project, the prototype
notice in plain words, who the vendor is, contact; only facts this site
already stated), then Try (`download.html`) and Buy, plain links like the rest (boxes round them were tried and taken off: *"too many different type styles"*)
(`price.html`), and Sign in (the Stripe portal). `works.html` only sends
on to `learn.html`. The price page keeps how seats are counted. No page
has a small label with the three squares above its heading any more
(*"header, dont use it anywhere"*). The demo video block that was commented
out on `works.html` went with the page; `scripts/demo_cut.py` still cuts it.
About us was taken out again the same day (*"remove about us section"*): the tab
is gone from every page and `about.html` only sends on to the front page.

The video block that was on `works.html` stayed commented out until the Archicad
clips are recorded and the cut committed; the cut list already names them,
and `--skip-missing` cuts the demo of what there is meanwhile.

**What it makes: the page (19 December 2026).** One block per study --
site from an address, solar analysis, shadow diagrams, sun views, yield,
your sheets, ask Claude -- because the page is to *"show real examples and
present all options in more detailed way ... be clear that everything is
quick and customazible"*. A block holds, in this order: screenshots of the
Loriini window and of Archicad beside the output sheets themselves
(`site/out/*.webp`, the sheets rendered from their vector PDFs; an image
with a `-full` twin opens the whole sheet); a reel of clips
(`site/clips/NAME.mp4` with `NAME.jpg` as its poster: 1280 x 720, silent,
a few seconds, a few hundred kilobytes, cut from the screen takes with no
caption on them); and one short line of what is yours to change and what
you are left with. The page sells, it is not the manual: a table of the
window's tiles and then a list of options were both tried and cut
(*"keep it please more brief and promotional"*).
The apartment building in the examples carries no design credit: the
credit to Max Mohl that stood at the foot of the page was wrong for this
building and was removed on 20 December (his design is another sample, not
shown on this page). The shadow layouts show each envelope in its own legend colour with no
terrain edge; the two height envelopes there are test masses, and the
caption says so. The clips load only when they come into view, play as loops with nothing
to press and stop when they leave it; images are `loading="lazy"`. No
subtitles on anything, no small label above a heading, and the black site
analysis drawing is not shown (Sami, the same day). The stills are of two kinds
only, each under its own heading -- *the software* (the Loriini window, and
Archicad where the result is a model) and *the layouts* (the drawing whole,
on white, every one in a frame of the same shape) -- with nothing written
onto an image in the edit, and a window's rounded corners white (*"its a
bit of chaos ... unite the outputs ... the software and the layout. no more
added texts in images"*). The old fifteen-second
animation (`demo-makes.mp4`) is no longer on the page.

**The front page: the promo.** `site/promo.mp4`, with `site/promo-poster.png`
as its poster, on the front page, under the picture (19 December 2026): sixty-two
seconds in hard cuts under big green subtitles, built round the address
(*"you type address and you get whole site geometry, almost instantly, the
same with the analysis ... from one address all you need"*). It opens on
Archicad and the window side by side, then the address typed in, the
neighbourhood turning in 3D, the context analysis, the site analysis and the
planning controls zoomed into inside Archicad, the drawing styles, the yield
as a spreadsheet, sun hours per apartment and on the facade, the communal
open space hour by hour, shadow diagrams for two schemes, the views from the
sun at any time of day, a second project turning in 3D with its
overshadowing and its views from the sun, three questions asked of Claude,
and the wordmark with the lorikeet landing on the L at the end. Cut outside the repository by one script from captures of the real
window and Archicad on the sample building and a Sydney address (the build
script and its sources are kept with the project's files, `promo_v17_build.py`),
then scaled to 1280 x 720 for the site, about 5.9 MB.

There are two cuts of it, the same pictures at two paces (*"one slower for
web, and one like you have for social media"*, 20 December): the site's holds
every still twice as long as the thirty-eight second cut for social media,
which is not in the repository.

No text in it sits in a pill or on a plate (*"no text there should be in
pill"*), and none has a white edge round it (*"anywhere. no white outline to
text"*, 20 December): the hours are plain dark type, top left, and the shadow
shots carry no scheme names (*"for shadow dont write there scheme A and
B"*).

**The building stays put in the views from the sun.** Each view is a capture
from a different sun position, and the cut used to crop each one round the
middle of its yellow windows, so the building sat somewhere else at every
hour (*"is it possible to keep the building on the same spot?"*, 20
December). Now the building's own outline is found in each capture and the
crop is centred on it, so it holds one place while the hour and the angle
change; the crop is never pushed back inside the capture, which is what would
move it. The Product page's clip of the same views is cut the same way.

**No designer's credit on the sample building.** The cuts of 19 and 20
December credited the apartment building of the sample, *"Building design:
Max Mohl"*. That was wrong: the sample building is not his (*"this building
is not by max mohl! please remove it"*, 20 December), and the credit came
off every shot of it, the video's description and the Product page. His
building is another project, three volumes, filmed separately; only shots of
that building may carry his name, and never an end card. The cut of 20
December (evening) shows that project under *"On any project."*: the model
turning, its overshadowing at 9 am, 12 pm and 3 pm with the sheet's own
legend, and its views from the sun. Those three shots carry the credit, on
every frame, and no other shot does (*"be sure the max mohl is written only
with right building"*); a script checks every frame of a cut for it
(`promo_creditcheck.py`, with the build script).

**The whole Archicad window, or none of it.** The sheets used to be shown in
a crop of the Archicad window that kept the toolbox and lost the toolbar
(*"you can see the left panel of archicad but not the top one ... so you can
see whole archicad window? or none of archicad"*, 20 December). Every sheet
shot now shows the whole window on the grey ground; the turning models and
the close drawings show no Archicad at all.

**The yield is a spreadsheet.** The yield shot, and the first answer in the
Claude beat, is the workbook Loriini writes (`Preliminary Yield
Analysis.xlsx`) for the sample, open in Numbers, the whole window (*"some
sheet loking program like excell"*, *"we can produce whole sheet with
numbers"*).

**Any time of day.** The views from the sun step through 9 am, 10:15, 11:30,
12 pm, 1:15, 1:30, 2:45 and 3 pm (*"show you are awailible to show what ever
time 1:30 or 1:15"*).

**Hours on white.** With no edge round the type, an hour does not read on a
dark shadow, so on the shadow plans the drawing stands square at the right
and the hour on the white paper beside it.

The views from the sun are Archicad's white model with the living rooms'
glazing yellow, as the analysis shows them (*"white building graphic overrite
with couple yellow windows visible"*). The sample file has no override
combination for it, so each hour is two captures of one 3D view from that
hour's sun: the *White Model* 3D style, and the same camera with the
living-room windows highlighted yellow through the add-on's
`HighlightElements`; the yellow of the second is laid on the first.

What else is drawn in the edit and not by Loriini: the subtitles, the hours,
the blue outline round the proposal's shadow, the percentages beside the
communal open space, and the Claude composer, which is a drawn likeness with
real results behind it; the second scheme is a test mass.

It plays as an animation, not a player: no controls or timeline, silent,
looping (*"not actual video player ... going in loop like an animation"*); a
reader who asks for less motion sees the poster. **Its link carries a
version**, `promo.mp4?v=17`, and so does the poster's: the server lets a
browser keep an `.mp4` for a day (`deploy/site/default.conf`), so a new cut
under the old address looks unchanged to anyone who saw the old one that day
(the end card's credit was still seen a day after it had been taken off).
Raise the number with every new cut.

Both videos are H.264 at 1280 x 720, a megabyte or so, muted, served from
the site itself like everything on it: no third-party request. The
animation plays itself and loops; a reader who asks for less motion gets
its poster and a play button. The recording plays when asked.

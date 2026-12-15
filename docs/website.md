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
| `site/index.html` | The front, made loud on 15 December 2026 (D240, after D166 to D174): black, the picture the width of the window and most of its height, the tabs in a white box over its top left and Sign in as a lime button over its top right, the wordmark large and white over the picture's foot with a line of what Loriini is above it and chips of what it makes under it (under the picture on a narrow screen), a lime band of what it makes running by, then *the flock*, and the one line of small print. The picture is one SVG with a small canvas behind it, everything but the buildings and the birds drawn cell by cell, eight picture units a cell, and scaled up whole: the sky a stepped, dithered gradient in the hour's colours (pink sunrise, electric noon, magenta and red sunset), the sun and its three shimmering bands of glow, a short night after each day with stars, and the ground with the day's sun-hours map (violet in the shade through blue, teal and yellow to orange in the open, five flat steps) and the hour's shadows of the buildings and the birds. The Sydney skyline, one outline a building as traced from the mock-up, each building in one of the lorikeet's colours with a grid of windows, dark by day, some lit at night, all lit under the pointer. **The way in:** the city builds itself from the ground up, brick by brick (a cell a brick, each dropping into place), building after building in a shuffled order, the sun rising behind it, the shadows and the sun-hours map growing as the buildings stand; then the birds fly in from the edges to the end roofs that can be seen. **After:** every 7 to 12 seconds one building with no bird on it comes down top first, its bricks thrown off as sparks, and is built again in another colour; a tap on a building does the same, and *Build it again* rebuilds the city. **The cursor is the sun** (the pointer is hidden over the picture on a mouse), at night too; it leaves a short trail of pixels, a tap elsewhere throws a burst of them and sends the nearer sitting bird to the roof nearest it. The birds fly, turn and land as before (the sheet of poses, D166, D170), only to roofs that are standing and can be seen, and as often as not take a new colourway as they land. *The flock* is the lorikeet in eight colourways (Rainbow, Sherbet, Acid, Ultraviolet, Lagoon, Ember, Ghost, Negative: hue turns, saturation and an inversion of the artist's bird, by CSS filters on the buttons and SVG colour matrices on the picture's birds); picking one dresses both birds in it and they keep it. A reader who asks for reduced motion gets the city standing, no night, the birds perched, the glow still, no ticker or stripe animation; the pointer may still take the sun. |
| `site/makes.html`, `site/works.html`, `site/price.html`, `site/download.html` | The tabs: what it makes, how it works, price, download. Contact lives in every footer. |
| `site/terms.html`, `site/privacy.html` | The licence terms and the privacy note, **drafts for a lawyer's hour** (licence-model.md §7). |
| `site/style.css` | The one stylesheet. Inter in two weights (400, 600) and three sizes (`--s`, `--m`, `--l`), and the system's own monospace (no font fetched) in small capitals for tabs, chips, labels and buttons. Since D240: a stripe of the lorikeet's colours along the top of every page, the tabs in a box, kickers and chips with a coloured pixel, acid-lime buttons with a hard black shadow that press in, cards that take their colour under the pointer, and the front in black. The flock's sprite size (`3216px 130px`, the sheet at twice its pixels) is written here: change it if `scripts/make_lorikeet_sheet.py` changes the sheet's size. |
| `site/fonts/` | Inter, regular and semibold, Latin and Latin Extended, self-hosted, with its licence (SIL OFL 1.1). |
| `site/favicon.ico`, `site/icon-*.png`, `site/apple-touch-icon.png` | The application icon, the lorikeet over the black L on its orange tile (D151), written by `scripts/make_icon.py`. `icon-52.png`, the mark at double density, is not shown in the top bar, which carries the wordmark alone, as the front does (D173). |
| `site/wordmark.png` | The wordmark, the same file the program's tool bar wears (`assets/loriini-wordmark.png`, D165, D171, D173), large on the front and small in every other page's top bar where the name was written: the logo as supplied, letter for letter -- its own pixels, the edges taken at sub-pixel precision and the whole set at twice its size, with the L cut to the x-height and, over the three i's, a round dot, a square one and a round one, as drawn -- black on nothing. Not set in any font: the faces tried (D165, D168, D169) had the logo's widths but not its letters. |
| `site/lorikeet-sheet.png` | Every pose of the front's birds on one sheet, at the bird's own pixels, shown at two picture units a pixel, facing right and mirrored for a bird going left: the perched bird, the six frames of the take-off from the crouch to the climb, the seven of the landing from the approach to the fold, and the nineteen of the turn from the perched bird to its mirror image (the turn back is the same frames reversed, so the page plays these, mirrored or not, for either turn). Written by `scripts/make_lorikeet_sheet.py` from `assets/lorikeet/` -- the perched drawing and the three animations supplied -- which also writes the page's table of where each cell is, where the artist placed it relative to the perched bird, and how long it holds. The page reads the sheet's pixels back for the birds' shadows, so the sheet is served from the site's own origin. Run the script when the artwork changes. |
| `site/demo-makes.mp4`, `site/demo-makes.png` | The animation on *What it makes* and its poster, from the engine's own run on the sample building; `site/demo.mp4` and `site/demo-poster.png`, the recording on *How it works*, once cut. See "The demo videos" below. |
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
4. ~~Sign in~~ Wired on 5 December 2026 (D235): Sign in on the front, the
   line under the prices and the clause in the terms all go to the Stripe
   customer portal, where a subscriber changes the card and the seats, or
   cancels, and `loriini.app/account` (with `/manage` and `/cancel`) goes on
   to it with a 302. The address in those five places (`site/index.html`,
   `site/price.html` twice, `site/terms.html` and `deploy/site/default.conf`)
   is Stripe's own login link, `https://billing.stripe.com/p/login/5kQ4gz2Axh1L9EM6Okffy00`,
   put in on 12 December 2026 (Settings > Billing > Customer portal >
   *Portal link*; licence-service.md, "Stripe", step 4). If Stripe ever
   gives a new one, change all five; `tests/unit/test_site_portal.py` holds
   the four files to one address, and the *Website* workflow refuses to
   deploy while the old placeholder `REPLACE_WITH_THE_LOGIN_LINK` is there,
   then checks after a deploy that `/account` goes on to Stripe.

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

The video block on `works.html` stays commented out until the Archicad
clips are recorded and the cut committed; the cut list already names them,
and `--skip-missing` cuts the demo of what there is meanwhile.

Both videos are H.264 at 1280 x 720, a megabyte or so, muted, served from
the site itself like everything on it: no third-party request. The
animation plays itself and loops; a reader who asks for less motion gets
its poster and a play button. The recording plays when asked.

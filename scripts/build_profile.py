#!/usr/bin/env python3
"""Build the animated graphics and the live sections of the profile README.

Writes profile/typing-*.svg, profile/quest-*.svg and profile/trophy-*.svg, then
rewrites the text between the "trophies" and "activity" markers in README.md.

Needs only the Python standard library. Reads public GitHub data, with
GITHUB_TOKEN in the environment (the daily workflow provides it).
To change what the page says, edit the settings below.
"""
import base64
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

# ---------------------------------------------------------------- settings

USER = os.environ.get("GITHUB_USER", "wahyuukyuun05")
WIB = timezone(timedelta(hours=7))

PHRASES = [
    "Android apps and utilities",
    "Embedded hardware and networking",
    "Game localization, English to Indonesian",
]

# Keep each feature under about 44 characters so that it fits the card.
QUESTS = [
    {
        "repo": "xdown",
        "about": "Android media downloader",
        "stack": "Kotlin, yt-dlp, FFmpeg",
        "features": [
            "Saves video and MP3 from X, YouTube, TikTok",
            "Queues links and keeps going in background",
            "Hides private downloads in its own vault",
        ],
        "look": "dark",
    },
    {
        "repo": "WhySound",
        "about": "Android music player",
        "stack": "Flutter, Riverpod, mpv",
        "features": [
            "18-band equalizer with preamp",
            "Synced lyrics over ambient backgrounds",
            "YouTube Music library sync",
        ],
        "look": "light",
    },
]

# key, label, counts that earn bronze, silver and gold.
# A trophy stays off the page until its bronze count is reached.
TROPHIES = [
    ("contributions", "Contributions", (1, 500, 1000)),
    ("repos", "Public repos", (1, 5, 15)),
    ("releases", "Releases", (1, 5, 15)),
    ("prs", "Pull requests", (1, 10, 50)),
    ("stars", "Stars", (1, 10, 50)),
]

ACTIVITY_ITEMS = 4
ACTIVITY_PER_REPO = 3

# ------------------------------------------------------------------- paths

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "profile"
README = ROOT / "README.md"
# Outlines of Grenze SemiBold (see GRENZE-OFL.txt), 1000 units per em, as
# {character: [advance, path]}. SVGs in a README cannot load web fonts.
GLYPHS = json.loads((Path(__file__).parent / "glyphs.json").read_text())

SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
STILL = "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"

# ------------------------------------------------------------- GitHub data


def request(path, body=None):
    req = urllib.request.Request(
        "https://api.github.com/" + path,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "User-Agent": "profile-readme",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res)


def when(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def day(moment):
    local = moment.astimezone(WIB)
    return f"{local.day} {local:%b %Y}"


def pubspec_version(repo):
    """Version of a Flutter app that has no GitHub release yet, or None."""
    try:
        file = request(f"repos/{USER}/{repo}/contents/pubspec.yaml")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise
    text = base64.b64decode(file["content"]).decode()
    found = re.search(r"^version:\s*(\d+\.\d+)(\.\d+)?", text, re.M)
    if not found:
        return None
    patch = found[2] if found[2] and found[2] != ".0" else ""
    return f"v{found[1]}{patch}"


def collect():
    repos, page = [], 1
    while True:
        batch = request(f"users/{USER}/repos?type=owner&per_page=100&page={page}")
        repos += [r for r in batch if not r["private"]]
        if len(batch) < 100:
            break
        page += 1
    own = [r for r in repos if not r["fork"]]

    releases, events = {}, []
    for repo in own:
        name = repo["name"]
        found = request(f"repos/{USER}/{name}/releases?per_page=100")
        releases[name] = [r for r in found if not r["draft"]]
        if name.lower() == USER.lower():
            continue  # this repository only receives the daily update
        link = repo["html_url"]
        for rel in releases[name]:
            events.append((when(rel["published_at"]), name, link, f"Released {rel['tag_name']}", rel["html_url"]))
        try:
            commits = request(f"repos/{USER}/{name}/commits?per_page=10")
        except urllib.error.HTTPError as err:
            if err.code == 409:  # the repository is still empty
                continue
            raise
        for item in commits:
            bot = (item.get("author") or {}).get("type") == "Bot"
            if bot or len(item["parents"]) > 1:
                continue
            title = item["commit"]["message"].split("\n")[0]
            events.append((when(item["commit"]["committer"]["date"]), name, link, title, item["html_url"]))

    answer = request("graphql", {
        "query": """query($login: String!) { user(login: $login) {
            contributionsCollection { contributionCalendar { totalContributions } }
            pullRequests { totalCount } } }""",
        "variables": {"login": USER},
    })
    if answer.get("errors"):
        raise RuntimeError(f"GraphQL: {answer['errors']}")
    user = answer["data"]["user"]

    quests = {}
    by_name = {r["name"]: r for r in own}
    for quest in QUESTS:
        name = quest["repo"]
        if name not in by_name:
            raise RuntimeError(f"{name} is not a public repository of {USER}")
        published = releases[name]
        newest = max(published, key=lambda r: r["published_at"], default=None)
        version = newest["tag_name"] if newest else pubspec_version(name)
        quests[name] = {"version": version, "updated": day(when(by_name[name]["pushed_at"]))}

    return {
        "quests": quests,
        "counts": {
            "contributions": user["contributionsCollection"]["contributionCalendar"]["totalContributions"],
            "repos": len(repos),
            "releases": sum(map(len, releases.values())),
            "prs": user["pullRequests"]["totalCount"],
            "stars": sum(r["stargazers_count"] for r in own),
        },
        "activity": latest(events),
    }


def latest(events):
    """The newest events, without letting one busy repository fill the list."""
    picked, used = [], {}
    for moment, name, link, title, url in sorted(events, key=lambda e: e[0], reverse=True):
        if used.get(name, 0) < ACTIVITY_PER_REPO:
            used[name] = used.get(name, 0) + 1
            picked.append({"repo": name, "link": link, "title": title, "url": url, "day": day(moment)})
        if len(picked) == ACTIVITY_ITEMS:
            break
    return picked


# ---------------------------------------------------------------- lettering


def num(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def width(text, size):
    return sum(GLYPHS[ch][0] for ch in text) * size / 1000


def lettering(text, size, x, y, fill, middle=False):
    """Text in the display face, drawn as outlines."""
    left, paths = 0, []
    for ch in text:
        advance, path = GLYPHS[ch]
        if path:
            paths.append(f'<path d="{path}" transform="translate({left} 0)"/>')
        left += advance
    x -= width(text, size) / 2 if middle else 0
    return f'<g fill="{fill}" transform="translate({num(x)} {num(y)}) scale({size / 1000})">{"".join(paths)}</g>'


# -------------------------------------------------------------- typing line


def typing_svg(ink, caret):
    w, h, size, slot = 480, 40, 27, 4.5
    total = slot * len(PHRASES)
    pct = lambda t: f"{t / total * 100:.2f}%"
    css, body, stops = [], [], []
    for p, phrase in enumerate(PHRASES):
        x = (w - width(phrase, size)) / 2
        start, clear = p * slot, p * slot + slot - 0.9
        stops.append((start, x))
        for i, ch in enumerate(phrase):
            advance, path = GLYPHS[ch]
            step = advance * size / 1000
            on = start + 0.25 + i * 0.045
            off = clear + (len(phrase) - 1 - i) * 0.018
            stops += [(on, x + step), (off, x)]
            if path:
                key = f"k{p}-{i}"
                css.append(
                    f"@keyframes {key}{{0%{{opacity:0}}{pct(on)}{{opacity:1}}{pct(off)},100%{{opacity:0}}}}"
                    f"#{key}{{animation-name:{key}}}"
                )
                body.append(
                    f'<path class="t{" later" if p else ""}" id="{key}" d="{path}" '
                    f'transform="translate({num(x)} 28) scale({size / 1000})"/>'
                )
            x += step
    moves = "".join(f"{pct(t)}{{transform:translateX({num(x)}px)}}" for t, x in sorted(stops))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape('. '.join(PHRASES))}">
<style>.t{{fill:{ink};animation:{total}s step-end infinite}}{"".join(css)}
@keyframes move{{{moves}}}@keyframes blink{{50%{{opacity:.15}}}}
#caret{{animation:move {total}s step-end infinite}}#caret rect{{animation:blink 1s step-end infinite}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}.later,#caret{{display:none}}}}</style>
{"".join(body)}<g id="caret"><rect x="2" y="7" width="2.5" height="26" fill="{caret}"/></g></svg>
"""


# -------------------------------------------------------------- quest cards

FEATHER = (
    "M-1 21C-.6 17 0 14 .4 11-4 10-8 6-9-1L-5.5 1C-8-3-8.5-8-7-12L-4-8C-4-14 0-20 7-24"
    " 10-17 10.5-10 9-4L6-5C7.5-1 7 4 5 8L3 5.500C2.6 8 1.6 10 .4 11M.4 11C.6 1 2.5-10 6-20"
)

# Both looks continue the banner: the dark wing on the left, the light one on the right.
LOOKS = {
    "dark": {
        "ground": ("#2A0F18", "#0E0B14"), "frame": "#8C6A4A", "gem": "#1A0A12", "accent": "#F0705E",
        "title": "#F6E9E4", "text": "#E2D3D1", "muted": "#AE9796",
        "feathers": [  # x, scale, seconds to fall, head start, colour
            (356, 1, 15, 3, "#5A1B28"), (378, .6, 20, 12, "#7A2430"), (322, .65, 18, 15, "#48161F"),
        ],
        "vane": "#A83A42", "haze": .85,
    },
    "light": {
        "ground": ("#16203A", "#33405F"), "frame": "#D4A95A", "gem": "#1B2745", "accent": "#F1CB7E",
        "title": "#FFF8E8", "text": "#E6EAF4", "muted": "#B3BDD3",
        "feathers": [
            (338, .95, 16, 3, "#FFF3DC"), (372, .55, 21, 12, "#E9EEFB"), (306, .6, 19, 15, "#FFF3DC"),
        ],
        "vane": "#8C93A8", "haze": .6,
    },
}


def download_art(accent):
    """A download arrow in the gem and a bar that fills, for xdown."""
    css = (
        ".bar{transform-origin:24px 0;animation:fill 7s cubic-bezier(.4,0,.3,1) infinite}"
        "@keyframes fill{0%{transform:scaleX(0)}62%,92%{transform:none;opacity:1}100%{transform:none;opacity:0}}"
        ".arrow{animation:drop 1.75s ease-in infinite}"
        "@keyframes drop{0%{transform:translateY(-7px);opacity:0}35%,70%{transform:none;opacity:1}"
        "100%{transform:translateY(5px);opacity:0}}"
    )
    gem = (
        f'<g fill="none" stroke="{accent}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path class="arrow" d="M0-10V4M-6-2L0 4.5 6-2"/><path d="M-9 10H9"/></g>'
    )
    strip = (
        f'<rect x="24" y="184" width="356" height="5" fill="{accent}" fill-opacity=".16"/>'
        f'<rect class="bar" x="24" y="184" width="356" height="5" fill="{accent}"/>'
    )
    return css, gem, strip


def equalizer_art(accent):
    """A note in the gem and one bar per equalizer band, for WhySound."""
    bands, slot = 18, 356 / 18
    ranges = [(.2, 1), (.45, .8), (.15, .65), (.5, .95)]
    css = ".band{transform-origin:0 194px;transform:scaleY(.6)}" + "".join(
        f"@keyframes e{i}{{from{{transform:scaleY({low})}}to{{transform:scaleY({high})}}}}"
        for i, (low, high) in enumerate(ranges)
    )
    gem = (
        f'<path d="M-5 9V-9L8-12V6M-5-4L8-7" fill="none" stroke="{accent}" stroke-width="2.4" stroke-linejoin="round"/>'
        f'<ellipse cx="-8" cy="9" rx="4" ry="3.2" fill="{accent}"/><ellipse cx="5" cy="6" rx="4" ry="3.2" fill="{accent}"/>'
    )
    strip = "".join(
        f'<rect class="band" x="{num(24 + i * slot + 2)}" y="177" width="{num(slot - 4)}" height="17" fill="{accent}" '
        f'style="animation:e{i * 7 % 4} {num(.7 + i * 5 % 7 * .13)}s ease-in-out -{num(i * 3 % 5 * .3)}s infinite alternate"/>'
        for i in range(bands)
    )
    return css, gem, strip


ART = {"dark": download_art, "light": equalizer_art}


def quest_svg(quest, live):
    w, h, cut = 404, 236, 14
    look = LOOKS[quest["look"]]
    accent, frame, muted = look["accent"], look["frame"], look["muted"]
    css, gem, strip = ART[quest["look"]](accent)
    edge = lambda i: (
        f"M{cut + i} {i}H{w - cut - i}L{w - i} {cut + i}V{h - cut - i}L{w - cut - i} {h - i}"
        f"H{cut + i}L{i} {h - cut - i}V{cut + i}Z"
    )
    feathers = "".join(
        f'<g class="fall" style="animation-duration:{secs}s;animation-delay:-{lead}s"><g transform="translate({x} 0)">'
        f'<g class="sway" style="animation-duration:{num(secs / 3)}s"><path d="{FEATHER}" fill="{colour}" '
        f'stroke="{look["vane"]}" stroke-width=".6" transform="scale({scale})"/></g></g></g>'
        for x, scale, secs, lead, colour in look["feathers"]
    )
    rows = "".join(
        f'<g class="row" style="animation-delay:{num(.3 + i * .35)}s">'
        f'<path class="tick" d="M24 {107.5 + i * 24}l3.6 3.8 7-8.4" stroke="{accent}" style="animation-delay:{num(.45 + i * .35)}s"/>'
        f'<text x="44" y="{112 + i * 24}" font-size="13.5" fill="{look["text"]}">{escape(feature)}</text></g>'
        for i, feature in enumerate(quest["features"])
    )
    version, badge = live["version"], ""
    if version:
        half = max(34, len(version) * 3.8 + 16)
        mid = w - 20 - half
        badge = (
            f'<path d="M{num(mid - half + 8)} 30H{num(mid + half - 8)}l8 11-8 11H{num(mid - half + 8)}l-8-11z" '
            f'fill="none" stroke="{accent}" stroke-opacity=".75"/>'
            f'<text x="{num(mid)}" y="45.5" text-anchor="middle" font-size="12.5" font-weight="600" fill="{accent}">{escape(version)}</text>'
        )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w + 8}" height="{h + 8}" viewBox="-4 -4 {w + 8} {h + 8}" role="img" aria-label="{escape(quest_alt(quest, live))}">
<style>text{{font-family:{SANS}}}
.fall{{animation:fall linear infinite}}@keyframes fall{{from{{transform:translateY(-30px)}}to{{transform:translateY({h + 30}px)}}}}
.sway{{animation:sway ease-in-out infinite alternate}}@keyframes sway{{from{{transform:translateX(-12px) rotate(-38deg)}}to{{transform:translateX(12px) rotate(34deg)}}}}
.row{{animation:show .4s ease-out backwards}}@keyframes show{{from{{opacity:0}}}}
.tick{{fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:18;animation:draw .35s ease-out backwards}}@keyframes draw{{from{{stroke-dashoffset:18}}}}
{css}{STILL}@media (prefers-reduced-motion:reduce){{.fall{{display:none}}}}</style>
<defs><clipPath id="card"><path d="{edge(1)}"/></clipPath><linearGradient id="ground" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{look["ground"][0]}"/><stop offset="1" stop-color="{look["ground"][1]}"/></linearGradient></defs>
<path d="{edge(1)}" fill="url(#ground)"/>
<g clip-path="url(#card)" opacity="{look["haze"]}">{feathers}</g>
<path d="{edge(1)}" fill="none" stroke="{frame}" stroke-width="1.5"/><path d="{edge(5)}" fill="none" stroke="{frame}" stroke-opacity=".32"/>
<g transform="translate(50 50)"><path d="M0-29L29 0 0 29-29 0Z" fill="{look["gem"]}" stroke="{frame}" stroke-width="1.5"/><path d="M0-22L22 0 0 22-22 0Z" fill="none" stroke="{accent}" stroke-opacity=".4"/>{gem}</g>
{lettering(quest["repo"], 34, 92, 51, look["title"])}
<text x="93" y="72" font-size="12.5" fill="{muted}">{escape(quest["stack"])}</text>
{badge}
{rows}
{strip}
<text x="24" y="{h - 19}" font-size="12" fill="{muted}">Updated {live["updated"]}</text>
</svg>
"""


def quest_alt(quest, live):
    version = f' {live["version"]}' if live["version"] else ""
    return f'{quest["repo"]}{version}, {quest["about"]}. ' + ". ".join(quest["features"]) + "."


# ----------------------------------------------------------------- trophies

TIERS = [  # name, colour on dark, colour on light
    ("Bronze", "#C98A56", "#8F5526"),
    ("Silver", "#B9C4D0", "#5C6875"),
    ("Gold", "#E3B95B", "#8A6100"),
]


def tier_of(count, steps):
    """Index of the highest tier reached, or None below bronze."""
    reached = [i for i, step in enumerate(steps) if count >= step]
    return reached[-1] if reached else None


def compact(count):
    return str(count) if count < 1000 else f"{math.floor(count / 100) / 10:g}k"


def trophy_svg(label, count, steps, theme):
    dark = theme == "dark"
    tier = tier_of(count, steps)
    goal = steps[tier + 1] if tier + 1 < len(steps) else None
    colour = TIERS[tier][1 if dark else 2]
    ink, muted, track = ("#E6EDF3", "#9198A1", "#2A313C") if dark else ("#1F2328", "#59636E", "#DDE1E6")
    radius = 33
    around = 2 * math.pi * radius
    done = around * (count / goal if goal else 1)
    leaves = "".join(
        f'<path d="M0 0C4-4.5 10-4.5 14-1 9 3 4 3 0 0Z" transform="rotate({a}) translate(41 0) rotate(-68)"/>'
        for a in (72, 50, 28, 6, -16)
    )
    shown = compact(count)
    size = 30 if len(shown) < 3 else 26 if len(shown) == 3 else 21
    goal_text = f"{TIERS[tier + 1][0]} at {goal}" if goal else "Top tier"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="160" height="148" viewBox="0 0 160 148" role="img" aria-label="{TIERS[tier][0]} trophy, {count} {label.lower()}, {goal_text.lower()}">
<style>text{{font-family:{SANS};text-anchor:middle}}
.ring{{stroke-dasharray:{num(done)} {num(around)};animation:ring 1.4s cubic-bezier(.2,.7,.2,1) backwards}}@keyframes ring{{from{{stroke-dasharray:0 {num(around)}}}}}
.shine{{transform:translateX(-70px);animation:shine 6s ease-in-out infinite}}@keyframes shine{{0%,70%{{transform:translateX(-70px) rotate(20deg)}}90%,100%{{transform:translateX(70px) rotate(20deg)}}}}{STILL}</style>
<defs><clipPath id="medal"><circle cx="80" cy="46" r="26"/></clipPath></defs>
<g fill="{colour}" fill-opacity=".55" transform="translate(80 46)">{leaves}<g transform="scale(-1 1)">{leaves}</g></g>
<circle cx="80" cy="46" r="{radius}" fill="none" stroke="{track}" stroke-width="3.5"/><circle class="ring" cx="80" cy="46" r="{radius}" fill="none" stroke="{colour}" stroke-width="3.5" stroke-linecap="round" transform="rotate(-90 80 46)"/>
<circle cx="80" cy="46" r="26" fill="{colour}" fill-opacity="{.18 if dark else .14}"/><g clip-path="url(#medal)"><g transform="translate(80 46)"><rect class="shine" x="-7" y="-45" width="14" height="90" fill="{"#fff" if dark else colour}" fill-opacity=".28"/></g></g>
{lettering(shown, size, 80, 46 + size * .32, colour, middle=True)}
<text x="80" y="112" font-size="13.5" font-weight="600" fill="{ink}">{label}</text><text x="80" y="131" font-size="12" fill="{muted}">{goal_text}</text>
</svg>
"""


# ------------------------------------------------------------------- README


def picture(name, width_px, alt):
    return f"""  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./profile/{name}-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="./profile/{name}-light.svg" />
    <img width="{width_px}" src="./profile/{name}-dark.svg" alt="{escape(alt)}" />
  </picture>"""


def plain(text, limit=80):
    """A commit title as literal text: no HTML and no Markdown."""
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return re.sub(r"([\\`*_\[\]~|$:])", r"\\\1", escape(text, quote=False))


def fill(readme, name, content):
    pattern = re.compile(rf"(<!-- {name}:start -->\n).*?(<!-- {name}:end -->)", re.S)
    if len(pattern.findall(readme)) != 1:
        raise RuntimeError(f"README.md needs one pair of {name} markers")
    return pattern.sub(lambda m: m[1] + content + "\n" + m[2], readme)


def build(data):
    OUT.mkdir(exist_ok=True)
    (OUT / "typing-dark.svg").write_text(typing_svg("#D4A95A", "#E6EDF3"))
    (OUT / "typing-light.svg").write_text(typing_svg("#8A5B00", "#1F2328"))

    for quest in QUESTS:
        name = quest["repo"]
        (OUT / f"quest-{name.lower()}.svg").write_text(quest_svg(quest, data["quests"][name]))

    shelf = []
    for key, label, steps in TROPHIES:
        count = data["counts"][key]
        tier = tier_of(count, steps)
        if tier is None:
            continue
        for theme in ("dark", "light"):
            (OUT / f"trophy-{key}-{theme}.svg").write_text(trophy_svg(label, count, steps, theme))
        shelf.append(picture(f"trophy-{key}", 160, f"{label}: {count} ({TIERS[tier][0]})"))

    log = [
        f"- [**{item['repo']}**]({item['link']}): [{plain(item['title'])}]({item['url']}), {item['day']}"
        for item in data["activity"]
    ]
    readme = README.read_text()
    readme = fill(readme, "trophies", '<p align="center">\n' + "\n".join(shelf) + "\n</p>")
    readme = fill(readme, "activity", "\n".join(log))
    README.write_text(readme)


if __name__ == "__main__":
    # With a file name, build from saved data instead of asking GitHub.
    build(json.loads(Path(sys.argv[1]).read_text()) if len(sys.argv) > 1 else collect())

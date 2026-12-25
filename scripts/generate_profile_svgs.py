#!/usr/bin/env python3
"""Generate clean, GitHub-native animated profile SVGs with live GraphQL telemetry."""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import subprocess
import urllib.request
from xml.sax.saxutils import escape

ASSETS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    name
    login
    createdAt
    followers { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      totalCount
      nodes {
        name
        isPrivate
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            weekday
          }
        }
      }
    }
  }
}
"""

EXCLUDED_LANGUAGES = {
    "Jupyter Notebook",
    "TeX",
    "Makefile",
    "Linker Script",
    "Objective-C",
    "Objective-C++",
    "ShaderLab",
    "HLSL",
    "HTML",
    "CSS",
    "Shell",
    "PowerShell",
}

EXCLUDED_LANG_REPOS = {
    "2D-Unity-Game",
}

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "card": "#0d1117",
        "card_alt": "#161b22",
        "border": "#30363d",
        "border_sub": "#21262d",
        "text": "#e6edf3",
        "text_sub": "#8b949e",
        "text_muted": "#6e7681",
        "accent": "#39d353",
        "accent2": "#a855f7",
        "accent3": "#58a6ff",
        "cyan": "#00f5d4",
        "pill_bg": "#161b22",
        "bar_bg": "#21262d",
        "iso_levels": [
            ("#161b22", "#11161d", "#0c1015"),  # 0
            ("#0e4429", "#0b3620", "#082918"),  # 1
            ("#006d32", "#005929", "#004520"),  # 2
            ("#26a641", "#1e8a35", "#176e2a"),  # 3
            ("#39d353", "#2ab342", "#1f8f33"),  # 4 (peak)
        ],
    },
    "light": {
        "bg": "#ffffff",
        "card": "#ffffff",
        "card_alt": "#f6f8fa",
        "border": "#d0d7de",
        "border_sub": "#e6ebf1",
        "text": "#1f2328",
        "text_sub": "#59636e",
        "text_muted": "#6e7781",
        "accent": "#1a7f37",
        "accent2": "#8250df",
        "accent3": "#0969da",
        "cyan": "#0891b2",
        "pill_bg": "#f6f8fa",
        "bar_bg": "#eaeef2",
        "iso_levels": [
            ("#ebedf0", "#dce0e5", "#cdd3da"),  # 0
            ("#9be9a8", "#7fd88e", "#66c476"),  # 1
            ("#40c463", "#31ab52", "#269143"),  # 2
            ("#30a14e", "#26873f", "#1e6e33"),  # 3
            ("#216e39", "#19572c", "#124221"),  # 4 (peak)
        ],
    },
}


def resolve_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL)
        return out.strip()
    except Exception as exc:
        raise RuntimeError("No GITHUB_TOKEN env var found and `gh auth token` failed.") from exc


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Mjakinin-Profile-Generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data["data"]["user"]


def compute_metrics(user: dict) -> dict:
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    weeks = cal["weeks"]
    days = [d for w in weeks for d in w["contributionDays"]]

    total_contribs = cal["totalContributions"]
    commits = cc["totalCommitContributions"] + cc.get("restrictedContributionsCount", 0)
    prs = cc["totalPullRequestContributions"]
    repos = user["repositories"]["nodes"]
    repo_count = user["repositories"]["totalCount"]
    followers = user["followers"]["totalCount"]

    active_days = sum(1 for d in days if d["contributionCount"] > 0)
    max_day = max(days, key=lambda d: d["contributionCount"]) if days else {"date": "-", "contributionCount": 0}

    longest_streak = 0
    running = 0
    for d in days:
        if d["contributionCount"] > 0:
            running += 1
            if running > longest_streak:
                longest_streak = running
        else:
            running = 0

    current_streak = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current_streak += 1
        idx -= 1

    weekday_totals = [0] * 7  # Mon..Sun
    for d in days:
        mon_idx = (d["weekday"] - 1) % 7
        weekday_totals[mon_idx] += d["contributionCount"]

    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for r in repos:
        if r["name"] in EXCLUDED_LANG_REPOS:
            continue
        for edge in r["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in EXCLUDED_LANGUAGES:
                continue
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
            lang_colors[name] = edge["node"]["color"] or "#58a6ff"

    total_bytes = sum(lang_bytes.values()) or 1
    top_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:6]
    languages = [
        {
            "name": name,
            "pct": round(size * 100.0 / total_bytes, 1),
            "color": lang_colors.get(name, "#58a6ff"),
        }
        for name, size in top_langs
    ]

    now = dt.datetime.now(dt.timezone.utc)
    return {
        "login": user["login"],
        "total_contribs": total_contribs,
        "commits": commits,
        "prs": prs,
        "repo_count": repo_count,
        "followers": followers,
        "active_days": active_days,
        "max_day_count": max_day["contributionCount"],
        "max_day_date": max_day["date"],
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "weekday_totals": weekday_totals,
        "weeks": weeks,
        "languages": languages,
        "sync_date": now.strftime("%Y-%m-%d"),
    }


def render_hero(m: dict, theme_name: str) -> str:
    """Clean, authentic Linux terminal header (maxim@tum) without radar or flashy fluff."""
    t = THEMES[theme_name]
    w, h = 900, 178

    return f'''<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" xmlns="http://www.w3.org/2000/svg">
  <style>
    .font-mono {{ font-family: "JetBrains Mono", "Fira Code", ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", Menlo, monospace; }}
    .font-sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    @keyframes blink {{ 0%, 49% {{ opacity: 1; }} 50%, 100% {{ opacity: 0; }} }}
    @keyframes cmd1 {{ 0%, 28% {{ opacity: 1; }} 33%, 95% {{ opacity: 0; }} 100% {{ opacity: 1; }} }}
    @keyframes cmd2 {{ 0%, 31% {{ opacity: 0; }} 35%, 62% {{ opacity: 1; }} 67%, 100% {{ opacity: 0; }} }}
    @keyframes cmd3 {{ 0%, 65% {{ opacity: 0; }} 69%, 94% {{ opacity: 1; }} 99%, 100% {{ opacity: 0; }} }}
    .cursor {{ animation: blink 1s step-end infinite; }}
    .cmd-a {{ animation: cmd1 12s ease-in-out infinite; }}
    .cmd-b {{ animation: cmd2 12s ease-in-out infinite; opacity: 0; }}
    .cmd-c {{ animation: cmd3 12s ease-in-out infinite; opacity: 0; }}
  </style>

  <!-- Terminal Window -->
  <rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" rx="12" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.2"/>
  <path d="M 1 12.75 A 12 12 0 0 1 12.75 1 L 887.25 1 A 12 12 0 0 1 899 12.75 L 899 36 L 1 36 Z" fill="{t["card_alt"]}"/>
  <line x1="1" y1="36" x2="899" y2="36" stroke="{t["border"]}" stroke-width="1"/>

  <!-- Window Controls & Title -->
  <circle cx="20" cy="18.5" r="5" fill="#ff5f56"/>
  <circle cx="36" cy="18.5" r="5" fill="#ffbd2e"/>
  <circle cx="52" cy="18.5" r="5" fill="#27c93f"/>
  <text x="450" y="22.5" text-anchor="middle" class="font-mono" font-size="11.5" fill="{t["text_sub"]}">maxim@tum: ~</text>

  <!-- Line 1: whoami -->
  <text x="26" y="68" class="font-mono" font-size="13" font-weight="700" fill="{t["accent"]}">maxim@tum</text>
  <text x="103" y="68" class="font-mono" font-size="13" fill="{t["text_muted"]}">:</text>
  <text x="111" y="68" class="font-mono" font-size="13" font-weight="700" fill="{t["accent3"]}">~</text>
  <text x="120" y="68" class="font-mono" font-size="13" fill="{t["text_muted"]}">$</text>
  <text x="135" y="68" class="font-mono" font-size="13" fill="{t["text_sub"]}">whoami</text>

  <text x="26" y="96" class="font-sans" font-size="22" font-weight="700" fill="{t["text"]}">Maxim Mjakinin</text>
  <text x="214" y="96" class="font-mono" font-size="12.5" fill="{t["text_sub"]}">// M.Sc. Automation &amp; Robotics @ TUM · Munich</text>

  <!-- Line 2: focus -->
  <text x="26" y="122" class="font-mono" font-size="12.5" fill="{t["text_sub"]}">Autonomous Systems · ROS 2 · Computer Vision · C++ &amp; Python · Linux/IT</text>

  <!-- Line 3: live cycling prompt -->
  <text x="26" y="152" class="font-mono" font-size="13" font-weight="700" fill="{t["accent"]}">maxim@tum</text>
  <text x="103" y="152" class="font-mono" font-size="13" fill="{t["text_muted"]}">:</text>
  <text x="111" y="152" class="font-mono" font-size="13" font-weight="700" fill="{t["accent3"]}">~</text>
  <text x="120" y="152" class="font-mono" font-size="13" fill="{t["text_muted"]}">$</text>

  <text x="135" y="152" class="font-mono cmd-a" font-size="13" fill="{t["text"]}">ros2 launch autonomous_stack planner.launch.py</text>
  <text x="135" y="152" class="font-mono cmd-b" font-size="13" fill="{t["text"]}">python train_policy.py --sim mujoco --gpu cuda</text>
  <text x="135" y="152" class="font-mono cmd-c" font-size="13" fill="{t["text"]}">ctest --test-dir build --output-on-failure -V</text>
  <rect x="502" y="140" width="7.5" height="14.5" rx="1.5" fill="{t["accent"]}" class="cursor"/>
</svg>
'''


def render_telemetry(m: dict, theme_name: str) -> str:
    """Single clean full-width Live Telemetry card (no S-Rank, no robot mascot, no neofetch bio)."""
    t = THEMES[theme_name]
    w, h = 900, 212

    kpis = [
        ("CONTRIBUTIONS (1Y)", f"{m['total_contribs']}", f"{m['active_days']} active days", t["accent"]),
        ("COMMITS & PRS", f"{m['commits']}", f"{m['prs']} pull requests", t["accent3"]),
        ("STREAK", f"{m['longest_streak']}d best", f"{m['current_streak']}d current", t["accent2"]),
        ("REPOSITORIES", f"{m['repo_count']}", f"peak {m['max_day_count']} / day", t["cyan"]),
    ]

    kpi_svg = []
    tile_w = 201
    gap = 14
    start_x = 26
    for i, (label, val, sub, col) in enumerate(kpis):
        kx = start_x + i * (tile_w + gap)
        ky = 50
        kpi_svg.append(
            f'<rect x="{kx}" y="{ky}" width="{tile_w}" height="72" rx="8" fill="{t["card_alt"]}" stroke="{t["border_sub"]}" stroke-width="1"/>'
            f'<rect x="{kx}" y="{ky + 12}" width="3" height="48" rx="1.5" fill="{col}"/>'
            f'<text x="{kx + 14}" y="{ky + 21}" class="font-mono" font-size="9.5" font-weight="600" fill="{t["text_muted"]}" letter-spacing="0.7">{escape(label)}</text>'
            f'<text x="{kx + 14}" y="{ky + 46}" class="font-sans" font-size="21" font-weight="700" fill="{t["text"]}">{escape(val)}</text>'
            f'<text x="{kx + 14}" y="{ky + 62}" class="font-mono" font-size="10" fill="{t["text_sub"]}">{escape(sub)}</text>'
        )

    bar_x, bar_y, bar_w, bar_h = 26, 152, 848, 10
    lang_rects = []
    lang_legend = []
    cur_x = float(bar_x)
    total_pct = sum(l["pct"] for l in m["languages"]) or 100.0
    col_step = bar_w / max(1, len(m["languages"]))

    for idx, lang in enumerate(m["languages"]):
        seg_w = max(5.0, (lang["pct"] / total_pct) * bar_w)
        if idx == len(m["languages"]) - 1:
            seg_w = max(5.0, (bar_x + bar_w) - cur_x)
        lang_rects.append(
            f'<rect x="{cur_x:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" fill="{lang["color"]}"/>'
        )
        cur_x += seg_w

        lx = bar_x + idx * col_step
        ly = 186
        lang_legend.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4" fill="{lang["color"]}"/>'
            f'<text x="{lx + 15}" y="{ly}" class="font-mono" font-size="11.5" font-weight="600" fill="{t["text"]}">{escape(lang["name"])}</text>'
            f'<text x="{lx + 15 + len(lang["name"]) * 7.2 + 6:.1f}" y="{ly}" class="font-mono" font-size="11" fill="{t["text_sub"]}">{lang["pct"]:.1f}%</text>'
        )

    return f'''<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5"/>
    </clipPath>
  </defs>
  <style>
    .font-sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    .font-mono {{ font-family: "JetBrains Mono", "Fira Code", ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", Menlo, monospace; }}
    @keyframes pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}
    .pulse {{ animation: pulse 2.2s ease-in-out infinite; }}
  </style>

  <rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" rx="12" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.2"/>

  <!-- Header -->
  <circle cx="31" cy="27" r="4" fill="{t["accent"]}" class="pulse"/>
  <text x="43" y="31" class="font-mono" font-size="11.5" font-weight="700" fill="{t["text"]}" letter-spacing="0.9">LIVE TELEMETRY</text>
  <text x="874" y="31" text-anchor="end" class="font-mono" font-size="10.5" fill="{t["text_muted"]}">synced {escape(m["sync_date"])} UTC</text>

  <!-- 4 Metric Tiles -->
  {''.join(kpi_svg)}

  <!-- Languages Bar -->
  <text x="26" y="143" class="font-mono" font-size="10" font-weight="600" fill="{t["text_muted"]}" letter-spacing="0.8">LANGUAGE DISTRIBUTION</text>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5" fill="{t["bar_bg"]}"/>
  <g clip-path="url(#langBarClip)">
    {''.join(lang_rects)}
  </g>
  {''.join(lang_legend)}
</svg>
'''


def render_skyline(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 900, 340
    weeks = m["weeks"]

    wx, wy = 13.1, 1.7
    dx, dy = -10.8, 8.2
    ox, oy = 140.0, 154.0
    gap = 0.82
    hwx, hwy = wx * gap / 2.0, wy * gap / 2.0
    hdx, hdy = dx * gap / 2.0, dy * gap / 2.0

    max_count = max(1, m["max_day_count"])
    iso_levels = t["iso_levels"]

    pillars = []
    peak_beacon = ""

    for wi, week in enumerate(weeks):
        for day in week["contributionDays"]:
            di = day["weekday"]
            cnt = day["contributionCount"]
            cx = ox + wi * wx + di * dx
            cy = oy + wi * wy + di * dy

            if cnt == 0:
                lvl = 0
                ph = 2.5
            elif cnt <= 2:
                lvl = 1
                ph = 8.0 + cnt * 3.5
            elif cnt <= 6:
                lvl = 2
                ph = 18.0 + (cnt - 2) * 4.5
            elif cnt <= 15:
                lvl = 3
                ph = 36.0 + (cnt - 6) * 2.8
            else:
                lvl = 4
                ph = min(108.0, 62.0 + math.sqrt(cnt - 15) * 4.6)

            top_c, left_c, right_c = iso_levels[lvl]

            p0x, p0y = cx - hwx - hdx, cy - hwy - hdy
            p1x, p1y = cx + hwx - hdx, cy + hwy - hdy
            p2x, p2y = cx + hwx + hdx, cy + hwy + hdy
            p3x, p3y = cx - hwx + hdx, cy - hwy + hdy

            t0x, t0y = p0x, p0y - ph
            t1x, t1y = p1x, p1y - ph
            t2x, t2y = p2x, p2y - ph
            t3x, t3y = p3x, p3y - ph

            cls = ' class="peak-tower"' if cnt == max_count and cnt > 0 else ""
            pillars.append(
                f'<g{cls}>'
                f'<polygon points="{t3x:.1f},{t3y:.1f} {t2x:.1f},{t2y:.1f} {p2x:.1f},{p2y:.1f} {p3x:.1f},{p3y:.1f}" fill="{left_c}"/>'
                f'<polygon points="{t2x:.1f},{t2y:.1f} {t1x:.1f},{t1y:.1f} {p1x:.1f},{p1y:.1f} {p2x:.1f},{p2y:.1f}" fill="{right_c}"/>'
                f'<polygon points="{t0x:.1f},{t0y:.1f} {t1x:.1f},{t1y:.1f} {t2x:.1f},{t2y:.1f} {t3x:.1f},{t3y:.1f}" fill="{top_c}"/>'
                f'</g>'
            )

            if cnt == max_count and cnt > 0:
                bx, by = cx, cy - ph - 14
                peak_beacon = (
                    f'<line x1="{cx:.1f}" y1="{cy - ph:.1f}" x2="{bx:.1f}" y2="{by + 6:.1f}" stroke="{t["accent"]}" stroke-width="1" stroke-dasharray="2 2"/>'
                    f'<polygon points="{bx:.1f},{by - 5:.1f} {bx + 4.5:.1f},{by:.1f} {bx:.1f},{by + 5:.1f} {bx - 4.5:.1f},{by:.1f}" fill="{t["accent"]}" class="beacon"/>'
                    f'<rect x="{bx + 10:.1f}" y="{by - 10:.1f}" width="66" height="19" rx="5" fill="{t["card_alt"]}" stroke="{t["border"]}" stroke-width="1"/>'
                    f'<text x="{bx + 43:.1f}" y="{by + 3:.1f}" text-anchor="middle" class="font-mono" font-size="9.5" font-weight="700" fill="{t["text"]}">PEAK {cnt}</text>'
                )

    wd_labels = ["M", "T", "W", "T", "F", "S", "S"]
    wd_totals = m["weekday_totals"]
    wd_max = max(1, max(wd_totals))
    wd_bars = []
    for i, (lbl, val) in enumerate(zip(wd_labels, wd_totals)):
        bh = max(4.0, (val / wd_max) * 34.0)
        bx = 718 + i * 22
        by = 62 - bh
        col = t["accent"] if val == wd_max else t["accent3"]
        wd_bars.append(
            f'<rect x="{bx}" y="{by:.1f}" width="12" height="{bh:.1f}" rx="3" fill="{col}" opacity="0.9"/>'
            f'<text x="{bx + 6}" y="75" text-anchor="middle" class="font-mono" font-size="9" fill="{t["text_muted"]}">{lbl}</text>'
        )

    legend_svg = []
    for i, (top_c, _, _) in enumerate(iso_levels):
        legend_svg.append(f'<rect x="{68 + i * 16}" y="311" width="11" height="11" rx="2.5" fill="{top_c}"/>')

    return f'''<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" xmlns="http://www.w3.org/2000/svg">
  <style>
    .font-sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    .font-mono {{ font-family: "JetBrains Mono", "Fira Code", ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", Menlo, monospace; }}
    @keyframes floatBeacon {{ 0%, 100% {{ transform: translateY(0px); opacity: 1; }} 50% {{ transform: translateY(-4px); opacity: 0.7; }} }}
    @keyframes glowTower {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.85; }} }}
    .beacon {{ animation: floatBeacon 2.2s ease-in-out infinite; }}
    .peak-tower {{ animation: glowTower 2.6s ease-in-out infinite; }}
  </style>

  <rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" rx="12" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.2"/>

  <!-- Header -->
  <text x="26" y="34" class="font-mono" font-size="12.5" font-weight="700" fill="{t["text"]}" letter-spacing="1.0">3D ISOMETRIC CONTRIBUTION SKYLINE</text>
  <text x="26" y="52" class="font-mono" font-size="10.5" fill="{t["text_sub"]}">52-WEEK ACTIVITY TOPOLOGY · {m["total_contribs"]} TOTAL · PEAK {m["max_day_count"]} ON {escape(m["max_day_date"])}</text>

  <!-- Weekday Rhythm Mini-Chart -->
  <rect x="704" y="16" width="174" height="68" rx="8" fill="{t["card_alt"]}" stroke="{t["border_sub"]}" stroke-width="1"/>
  <text x="716" y="28" class="font-mono" font-size="8.5" font-weight="600" fill="{t["text_muted"]}" letter-spacing="0.8">WEEKDAY RHYTHM</text>
  {''.join(wd_bars)}

  <!-- 3D Isometric Bars -->
  {''.join(pillars)}
  {peak_beacon}

  <!-- Bottom Legend & Sync Stamp -->
  <text x="26" y="320" class="font-mono" font-size="10" fill="{t["text_muted"]}">LESS</text>
  {''.join(legend_svg)}
  <text x="152" y="320" class="font-mono" font-size="10" fill="{t["text_muted"]}">MORE</text>
  <text x="874" y="320" text-anchor="end" class="font-mono" font-size="10" fill="{t["text_muted"]}">AUTO-SYNCED VIA GITHUB ACTIONS · {escape(m["sync_date"])} UTC</text>
</svg>
'''


def main() -> None:
    username = os.environ.get("GH_USERNAME", "Mjakinin").strip()
    token = resolve_token()
    user = fetch_github_data(username, token)
    metrics = compute_metrics(user)

    os.makedirs(ASSETS_DIR, exist_ok=True)
    for theme in ("dark", "light"):
        with open(os.path.join(ASSETS_DIR, f"hero-{theme}.svg"), "w", encoding="utf-8") as f:
            f.write(render_hero(metrics, theme))
        with open(os.path.join(ASSETS_DIR, f"telemetry-{theme}.svg"), "w", encoding="utf-8") as f:
            f.write(render_telemetry(metrics, theme))
        with open(os.path.join(ASSETS_DIR, f"skyline-{theme}.svg"), "w", encoding="utf-8") as f:
            f.write(render_skyline(metrics, theme))

    print(
        f"Generated 6 SVGs for {username}: "
        f"{metrics['total_contribs']} contribs, {metrics['repo_count']} repos, "
        f"peak {metrics['max_day_count']} on {metrics['max_day_date']}, "
        f"langs={[l['name'] for l in metrics['languages']]}"
    )


if __name__ == "__main__":
    main()

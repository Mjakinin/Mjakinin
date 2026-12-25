#!/usr/bin/env python3
"""Generate animated, theme-adaptive GitHub profile SVGs with live GraphQL telemetry."""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import subprocess
import urllib.error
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

# Exclude generated/notebook/markup noise so real engineering languages stand out accurately.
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

# Skip massive vendored/engine-generated bundles (e.g., Unity asset scripts).
EXCLUDED_LANG_REPOS = {
    "2D-Unity-Game",
}

THEMES = {
    "dark": {
        "bg": "#0b0f19",
        "card": "#111827",
        "card_alt": "#0f172a",
        "border": "#1f2937",
        "border_glow": "#00f5d4",
        "grid": "#1e293b",
        "text": "#f8fafc",
        "text_sub": "#94a3b8",
        "text_muted": "#64748b",
        "accent": "#00f5d4",
        "accent2": "#a855f7",
        "accent3": "#38bdf8",
        "amber": "#fbbf24",
        "rose": "#fb7185",
        "pill_bg": "#132232",
        "pill_border": "#1e3a52",
        "bar_bg": "#1e293b",
        "iso_levels": [
            ("#172033", "#111827", "#0d1320"),  # 0
            ("#0e7490", "#0b5c73", "#084457"),  # 1
            ("#06b6d4", "#0891b2", "#0e7490"),  # 2
            ("#00f5d4", "#00cbb0", "#009e8a"),  # 3
            ("#c084fc", "#9333ea", "#6b21a8"),  # 4 (peak)
        ],
    },
    "light": {
        "bg": "#f8fafc",
        "card": "#ffffff",
        "card_alt": "#f1f5f9",
        "border": "#cbd5e1",
        "border_glow": "#0891b2",
        "grid": "#e2e8f0",
        "text": "#0f172a",
        "text_sub": "#475569",
        "text_muted": "#64748b",
        "accent": "#0891b2",
        "accent2": "#7c3aed",
        "accent3": "#0284c7",
        "amber": "#d97706",
        "rose": "#e11d48",
        "pill_bg": "#ecfeff",
        "pill_border": "#a5f3fc",
        "bar_bg": "#e2e8f0",
        "iso_levels": [
            ("#e2e8f0", "#cbd5e1", "#b6c4d6"),  # 0
            ("#67e8f9", "#22d3ee", "#06b6d4"),  # 1
            ("#22d3ee", "#06b6d4", "#0891b2"),  # 2
            ("#0891b2", "#0e7490", "#155e75"),  # 3
            ("#8b5cf6", "#7c3aed", "#6d28d9"),  # 4 (peak)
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
    stars = sum(r.get("stargazerCount", 0) for r in repos)
    followers = user["followers"]["totalCount"]

    # Peak day & active days
    active_days = sum(1 for d in days if d["contributionCount"] > 0)
    max_day = max(days, key=lambda d: d["contributionCount"]) if days else {"date": "-", "contributionCount": 0}

    # Longest streak & current streak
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
    # Allow today (last item) to be 0 if user committed yesterday
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current_streak += 1
        idx -= 1

    # Weekday distribution (Mon=0 .. Sun=6; GitHub weekday: 0=Sun..6=Sat)
    weekday_totals = [0] * 7  # Mon..Sun
    for d in days:
        gh_wd = d["weekday"]  # 0=Sun, 1=Mon, ..., 6=Sat
        mon_idx = (gh_wd - 1) % 7
        weekday_totals[mon_idx] += d["contributionCount"]

    # Language breakdown (filtered for true stack signal)
    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for r in repos:
        if r["name"] in EXCLUDED_LANG_REPOS:
            continue
        for edge in r["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in EXCLUDED_LANGUAGES:
                continue
            size = edge["size"]
            lang_bytes[name] = lang_bytes.get(name, 0) + size
            lang_colors[name] = edge["node"]["color"] or "#00f5d4"

    total_bytes = sum(lang_bytes.values()) or 1
    top_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:6]
    languages = [
        {
            "name": name,
            "pct": round(size * 100.0 / total_bytes, 1),
            "color": lang_colors.get(name, "#00f5d4"),
        }
        for name, size in top_langs
    ]

    # Years on GitHub
    created = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)
    years = max(1, round((now - created).days / 365.25, 1))

    # Cyber rank tier
    score = total_contribs + repo_count * 12 + stars * 25
    if score >= 1200:
        rank = "S-RANK"
    elif score >= 800:
        rank = "A+ TIER"
    elif score >= 450:
        rank = "A-TIER"
    else:
        rank = "B+ TIER"

    return {
        "login": user["login"],
        "total_contribs": total_contribs,
        "commits": commits,
        "prs": prs,
        "repo_count": repo_count,
        "stars": stars,
        "followers": followers,
        "active_days": active_days,
        "max_day_count": max_day["contributionCount"],
        "max_day_date": max_day["date"],
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "weekday_totals": weekday_totals,
        "weeks": weeks,
        "languages": languages,
        "years": years,
        "rank": rank,
        "sync_date": now.strftime("%Y-%m-%d"),
    }


def render_hero(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 900, 250

    # Background grid lines
    grid_lines = []
    for x in range(30, w, 45):
        grid_lines.append(f'<line x1="{x}" y1="0" x2="{x}" y2="{h}" stroke="{t["grid"]}" stroke-width="1" opacity="0.45"/>')
    for y in range(25, h, 40):
        grid_lines.append(f'<line x1="0" y1="{y}" x2="{w}" y2="{y}" stroke="{t["grid"]}" stroke-width="1" opacity="0.45"/>')

    cx, cy = 740, 122
    blips = [
        (cx - 42, cy - 34, "ROS2", "0s"),
        (cx + 38, cy - 44, "CV", "1.4s"),
        (cx + 54, cy + 16, "ML", "2.6s"),
        (cx - 26, cy + 48, "C++", "3.9s"),
        (cx + 12, cy - 16, "AMR", "0.8s"),
    ]
    blip_svg = []
    for bx, by, label, delay in blips:
        blip_svg.append(
            f'<circle cx="{bx}" cy="{by}" r="3.2" fill="{t["accent"]}" class="blip" style="animation-delay:{delay}"/>'
            f'<circle cx="{bx}" cy="{by}" r="8" fill="none" stroke="{t["accent"]}" stroke-width="1" class="blip-ring" style="animation-delay:{delay}"/>'
            f'<text x="{bx + 7}" y="{by - 4}" fill="{t["text_sub"]}" font-size="8.5" font-family="monospace" font-weight="600">{label}</text>'
        )

    # Oscilloscope wave path across bottom
    pts = []
    for i in range(0, 901, 12):
        y_val = 236 + math.sin(i * 0.038) * 4.5 * math.sin(i * 0.007)
        pts.append(f"{i},{y_val:.1f}")
    wave_d = "M " + " L ".join(pts)

    return f'''<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="heroBg" x1="0" y1="0" x2="{w}" y2="{h}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["bg"]}"/>
      <stop offset="65%" stop-color="{t["card"]}"/>
      <stop offset="100%" stop-color="{t["card_alt"]}"/>
    </linearGradient>
    <linearGradient id="titleGrad" x1="36" y1="70" x2="480" y2="120" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["accent"]}"/>
      <stop offset="55%" stop-color="{t["accent3"]}"/>
      <stop offset="100%" stop-color="{t["accent2"]}"/>
    </linearGradient>
    <linearGradient id="sweepGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.42"/>
      <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0.0"/>
    </linearGradient>
    <linearGradient id="scanGrad" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t["accent"]}" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="heroClip">
      <rect width="{w}" height="{h}" rx="18"/>
    </clipPath>
  </defs>

  <style>
    .font-sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    .font-mono {{ font-family: "JetBrains Mono", "Fira Code", Consolas, "Liberation Mono", Menlo, monospace; }}
    @keyframes spin {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
    @keyframes pulseDot {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}
    @keyframes blipPulse {{ 0%, 100% {{ opacity: 0.35; }} 25% {{ opacity: 1; }} 60% {{ opacity: 0.45; }} }}
    @keyframes ringPulse {{ 0% {{ opacity: 0.85; }} 100% {{ opacity: 0; }} }}
    @keyframes scanX {{ 0% {{ transform: translateX(-140px); }} 100% {{ transform: translateX(960px); }} }}
    @keyframes blink {{ 0%, 49% {{ opacity: 1; }} 50%, 100% {{ opacity: 0; }} }}
    @keyframes cmd1 {{ 0%, 28% {{ opacity: 1; }} 33%, 95% {{ opacity: 0; }} 100% {{ opacity: 1; }} }}
    @keyframes cmd2 {{ 0%, 31% {{ opacity: 0; }} 35%, 62% {{ opacity: 1; }} 67%, 100% {{ opacity: 0; }} }}
    @keyframes cmd3 {{ 0%, 65% {{ opacity: 0; }} 69%, 94% {{ opacity: 1; }} 99%, 100% {{ opacity: 0; }} }}
    .radar-sweep {{ transform-origin: {cx}px {cy}px; animation: spin 5.5s linear infinite; }}
    .live-dot {{ animation: pulseDot 1.8s ease-in-out infinite; }}
    .blip {{ animation: blipPulse 5.5s ease-in-out infinite; }}
    .blip-ring {{ animation: ringPulse 2.8s ease-out infinite; }}
    .scan-bar {{ animation: scanX 7.5s linear infinite; }}
    .cursor {{ animation: blink 1s step-end infinite; }}
    .cmd-a {{ animation: cmd1 12s ease-in-out infinite; }}
    .cmd-b {{ animation: cmd2 12s ease-in-out infinite; opacity: 0; }}
    .cmd-c {{ animation: cmd3 12s ease-in-out infinite; opacity: 0; }}
  </style>

  <g clip-path="url(#heroClip)">
    <rect width="{w}" height="{h}" rx="18" fill="url(#heroBg)"/>
    {''.join(grid_lines)}
    <rect class="scan-bar" x="0" y="0" width="120" height="{h}" fill="url(#scanGrad)"/>

    <!-- Corner HUD brackets -->
    <path d="M 14 30 L 14 14 L 30 14" stroke="{t["accent"]}" stroke-width="2" opacity="0.8"/>
    <path d="M 870 14 L 886 14 L 886 30" stroke="{t["accent2"]}" stroke-width="2" opacity="0.8"/>
    <path d="M 14 220 L 14 236 L 30 236" stroke="{t["accent2"]}" stroke-width="2" opacity="0.8"/>
    <path d="M 870 236 L 886 236 L 886 220" stroke="{t["accent"]}" stroke-width="2" opacity="0.8"/>

    <!-- Live Status Pill -->
    <rect x="36" y="28" width="388" height="24" rx="12" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>
    <circle cx="51" cy="40" r="4" fill="{t["accent"]}" class="live-dot"/>
    <text x="63" y="43.5" class="font-mono" font-size="10.5" font-weight="600" fill="{t["accent"]}" letter-spacing="0.8">ONLINE · TUM MUNICH · AUTOMATION &amp; ROBOTICS</text>

    <!-- Main Name -->
    <text x="36" y="103" class="font-sans" font-size="45" font-weight="800" fill="url(#titleGrad)" letter-spacing="2.2">MAXIM MJAKININ</text>
    <text x="38" y="127" class="font-mono" font-size="12" fill="{t["text_sub"]}" letter-spacing="1.1">AUTONOMOUS SYSTEMS · COMPUTER VISION · SOFTWARE &amp; IT</text>

    <!-- Animated Terminal Command Bar -->
    <rect x="36" y="143" width="548" height="34" rx="8" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1.2"/>
    <text x="48" y="164" class="font-mono" font-size="12" font-weight="700" fill="{t["accent"]}">maxim@tum:~$</text>
    <text x="145" y="164" class="font-mono cmd-a" font-size="11.8" fill="{t["text"]}">ros2 launch autonomous_stack planner.launch.py</text>
    <text x="145" y="164" class="font-mono cmd-b" font-size="11.8" fill="{t["text"]}">python train_policy.py --sim mujoco --gpu 0</text>
    <text x="145" y="164" class="font-mono cmd-c" font-size="11.8" fill="{t["text"]}">./deploy_modern_web.sh --target maxim.tk</text>
    <rect x="562" y="153" width="7" height="14" rx="1.5" fill="{t["accent"]}" class="cursor"/>

    <!-- Bottom Telemetry Chips -->
    <rect x="36" y="191" width="154" height="27" rx="7" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>
    <text x="48" y="208.5" class="font-mono" font-size="11" font-weight="600" fill="{t["text"]}">⚡ {m["total_contribs"]} CONTRIBS/YR</text>

    <rect x="200" y="191" width="112" height="27" rx="7" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>
    <text x="212" y="208.5" class="font-mono" font-size="11" font-weight="600" fill="{t["text"]}">📦 {m["repo_count"]} REPOS</text>

    <rect x="322" y="191" width="136" height="27" rx="7" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>
    <text x="334" y="208.5" class="font-mono" font-size="11" font-weight="600" fill="{t["text"]}">🔥 PEAK {m["max_day_count"]}/DAY</text>

    <rect x="468" y="191" width="116" height="27" rx="7" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>
    <text x="480" y="208.5" class="font-mono" font-size="11" font-weight="600" fill="{t["accent2"]}">◆ {m["rank"]}</text>

    <!-- Right LiDAR / Radar HUD -->
    <circle cx="{cx}" cy="{cy}" r="92" fill="{t["bg"]}" fill-opacity="0.65" stroke="{t["border"]}" stroke-width="1.2"/>
    <circle cx="{cx}" cy="{cy}" r="70" fill="none" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="4 4"/>
    <circle cx="{cx}" cy="{cy}" r="46" fill="none" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="3 3"/>
    <circle cx="{cx}" cy="{cy}" r="22" fill="none" stroke="{t["grid"]}" stroke-width="1"/>
    <line x1="{cx - 92}" y1="{cy}" x2="{cx + 92}" y2="{cy}" stroke="{t["grid"]}" stroke-width="1"/>
    <line x1="{cx}" y1="{cy - 92}" x2="{cx}" y2="{cy + 92}" stroke="{t["grid"]}" stroke-width="1"/>

    <!-- Rotating Radar Beam -->
    <g class="radar-sweep">
      <path d="M {cx} {cy} L {cx} {cy - 90} A 90 90 0 0 1 {cx + 78} {cy - 45} Z" fill="url(#sweepGrad)"/>
      <line x1="{cx}" y1="{cy}" x2="{cx}" y2="{cy - 90}" stroke="{t["accent"]}" stroke-width="1.8" opacity="0.9"/>
    </g>

    {''.join(blip_svg)}
    <circle cx="{cx}" cy="{cy}" r="4.5" fill="{t["accent"]}"/>
    <circle cx="{cx}" cy="{cy}" r="92" fill="none" stroke="{t["accent"]}" stroke-width="1.2" opacity="0.45"/>
    <text x="{cx}" y="228" text-anchor="middle" class="font-mono" font-size="9.5" fill="{t["text_muted"]}" letter-spacing="1.4">LIDAR.SCAN // 360° LIVE</text>

    <!-- Oscilloscope trace -->
    <path d="{wave_d}" stroke="{t["accent"]}" stroke-width="1.2" fill="none" opacity="0.35"/>
  </g>
  <rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" rx="17.5" stroke="{t["border"]}" stroke-width="1.5"/>
</svg>
'''


def render_telemetry(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 900, 326

    # Left terminal specs
    specs = [
        ("role", "M.Sc. Robotics & AI @ TUM"),
        ("prev", "B.Sc. Comp. Eng. @ TU Berlin"),
        ("base", "Munich · Naumburg (Saale)"),
        ("core", "Python · C++ · ROS 2 · Linux"),
        ("ai/cv", "PyTorch · OpenCV · Gazebo"),
        ("web", "maxim.tk · IT & Systems"),
        ("langs", "DE · RU · EN"),
        ("since", f"GitHub {m['years']} yrs · {m['followers']} followers"),
    ]
    spec_rows = []
    for i, (k, v) in enumerate(specs):
        y = 70 + i * 24
        spec_rows.append(
            f'<text x="132" y="{y}" class="font-mono" font-size="11.5" font-weight="700" fill="{t["accent"]}">{escape(k)}</text>'
            f'<text x="178" y="{y}" class="font-mono" font-size="11.5" fill="{t["text_muted"]}">:</text>'
            f'<text x="190" y="{y}" class="font-mono" font-size="11.5" fill="{t["text"]}">{escape(v)}</text>'
        )

    # Neofetch color swatches
    swatches = [t["accent"], t["accent3"], t["accent2"], t["rose"], t["amber"], "#22c55e", t["text_sub"], t["text"]]
    swatch_svg = []
    for i, col in enumerate(swatches):
        swatch_svg.append(f'<rect x="{132 + i * 24}" y="260" width="18" height="10" rx="2.5" fill="{col}"/>')

    # Right panel KPI tiles
    kpis = [
        ("YEARLY CONTRIBS", f"{m['total_contribs']}", t["accent"]),
        ("COMMITS · PRS", f"{m['commits']} · {m['prs']} PRs", t["accent3"]),
        ("BEST / STREAK", f"{m['longest_streak']}d · {m['current_streak']}d now", t["amber"]),
        ("OWN REPOS", f"{m['repo_count']} ({m['active_days']}d active)", t["accent2"]),
    ]
    kpi_svg = []
    for idx, (label, val, col) in enumerate(kpis):
        col_i = idx % 2
        row_i = idx // 2
        kx = 478 + col_i * 206
        ky = 54 + row_i * 62
        kpi_svg.append(
            f'<rect x="{kx}" y="{ky}" width="196" height="52" rx="10" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1"/>'
            f'<rect x="{kx}" y="{ky + 10}" width="3.5" height="32" rx="1.75" fill="{col}"/>'
            f'<text x="{kx + 14}" y="{ky + 20}" class="font-mono" font-size="9.5" font-weight="600" fill="{t["text_muted"]}" letter-spacing="0.8">{escape(label)}</text>'
            f'<text x="{kx + 14}" y="{ky + 41}" class="font-sans" font-size="17" font-weight="800" fill="{t["text"]}">{escape(val)}</text>'
        )

    # Stacked Language Bar + 2-column legend
    bar_x, bar_y, bar_w, bar_h = 478, 206, 402, 12
    lang_rects = []
    lang_legend = []
    cur_x = float(bar_x)
    total_pct = sum(l["pct"] for l in m["languages"]) or 100.0
    for idx, lang in enumerate(m["languages"]):
        seg_w = max(4.0, (lang["pct"] / total_pct) * bar_w)
        if idx == len(m["languages"]) - 1:
            seg_w = max(4.0, (bar_x + bar_w) - cur_x)
        lang_rects.append(
            f'<rect x="{cur_x:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" fill="{lang["color"]}"/>'
        )
        cur_x += seg_w

        col_i = idx % 2
        row_i = idx // 2
        lx = 478 + col_i * 206
        ly = 242 + row_i * 26
        lang_legend.append(
            f'<circle cx="{lx + 6}" cy="{ly - 4}" r="4.5" fill="{lang["color"]}"/>'
            f'<text x="{lx + 18}" y="{ly}" class="font-mono" font-size="11.5" font-weight="600" fill="{t["text"]}">{escape(lang["name"])}</text>'
            f'<text x="{lx + 194}" y="{ly}" text-anchor="end" class="font-mono" font-size="11.5" fill="{t["text_sub"]}">{lang["pct"]:.1f}%</text>'
        )

    return f'''<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6"/>
    </clipPath>
    <linearGradient id="rankGrad" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{t["accent"]}"/>
      <stop offset="100%" stop-color="{t["accent2"]}"/>
    </linearGradient>
  </defs>
  <style>
    .font-sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    .font-mono {{ font-family: "JetBrains Mono", "Fira Code", Consolas, "Liberation Mono", Menlo, monospace; }}
    @keyframes blink {{ 0%, 49% {{ opacity: 1; }} 50%, 100% {{ opacity: 0; }} }}
    @keyframes visorScan {{ 0%, 100% {{ transform: translateX(0px); }} 50% {{ transform: translateX(30px); }} }}
    @keyframes pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.4; }} }}
    .cursor {{ animation: blink 1s step-end infinite; }}
    .visor-dot {{ animation: visorScan 2.6s ease-in-out infinite; }}
    .pulse {{ animation: pulse 2s ease-in-out infinite; }}
  </style>

  <!-- LEFT PANEL: NEOFETCH TERMINAL -->
  <rect x="0.75" y="0.75" width="440.5" height="{h - 1.5}" rx="16" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>
  <path d="M 1 16.75 A 16 16 0 0 1 16.75 1 L 425.25 1 A 16 16 0 0 1 441 16.75 L 441 36 L 1 36 Z" fill="{t["card_alt"]}"/>
  <line x1="1" y1="36" x2="441" y2="36" stroke="{t["border"]}" stroke-width="1"/>
  <circle cx="20" cy="18.5" r="5" fill="#fb7185"/>
  <circle cx="36" cy="18.5" r="5" fill="#fbbf24"/>
  <circle cx="52" cy="18.5" r="5" fill="#34d399"/>
  <text x="221" y="22.5" text-anchor="middle" class="font-mono" font-size="11" font-weight="600" fill="{t["text_sub"]}">maxim@tum-robotics: ~</text>

  <!-- Cyber-Bot Vector Emblem -->
  <g transform="translate(22, 62)">
    <line x1="46" y1="0" x2="46" y2="16" stroke="{t["accent"]}" stroke-width="2"/>
    <circle cx="46" cy="0" r="4" fill="{t["accent"]}" class="pulse"/>
    <rect x="10" y="16" width="72" height="58" rx="14" fill="{t["bg"]}" stroke="{t["accent"]}" stroke-width="2"/>
    <!-- Ear mounts -->
    <rect x="3" y="34" width="7" height="22" rx="3" fill="{t["accent2"]}"/>
    <rect x="82" y="34" width="7" height="22" rx="3" fill="{t["accent2"]}"/>
    <!-- Visor -->
    <rect x="20" y="30" width="52" height="20" rx="7" fill="{t["pill_bg"]}" stroke="{t["border"]}" stroke-width="1"/>
    <circle cx="31" cy="40" r="4.5" fill="{t["accent"]}" class="visor-dot"/>
    <!-- Mouth telemetry bars -->
    <rect x="28" y="58" width="8" height="4" rx="2" fill="{t["accent3"]}"/>
    <rect x="40" y="58" width="12" height="4" rx="2" fill="{t["accent"]}"/>
    <rect x="56" y="58" width="8" height="4" rx="2" fill="{t["accent2"]}"/>
    <!-- Chassis label -->
    <rect x="14" y="84" width="64" height="20" rx="5" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>
    <text x="46" y="97.5" text-anchor="middle" class="font-mono" font-size="9.5" font-weight="700" fill="{t["accent"]}">ROS2 // C++</text>
    <text x="46" y="122" text-anchor="middle" class="font-mono" font-size="9" fill="{t["text_muted"]}">NEOFETCH v2.6</text>
  </g>

  {''.join(spec_rows)}
  {''.join(swatch_svg)}

  <!-- Bottom terminal prompt -->
  <line x1="18" y1="286" x2="424" y2="286" stroke="{t["border"]}" stroke-width="1"/>
  <text x="20" y="308" class="font-mono" font-size="11" font-weight="700" fill="{t["accent"]}">maxim@tum:~$</text>
  <text x="112" y="308" class="font-mono" font-size="11" fill="{t["text_sub"]}">./status --all  [OK]</text>
  <rect x="258" y="297" width="7" height="13" rx="1.5" fill="{t["accent"]}" class="cursor"/>

  <!-- RIGHT PANEL: LIVE TELEMETRY & CODE DNA -->
  <rect x="458.75" y="0.75" width="440.5" height="{h - 1.5}" rx="16" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>
  <circle cx="482" cy="27" r="4.5" fill="{t["accent"]}" class="pulse"/>
  <text x="494" y="31" class="font-mono" font-size="12" font-weight="700" fill="{t["text"]}" letter-spacing="1.1">LIVE GITHUB TELEMETRY</text>

  <!-- Rank Badge -->
  <rect x="802" y="15" width="78" height="24" rx="12" fill="url(#rankGrad)"/>
  <text x="841" y="30.5" text-anchor="middle" class="font-mono" font-size="10.5" font-weight="800" fill="#0b0f19">{escape(m["rank"])}</text>

  {''.join(kpi_svg)}

  <!-- Code DNA Section -->
  <text x="478" y="196" class="font-mono" font-size="10.5" font-weight="700" fill="{t["text_sub"]}" letter-spacing="1">CODE DNA · CORE ENGINEERING STACK</text>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" fill="{t["bar_bg"]}"/>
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
    num_weeks = len(weeks)

    # Isometric projection vectors (painter's order: w=0..N-1, d=0..6 is strictly back-to-front)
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
            di = day["weekday"]  # 0=Sun..6=Sat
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

            # Base & top diamond vertices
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
                    f'<line x1="{cx:.1f}" y1="{cy - ph:.1f}" x2="{bx:.1f}" y2="{by + 6:.1f}" stroke="{t["accent2"]}" stroke-width="1" stroke-dasharray="2 2"/>'
                    f'<polygon points="{bx:.1f},{by - 6:.1f} {bx + 5:.1f},{by:.1f} {bx:.1f},{by + 6:.1f} {bx - 5:.1f},{by:.1f}" fill="{t["accent"]}" class="beacon"/>'
                    f'<rect x="{bx + 10:.1f}" y="{by - 10:.1f}" width="78" height="19" rx="5" fill="{t["pill_bg"]}" stroke="{t["accent2"]}" stroke-width="1"/>'
                    f'<text x="{bx + 49:.1f}" y="{by + 3:.1f}" text-anchor="middle" class="font-mono" font-size="9.5" font-weight="700" fill="{t["text"]}">PEAK {cnt} ⚡</text>'
                )

    # Weekday equalizer widget (top-right)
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

    # Bottom intensity legend swatches
    legend_svg = []
    for i, (top_c, _, _) in enumerate(iso_levels):
        legend_svg.append(f'<rect x="{68 + i * 16}" y="311" width="11" height="11" rx="2.5" fill="{top_c}"/>')

    return f'''<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="skyBg" x1="0" y1="0" x2="{w}" y2="{h}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["bg"]}"/>
      <stop offset="100%" stop-color="{t["card"]}"/>
    </linearGradient>
    <radialGradient id="skyGlow" cx="50%" cy="62%" r="50%">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.12"/>
      <stop offset="60%" stop-color="{t["accent2"]}" stop-opacity="0.05"/>
      <stop offset="100%" stop-color="{t["bg"]}" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <style>
    .font-sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    .font-mono {{ font-family: "JetBrains Mono", "Fira Code", Consolas, "Liberation Mono", Menlo, monospace; }}
    @keyframes floatBeacon {{ 0%, 100% {{ transform: translateY(0px); opacity: 1; }} 50% {{ transform: translateY(-4px); opacity: 0.7; }} }}
    @keyframes glowTower {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.82; }} }}
    .beacon {{ animation: floatBeacon 2.2s ease-in-out infinite; }}
    .peak-tower {{ animation: glowTower 2.6s ease-in-out infinite; }}
  </style>

  <rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" rx="16" fill="url(#skyBg)" stroke="{t["border"]}" stroke-width="1.5"/>
  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="16" fill="url(#skyGlow)"/>

  <!-- Header -->
  <text x="26" y="34" class="font-mono" font-size="13" font-weight="700" fill="{t["text"]}" letter-spacing="1.2">3D ISOMETRIC CONTRIBUTION SKYLINE</text>
  <text x="26" y="52" class="font-mono" font-size="10.5" fill="{t["text_sub"]}">52-WEEK ACTIVITY TOPOLOGY · {m["total_contribs"]} TOTAL · PEAK {m["max_day_count"]} ON {escape(m["max_day_date"])}</text>

  <!-- Weekday Rhythm Mini-Chart -->
  <rect x="704" y="16" width="174" height="68" rx="10" fill="{t["card_alt"]}" stroke="{t["border"]}" stroke-width="1"/>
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

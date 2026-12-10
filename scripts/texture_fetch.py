#!/usr/bin/env python3
"""Find free CC0 PBR textures on Poly Haven and ambientCG and get them ready for Roblox.

Standard library only (Windows, macOS, Linux). Prints JSON on stdout.

  python texture_fetch.py search "mossy brick" [--source all|polyhaven|ambientcg] [--limit 8] [--thumbs DIR]
  python texture_fetch.py maps polyhaven:mossy_brick [--res 1k|2k] [--out DIR]
  python texture_fetch.py maps ambientcg:Bricks101   [--res 1k|2k]  --out DIR

`maps` returns one entry per Roblox MaterialVariant slot (ColorMap, NormalMap,
RoughnessMap, MetalnessMap). Poly Haven entries carry a direct image URL (for the
Studio MCP `upload_image` tool); with --out they are also saved locally.
ambientCG only serves zip files, so it always needs --out: the four maps are
extracted there for an Open Cloud upload from an approved folder.
"""
from __future__ import annotations

import argparse
import html
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

# Poly Haven's API terms require a unique User-Agent per app; requests without one get HTTP 403.
UA = "roblox-texture-gatherer/1.0 (Claude Code skill)"
STUD_M = 0.28  # 1 Roblox stud = 28 cm (create.roblox.com/docs/physics/units)
CACHE = Path(os.environ.get("RTG_CACHE") or Path.home() / ".cache" / "roblox-texture-gatherer")
MAX_ZIP_BYTES = 80 * 1024 * 1024  # a 2K-JPG ambientCG zip is ~35 MB; refuse anything far bigger
MAX_MAP_BYTES = 64 * 1024 * 1024  # one unpacked map; guards against a zip bomb
STOP = {"a", "an", "the", "of", "and", "for", "with", "texture", "textures", "seamless", "pbr", "material"}

# First matching rule wins. Values are Enum.Material names that exist in Roblox.
BASE_MATERIAL_RULES = [
    (("diamond plate", "diamond_plate", "tread plate"), "DiamondPlate"),
    (("rust", "corroded"), "CorrodedMetal"),
    (("metal", "steel", "iron", "aluminium", "aluminum", "copper", "brass"), "Metal"),
    (("cobblestone", "cobble"), "Cobblestone"),
    (("brick",), "Brick"),
    (("roof tile", "roof_tile", "clay roof"), "ClayRoofTiles"),
    (("shingle", "roofing"), "RoofShingles"),
    (("tile", "tiles"), "CeramicTiles"),
    (("marble",), "Marble"),
    (("granite",), "Granite"),
    (("slate",), "Slate"),
    (("sandstone",), "Sandstone"),
    (("limestone",), "Limestone"),
    (("basalt",), "Basalt"),
    (("asphalt", "road"), "Asphalt"),
    (("pavement", "paving", "paving stones"), "Pavement"),
    (("plaster", "stucco"), "Plaster"),
    (("concrete", "cement"), "Concrete"),
    (("gravel", "pebble"), "Pebble"),
    (("rock", "stone", "cliff"), "Rock"),
    (("plank", "planks", "floorboard", "parquet", "wood floor"), "WoodPlanks"),
    (("wood", "bark", "timber"), "Wood"),
    (("leaf", "leaves", "foliage"), "LeafyGrass"),
    (("grass", "moss", "lawn"), "Grass"),
    (("mud",), "Mud"),
    (("snow",), "Snow"),
    (("ice",), "Ice"),
    (("sand",), "Sand"),
    (("ground", "soil", "dirt", "forest floor", "terrain"), "Ground"),
    (("carpet", "rug"), "Carpet"),
    (("leather",), "Leather"),
    (("fabric", "cotton", "denim", "wool", "fleece", "cloth", "knitted", "velvet", "canvas"), "Fabric"),
    (("cardboard",), "Cardboard"),
    (("rubber",), "Rubber"),
]

PH_SLOTS = {"ColorMap": "Diffuse", "NormalMap": "nor_gl", "RoughnessMap": "Rough", "MetalnessMap": "Metal"}
# Roblox only accepts OpenGL tangent-space normal maps: NormalGL, never NormalDX.
ACG_SLOTS = {"ColorMap": "_Color", "NormalMap": "_NormalGL", "RoughnessMap": "_Roughness", "MetalnessMap": "_Metalness"}


_TLS = []  # fallback context, built on first certificate failure


def _fallback_context() -> ssl.SSLContext:
    """python.org builds on macOS ship without CA certificates until 'Install Certificates.command' runs."""
    ctx = ssl.create_default_context()
    try:
        import certifi  # optional
        ctx.load_verify_locations(certifi.where())
    except ImportError:
        if sys.platform == "darwin":
            pem = subprocess.run(
                ["/usr/bin/security", "find-certificate", "-a", "-p",
                 "/System/Library/Keychains/SystemRootCertificates.keychain", "/Library/Keychains/System.keychain"],
                capture_output=True, text=True).stdout
            if pem:
                ctx.load_verify_locations(cadata=pem)
    return ctx


def _open(url: str, timeout: int, limit: int | None, ctx=None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(limit + 1) if limit else r.read()
    if limit and len(data) > limit:
        raise ValueError(f"{url} is bigger than {limit // 1048576} MB; use --res 1k")
    return data


def _is_tls(e: Exception) -> bool:
    return isinstance(e, urllib.error.URLError) and isinstance(e.reason, ssl.SSLError)


def fetch(url: str, timeout: int = 60, limit: int | None = None) -> bytes:
    try:
        return _open(url, timeout, limit, _TLS[0] if _TLS else None)
    except urllib.error.URLError as e:
        if not _is_tls(e):
            raise
    if not _TLS:
        _TLS.append(_fallback_context())
        try:
            return _open(url, timeout, limit, _TLS[0])
        except urllib.error.URLError as e:
            if not _is_tls(e):
                raise
    curl = shutil.which("curl")  # ships with Windows 10+ and macOS, and uses the system's certificates
    if curl:
        p = subprocess.run([curl, "-fsSL", "--max-time", str(timeout), "-A", UA, url], capture_output=True)
        if p.returncode == 0:
            if limit and len(p.stdout) > limit:
                raise ValueError(f"{url} is bigger than {limit // 1048576} MB; use --res 1k")
            return p.stdout
    raise urllib.error.URLError("TLS certificate check failed. macOS: run 'Install Certificates.command' in "
                                "/Applications/Python 3.x/. Windows: run Windows Update, or check antivirus HTTPS scanning.")


def fetch_json(url: str):
    return json.loads(fetch(url))


def guess_base_material(words: list[str]) -> str:
    text = " " + " ".join(w.lower().replace("_", " ") for w in words) + " "
    for keys, mat in BASE_MATERIAL_RULES:
        for k in keys:
            if re.search(r"(?<![a-z])" + re.escape(k.replace("_", " ")) + r"s?(?![a-z])", text):
                return mat
    return "Plastic"


def studs_for(width_m: float | None) -> float | None:
    if not width_m:
        return None
    return round(width_m / STUD_M, 1)


def query_words(q: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", q.lower()) if w and w not in STOP]


def stems(w: str) -> set[str]:
    """'mossy' -> moss, 'rusty' -> rust, 'bricks' -> brick, 'painted' -> paint: tags use the plain word."""
    out = {w}
    for suf in ("ies", "ing", "ed", "es", "y", "s"):
        if len(w) - len(suf) >= 4 and w.endswith(suf):
            out.add(w[: -len(suf)] + ("y" if suf == "ies" else ""))
    if len(w) > 4 and w[-1] == w[-2]:  # 'mossy' -> 'moss' already; 'grassy' -> 'grass'
        out.add(w[:-1])
    return out


def score(words: list[str], hay: str) -> int:
    """Whole-word match, or prefix match for stems of 4+ letters ('gray' must not match 'gravel')."""
    toks = set(re.split(r"[^a-z0-9]+", hay.lower()))
    return sum(1 for w in words
               if any(st in toks or (len(st) > 3 and any(t.startswith(st) for t in toks)) for st in stems(w)))


# ---------- Poly Haven ----------

def ph_all_textures() -> dict:
    """Poly Haven has no text search, so cache the full texture list (~900 entries) for a day."""
    f = CACHE / "polyhaven_textures.json"
    if f.exists() and time.time() - f.stat().st_mtime < 86400:
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            pass  # half-written cache: fetch again
    data = fetch_json("https://api.polyhaven.com/assets?t=textures")
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass  # no writable cache folder: still works, just slower
    return data


def ph_search(q: str, limit: int) -> list[dict]:
    words = query_words(q)
    hits = []
    for aid, a in ph_all_textures().items():
        hay = " ".join([aid, a.get("name", ""), " ".join(a.get("tags", [])),
                        " ".join(a.get("categories", [])), a.get("category", "")]).lower()
        n = score(words, hay)
        if n == 0:
            continue
        in_name = score(words, (aid + " " + a.get("name", "")).lower())  # 'Mossy Brick' beats a tag-only match
        hits.append((n, in_name, a.get("download_count", 0), aid, a))
    hits.sort(key=lambda h: (-h[0], -h[1], -h[2]))
    out = []
    for n, _, _, aid, a in hits[:limit]:
        dims = a.get("dimensions") or []
        width_m = (dims[0] / 1000.0) if dims else None  # Poly Haven dimensions are in millimetres
        out.append({
            "ref": f"polyhaven:{aid}",
            "source": "Poly Haven",
            "name": a.get("name", aid),
            "matched_words": n,
            "of_words": len(words),
            "page": f"https://polyhaven.com/a/{aid}",
            "thumbnail": f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?width=256&height=256",
            "has_metalness": None,  # known after `maps`
            "real_width_m": width_m,
            "studs_per_tile": studs_for(width_m),
            "base_material": guess_base_material([aid, a.get("name", "")] + a.get("tags", []) + a.get("categories", [])),
            "license": "CC0",
            "tags": a.get("tags", [])[:10],
        })
    return out


def ph_maps(aid: str, res: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", aid):
        raise SystemExit(f"error: bad Poly Haven id {aid!r}")
    files = fetch_json(f"https://api.polyhaven.com/files/{urllib.parse.quote(aid)}")
    maps = {}
    for slot, key in PH_SLOTS.items():
        entry = (files.get(key) or {}).get(res) or {}
        jpg = entry.get("jpg") or entry.get("png")
        if jpg:
            maps[slot] = {"url": jpg["url"], "bytes": jpg.get("size")}
    if not maps:
        raise SystemExit(f"error: no {res} maps for polyhaven:{aid} (check the id; try --res 1k)")
    info = fetch_json(f"https://api.polyhaven.com/info/{urllib.parse.quote(aid)}")
    dims = info.get("dimensions") or []
    width_m = (dims[0] / 1000.0) if dims else None
    return {
        "ref": f"polyhaven:{aid}",
        "name": info.get("name", aid),
        "page": f"https://polyhaven.com/a/{aid}",
        "maps": maps,
        "real_width_m": width_m,
        "studs_per_tile": studs_for(width_m),
        "base_material": guess_base_material([aid, info.get("name", "")] + info.get("tags", []) + info.get("categories", [])),
        "credit": f"{info.get('name', aid)} by {', '.join((info.get('authors') or {}).keys()) or 'Poly Haven'}, "
                  f"Poly Haven (CC0), https://polyhaven.com/a/{aid}. Powered by Poly Haven.",
    }


# ---------- ambientCG ----------

def acg_search(q: str, limit: int) -> list[dict]:
    """ambientCG ANDs exact tags ('mossy brick' finds nothing), so fall back to one query per word stem."""
    words = query_words(q)
    queries = [" ".join(words)] + sorted({st for w in words for st in stems(w)}, key=len, reverse=True)
    found: dict[str, dict] = {}
    for qq in queries:
        url = ("https://ambientcg.com/api/v2/full_json?type=Material&sort=Popular&include=tagData,displayData,previewData,mapData"
               f"&limit={max(limit, 10)}&q={urllib.parse.quote(qq)}")
        for a in fetch_json(url).get("foundAssets", []):
            found.setdefault(a["assetId"], a)
        if qq == queries[0] and len(found) >= limit:
            break  # the full query alone was enough
    out = []
    for aid, a in found.items():
        tags = a.get("tags", [])
        hay = " ".join([aid, a.get("displayName", ""), a.get("displayCategory", ""), " ".join(tags)]).lower()
        prev = a.get("previewImage") or {}
        out.append({
            "ref": f"ambientcg:{aid}",
            "source": "ambientCG",
            "name": a.get("displayName", aid),
            "matched_words": score(words, hay),
            "of_words": len(words),
            "page": f"https://ambientcg.com/view?id={aid}",
            "thumbnail": prev.get("256-PNG") or prev.get("128-PNG"),
            "has_metalness": "metalness" in (a.get("maps") or []),
            "real_width_m": None,  # ambientCG rarely publishes a physical size
            "studs_per_tile": None,
            "base_material": guess_base_material([aid, a.get("displayName", ""), a.get("displayCategory", "")] + tags),
            "license": "CC0",
            "tags": tags[:10],
        })
    for r in out:
        r["_in_name"] = score(words, (r["ref"] + " " + r["name"]).lower())
    out.sort(key=lambda r: (-r["matched_words"], -r.pop("_in_name")))  # stable: keeps popularity order within ties
    return out[:limit]


def acg_maps(aid: str, res: str, out_dir: Path) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_]+", aid):
        raise SystemExit(f"error: bad ambientCG id {aid!r}")
    label = f"{res.upper()}-JPG"
    url = f"https://ambientcg.com/get?file={aid}_{label}.zip"
    data = fetch(url, timeout=300, limit=MAX_ZIP_BYTES)
    z = zipfile.ZipFile(io.BytesIO(data))
    dest = out_dir  # flat: Studio's approved upload folder may not cover subfolders
    dest.mkdir(parents=True, exist_ok=True)
    maps = {}
    for slot, suffix in ACG_SLOTS.items():
        for info in z.infolist():
            base = info.filename.rsplit("/", 1)[-1]
            if "__MACOSX" in info.filename or base.startswith("._") or info.file_size > MAX_MAP_BYTES:
                continue
            if base.endswith(suffix + ".jpg") or base.endswith(suffix + ".png"):
                ext = base.rsplit(".", 1)[-1]
                target = dest / f"{aid}{suffix}.{ext}"  # our own name: never trust paths inside the zip
                target.write_bytes(z.read(info))
                maps[slot] = {"file": str(target.resolve()), "bytes": info.file_size}
                break
    if "ColorMap" not in maps:
        raise SystemExit(f"error: no color map inside {url}")
    meta = (fetch_json(f"https://ambientcg.com/api/v2/full_json?id={aid}&include=tagData,displayData").get("foundAssets") or [{}])[0]
    return {
        "ref": f"ambientcg:{aid}",
        "name": meta.get("displayName", aid),
        "page": f"https://ambientcg.com/view?id={aid}",
        "maps": maps,
        "real_width_m": None,
        "studs_per_tile": None,
        "base_material": guess_base_material([aid, meta.get("displayName", ""), meta.get("displayCategory", "")] + meta.get("tags", [])),
        "credit": f"{meta.get('displayName', aid)}, ambientCG (CC0), https://ambientcg.com/view?id={aid}",
    }


# ---------- output helpers ----------

def save_thumbs(results: list[dict], folder: Path, query: str = "") -> str:
    folder.mkdir(parents=True, exist_ok=True)
    e = html.escape
    cards = []
    for i, r in enumerate(results, 1):
        local = ""
        if r.get("thumbnail"):
            name = f"{i:02d}_{r['ref'].replace(':', '_')}.png"
            try:
                (folder / name).write_bytes(fetch(r["thumbnail"]))
                r["thumbnail_file"] = str((folder / name).resolve())
                local = name
            except Exception as ex:  # a missing thumbnail must not lose the result
                r["thumbnail_error"] = str(ex)
        size = f"{r['real_width_m']:.2f} m wide, about {r['studs_per_tile']:g} studs" if r.get("real_width_m") else "size unknown"
        img = (f'<img src="{e(local)}" alt="{e(r["name"])}" width="256" height="256" loading="lazy">' if local
               else '<div class="ph">No preview</div>')
        cards.append(
            f'<li class="card">{img}<div class="body"><h2><span class="n">{i}</span> {e(r["name"])}</h2>'
            f'<p class="meta">{e(r["source"])} · {e(size)}</p>'
            f'<p class="meta">Roblox base material: <b>{e(r["base_material"])}</b></p>'
            f'<div class="ref"><code>{e(r["ref"])}</code>'
            f'<button type="button" class="copy" data-ref="{e(r["ref"])}" aria-label="Copy {e(r["ref"])}">Copy</button></div>'
            f'<a href="{e(r["page"])}" target="_blank" rel="noopener noreferrer">View on {e(r["source"])}'
            f'<span class="sr"> (opens in new tab)</span></a></div></li>')
    q = f"Textures for “{e(query)}”" if query else "Texture picks"
    body = "".join(cards) or '<li class="card"><div class="body"><p>No textures found.</p></div></li>'
    page = ("<!doctype html><html lang=en><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{q}</title><style>"
            ":root{color-scheme:light dark;--bg:#f5f5f4;--fg:#1c1917;--mut:#57534e;--card:#fff;--bd:#d6d3d1;--ac:#0b5cad;--ph:#e7e5e4}"
            "@media(prefers-color-scheme:dark){:root{--bg:#121212;--fg:#f2f2f2;--mut:#b4b4b4;--card:#1d1d1d;--bd:#3a3a3a;--ac:#8ec5ff;--ph:#2a2a2a}}"
            "*{box-sizing:border-box}body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}"
            "@media(min-width:700px){body{padding:24px 32px}}"
            "header,ul{max-width:1280px;margin:0 auto}h1{font-size:1.5rem;line-height:1.25;margin:0 0 4px;overflow-wrap:anywhere}"
            "header p{margin:0 0 20px;color:var(--mut)}"
            "ul{list-style:none;padding:0;display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(min(100%,240px),1fr))}"
            ".card{background:var(--card);border:1px solid var(--bd);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}"
            ".card img,.ph{display:block;width:100%;height:auto;aspect-ratio:1;object-fit:cover;background:var(--ph)}"
            ".ph{display:grid;place-items:center;color:var(--mut)}"
            ".body{padding:12px;display:flex;flex-direction:column;gap:6px}"
            "h2{font-size:1.05rem;line-height:1.3;margin:0;overflow-wrap:anywhere}"
            ".n{display:inline-block;min-width:1.6em;padding:0 6px;border-radius:99px;border:1px solid var(--fg);text-align:center;font-size:.9rem}"
            ".meta{margin:0;color:var(--mut);font-size:.9rem}.meta b{color:var(--fg);font-weight:600}"
            ".ref{display:flex;gap:8px;align-items:center}"
            "code{flex:1;min-width:0;overflow-wrap:anywhere;font-size:.85rem;padding:6px 8px;border:1px solid var(--bd);border-radius:6px;user-select:all}"
            "button{min-height:44px;min-width:64px;padding:0 12px;font:inherit;font-size:.9rem;color:var(--fg);background:transparent;"
            "border:1px solid var(--fg);border-radius:6px;cursor:pointer}"
            "a{color:var(--ac);display:inline-flex;align-items:center;min-height:44px}"
            "a:focus-visible,button:focus-visible{outline:3px solid var(--ac);outline-offset:2px}"
            ".sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}"
            "footer{max-width:1280px;margin:20px auto 0;color:var(--mut);font-size:.9rem}"
            "@media(prefers-reduced-motion:no-preference){button{transition:background-color .15s}button:hover{background:var(--ph)}}"
            f"</style><header><h1>{q}</h1><p>Pick one: say its number, or copy its ref.</p></header>"
            f"<ul>{body}</ul>"
            "<footer><p>Textures from Poly Haven and ambientCG, all CC0. Powered by Poly Haven.</p></footer>"
            "<script>document.addEventListener('click',function(ev){var b=ev.target.closest('.copy');if(!b)return;"
            "var t=b.dataset.ref,c=b.previousElementSibling;function done(m){b.textContent=m;setTimeout(function(){b.textContent='Copy'},1500)}"
            "function sel(){var r=document.createRange();r.selectNodeContents(c);var s=getSelection();s.removeAllRanges();s.addRange(r)}"
            "function old(){try{sel();done(document.execCommand('copy')?'Copied':'Press Ctrl+C')}catch(x){done('Press Ctrl+C')}}"
            "if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(function(){done('Copied')},old)}else old()});"
            "</script>")
    gallery = folder / "gallery.html"
    gallery.write_text(page, encoding="utf-8")
    return str(gallery.resolve())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--source", choices=["all", "polyhaven", "ambientcg"], default="all")
    s.add_argument("--limit", type=lambda v: max(1, min(25, int(v))), default=6, help="results per source (1-25)")
    s.add_argument("--thumbs", help="folder to save thumbnails and gallery.html")
    m = sub.add_parser("maps")
    m.add_argument("ref", help="polyhaven:<id> or ambientcg:<id>")
    m.add_argument("--res", choices=["1k", "2k"], default="1k")
    m.add_argument("--out", help="folder to save the map images in")
    a = p.parse_args()

    if a.cmd == "search":
        results, errors = [], {}
        for name, fn in (("polyhaven", ph_search), ("ambientcg", acg_search)):
            if a.source in ("all", name):
                try:
                    results += fn(a.query, a.limit)
                except Exception as e:  # one site down must not hide the other's results
                    errors[name] = str(e)
        results.sort(key=lambda r: -r["matched_words"])
        out = {"query": a.query, "results": results, "errors": errors}
        if a.thumbs:
            out["gallery"] = save_thumbs(results, Path(a.thumbs), a.query)
        print(json.dumps(out, indent=2))
        return

    source, _, aid = a.ref.partition(":")
    if source == "polyhaven":
        res = ph_maps(aid, a.res)
        if a.out:
            dest = Path(a.out)
            dest.mkdir(parents=True, exist_ok=True)
            for slot, mp in res["maps"].items():
                ext = urllib.parse.urlparse(mp["url"]).path.rsplit(".", 1)[-1]
                target = dest / f"{aid}_{slot}.{ext}"
                target.write_bytes(fetch(mp["url"], timeout=300))
                mp["file"] = str(target.resolve())
    elif source == "ambientcg":
        if not a.out:
            raise SystemExit("error: ambientCG only serves zip files; pass --out <approved upload folder>")
        res = acg_maps(aid, a.res, Path(a.out))
    else:
        raise SystemExit("error: ref must start with polyhaven: or ambientcg:")
    res["missing_slots"] = [s for s in PH_SLOTS if s not in res["maps"]]
    if a.out:
        credits = Path(a.out) / "CREDITS.md"
        line = f"- {res['credit']}\n"
        if not credits.exists() or line not in credits.read_text(encoding="utf-8", errors="replace"):
            with credits.open("a", encoding="utf-8") as f:
                f.write(line)
        res["credits_file"] = str(credits.resolve())
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        sys.exit(f"error: HTTP {e.code} from {e.url}")
    except urllib.error.URLError as e:
        sys.exit(f"error: network: {e.reason}")
    except (OSError, ValueError, KeyError, IndexError, zipfile.BadZipFile) as e:
        sys.exit(f"error: {type(e).__name__}: {e}")

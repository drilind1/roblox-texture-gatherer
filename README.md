# roblox-texture-gatherer

A Claude Code skill for Roblox Studio. Ask for a texture ("mossy stone walls", "rusty metal floor")
and Claude:
1. searches **Poly Haven** and **ambientCG** (free CC0 textures),
2. shows you a preview gallery to pick from,
3. uploads the maps to Roblox,
4. builds a custom material (`MaterialVariant`) with the right tile size and applies it to your parts,
5. takes a screenshot in Studio to check the result.

## What you need
- Roblox Studio with the **Studio MCP server** enabled and connected to Claude Code:
  https://create.roblox.com/docs/studio/mcp
- Claude Code on the same computer as Studio (Windows or Mac).
- Python 3.7 or newer (`python --version`). Nothing else to install.

## Install
Copy this whole folder into your Claude Code skills folder, then restart Claude Code.

- **Windows:** `%USERPROFILE%\.claude\skills\roblox-texture-gatherer\`
- **macOS:** `~/.claude/skills/roblox-texture-gatherer/`

The folder must contain `SKILL.md` directly, plus `scripts/texture_fetch.py`.

## One-time Studio setup for ambientCG textures
Poly Haven textures upload without any setup. ambientCG only offers zip files, so Claude extracts the
maps into a folder and uploads them through Studio's Open Cloud permissions:

1. The place must belong to a **published** game.
2. In Studio, click **MCP** (bottom-right) ⟩ **MCP Permissions** and turn on **Publish & manage assets**.
3. In the same tab, add an **upload folder**, for example `Documents\Roblox\textures`. Tell Claude to use
   that folder.

## Use it
Just ask in Claude Code with Studio open:

> Find a mossy brick texture and put it on workspace.Castle.Walls

> Make the lobby floor look like rusty metal, use ambientCG

> Give me 6 options for a sci-fi floor, I'll pick

Everything you upload is listed in `CREDITS.md` in the textures folder. The textures are CC0, so you
owe no credit, but it's handy to know where they came from.

## Try the script on its own
```
python scripts/texture_fetch.py search "wood planks" --thumbs picks
python scripts/texture_fetch.py maps polyhaven:weathered_brown_planks
python scripts/texture_fetch.py maps ambientcg:Planks037A --out textures
```

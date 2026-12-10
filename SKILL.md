---
name: roblox-texture-gatherer
description: Use when a Roblox Studio user wants real textures or a custom material on parts, walls, floors, terrain or a whole map - "find a brick texture", "make my floor look realistic", "mossy stone walls", "rusty metal", PBR textures, MaterialVariant, MaterialService, Material Manager, Poly Haven, ambientCG, CC0 textures - or when uploaded texture IDs show nothing, the texture looks stretched, tiny or inverted, or upload_image rejects a local file.
---

# Roblox Texture Gatherer

Finds free CC0 PBR textures on **Poly Haven** and **ambientCG**, lets the user pick from a
preview gallery, uploads the maps to Roblox, and builds a `MaterialVariant` applied to their parts,
all through the official Roblox Studio MCP server.

`scripts/texture_fetch.py` (Python 3.7+, standard library only) does the website side. Run it from this
skill's folder: `python "<skill dir>/scripts/texture_fetch.py" ...` (`py` or `python3` if `python`
is not found). It prints JSON, or one `error: ...` line and exit code 1. A certificate error on a Mac
means the user must run `Install Certificates.command` from their Python folder.

## Roblox facts the agent gets wrong without this skill

| Fact | Consequence |
|---|---|
| Roblox only accepts **OpenGL** normal maps. Poly Haven `nor_gl`, ambientCG `_NormalGL`. | A DirectX map makes bumps look lit from the wrong side. The script always picks GL. |
| `MaterialVariant` has 4 texture slots: `ColorMap`, `NormalMap`, `RoughnessMap`, `MetalnessMap`. AO and displacement have **no slot**. | Don't download or upload them. |
| Studio MCP `upload_image` takes **HTTP URLs only**, not local file paths. | Poly Haven maps are direct URLs: upload them directly. ambientCG only serves zips, so those go through Open Cloud (route B). |
| An image must be uploaded as **`Image`**, not `Decal`. A Decal ID in a texture slot silently shows nothing. | Check every returned ID is an Image ID. |
| A part shows a variant only when `part.MaterialVariant == variant.Name` **and** `part.Material == variant.BaseMaterial`. Variants only work as children of `MaterialService`. | Set both on every part. |
| Tiling is `StudsPerTile`. 1 stud = 0.28 m. | The script derives it from Poly Haven's real-world size. Don't guess 8 when it gave a number. |
| The property for tiling style is `MaterialPattern` (`Regular` for brick, tiles, planks and plates; `Organic` for rock, ground and grass). | |
| `part.Color` tints the color map. | Ask before changing the user's colors. Don't silently reset them to white. |
| Textures up to 1024 px (1k) are plenty for parts (Roblox draws 1024 px over 8 studs). | Use `--res 1k` by default and `2k` only for huge surfaces. |

## Workflow

### 0. Find Studio
Load the Studio MCP tools with ToolSearch (for example `roblox studio upload_image execute_luau`;
the prefix depends on the user's config, such as `mcp__Roblox_Studio__`). Call `list_roblox_studios`.
Every later tool call takes its `studio_id`. If it returns nothing, stop and tell the user to open
Studio and enable the MCP server (Assistant ⟩ … ⟩ MCP, or the MCP button bottom-right). If several
Studios are open, name them and ask which one before changing anything.
`inspect_instance` the target (for example `workspace.Castle.Walls`) and note the parts' current
`Material` and `Color`.

### 1. Search and let the user pick
```
python texture_fetch.py search "mossy brick" --limit 6 --thumbs "<project>/textures/_picks"
```
- Each result has `ref` (such as `polyhaven:mossy_brick`), `matched_words`/`of_words`, `base_material`
  (a guess), `studs_per_tile` (Poly Haven only) and a thumbnail.
- Open `gallery.html` for the user (`start` on Windows, `open` on macOS), or Read the thumbnail PNGs
  yourself and describe them.
- Ask which one they want. Never pick for them when 2 or more fit, and never guess an asset ID that
  the search didn't return.
- Few or no hits: try a simpler word (`moss`, `cobblestone`) or `--source polyhaven` / `--source ambientcg`.

### 2. Get the maps
```
python texture_fetch.py maps polyhaven:mossy_brick                    # URLs for route A
python texture_fetch.py maps ambientcg:Bricks101 --out "<upload folder>"   # files for route B
```
Use `--out <project>/textures` for Poly Haven as well: it keeps local copies and appends the
`credit` line to `<out>/CREDITS.md` (without `--out` nothing is written, so record the `credit`
yourself). All maps are saved flat in `--out` (no subfolders), so approving that one folder in Studio is
enough. Write Windows paths without a trailing backslash (`"C:\Users\me\textures"`, not `"...\textures\"`).
`missing_slots` lists slots the texture doesn't have (MetalnessMap is usually
missing on non-metals: leave that slot empty).

**Base material:** `base_material` is a keyword guess. The user's words win: "rusty" means
`CorrodedMetal` even when the guess says `Metal`. It also sets footstep sounds and physics, so say
which one you're using.
**Tile size:** use `studs_per_tile` when it's a number. When it's null (ambientCG), start at 8 and
fix it in step 5 by looking.

### 3. Upload: one route per source
**Route A: Poly Haven, using `upload_image`.** Load its schema first (the field names can change
between Studio versions), then pass all the map URLs in one call. It returns a URL-to-asset-ID map.
`upload_image` creates Image assets, so its IDs go straight into the texture slots.

**Route B: ambientCG (local files), using `open_cloud_invoke`.** It needs three things:
1. The place belongs to a published game.
2. The user has enabled **Publish & manage assets** in Studio ⟩ MCP Permissions.
3. The user has approved the `--out` folder as an **upload folder** there. You cannot approve it
   yourself or move files into it to get around this.

Then, for each map:
- Get the creator with `execute_luau`:
  `return game.CreatorType == Enum.CreatorType.Group and ('{"groupId":"'..game.CreatorId..'"}') or ('{"userId":"'..game:GetService("StudioService"):GetUserId()..'"}')`
  and paste that JSON as `creationContext.creator`.
- `open_cloud_invoke` with `method: "POST"`, `endpoint: "/assets/v1/assets"`, `scopes: ["asset:write"]`, a
  multipart `request` field
  `{"assetType":"Image","displayName":"Bricks101_Color","description":"CC0 ambientCG","creationContext":{"creator":{"userId":"<id>"}}}`
  (`groupId` for a group), and the image as `fileContent` in `files`.
- It returns `operations/<id>`. Poll `GET /assets/v1/operations/<id>` (scope `asset:read`) every
  few seconds until `done: true`, then read `response.assetId`. Images go through moderation, which
  can take a minute. A rejected image comes back as an error: tell the user, don't retry it.

**Route C: no MCP upload possible.** Give the user the files (`--out`) and ask them to bulk-import in
Asset Manager, then paste the IDs back. Or they can build it by hand in the Material Manager.

### 4. Build and apply the material with `execute_luau` (datamodel `Edit`)
```lua
local MaterialService = game:GetService("MaterialService")
local CHS = game:GetService("ChangeHistoryService")
local NAME, BASE = "MossyBrick", Enum.Material.Brick          -- base_material from the script
local IDS = { ColorMap = 0, NormalMap = 0, RoughnessMap = 0 }   -- MetalnessMap only if uploaded
local TARGET = workspace.Castle.Walls

local rec = CHS:TryBeginRecording("Apply " .. NAME)           -- one Ctrl+Z undoes all of it
local mv = MaterialService:FindFirstChild(NAME) or Instance.new("MaterialVariant")
mv.Name = NAME
mv.BaseMaterial = BASE
for slot, id in IDS do
	local ok = pcall(function() mv[slot .. "Content"] = Content.fromAssetId(id) end)
	if not ok then mv[slot] = "rbxassetid://" .. id end        -- older Studio: string property
end
mv.StudsPerTile = 5.2                                          -- studs_per_tile, or 8 if null
mv.MaterialPattern = Enum.MaterialPattern.Regular              -- Organic for rock, ground, grass
mv.Parent = MaterialService

local n = 0
local function apply(p) if p:IsA("BasePart") then p.Material = BASE; p.MaterialVariant = NAME; n += 1 end end
if TARGET:IsA("BasePart") then apply(TARGET) end
for _, d in TARGET:GetDescendants() do apply(d) end
if rec then CHS:FinishRecording(rec, Enum.FinishRecordingOperation.Commit) end
return ("%s on %d parts"):format(NAME, n)
```
To make **every** part of that base material (and terrain) use it, call
`MaterialService:SetBaseMaterialOverride(BASE, NAME)` instead of the loop. Only do that when the
user asks for it.

### 5. Check it, then hand over
- `screen_capture` with the camera on the target. Too big or too small? Change `StudsPerTile` and
  capture again. Shows grey or default? Check the IDs are Image IDs and the part's Material equals
  `BaseMaterial`.
- Ask the user whether the tint looks right before changing `Color`.
- `save_place` with a note if they want it saved.
- Tell them where `CREDITS.md` is. The textures are CC0 and need no credit, but if a game or tool
  you build lists Poly Haven content, label it as coming from Poly Haven.

## Common mistakes
| Mistake | Fix |
|---|---|
| `upload_image` with `C:\...\color.jpg` | Local files go through route B; `upload_image` takes URLs. |
| Requests to Poly Haven get HTTP 403 | Its API requires a named User-Agent; the script sends one. Don't call the API with bare curl. |
| Guessing `mossy_brick` exists | Only use `ref`s the search returned. |
| Uploading the `_NormalDX` map, AO or displacement | GL normal plus color, roughness and metalness only. |
| Variant created but parts unchanged | Set `part.Material = BaseMaterial` as well as `MaterialVariant`. |
| `StudsPerTile` left at the default 10 | Use `studs_per_tile` and check with `screen_capture`. |

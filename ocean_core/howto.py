"""How to use the web map: short task guides that name the real UI controls (eval 2026-12-02 #5).

One source for GET /api/help `how_to`, MCP `get_how_to` (which the in-page chat also uses to
answer "How do I ...?" questions) and /llms.txt. Control names are written exactly as the page
shows them, in quotes; keep them in step with frontend/index.html and frontend/src when a label
changes (tests/backend/test_chat_howto.py checks the quoted labels against the frontend source).
"""
from __future__ import annotations

from .uploads import MAX_BYTES

# (id, task, steps)
_GUIDES: list[tuple[str, str, list[str]]] = [
    ("pick_place", "Find a country, EEZ, sea or world region", [
        "Type a name in the search box above the tabs (\"Search a country or region\"), then press \"Search\" or pick a result.",
        "Or press a region shortcut in the \"Place\" tab (for example \"Coral Sea\"), or click a country or EEZ on the map.",
        "The map zooms to the place and outlines it; its figures appear in the results panel under the map.",
    ]),
    ("compare_places", "Compare two or more places", [
        "Search the first place in the search box above the tabs and pick it.",
        "Search the next place and press \"+ Add\" next to it in the results (or press \"+ Add place\" in the details panel, or tick \"Map clicks add to the selection\" on the map, and click it on the map).",
        "The results panel shows the combined figures and a \"Compare\" table with one row per place.",
    ]),
    ("layers", "Turn datasets on or off, or view one alone", [
        "Under \"Map layers\" in the \"Place\" tab (on screen when the page opens), tick or untick a dataset (MPA, OECM, EBSA, IMMA, KBA, ...).",
        "Press \"only\" next to a dataset to view it alone; \"All\" and \"None\" turn every layer on or off.",
        "The category boxes (\"Already protected\", \"Should be protected\", \"Pressure\") turn a whole category on or off.",
        "Tick \"World regions\" (in the Regions group under \"Map layers\") to outline and name the continents and oceans.",
    ]),
    ("overlap", "See where datasets overlap", [
        "Under \"Map layers\" in the \"Place\" tab, turn on the datasets you want to compare.",
        "Choose \"Overlap only\" to draw just the area where the visible layers overlap.",
        "Or pick the analysis view \"Types overlap\" in the \"Analysis\" tab for areas where two or more important-area types overlap.",
    ]),
    ("gaps", "Show protection gaps", [
        "In the \"Analysis\" tab, under \"Analysis views\", pick \"Gaps: no overlap\" (important areas with no MPA or OECM overlap).",
        "\"Gap types\" picks which important-area types count.",
        "Pick a place to list its gaps in the results panel.",
    ]),
    ("export", "Download the figures", [
        "Pick one or more places.",
        "In the results panel, press \"CSV\" or \"JSON\" to download the statistics of the selected places.",
        "With no place picked (the whole world), open the \"Analysis\" tab and press \"CSV\" or \"JSON\" "
        "under \"Export report\": the same report.",
    ]),
    ("share_link", "Share the current map view", [
        "Press \"Link\" on the map (or in the results panel) to copy a link that opens the same view.",
    ]),
    ("draw_area", "Draw your own area", [
        "Press \"Draw area\" on the map and click to add points. Double-click, press Enter or press \"Finish\" to finish; Esc or \"Cancel\" stops.",
        "The area is added to the map as your own data, the same way as an uploaded file.",
    ]),
    ("upload", "Add your own data", [
        "Press \"Upload\" on the map, or open the \"Data\" tab and press \"Choose a GeoJSON file\" under \"Add your own dataset\".",
        f"Only GeoJSON is accepted (.geojson or .json FeatureCollection, up to {MAX_BYTES // (1024 * 1024)} MB). "
        "The map zooms to your data and lists it under \"Map layers\" in the \"Place\" tab, where \"only\" and \"Overlap only\" apply to it. Uploads are private to you and expire after 24 hours.",
    ]),
    ("display", "Change the theme, text size or map colours", [
        "Press \"Display\" at the top right.",
        "Pick a theme (\"Auto\", \"Light\" or \"Dark\"), make the text larger or smaller with \"A+\" and \"A−\" (\"Reset\" goes back), or choose \"Colour-blind safe\" under \"Map colours\".",
        "The choices are saved in this browser.",
    ]),
    ("navigate", "Zoom and pan the map", [
        "Drag the map or use the arrow buttons to pan; scroll or use \"+\" and \"−\" to zoom.",
        "\"World\" returns to the whole globe.",
    ]),
    ("data_sources", "See which data is used", [
        "Open the \"Data\" tab: \"Data sources\" lists each dataset with its version, record count and licence, and the \"Glossary\" explains each term.",
    ]),
    ("chat", "Ask the chat", [
        "Type in the chat box on the right (on smaller screens, press \"Ask the map\" at the top right first). The chat answers with computed figures and can change the layers, filters and map view for you.",
    ]),
]


def how_to() -> list[dict]:
    """[{id, task, steps}] in a fixed order."""
    return [{"id": i, "task": t, "steps": list(s)} for i, t, s in _GUIDES]

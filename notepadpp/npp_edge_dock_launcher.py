# -*- coding: utf-8 -*-
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS_DIR = (
    os.path.dirname(os.path.dirname(_HERE))
    if os.path.basename(_HERE) == "notepadpp"
    else _HERE
)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import npp_edge_dock

npp_edge_dock.show_live_preview()    # Live HTML / Markdown Preview
# npp_edge_dock.show_docs_viewer()   # Offline HTML Documentation Viewer
# npp_edge_dock.show_slide_preview() # Live Slideshow Deck Builder

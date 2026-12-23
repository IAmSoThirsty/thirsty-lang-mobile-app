"""Create the iOS WebView's classic-script bundle from the checked application source."""
from pathlib import Path
import shutil
import sys

here=Path(__file__).resolve().parent
source=here.parent/"src"/"tl_pocket"/"assets"
dest=Path(sys.argv[1]) if len(sys.argv)>1 else here/"ios"/"Pocket"/"Resources"
dest.mkdir(parents=True,exist_ok=True)
core=(source/"core.mjs").read_text()
app=(source/"app.mjs").read_text()
assert core.count("export class PocketNotes")==1
assert app.startswith('import { PocketNotes } from "./core.mjs";\n')
core=core.replace("export class PocketNotes","class PocketNotes",1)
app=app.split("\n",1)[1]
script='"use strict";\n(async () => {\n'+core+'\n'+app+'\n})();\n'
(dest/"native.js").write_text(script)
html=(source/"index.html").read_text().replace(
    "default-src 'self'; object-src 'none'; base-uri 'none'",
    "default-src 'none'; script-src 'self' file:; style-src 'self' file:; object-src 'none'; base-uri 'none'")
assert html.count('<script type="module" src="./app.mjs"></script>') == 1
(dest/"index.html").write_text(html.replace('<script type="module" src="./app.mjs"></script>',
                                           '<script defer src="./native.js"></script>'))
shutil.copyfile(source/"app.css",dest/"app.css")

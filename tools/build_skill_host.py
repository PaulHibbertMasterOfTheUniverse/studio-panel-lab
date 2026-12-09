"""Bundle the same handler and sounds used by the Alexa-hosted deployment."""
from pathlib import Path
import shutil
root = Path(__file__).resolve().parents[1]
app = root / 'studio_panel_skill'
shutil.copy2(root / 'lambda/index.js', app / 'skill.js')
(app / 'media').mkdir(exist_ok=True)
for name in ('input_ok_4.mp3', 'padd_3.mp3', 'processing3.mp3', 'scrshow.mp3'):
    shutil.copy2(root / 'media' / name, app / 'media' / name)

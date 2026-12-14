import json
from pathlib import Path
P=Path(__file__).resolve().parent.parent/'config'/'email_template.json'
def load_template(): return json.loads(P.read_text(encoding='utf-8'))

import ast, re
from pathlib import Path

files = list(Path('launcher').glob('*.py'))
all_src = ""
for f in files:
    all_src += f.read_text(encoding='utf-8')
extra = list(Path('apps').rglob('*.py')) + [Path('publish.py'), Path('launcher.py')] + list(Path('tools').glob('*.py'))
for f in extra:
    try:
        all_src += f.read_text(encoding='utf-8')
    except Exception:
        pass

for f in files:
    tree = ast.parse(f.read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name
            if name.startswith('__') and name.endswith('__'):
                continue
            uses = len(re.findall(r'\b' + re.escape(name) + r'\b', all_src))
            if uses <= 1:
                print(f"{f}:{node.lineno}: dead? {name} (refs={uses})")
print("SCAN_DONE")

"""Validate repository Markdown paths and the generated route inventory."""
import ast,json,re,sys
from pathlib import Path
from urllib.parse import unquote
root=Path.cwd()
issues=[]
count=0
for file in [*root.glob('*.md'),*(root/'site').rglob('*.md')]:
 if '.vitepress' in file.parts:continue
 for link in re.findall(r'\]\(([^)\n]+)\)',file.read_text('utf-8')):
  target=link.split('#')[0]
  if not target or '://' in target or target.startswith('mailto:'):continue
  path=(file.parent/unquote(target)).resolve()
  if not path.is_relative_to(root) or not path.exists():issues.append((file.name,target))
  count+=1
nodes=json.loads(Path('site/.vitepress/theme/network.json').read_text('utf8'))['nodes']
api=Path('site/development/api.md').read_text('utf8')
listed={a+' '+b for a,b in re.findall(r'\|([A-Z]+)\|\x60(/[^\x60]*)',api)}
routes={k for k,n in nodes.items() if n[3]=='接口'}
assert len(routes)==102 and routes==listed, (routes^listed)
for n,(name,file,line,kind) in nodes.items():
 if not Path(file).is_file() or line<1:issues.append(n)
for path in Path('windows/bundle').rglob('*.py'):ast.parse(path.read_text('utf-8-sig'))
print('checked',count,'relative links,',len(routes),'routes,',len(nodes),'source anchors')
if issues:print(issues[:20]);sys.exit(1)

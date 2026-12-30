"""Validate repository Markdown paths and the generated route inventory."""
import ast,json,re,sys
from pathlib import Path
from urllib.parse import unquote
root=Path.cwd()
issues=[]
count=0
import subprocess
tracked=set(subprocess.check_output(['git','ls-files','-z']).decode().split('\0'))
for file in (root/name for name in tracked if name.endswith('.md')):
 if '.vitepress' in file.parts:continue
 for link in re.findall(r'\]\(([^)\n]+)\)',file.read_text('utf-8')):
  target=link.split('#')[0]
  if not target or '://' in target or target.startswith('mailto:'):continue
  path=(file.parent/unquote(target)).resolve()
  if not path.is_relative_to(root) or not path.exists():issues.append((file.name,target))
  count+=1
graph=json.loads(Path('site/.vitepress/theme/network.json').read_text('utf8'))
nodes=graph['nodes']
api=Path('site/development/api.md').read_text('utf8')
listed={a+' '+b for a,b in re.findall(r'\|([A-Z]+)\|\x60(/[^\x60]*)',api)}
routes={k for k,n in nodes.items() if n[3]=='接口'}
assert routes and routes==listed, (routes^listed)
for a,b,kind in graph['edges']:
 if kind=='路由注册':
  fn,_,line,_=nodes[b]
  verb,path=a.split(' ',1)
  if f'|{verb}|\x60{path}\x60|\x60{fn}:{line}\x60|' not in api:issues.append(a)
tables={k for k,n in nodes.items() if n[3]=='数据表'}
dictionary=Path('site/development/database.md').read_text('utf8')
assert tables and all(name in dictionary for name in tables)
line_counts={}
for n,(name,file,line,kind) in nodes.items():
 if file not in line_counts:line_counts[file]=len(Path(file).read_bytes().splitlines())
 if not 1<=line<=line_counts[file]:issues.append(n)
for path in Path('windows/bundle').rglob('*.py'):ast.parse(path.read_text('utf-8-sig'))
print('checked',count,'relative links,',len(routes),'routes,',len(nodes),'source anchors')
if issues:print(issues[:20]);sys.exit(1)

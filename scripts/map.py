"""Generate a repository-local, inspectable source map without running application code."""
import ast,json,re
from pathlib import Path
from collections import defaultdict
root=Path('windows/bundle/app/apps/api/app')
web=Path('windows/bundle/app/apps/web/js')
nodes={}
edges={}
names=defaultdict(list)
tables={}
trees={}
def node(k,label,file,line,kind):
    nodes[k]=[label,file.as_posix(),line,kind]
def edge(a,b,how):
    if a!=b: edges[(a,b)]=how
for f in sorted(root.rglob('*.py')):
    t=ast.parse(f.read_text(encoding='utf-8-sig'))
    trees[f]=t
    literals={a.targets[0].id:a.value.value for a in t.body if isinstance(a,ast.Assign) and isinstance(a.targets[0],ast.Name) and isinstance(a.value,ast.Constant) and isinstance(a.value.value,str)}
    prefixes={a.targets[0].id:next((kw.value.value for kw in a.value.keywords if kw.arg=="prefix" and isinstance(kw.value,ast.Constant)),"") for a in t.body if isinstance(a,ast.Assign) and isinstance(a.targets[0],ast.Name) and isinstance(a.value,ast.Call) and getattr(a.value.func,"id","")=="APIRouter"}
    for d in ast.walk(t):
        if isinstance(d,ast.ClassDef):
            for a in d.body:
                if isinstance(a,ast.Assign) and ast.unparse(a.targets[0])=='__tablename__':
                    key=ast.literal_eval(a.value)
                    tables[d.name]=key
                    node(key,key,f,a.lineno,'数据表')
        if isinstance(d,(ast.FunctionDef,ast.AsyncFunctionDef)):
            k=f'{f.as_posix()}:{d.lineno}'
            names[d.name].append(k)
            node(k,d.name,f,d.lineno,'函数')
            for dec in d.decorator_list:
                if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute) and dec.func.attr in ('get','post','put','delete','patch','websocket') and dec.args and (isinstance(dec.args[0],ast.Constant) or getattr(dec.args[0],"id",None) in literals):
                    path=prefixes.get(ast.unparse(dec.func.value),"")+(dec.args[0].value if isinstance(dec.args[0],ast.Constant) else literals[dec.args[0].id])
                    if isinstance(path,str) and path.startswith('/'):
                        label=dec.func.attr.upper()+' '+path
                        node(label,label,f,dec.lineno,'接口')
                        edge(label,k,'路由注册')
sql_tables=set(re.findall(r'^\| \x60(\w+)\x60 \|',Path('site/development/database.md').read_text('utf8').split('## DDL')[1].split('\n## ')[0],re.M))
sql_re=re.compile(r'\b(?:FROM|JOIN|UPDATE|INTO|TABLE(?: IF NOT EXISTS)?)\s+('+'|'.join(sorted(sql_tables))+r')\b',re.I)
for f,t in trees.items():
    for x in ast.walk(t):
        if isinstance(x,ast.Constant) and isinstance(x.value,str):
            for match in sql_re.finditer(x.value):
                key=match[1].lower()
                if key not in nodes or 'table' in match[0].lower():
                    node(key,key,f,x.lineno+x.value.count('\n',0,match.start()),'数据表')
assert not sql_tables-nodes.keys(),sql_tables-nodes.keys()
class Visitor(ast.NodeVisitor):
    current=None
    def visit_FunctionDef(self,x):
        old=self.current
        self.current=f'{f.as_posix()}:{x.lineno}'
        for b in x.body:self.visit(b)
        self.current=old
    visit_AsyncFunctionDef=visit_FunctionDef
    def visit_Call(self,x):
        fn=x.func
        n=getattr(fn,'id',getattr(fn,'attr',None))
        if self.current and len(names[n])==1:
            edge(self.current,names[n][0],'方法名匹配' if isinstance(fn,ast.Attribute) else '调用名匹配')
        self.generic_visit(x)
    def visit_Constant(self,x):
        if self.current and isinstance(x.value,str):
            for m in sql_re.finditer(x.value):edge(self.current,m[1].lower(),'SQL 引用')
    def visit_Name(self,x):
        if self.current and x.id in tables:edge(self.current,tables[x.id],'ORM 引用')
for f,t in trees.items():Visitor().visit(t)
for f in sorted(web.glob('*.js')):
    if f.name in ('qrcode.js','exam_qr.js'):continue
    src=f.read_text(encoding='utf-8-sig')
    for m in re.finditer(r"""\b(fetch|consumeSolveStream)\s*\(\s*(['"\x60])(/[^'"\x60]+)\2\s*([,)])""",src):
        path=re.sub(r'\$\{[^}]+\}','{}',m[3]).split('?')[0]
        method='POST' if m[1]=='consumeSolveStream' else 'GET'
        if m[1]=='fetch' and m[4]==',':
            opt=re.match(r'\s*\{([^{}]*)',src[m.end():])
            if not opt or '...' in opt[1]:continue
            verb=re.search(r"""method\s*:\s*['"]([a-zA-Z]+)['"]""",opt[1])
            if verb:method=verb[1].upper()
            elif 'method' in opt[1] or src[m.end()+opt.end():][:1]!='}':continue
        matches=[k for k in nodes if k.startswith(method+' ') and re.sub(r'\{[^}]+\}','{}',k)==method+' '+path]
        if len(matches)==1:
            key=f.name+':'+str(m.start())
            node(key,f.name,f,src.count('\n',0,m.start())+1,'前端')
            edge(key,matches[0],'方法与路径模板')
trace=[
('上传原图',web/'student.js',"fetch('/api/v2/assets'"),('接收资源',root/'api/v2_assets.py','async def upload_asset('),
('启动解题',web/'student.js',"consumeSolveStream('/api/v2/solve/stream'"),
('视觉感知',root/'api/v2_solve.py','registry.call_vision_perception('),
('模式分支',root/'api/v2_solve.py','if retrieval_mode == "textbook_grounded":'),
('A · 编译提示词',root/'api/v2_solve.py','await compiler.compile_solve_messages('),
('A · 流式求解',root/'api/v2_solve.py','registry.stream_solve('),
('B · 考点检索',root/'api/v2_solve.py','await rag.retrieve_for_solve('),
('条件验算',root/'api/v2_solve.py','verify_math_solution,'),
('前端接收',web/'student.js','function consumeSolveStream(')]
chain=[]
for i,(label,f,pat) in enumerate(trace):
    lines=f.read_text(encoding='utf-8-sig').splitlines()
    line=next(j for j,l in enumerate(lines,1) if pat in l)
    node(str(i),label,f,line,'流程')
    chain.append(str(i))
for a,b in edges:assert a in nodes and b in nodes
print(len(nodes),'nodes,',len(edges),'edges')
Path('site/.vitepress/theme/network.json').write_text(json.dumps(dict(nodes=nodes,edges=[[a,b,r] for (a,b),r in edges.items()],chain=chain),ensure_ascii=False),encoding='utf-8')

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
            k=f'{f.stem}:{d.lineno}'
            names[d.name].append(k)
            node(k,d.name,f,d.lineno,'函数')
            for dec in d.decorator_list:
                if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute) and dec.func.attr in ('get','post','put','delete','patch','websocket') and dec.args and (isinstance(dec.args[0],ast.Constant) or getattr(dec.args[0],"id",None) in literals):
                    path=prefixes.get(ast.unparse(dec.func.value),"")+(dec.args[0].value if isinstance(dec.args[0],ast.Constant) else literals[dec.args[0].id])
                    if isinstance(path,str) and path.startswith('/'):
                        label=dec.func.attr.upper()+' '+path
                        node(label,label,f,dec.lineno,'接口')
                        edge(label,k,'路由注册')
class Visitor(ast.NodeVisitor):
    current=None
    def visit_FunctionDef(self,x):
        old=self.current
        self.current=f'{f.stem}:{x.lineno}'
        for b in x.body:self.visit(b)
        self.current=old
    visit_AsyncFunctionDef=visit_FunctionDef
    def visit_Call(self,x):
        fn=x.func
        n=getattr(fn,'id',getattr(fn,'attr',None))
        if self.current and len(names[n])==1:
            edge(self.current,names[n][0],'方法名匹配' if isinstance(fn,ast.Attribute) else '调用名匹配')
        self.generic_visit(x)
    def visit_Name(self,x):
        if self.current and x.id in tables:edge(self.current,tables[x.id],'ORM 引用')
for f,t in trees.items():Visitor().visit(t)
for f in sorted(web.glob('*.js')):
    if f.name in ('qrcode.js','exam_qr.js'):continue
    src=f.read_text(encoding='utf-8-sig')
    for k,(label,_,_,kind) in list(nodes.items()):
        if kind!='接口':continue
        path=label.split(' ')[1]
        if path=='/':continue
        reg=re.escape(path.split('{')[0])
        if '{' not in path:reg+=r"(?=[?'"+'"'+r"\x60])"
        m=re.search(r"['"+'"'+r"\x60]"+reg,src)
        if m:
            key=f.name+':'+str(m.start())
            node(key,f.name,f,src.count('\n',0,m.start())+1,'前端')
            edge(key,k,'路径候选' if '{' in path else '路径匹配')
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

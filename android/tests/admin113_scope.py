"""Host replay of Android's candidate heap and model compatibility check. No live data or network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, os
base=Path(__file__).resolve().parents[1]
j=Path(os.environ['JAVA_HOME'])/'bin' if 'JAVA_HOME' in os.environ else next((base/'tools').glob('jdk-17*/bin'))
src=(base/'app/Main.java').read_text('utf8')
def segment(begin,end):return src[src.index(begin):src.index(end,src.index(begin))]
code="""import java.io.*; import java.nio.*; import java.util.*; import static java.nio.charset.StandardCharsets.UTF_8;
class Main{
 static class JSONObject extends HashMap<String,String>{String optString(String k,String alt){return getOrDefault(k,alt);} String getString(String k){return get(k);}}
 static class JSONArray extends ArrayList<Object>{JSONArray put(Object o){add(o);return this;}}
 static class Admin {static JSONArray rank(Main a,String file,float[] q,JSONArray out,int n,Set<String> allowed,String space){return out;}}
 Map<String,Map<String,String[]>> scopes=new HashMap<>(); File data=new File("."); Set<String> cancelled=new HashSet<>(); String API="https://base";
 """+segment(" static class Hit"," // Build compact scope")+segment(" String vectorSpace"," String snapshotSpace")+segment(" static boolean accepts"," Set<String> scope")+src[src.index(" JSONArray search("):src.rindex("}")]+"""
 public static void main(String[]args)throws Exception{
  Main a=new Main();JSONObject cfg=new JSONObject();cfg.put("model","m1");
  String ref=a.vectorSpace(cfg);cfg.put("model","m2");assert !ref.equals(a.vectorSpace(cfg));
  cfg.put("model","m1");cfg.put("base","https://other");assert !ref.equals(a.vectorSpace(cfg));
  cfg.put("base","https://base");assert ref.equals(a.vectorSpace(cfg));
  String target=null;Set<String> ids=new HashSet<>();
  try(FileOutputStream f=new FileOutputStream("qv")){
   for(int i=0;i<601;i++){
    String id=UUID.randomUUID().toString();String[] row={i<300?"math":"chemistry",i<600?"high_school":"primary"};
    if(accepts(row,"chemistry","primary")){ids.add(id);target=id;}
    ByteBuffer b=ByteBuffer.allocate(3108).order(ByteOrder.LITTLE_ENDIAN);
    b.put(id.getBytes(UTF_8));b.putFloat(1);b.putFloat(i==600?1:0);f.write(b.array());
   }
  }
  float[] query=new float[768];query[0]=1;
  JSONArray scoped=a.search("qv",query,300,"id",ids,ref,true);
  assert ids.size()==1&&scoped.size()==1&&target.equals(((JSONArray)scoped.get(0)).get(0));
  assert a.search("qv",query,300,"id",ids,ref,false).isEmpty();
  a.cancelled.add("id");try{a.search("qv",query,300,"id",ids,ref,true);throw new AssertionError();}catch(InterruptedIOException expected){}
  System.out.println("031/105: 600 higher out-of-scope hits excluded, provider/model isolation, restore and cancellation passed");
 }
}"""
with TemporaryDirectory() as tmp:
 for cls in ('CatalogUpgrade','Provider','VectorRows'):
  (Path(tmp)/(cls+'.java')).write_text((base/'app'/(cls+'.java')).read_text('utf8').replace("package cn.starplus.tutor;",""),encoding="utf8")
 (Path(tmp)/'Main.java').write_text(code,encoding='utf8')
 subprocess.run([j/'javac','-encoding','UTF-8','Main.java'],cwd=tmp,check=True)
 subprocess.run([j/'java','-ea','Main'],cwd=tmp,check=True)

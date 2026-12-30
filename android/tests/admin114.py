"""Execute native config, candidate validation and DAG checks in a JVM with no network or user data."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'app/Admin.java').read_text('utf8')
def part(start,end):
    i=s.index(start)
    return s[i:s.index(end,i)]
java=r"""
import java.util.*;import java.nio.*;import java.net.*;import java.security.*;import static java.nio.charset.StandardCharsets.UTF_8;
public class Audit {
 static class JSONObject extends HashMap<String,Object>{
  static JSONObject copy;
  JSONObject(){} JSONObject(String s){putAll(copy);}
  public JSONObject put(String k,Object v){super.put(k,v);return this;}
  JSONObject getJSONObject(String k){return (JSONObject)get(k);}
  String optString(String k){return optString(k,"");}
  String optString(String k,String d){return getOrDefault(k,d).toString();}
  String getString(String k){return get(k).toString();}
  int getInt(String k){return (int)get(k);}
  int optInt(String k,int d){return (int)getOrDefault(k,d);}
  boolean optBoolean(String k){return (boolean)getOrDefault(k,false);}
  double getDouble(String k){return ((Number)get(k)).doubleValue();}
 }
 static class JSONArray extends ArrayList<Object>{
  JSONArray put(Object v){add(v);return this;} int length(){return size();}
  String getString(int n){return get(n).toString();}String optString(int n){return n<size()?getString(n):"";}
  JSONArray getJSONArray(int n){return (JSONArray)get(n);}
 }
 static class Main{
  static byte[] dec(String s){return Base64.getDecoder().decode(s);}
  static String enc(byte[] b){return Base64.getEncoder().encodeToString(b);}
  final String API="https://test.invalid";JSONObject cfg=new JSONObject();
 }
 Main a=new Main();
 void setCfg(JSONObject c){a.cfg=c;JSONObject.copy=c;}
 boolean autoIndex(){return false;} void reindex(){}
""" + part(" private static final String[] ROLES"," private static final SecureRandom")+part(" private static void require"," private static byte[] random")+part(" private static int bounded"," // No expiry")+part(" private static String signature"," static JSONArray rank")+part(" private static void checkGraph"," private JSONObject mergeGuardian")+r"""
 static JSONArray edge(String x,String y,String k){return new JSONArray().put(x).put(y).put(k);}
 public static void main(String[] args)throws Exception{
  Audit test=new Audit();for(String role:ROLES)test.a.cfg.put(role,new JSONObject().put("key","preserved"));
  JSONObject.copy=test.a.cfg;
  for(String role:Arrays.asList("coach","vision","embedding","diagram")){
   JSONObject o=new JSONObject().put("role",role).put("model","x").put("base",test.a.API).put("key","");
   if(!role.equals("embedding"))o.put("temperature",.3);
   test.update(o);
   JSONObject cfg=test.a.cfg.getJSONObject(role);
   assert cfg.getString("key").equals("preserved");
   if(role.equals("vision"))assert cfg.getDouble("temperature")==0;
   try {test.update(o.put("base","https://other.invalid"));throw new AssertionError();}catch(IllegalArgumentException ok){}
  }
  for(int[] bounds:new int[][]{{30,30,10,0},{900,900,300,32768},{180,180,60,1024},{180,180,301,0},{29,30,10,0},{901,50,30,0},{60,60,61,0},{60,60,20,1023},{60,60,20,32769}}){
   boolean valid=bounds[0]>=30&&bounds[0]<=900&&bounds[2]<=300&&bounds[2]<=bounds[1]&&(bounds[3]==0||bounds[3]>=1024&&bounds[3]<=32768);
   try{test.update(new JSONObject().put("role","limits").put("t",bounds[0]).put("d",bounds[1]).put("idle",bounds[2]).put("budget",bounds[3]));assert valid;}catch(IllegalArgumentException e){assert !valid;}
  }
  for(double rate:new double[]{.49,.5,2,2.01}){
   try{test.update(new JSONObject().put("role","speech").put("voice","test_1").put("rate",rate));assert rate>=.5&&rate<=2;}catch(IllegalArgumentException expected){assert rate<.5||rate>2;}
  }
  String pr="PREREQUISITE";
  JSONArray a=new JSONArray().put(edge("a","b",pr)),b=new JSONArray().put(edge("b","c",pr)).put(edge("c","a","RELATED"));
  checkGraph(a,b);b.put(edge("c","a",pr));try{checkGraph(a,b);throw new AssertionError();}catch(IllegalArgumentException ok){}
  ByteBuffer b1=ByteBuffer.allocate(768*4).order(ByteOrder.LITTLE_ENDIAN);
  assert !validVector(Main.enc(b1.array()));assert !validVector("x");
  b1.putFloat(1);assert validVector(Main.enc(b1.array()));b1.putFloat(Float.NaN);assert !validVector(Main.enc(b1.array()));
  JSONArray row=new JSONArray().put("id").put("math").put("primary").put("x").put("y");
  String first=signature(row,true,false);row.set(4,"changed");assert !first.equals(signature(row,true,false));
  System.out.println("086–088 actual role updates, empty key inheritance, endpoint change, temperature, nine limit cases, voice bounds OK");
  System.out.println("095/100/105 graph union cycle rejected, RELATED allowed, stale signatures and invalid vector detection OK");
 }
}
"""
with tempfile.TemporaryDirectory() as d:
    p=Path(d)
    (p/'Audit.java').write_text(java,'utf8')
    jdk=next((root/'tools').glob('jdk-17*/bin'))
    subprocess.run([jdk/'javac','-encoding','UTF-8','Audit.java'],cwd=p,check=True)
    subprocess.run([jdk/'java','-ea','Audit'],cwd=p,check=True)

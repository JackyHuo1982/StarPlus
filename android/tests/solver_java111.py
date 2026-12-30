"""Host JDK replay of production Java request assembly, queue, retries; network stubbed."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, os
root=Path(__file__).resolve().parents[1]
source=(root/'app/Main.java').read_text('utf8')
def chunk(start,end):
    i=source.index(start)
    return source[i:source.index(end,i)]
lanes=chunk('static ThreadPoolExecutor lane','final Set<String> outputSeen')
scheduler=chunk('@JavascriptInterface public void cancel','void requestModel').replace('@JavascriptInterface','').replace('\n }\n static class Retryable','\n static class Retryable')
compiler=chunk('boolean tts=role.equals("speech")','JSONObject details=new JSONObject')
program="""
import java.util.*;
import java.util.concurrent.*;
import java.net.*;
import java.io.*;
class Runner {
 static class SystemClock{static long elapsedRealtime(){return System.nanoTime()/1000000;}}
 static class JSONObject{
  final Map<String,Object> m=new HashMap<>();
  JSONObject(){}
  JSONObject(String s){}
  JSONObject put(String k,Object o){m.put(k,o);return this;}
  JSONObject remove(String k){m.remove(k);return this;}
  boolean optBoolean(String k){return Boolean.TRUE.equals(m.get(k));}
  int optInt(String k,int d){return (Integer)m.getOrDefault(k,d);}
  int optInt(String k){return optInt(k,0);}
  int getInt(String k){return (Integer)m.get(k);}
  String optString(String k){return (String)m.get(k);}
  String getString(String k){return (String)m.get(k);}
  double optDouble(String k,double d){return (Double)m.getOrDefault(k,d);}
  JSONArray getJSONArray(String k){return new JSONArray();}
 }
 static class JSONArray{int optInt(int n,int d){return 300;}}
 final Set<String> outputSeen=ConcurrentHashMap.newKeySet(),cancelled=ConcurrentHashMap.newKeySet();
 final Map<String,HttpURLConnection> calls=new ConcurrentHashMap<>();
 final ExecutorService pool=Executors.newSingleThreadExecutor();
 final JSONObject cfg=new JSONObject();
 final Map<String,Integer> attempts=new ConcurrentHashMap<>();
 final Map<String,String> errors=new ConcurrentHashMap<>();
 final CountDownLatch barrier=new CountDownLatch(1);
 void emit(String id,String kind,String msg){if(kind.equals("error"))errors.put(id,msg);}
 """+lanes+scheduler+"""
 JSONObject wire(String role,int max,int limit,boolean complex)throws Exception{
 long deadline=SystemClock.elapsedRealtime()+300000;
 int attempt=0;
 JSONObject body=new JSONObject().put("complex",complex);
 JSONObject model=new JSONObject().put("model","qwen3.8-max").put("max_tokens",max);
 JSONObject config=new JSONObject().put("budget",limit);
 """+compiler+"""
 return body;}
 void requestModel(String id,String role,JSONObject body,long deadline,int attempt)throws Exception{
  attempts.put(id,attempt+1);
  if(id.startsWith("hold"))barrier.await();
  if(id.equals("busy"))throw new Retryable("busy");
  if(id.equals("late"))outputSeen.add(id);
  if(id.equals("late")||id.equals("timeout"))throw new SocketTimeoutException();
  if(id.equals("auth")||id.equals("length"))throw new IOException("no retry");
 }
 void runAll()throws Exception{
  JSONObject v=wire("vision",0,0,true);
  assert Boolean.FALSE.equals(v.m.get("enable_thinking"))&&v.getInt("temperature")==0;
  assert wire("coach",0,0,false).getInt("max_tokens")==12288;
  assert wire("coach",4500,0,false).getInt("max_tokens")==4500;
  assert wire("diagram",0,0,true).getInt("thinking_budget")==8192;
  assert wire("diagram",0,0,false).getInt("thinking_budget")==6144;
  assert wire("diagram",0,3100,true).getInt("thinking_budget")==3100;
  assert wire("embedding",0,0,false).getInt("dimensions")==768;
  for(int i=0;i<50;i++)request("hold"+i,"coach","{}");
  assert errors.size()==44&&solver.getQueue().size()==4;
  cancel("hold5"); assert solver.getQueue().size()==3;
  request("recall","embedding","{}");request("read","vision","{}");request("speak","speech","{}");
  for(int i=0;i<100&&attempts.size()<5;i++)Thread.sleep(10);
  assert attempts.size()==5;
  barrier.countDown();
  while(!submissions.isEmpty())Thread.sleep(5);
  assert !attempts.containsKey("hold5")&&cancelled.isEmpty();
  for(String id:new String[]{"auth","length","timeout","late","busy"}){
   request(id,"diagram","{}");
   while(submissions.containsKey(id))Thread.sleep(5);
  }
  while(!submissions.isEmpty())Thread.sleep(5);
  assert attempts.get("auth")==1&&attempts.get("length")==1&&attempts.get("timeout")==2&&attempts.get("late")==1&&attempts.get("busy")==2;
  System.out.println("request roles & budgets passed, 50 submissions: 2 active, 4 pending, 44 rejected, one cancelled; 3 other roles independent; five retry cases passed");
 }
 public static void main(String[]a)throws Exception{try{new Runner().runAll();}catch(Throwable t){t.printStackTrace();System.exit(1);}System.exit(0);}
}"""
jdk=Path(os.environ['JAVA_HOME'])/'bin' if 'JAVA_HOME' in os.environ else next((root/'tools').glob('jdk-17*'))/'bin'
with TemporaryDirectory() as tmp:
    f=Path(tmp)/'Runner.java'
    f.write_text(program,'utf8')
    subprocess.run([jdk/'javac','-encoding','UTF-8',f],check=True)
    subprocess.run([jdk/'java','-ea','-cp',tmp,'Runner'],timeout=9,check=True)

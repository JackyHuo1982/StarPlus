package cn.starplus.tutor;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.SystemClock;
import android.webkit.JavascriptInterface;
import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.*;
import java.security.*;
import java.util.*;
import java.util.zip.*;
import javax.crypto.*;
import javax.crypto.spec.*;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Parent operations never return an API key to the WebView. */
public final class Admin {
 private final Main a;
 private final SharedPreferences prefs;
 private volatile long expiry;
 private volatile Pending pending;
 private volatile File preview;
 private static final int CREATE=801, OPEN=802, MAX=24*1024*1024;
 private static final String[] ROLES={"vision","coach","diagram","embedding","speech"};
 private static final SecureRandom RNG=new SecureRandom();
 Admin(Main activity){a=activity;prefs=a.getSharedPreferences("parent-auth",0);}
 boolean authorized(){return expiry>SystemClock.elapsedRealtime();}
 private void check(){if(!authorized())throw new SecurityException("请重新验证家长身份");}
 private static void require(boolean ok,String msg){if(!ok)throw new IllegalArgumentException(msg);}
 private static byte[] random(int n){byte[] b=new byte[n];RNG.nextBytes(b);return b;}
 private static byte[] derive(String password,byte[] salt,int loops)throws Exception{
  PBEKeySpec spec=new PBEKeySpec(password.toCharArray(),salt,loops,256);
  try{return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();}
  finally{spec.clearPassword();}
 }
 private File file(String name){return new File(a.getFilesDir(),"guardian-"+name);}
 private String read(String name)throws Exception{
  File f=file(name);return f.exists()?new String(Main.read(new FileInputStream(f),MAX),UTF_8):"{}";
 }
 private void store(String name,JSONObject data)throws Exception{
  byte[] raw=data.toString().getBytes(UTF_8);require(raw.length<=MAX,"本机管理数据已达容量限制，请先备份");
  Main.write(file(name),raw);
 }
 private synchronized void login(JSONObject obj)throws Exception{
  String pass=obj.getString("password");long now=System.currentTimeMillis();
  require(prefs.getLong("until",0)<=now,"尝试次数过多，请稍后再试");
  if(!prefs.contains("hash")){
   require(pass.length()>=6&&pass.length()<=128&&obj.optString("confirm").equals(pass),"请重复输入至少 6 位家长管理码");
   byte[] salt=random(16);
   require(prefs.edit().putString("salt",Main.enc(salt)).putString("hash",Main.enc(derive(pass,salt,210000))).commit(),"无法保存家长管理码");
  }else if(!MessageDigest.isEqual(derive(pass,Main.dec(prefs.getString("salt","")),210000),Main.dec(prefs.getString("hash","")))){
   int fails=prefs.getInt("fails",0)+1;
   prefs.edit().putInt("fails",fails).putLong("until",fails>=5?now+60000:0).commit();
   throw new IllegalArgumentException("家长管理码不正确");
  }
  prefs.edit().remove("fails").remove("until").apply();
  expiry=SystemClock.elapsedRealtime()+3600000L;
 }
 @JavascriptInterface public String plugins(){
  try{return new JSONObject(read("plugins")).getJSONObject("active").toString();}catch(Exception e){return "{}";}
 }
 @JavascriptInterface public String versions(){
  try{return new JSONObject(read("plugins")).getJSONObject("versions").toString();}catch(Exception e){return "{}";}
 }
 @JavascriptInterface public String overlay(){
  try{return new JSONObject(read("catalog")).getJSONObject("published").toString();}catch(Exception e){return "{}";}
 }
 private void setCfg(JSONObject next)throws Exception{
  check();
  Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,a.master());
  byte[] cipher=c.doFinal(next.toString().getBytes(UTF_8));
  Main.write(new File(a.data,"config"),ByteBuffer.allocate(12+cipher.length).put(c.getIV()).put(cipher).array());
  a.cfg=next;
 }
 private JSONObject settings()throws Exception{
  JSONObject cfg=new JSONObject();
  for(String k:ROLES){
   JSONObject old=a.cfg.getJSONObject(k),safe=new JSONObject();
   for(String field:new String[]{"voice","rate","autoplay","cache","enabled","temperature","model","max_tokens","mock","version"})
    if(old.has(field))safe.put(field,old.get(field));
   cfg.put(k,safe.put("configured",!old.optString("key").isEmpty()).put("base",old.optString("base",a.API)));
  }
  return cfg.put("limits",a.cfg.getJSONArray("limits")).put("budget",a.cfg.optInt("budget",0));
 }
 private static int bounded(int v,int min,int max){require(v>=min&&v<=max,"数值超出有效范围");return v;}
 private void update(JSONObject o)throws Exception{
  JSONObject c=new JSONObject(a.cfg.toString());String k=o.getString("role");
  if(k.equals("limits")){
   int t=bounded(o.getInt("t"),30,900),d=bounded(o.getInt("d"),30,900);
   c.put("limits",new JSONArray().put(t).put(d).put(bounded(o.getInt("idle"),10,Math.min(300,Math.min(t,d)))));
   if(o.optInt("budget",0)==0)c.remove("budget");else c.put("budget",bounded(o.getInt("budget"),1024,32768));
  }else{
   require(Arrays.asList(ROLES).contains(k),"角色不存在");
   JSONObject m=c.getJSONObject(k); String secret=o.optString("key").trim();
   if(k.equals("speech")){
    String voice=o.getString("voice").trim();
    require(voice.matches("[a-zA-Z0-9_.-]{1,128}"),"请输入音色 ID");double rate=o.getDouble("rate");
    require(rate>=.5&&rate<=2,"语速应在 0.5–2 之间");
    m.put("rate",rate).put("voice",voice).put("cache",o.optBoolean("cache")).put("enabled",o.optBoolean("enabled")).put("autoplay",o.optBoolean("autoplay"));
   }else{
    String base;
    try{base=Provider.normalize(o.getString("base"));}
    catch(IOException e){throw new IllegalArgumentException(e.getMessage());}
    require(base.equals(m.optString("base",a.API))||!secret.isEmpty(),"更换服务地址时请重新输入该平台密钥");
    String name=o.getString("model").trim();require(name.length()>0&&name.length()<=128,"请填写模型名称");
    if(!k.equals("embedding")){
     double temp=k.equals("vision")?0:o.getDouble("temperature");require(temp>=0&&temp<=2,"温度应在 0–2 之间");
     m.put("temperature",temp);
    }
    m.put("model",name).put("base",base).put("mock",o.optBoolean("mock"));
    if(k.equals("coach")){
     if(o.optInt("max_tokens",0)==0)m.remove("max_tokens");else m.put("max_tokens",bounded(o.getInt("max_tokens"),1,262144));
    }
   }
   if(!secret.isEmpty()){require(secret.length()<4096&&secret.matches("[!-~]+"),"密钥格式不正确");m.put("key",secret);}
   m.put("version",m.optInt("version",1)+1);
  }
  setCfg(c);
  if(k.equals("embedding")&&autoIndex())reindex();
 }
 // No expiry for saved learning media. Only stale private decoder copies can expire.
 private JSONObject mediaAudit(boolean clean)throws Exception{
  int stored=0,missing=0,expired=0,purged=0,imported=0;
  long cutoff=System.currentTimeMillis()-86400000L;
  Set<String> refs=new HashSet<>();
  String source=a.records.load();
  JSONArray rows=source.isEmpty()?new JSONArray():new JSONArray(source);
  for(int i=0;i<rows.length();i++){
   JSONObject row=rows.getJSONObject(i);
   String src=row.optString("photo");
   if(src.matches("[0-9]{10,18}"))refs.add(src+".jpg");
   JSONArray images=row.optJSONArray("diagramPhotos");
   if(images!=null)for(int k=0;k<images.length();k++){
    String id=images.optString(k);
    if(id.matches("[0-9]{10,18}"))refs.add(id+".jpg");
   }
  }
  for(String name:refs)if(!new File(a.getFilesDir(),name).isFile())missing++;
  File[] local=a.getFilesDir().listFiles(),family=a.data.listFiles(),temp=a.getCacheDir().listFiles();
  if(local==null||family==null||temp==null)throw new IOException();
  for(File f:local)if(f.getName().matches("[0-9]{10,18}[.]jpg"))stored++;
  for(File f:family)if(f.getName().endsWith(".img"))imported++;
  synchronized(a){
   for(File f:temp)if(f.isFile()&&f.getName().matches("source-[0-9]+[.]image")&&f.lastModified()>0&&f.lastModified()<cutoff&&!f.equals(a.captureSource)){
    expired++;
    if(clean&&authorized()&&f.delete())purged++;
   }
  }
  if(clean)prefs.edit().putLong("mediaAuditTime",System.currentTimeMillis()).putInt("mediaPurged",purged).apply();
  return new JSONObject().put("stored",stored).put("missing",missing).put("imported",imported).put("expired",expired-purged)
   .put("last",prefs.getLong("mediaAuditTime",0)).put("purged",prefs.getInt("mediaPurged",0));
 }
 private JSONObject runtime()throws Exception{
  JSONObject result=new JSONObject(),queues=new JSONObject();
  for(String role:ROLES){
   int active=0,waiting=0;
   for(Map.Entry<String,String> entry:a.requestRoles.entrySet())if(role.equals(entry.getValue())){
    if(a.runningIds.contains(entry.getKey()))active++;else waiting++;
   }
   queues.put(role,new JSONObject().put("active",active).put("waiting",waiting));
  }
  String network="未知";
  try{
   android.net.ConnectivityManager manager=a.getSystemService(android.net.ConnectivityManager.class);
   android.net.NetworkCapabilities caps=manager.getNetworkCapabilities(manager.getActiveNetwork());
   network=caps==null?"未连接":caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED)?"已联网":"已连接，互联网待验证";
  }catch(Exception ignored){}
  return result.put("network",network).put("queues",queues).put("indexing",indexing).put("progress",progress).put("lastIndex",lastIndex)
   .put("baseActive",a.vectorSpace(a.cfg.getJSONObject("embedding")).equals(a.snapshotSpace()));
 }
 @JavascriptInterface public String call(String op,String raw){
  JSONObject r=new JSONObject();
  try{
   if(op.equals("session"))return r.put("set",prefs.contains("hash")).put("active",authorized()).toString();
   JSONObject o=new JSONObject(raw);
   if(op.equals("login"))login(o);
   check();
   switch(op){
    case "login":if(autoIndex())reindex();break;
    case "logout":expiry=0;stopIndex();pending=null;cancelFetch();discard();break;
    case "config":return settings().toString();
    case "save":update(o);break;
    case "catalogStorage":{
     synchronized(Main.setupLock){
      boolean clean=o.optBoolean("clean");
      if(clean)require(a.cfg.optBoolean("emptyProfile")&&new File(a.data,CatalogUpgrade.MARKER).isFile()&&new File(a.data,"bank").length()>0,"请先核对当前教学库");
      long bytes=CatalogUpgrade.prune(a.getFilesDir(),clean);
      return r.put("bytes",bytes).put("copies",CatalogUpgrade.backups(a.getFilesDir()).length).toString();
     }
    }
    case "media":return mediaAudit(o.optBoolean("clean")).toString();
    case "stats":return runtime().put("free",a.getFilesDir().getUsableSpace()).put("active",a.calls.size()).put("points",new File(a.data,"pv").length()/3108).put("questions",new File(a.data,"qv").length()/3108).toString();
    case "get":case "put":{
     String key=o.getString("name");require(key.matches("plugins|catalog|tickets|traces"),"无效类别");
     if(op.equals("get"))return read(key);store(key,o.getJSONObject("value"));if(key.equals("catalog")&&autoIndex())reindex();break;
    }
    case "restore":case "backup":openPicker(op,o);break;
    case "confirm":restore();break;
    case "discard":discard();break;
    case "template":openPicker(op,o);break;
    case "abort":cancelFetch();break;
    case "fetch":fetch(o.getString("url"));break;
    case "indexStatus":return r.put("running",indexing).put("count",progress).put("message",lastIndex).put("auto",autoIndex()).toString();
    case "autoIndex":{
     boolean on=o.optBoolean("enabled");prefs.edit().putBoolean("autoIndex",on).apply();
     if(on)reindex();else stopIndex();
     break;
    }
    case "index":reindex();break;
    case "fillIndex":reindex(o.getJSONArray("rows"));break;
    case "test":test(o.getString("role"));break;
    case "listen":listen(o);break;
    default:throw new IllegalArgumentException("不支持的管理操作");
   }
   return r.put("ok",true).toString();
  }catch(Exception e){
   try{return r.put("error",(e instanceof IllegalArgumentException||e instanceof SecurityException)?e.getMessage():"操作未完成，请检查填写内容与可用空间").toString();}catch(Exception ignored){return "{\"error\":\"请重试\"}";}
  }
 }
 @JavascriptInterface public synchronized boolean event(String key,String raw){
  if(!key.equals("traces")&&!key.equals("tickets"))return false;
  try{
   JSONObject item=new JSONObject(raw); String id=item.getString("id");
   if(id.length()>128||id.isEmpty()||raw.length()>500000)return false;
   JSONObject box=new JSONObject(read(key));if(key.equals("tickets")&&box.has(id))return false;
   box.put(id,item);
   if(key.equals("traces"))while(box.length()>25)box.remove(box.keys().next());
   store(key,box);return true;
  }catch(Exception e){return false;}
 }
 private void notifyJS(String kind,String value){
  if(!authorized())return;
  a.runOnUiThread(()->{if(a.web!=null&&authorized())a.web.evaluateJavascript("window.parentResult&&parentResult("+JSONObject.quote(kind)+","+JSONObject.quote(value)+")",null);});
 }
 private volatile HttpURLConnection source;
 private volatile int fetchId;
 private void cancelFetch(){fetchId++;HttpURLConnection c=source;if(c!=null)a.pool.execute(c::disconnect);}
 private void fetch(String link){
  cancelFetch();int token=fetchId;
  a.pool.execute(()->{
   HttpURLConnection c=null;
   try{
    check();URL u=new URL(link);
    require("https".equals(u.getProtocol())&&u.getUserInfo()==null&&u.getPort()==-1&&u.getHost().matches("(?i)[A-Z0-9.-]+\\.[a-z]{2,}"),"仅接受公开 HTTPS 地址");
    require(u.getHost().equalsIgnoreCase("raw.githubusercontent.com")||u.getHost().equalsIgnoreCase("huggingface.co")||u.getHost().endsWith(".edu.cn")||u.getHost().endsWith(".gov.cn"),"此来源未经允许。请改为导入本地文件");
    c=(HttpURLConnection)u.openConnection();if(token!=fetchId)return;source=c;c.setInstanceFollowRedirects(false);c.setConnectTimeout(10000);c.setReadTimeout(30000);
    if(c.getResponseCode()!=200)throw new IOException();
    String content=new String(Main.read(c.getInputStream(),2*1024*1024),UTF_8);if(token==fetchId)notifyJS("source",content);
   }catch(Exception e){if(token==fetchId)notifyJS("error",e instanceof IllegalArgumentException?e.getMessage():"无法读取公开资料，请检查直链或改用文件导入");}
   finally{if(c!=null)c.disconnect();}
  });
 }
 private void test(String role){
  a.pool.execute(()->{
   HttpURLConnection c=null;
   try{
    check();require(Arrays.asList(ROLES).contains(role)&&!"speech".equals(role),"请选择模型");
    JSONObject model=a.cfg.getJSONObject(role);
    if(model.optBoolean("mock")){notifyJS("done","模拟模式，无外部请求");return;}
    boolean emb=role.equals("embedding");
    c=(HttpURLConnection)Provider.endpoint(model.optString("base",a.API),emb).openConnection();c.setInstanceFollowRedirects(false);
    c.setConnectTimeout(15000);c.setReadTimeout(35000);c.setRequestMethod("POST");c.setDoOutput(true);
    c.setRequestProperty("Authorization","Bearer "+model.getString("key"));c.setRequestProperty("Content-Type","application/json");
    JSONObject body=new JSONObject().put("model",model.getString("model"));
    if(emb)body.put("input",new JSONArray().put("测试")).put("dimensions",768);
    else body.put("messages",new JSONArray().put(new JSONObject().put("role","user").put("content","只回复 OK"))).put("max_tokens",32).put("enable_thinking",false);
    try(OutputStream out=c.getOutputStream()){out.write(body.toString().getBytes(UTF_8));}
    int status=c.getResponseCode();if(status!=200){notifyJS("error","模型接口返回 "+status);return;}
    JSONObject answer=new JSONObject(new String(Main.read(c.getInputStream(),1024*1024),UTF_8));
    if(emb?answer.getJSONArray("data").getJSONObject(0).getJSONArray("embedding").length()!=768:answer.getJSONArray("choices").length()==0)throw new IOException();
    notifyJS("done","已保存的模型连接正常");
   }catch(Exception e){notifyJS("error","连接测试未通过，请核对已保存的配置");}
   finally{if(c!=null)c.disconnect();}
  });
 }
 private void listen(JSONObject o)throws Exception{
  String text=o.getString("text").trim(),voice=o.getString("voice").trim();
  require(!text.isEmpty()&&text.length()<=500&&voice.matches("[A-Za-z0-9_.-]{1,128}"),"请检查音色及试听文字");
  a.pool.execute(()->{
   HttpURLConnection c=null;
   try{
    check();
    String secret=o.optString("key").trim();if(secret.isEmpty())secret=a.cfg.getJSONObject("speech").getString("key");
    c=(HttpURLConnection)new URL(a.API+"/api/v1/services/audio/tts/SpeechSynthesizer").openConnection();c.setInstanceFollowRedirects(false);
    c.setConnectTimeout(15000);c.setReadTimeout(45000);c.setRequestMethod("POST");c.setDoOutput(true);
    c.setRequestProperty("Authorization","Bearer "+secret);c.setRequestProperty("Content-Type","application/json");c.setRequestProperty("X-DashScope-SSE","enable");
    JSONObject body=new JSONObject().put("model","qwen-audio-3.1-tts-flash").put("input",new JSONObject().put("voice",voice).put("text",text).put("format","pcm").put("sample_rate",24000));
    try(OutputStream out=c.getOutputStream()){out.write(body.toString().getBytes(UTF_8));}
    ByteArrayOutputStream pcm=new ByteArrayOutputStream();
    try(BufferedReader br=new BufferedReader(new InputStreamReader(c.getInputStream(),UTF_8))){
     String line;
     while((line=br.readLine())!=null){
      if(!line.startsWith("data:"))continue;String val=line.substring(5).trim();if(val.equals("[DONE]"))break;
      JSONObject sound=new JSONObject(val).getJSONObject("output").optJSONObject("audio");
      if(sound!=null&&sound.has("data"))pcm.write(Main.dec(sound.getString("data")));
      if(pcm.size()>12000000)throw new IOException();
     }
    }
    if(pcm.size()==0)throw new IOException();notifyJS("audio",Main.enc(pcm.toByteArray()));
   }catch(Exception e){notifyJS("error","试听失败，请检查密钥和音色");}
   finally{if(c!=null)c.disconnect();}
  });
 }
 static void mock(Main a,String id,String role,JSONObject body)throws Exception{
  if(role.equals("vision")){a.emit(id,"done",new JSONObject().put("is_question",false).put("message","当前为模拟识别").toString());return;}
  if(role.equals("embedding")){a.emit(id,"done","{\"points\":[],\"related\":[]}");return;}
  String text="模拟模式已启用，未调用真实模型。请家长切换为真实模式后再试。";
  a.emit(id,"error",text);
 }
 private static String indexSpace(Main a,JSONObject index){
  // Old entries lack an endpoint. Only the originally shipped provider can reuse them.
  return index.optString("space",a.API+"|768|"+index.optString("model"));
 }
 private static String signature(JSONArray row,boolean point,boolean pending)throws Exception{
  String text=row.getString(3)+(point?" "+row.optString(4):"");
  return Main.enc(MessageDigest.getInstance("SHA-256").digest((pending?row.optString(1)+"\n"+text:text).getBytes(UTF_8)));
 }
 private static boolean validVector(String value){
  try{
   byte[] b=Main.dec(value);if(b.length!=768*4)return false;
   ByteBuffer buf=ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN);
   boolean present=false;
   while(buf.hasRemaining()){float x=buf.getFloat();if(!Float.isFinite(x))return false;present|=x!=0;}
   return present;
  }catch(Exception e){return false;}
 }
 static JSONArray rank(Main a,String key,float[] query,JSONArray result,int n,Set<String> allowed,String space){
  // Once a published item changes, the shipped vector for that ID is no longer authoritative.
  Map<String,String> current=new HashMap<>();
  try{
   boolean point=key.equals("pv");
   JSONArray items=new JSONObject(a.parent.overlay()).optJSONArray(point?"points":"bank");
   if(items!=null)for(int i=0;i<items.length();i++){
    JSONArray row=items.getJSONArray(i);current.put(row.getString(0),signature(row,point,false));
   }
   for(int i=result.length()-1;i>=0;i--)if(current.containsKey(result.getJSONArray(i).getString(0)))result.remove(i);
  }catch(Exception e){return new JSONArray();}
  File f=new File(a.getFilesDir(),"guardian-vectors");
  if(!f.exists())return result;
  try{
   JSONObject root=new JSONObject(new String(Main.read(new FileInputStream(f),MAX),UTF_8));
   if(!space.equals(indexSpace(a,root)))return result;
   JSONObject vectors=root.optJSONObject(key);if(vectors==null)return result;
   JSONObject signs=root.optJSONObject("sign");if(signs==null)return result;
   Map<String,Double> scores=new HashMap<>();
   for(int i=0;i<result.length();i++){JSONArray pair=result.getJSONArray(i);scores.put(pair.getString(0),pair.getDouble(1));}
   for(Iterator<String> it=vectors.keys();it.hasNext();){
    String id=it.next();
    if(!allowed.contains(id)||!signs.has(id)||(current.containsKey(id)&&!current.get(id).equals(signs.optString(id))))continue;
    byte[] b;
    try{b=Main.dec(vectors.getString(id));}catch(Exception invalid){continue;}
    if(b.length!=query.length*4)continue;
    ByteBuffer buf=ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN);
    double norm=0,dot=0,total=0;
    for(float v:query){float w=buf.getFloat();norm+=w*w;dot+=v*w;total+=v*v;}
    if(norm>0&&total>0&&Double.isFinite(norm)&&Double.isFinite(dot))scores.put(id,dot/Math.sqrt(norm*total));
   }
   ArrayList<String> ids=new ArrayList<>(scores.keySet());Collections.sort(ids,(x,y)->Double.compare(scores.get(x),scores.get(y)));
   JSONArray out=new JSONArray();
   for(int i=Math.max(0,ids.size()-n);i<ids.size();i++){String id=ids.get(i);out.put(new JSONArray().put(id).put(scores.get(id)));}
   return out;
  }catch(Exception e){return result;}
 }
 private volatile boolean indexing,stop,restart;
 private volatile int progress;
 private volatile String lastIndex="";
 private boolean autoIndex(){return prefs.getBoolean("autoIndex",false);}
 private synchronized void stopIndex(){stop=true;restart=false;}
 private void stillCurrent(JSONObject cfg){
  check();require(!stop&&cfg==a.cfg.optJSONObject("embedding"),"已暂停同步");
 }
 private static String vectorKey(String model)throws Exception{
  byte[] b=MessageDigest.getInstance("SHA-256").digest(model.getBytes(UTF_8));
  return "archive-"+UUID.nameUUIDFromBytes(b);
 }
 private void reindex(){reindex(null);}
 private synchronized void reindex(JSONArray pendingRows){
  if(pendingRows!=null){require(!indexing,"请等当前任务结束");require(pendingRows.length()>0&&pendingRows.length()<=10000,"请确认待更新题目");}
  if(indexing){restart=true;return;}indexing=true;stop=false;restart=false;progress=0;
  a.pool.execute(()->{
   int done=0;
   try{
    check();JSONObject cfg=a.cfg.getJSONObject("embedding");
    require(!cfg.optBoolean("mock"),"模拟模式下不创建向量");
    String model=cfg.getString("model"),space=a.vectorSpace(cfg);JSONObject index=new JSONObject(read("vectors"));
    if(!space.equals(indexSpace(a,index))){
     if(index.has("model")){stillCurrent(cfg);store(vectorKey(indexSpace(a,index)),index);}
     index=new JSONObject(read(vectorKey(space)));
     if(!index.has("model")&&space.equals(a.API+"|768|"+model))index=new JSONObject(read(vectorKey(model)));
     if(space.equals(indexSpace(a,index))){stillCurrent(cfg);store("vectors",index);}
    }
    if(!space.equals(indexSpace(a,index)))index=new JSONObject().put("model",model).put("pv",new JSONObject()).put("qv",new JSONObject()).put("sign",new JSONObject());
    index.put("space",space);
    JSONObject published=pendingRows==null?new JSONObject(overlay()):new JSONObject().put("bank",pendingRows);
    for(String kind:new String[]{"bank","points"}){
     JSONArray rows=published.optJSONArray(kind);if(rows==null)continue;
     JSONObject values=index.getJSONObject(kind.equals("bank")?"qv":"pv");
     for(int i=0;i<rows.length();i++){
      stillCurrent(cfg);JSONArray row=rows.getJSONArray(i);String id=row.getString(0);
      String text=row.getString(3)+(kind.equals("points")?" "+row.optString(4):"");
      String hash=signature(row,kind.equals("points"),pendingRows!=null);
      if(hash.equals(index.getJSONObject("sign").optString(id))&&validVector(values.optString(id)))continue;
      if(!a.calls.isEmpty()){Thread.sleep(500);i--;continue;}
      HttpURLConnection c=(HttpURLConnection)Provider.endpoint(cfg.optString("base",a.API),true).openConnection();
      try{
       c.setInstanceFollowRedirects(false);c.setConnectTimeout(10000);c.setReadTimeout(25000);c.setRequestMethod("POST");c.setDoOutput(true);
       c.setRequestProperty("Authorization","Bearer "+cfg.getString("key"));c.setRequestProperty("Content-Type","application/json");
       byte[] req=new JSONObject().put("input",new JSONArray().put(text.substring(0,Math.min(text.length(),3000)))).put("dimensions",768).put("model",model).toString().getBytes(UTF_8);
       try(OutputStream out=c.getOutputStream()){out.write(req);}
       JSONArray v=new JSONObject(new String(Main.read(c.getInputStream(),2*1024*1024),UTF_8)).getJSONArray("data").getJSONObject(0).getJSONArray("embedding");
       if(v.length()!=768)throw new IOException();
       ByteBuffer raw=ByteBuffer.allocate(768*4).order(ByteOrder.LITTLE_ENDIAN);double norm=0;
       for(int j=0;j<768;j++){float x=(float)v.getDouble(j);if(!Float.isFinite(x))throw new IOException();raw.putFloat(x);norm+=(double)x*x;}
       if(norm==0)throw new IOException();
       values.put(id,Main.enc(raw.array()));index.getJSONObject("sign").put(id,hash);stillCurrent(cfg);++done;
       if(pendingRows==null||done%32==0){store("vectors",index);progress=done;}
      }finally{c.disconnect();}
     }
    }
    if(done!=progress){stillCurrent(cfg);store("vectors",index);progress=done;}
    notifyJS("done",lastIndex="本次索引更新 "+done+" 项");
   }catch(Exception e){notifyJS("error",lastIndex="已保存 "+progress+" 项，剩余索引可稍后继续");}
   finally{synchronized(Admin.this){indexing=false;if(restart&&authorized())reindex();}}
  });
 }
 private static final class Pending{
  String op,kind,password;
  JSONObject body;
 }
 private void openPicker(String op,JSONObject o)throws Exception{
  Pending p=new Pending();p.op=op;p.kind=o.optString("kind");p.password=o.optString("password");p.body=o;
  if(!op.equals("template"))require(p.password.length()>=10&&p.password.length()<=200,"备份密码须为 10 到 200 位");
  boolean export=!op.equals("restore");
  if(op.equals("backup")){
   require(p.kind.matches("full|study|book|bank"),"请选择导出类型");
   require(o.getJSONObject("state").toString().getBytes(UTF_8).length<=MAX,"手机记录文本超过 24 MB，请缩小备份范围");
  }
  Intent intent=new Intent(export?Intent.ACTION_CREATE_DOCUMENT:Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
  intent.setType(export?(op.equals("template")?"text/csv":"application/octet-stream"):"*/*");
  if(export)intent.putExtra(Intent.EXTRA_TITLE,op.equals("template")?"StarPlus.csv":"StarPlus-"+p.kind+"-"+System.currentTimeMillis()+".spab");
  pending=p;a.runOnUiThread(()->{try{a.startActivityForResult(intent,export?CREATE:OPEN);}catch(Exception e){pending=null;notifyJS("error","无法打开文件管理器");}});
 }
 boolean result(int req,int status,Intent i){
  if(req!=CREATE&&req!=OPEN)return false;
  Pending p=pending;pending=null;
  if(p==null||!authorized()||status!=Activity.RESULT_OK||i==null||i.getData()==null)return true;
  Uri uri=i.getData();if(!"content".equals(uri.getScheme()))return true;
  a.disk.execute(()->{
   try{
    check();if(req==OPEN){
     try(InputStream in=a.getContentResolver().openInputStream(uri)){preview(in,p.password);}
    }else{
     try(OutputStream out=a.getContentResolver().openOutputStream(uri,"wt")){
      if(p.op.equals("template"))out.write(("\ufeffsubject,grade,question_type,stem_md,answer_md,solution_md,difficulty\r\n").getBytes(UTF_8));
      else backup(out,p);
     }
     notifyJS("done",p.op.equals("template")?"模板已保存":"已保存安卓加密备份");
    }
   }catch(Exception e){notifyJS("error","操作未完成，请检查密码、文件类型、剩余空间及家长授权");}
  });return true;
 }
 private static final byte[] MAGIC="STARPLUS-ANDROID-1".getBytes(UTF_8);
 private static final int BLOCK=262144;
 private static byte[] box(SecretKey key,int mode,int counter,byte[] data)throws Exception{
  Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
  cipher.init(mode,key,new GCMParameterSpec(128,ByteBuffer.allocate(12).putLong(0).putInt(counter).array()));
  cipher.updateAAD(MAGIC);return cipher.doFinal(data);
 }
 private static void put(ZipOutputStream zip,String name,byte[] bytes)throws Exception{
  zip.putNextEntry(new ZipEntry(name));zip.write(bytes);zip.closeEntry();
 }
 private static void transfer(InputStream in,OutputStream out,long max)throws IOException{
  byte[] buf=new byte[32768];int n;while((n=in.read(buf))!=-1){max-=n;if(max<0)throw new IOException();out.write(buf,0,n);}
 }
 private static void attach(ZipOutputStream zip,File file,String name)throws Exception{
  if(!file.isFile())return;
  zip.putNextEntry(new ZipEntry(name));try(InputStream in=new FileInputStream(file)){transfer(in,zip,100*1024*1024L);}zip.closeEntry();
 }
 private void backup(OutputStream stream,Pending p)throws Exception{
  byte[] salt=random(16);SecretKeySpec key=new SecretKeySpec(derive(p.password,salt,600000),"AES");
  DataOutputStream file=new DataOutputStream(new BufferedOutputStream(stream));file.write(MAGIC);file.write(salt);
  OutputStream encrypted=new OutputStream(){
   int i=0;
   public void write(int v)throws IOException{write(new byte[]{(byte)v},0,1);}
   public void write(byte[] b,int off,int n)throws IOException{
    if(n==0)return;
    try{byte[] packet=box(key,1,i++,Arrays.copyOfRange(b,off,off+n));file.writeInt(packet.length);file.write(packet);}
    catch(Exception e){throw new IOException(e);}
   }
   public void close()throws IOException{
    try{file.writeInt(16);file.write(box(key,1,i++,new byte[0]));file.flush();}catch(Exception e){throw new IOException(e);}
   }
  };
  boolean full=p.kind.equals("full"),bank=full||p.kind.equals("bank"),study=full||p.kind.equals("study");
  try(ZipOutputStream zip=new ZipOutputStream(new BufferedOutputStream(encrypted,BLOCK))){
   zip.setLevel(2);put(zip,"kind",p.kind.getBytes(UTF_8));
   JSONObject state=p.body.getJSONObject("state");put(zip,"state",state.toString().getBytes(UTF_8));
   if(full)put(zip,"config",a.cfg.toString().getBytes(UTF_8));
   if(bank){
    for(String n:new String[]{"bank","points","nodes","edges","map","links","pv","qv"})attach(zip,new File(a.data,n),n);
    if(full){
     attach(zip,new File(a.data,"extra"),"extra");
     attach(zip,file("catalog"),"guardian-catalog");
    }else{
     // A bank-only export may not contain study sessions, feedback, exams or private mistakes.
     JSONObject extra=new JSONObject(new String(Main.read(new FileInputStream(new File(a.data,"extra")),48*1024*1024),UTF_8));
     JSONObject safe=new JSONObject();
     for(String k:new String[]{"points","nodes","difficulty","indexes","pendingVectors","versions","version"})if(extra.has(k))safe.put(k,extra.get(k));
     put(zip,"extra",safe.toString().getBytes(UTF_8));
     if(file("catalog").isFile()){
      JSONObject catalog=new JSONObject(new String(Main.read(new FileInputStream(file("catalog")),MAX),UTF_8));
      JSONObject published=catalog.optJSONObject("published");
      if(published!=null){
       published.remove("mistakes");
       JSONObject metadata=published.optJSONObject("extra");
       if(metadata!=null)for(String k:new String[]{"mistakes","papers","runs","feedback","explanations"})metadata.remove(k);
      }
      put(zip,"guardian-catalog",catalog.toString().getBytes(UTF_8));
     }
    }
    attach(zip,file("vectors"),"guardian-vectors");
   }
   if(full)for(String n:new String[]{"tickets","traces","plugins"})attach(zip,file(n),"guardian-"+n);
   if(study||p.kind.equals("book")){
    attach(zip,new File(a.data,"mistakes"),"mistakes");
    if(study)attach(zip,new File(a.data,"history"),"history");
    JSONArray records=state.optJSONArray("records");
    if(records!=null){Set<String> added=new HashSet<>();
     for(int i=0;i<records.length();i++){
      JSONObject record=records.getJSONObject(i);
      JSONArray diagrams=record.optJSONArray("diagramPhotos");
      if(diagrams!=null)for(int d=0;d<diagrams.length();d++){
       String part=diagrams.optString(d);
       if(part.matches("[0-9]{10,18}")&&added.add(part))attach(zip,new File(a.getFilesDir(),part+".jpg"),part+".jpg");
      }
      String photo=record.optString("photo");
      if(photo.matches("[0-9]{10,18}")&&added.add(photo))attach(zip,new File(a.getFilesDir(),photo+".jpg"),photo+".jpg");
     }
    }
    File[] files=a.data.listFiles();
    String refs=study?"":new String(Main.read(new FileInputStream(new File(a.data,"extra")),48*1024*1024),UTF_8);
    if(!study){
     JSONObject mistakes=new JSONObject(refs).optJSONObject("mistakes");
     refs=(mistakes==null?"":mistakes.toString())+state;
    }
    if(files!=null)for(File f:files)if(f.getName().matches("[a-f0-9-]{36}\\.img")&&(study||refs.contains(f.getName())))attach(zip,f,f.getName());
   }
  }
 }
 private void discard(){File f=preview;preview=null;if(f!=null)a.clear(f);}
 private void preview(InputStream stream,String password)throws Exception{
  discard();DataInputStream file=new DataInputStream(new BufferedInputStream(stream));
  byte[] magic=new byte[MAGIC.length];file.readFully(magic);if(!Arrays.equals(magic,MAGIC))throw new IOException();
  byte[] salt=new byte[16];file.readFully(salt);SecretKeySpec key=new SecretKeySpec(derive(password,salt,600000),"AES");
  InputStream plain=new InputStream(){
   ByteArrayInputStream current=new ByteArrayInputStream(new byte[0]);int pos;boolean end=false;
   public int read()throws IOException{byte[] b=new byte[1];return read(b,0,1)<0?-1:b[0]&255;}
   public int read(byte[] dst,int off,int n)throws IOException{
    if(n==0)return 0;
    if(current.available()==0){
     if(end)return -1;
     int len=file.readInt();if(len<16||len>BLOCK+16||pos>4096)throw new IOException();
     byte[] raw=new byte[len];file.readFully(raw);
     try{current=new ByteArrayInputStream(box(key,2,pos++,raw));}catch(Exception e){throw new IOException(e);}
     if(len==16){end=true;if(file.read()!=-1)throw new IOException();return -1;}
    }
    return current.read(dst,off,n);
   }
  };
  File stage=new File(a.getCacheDir(),"guardian-spab");a.clear(stage);if(!stage.mkdirs())throw new IOException();
  try{
   int count=0;long total=0;
   try(ZipInputStream zip=new ZipInputStream(plain)){
    ZipEntry e;
    while((e=zip.getNextEntry())!=null){
     String n=e.getName();if(!n.matches("kind|state|config|history|mistakes|extra|bank|points|nodes|map|edges|links|pv|qv|guardian-(plugins|tickets|traces|vectors|catalog)|[0-9]{10,18}\\.jpg|[a-f0-9-]{36}\\.img"))throw new IOException();
     File f=new File(stage,n);if(f.exists()||++count>50000)throw new IOException();
     if(n.equals("config")){
      ByteArrayOutputStream raw=new ByteArrayOutputStream();transfer(zip,raw,131072);Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(1,a.master());
      try(FileOutputStream out=new FileOutputStream(f)){out.write(c.getIV());out.write(c.doFinal(raw.toByteArray()));}
     }else try(FileOutputStream out=new FileOutputStream(f)){transfer(zip,out,100*1024*1024L);}
     total+=f.length();if(total>600L*1024*1024)throw new IOException();
    }
    while(plain.read()!=-1){}
   }
   String kind=new String(Main.read(new FileInputStream(new File(stage,"kind")),32),UTF_8);if(!kind.matches("full|book|study|bank"))throw new IOException();
   JSONObject state=new JSONObject(new String(Main.read(new FileInputStream(new File(stage,"state")),MAX),UTF_8));
   check();preview=stage;notifyJS("preview",new JSONObject().put("kind",kind).put("files",count).put("records",state.has("records")?state.getJSONArray("records").length():0).toString());
  }catch(Exception e){a.clear(stage);throw e;}
 }
 // The active version wins. Never replace an existing ID on a repeated import.
 private static JSONArray union(JSONArray local,JSONArray other,String kind)throws Exception{
  JSONArray rows=new JSONArray();Set<String> ids=new HashSet<>();
  for(JSONArray source:new JSONArray[]{local,other}){
   if(source==null)continue;
   for(int i=0;i<source.length();i++){
    Object r=source.get(i);String id;
    if(kind.equals("drafts"))id=((JSONObject)r).getJSONArray("row").getString(0);
    else if(r instanceof JSONObject)id=((JSONObject)r).getString("id");
    else if(kind.matches("links|edges|map"))id=r.toString();
    else id=((JSONArray)r).getString(0);
    if(ids.add(id))rows.put(r);
   }
  }
  return rows;
 }
 private static void appendMissing(JSONObject local,JSONObject other,int depth)throws Exception{
  if(other==null)return;
  for(Iterator<String> it=other.keys();it.hasNext();){
   String k=it.next();
   if(!local.has(k))local.put(k,other.get(k));
   else if(depth>0&&local.optJSONObject(k)!=null)appendMissing(local.getJSONObject(k),other.optJSONObject(k),depth-1);
  }
 }
 private static JSONObject json(File f)throws Exception{
  return new JSONObject(new String(Main.read(new FileInputStream(f),MAX),UTF_8));
 }
 // Two valid DAGs can create a cycle after a merge. Verify before publishing any files.
 private static void checkGraph(JSONArray base,JSONArray edits)throws Exception{
  Map<String,List<String>> out=new HashMap<>();Map<String,Integer> in=new HashMap<>();
  for(JSONArray src:new JSONArray[]{base,edits})if(src!=null)for(int i=0;i<src.length();i++){
   JSONArray e=src.getJSONArray(i);if(!"PREREQUISITE".equals(e.getString(2)))continue;
   String x=e.getString(0),y=e.getString(1);
   out.computeIfAbsent(x,k->new ArrayList<>()).add(y);
   in.putIfAbsent(x,0);in.put(y,in.getOrDefault(y,0)+1);
  }
  ArrayDeque<String> ready=new ArrayDeque<>();
  for(Map.Entry<String,Integer> it:in.entrySet())if(it.getValue()==0)ready.add(it.getKey());
  int seen=0;
  while(!ready.isEmpty()){
   String x=ready.removeFirst();seen++;
   for(String y:out.getOrDefault(x,Collections.emptyList()))if(in.compute(y,(k,n)->n-1)==0)ready.add(y);
  }
  require(seen==in.size(),"合并会形成先修关系环，已取消恢复");
 }
 private JSONObject mergeGuardian(File f,String name)throws Exception{
  JSONObject old=new JSONObject(read(name)),saved=json(f);
  if(name.equals("catalog")){
   JSONObject local=old.optJSONObject("published");if(local==null)local=new JSONObject();
   JSONObject src=saved.optJSONObject("published");
   if(src!=null){
    for(String k:new String[]{"bank","points","nodes","mistakes","links","map","edges"})
     local.put(k,union(local.optJSONArray(k),src.optJSONArray(k),k));
    File edges=new File(a.data,"edges");
    checkGraph(edges.isFile()?new JSONArray(new String(Main.read(new FileInputStream(edges),MAX),UTF_8)):null,local.optJSONArray("edges"));
    JSONObject extra=local.optJSONObject("extra");if(extra==null)extra=new JSONObject();
    appendMissing(extra,src.optJSONObject("extra"),1);local.put("extra",extra);
   }
   old.put("published",local);
   for(String k:new String[]{"drafts","batches"})old.put(k,union(old.optJSONArray(k),saved.optJSONArray(k),k));
  }else appendMissing(old,saved,name.equals("plugins")?1:0);
  check();return old;
 }
 private void restore(){
  require(preview!=null,"请先预览备份文件");
  File stage=preview;preview=null;
  a.disk.execute(()->{
   List<File> addedFiles=new ArrayList<>();
   Map<File,File> rollback=new LinkedHashMap<>();
   try{
    check();JSONObject state=new JSONObject(new String(Main.read(new FileInputStream(new File(stage,"state")),MAX),UTF_8));
    synchronized(Admin.this){
     Map<File,File> publish=new LinkedHashMap<>();
     for(File f:stage.listFiles()){
      String n=f.getName();if(n.equals("kind")||n.equals("state"))continue;
      File dest=n.startsWith("guardian-")||n.endsWith(".jpg")?new File(a.getFilesDir(),n):new File(a.data,n);
      if(n.matches("guardian-(catalog|tickets|plugins|traces)")){
       byte[] content=mergeGuardian(f,n.substring(9)).toString().getBytes(UTF_8);
       require(content.length<=MAX,"可用容量不足，已取消恢复");
       Main.write(f,content);
       if(dest.exists()){
        File copy=new File(stage,"original-"+n);
        java.nio.file.Files.copy(dest.toPath(),copy.toPath());
        rollback.put(dest,copy);
       }
      }else if(dest.exists())continue;
      publish.put(dest,f);
     }
     try{
      check();
      for(Map.Entry<File,File> it:publish.entrySet()){
       File dest=it.getKey();
       java.nio.file.Files.move(it.getValue().toPath(),dest.toPath(),java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);
       if(!rollback.containsKey(dest))addedFiles.add(dest);
      }
     }catch(Exception failed){
      for(Map.Entry<File,File> it:rollback.entrySet())java.nio.file.Files.move(it.getValue().toPath(),it.getKey().toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
      for(File f:addedFiles)f.delete();
      throw failed;
     }
    }
    notifyJS("restore",state.put("added",addedFiles.size()).toString());
   }catch(Exception e){notifyJS("error",e instanceof IllegalArgumentException?e.getMessage():"恢复失败，请检查可用空间和备份文件");}
   finally{a.clear(stage);}
  });
 }
}

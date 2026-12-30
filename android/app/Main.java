package cn.starplus.tutor;
import android.app.*;
import android.content.*;
import android.os.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import android.net.Uri;
import android.provider.MediaStore;
import android.security.keystore.*;
import android.graphics.*;
import android.media.*;
import org.json.*;
import java.net.*;
import java.io.*;
import java.nio.*;
import java.nio.file.Files;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.zip.*;
import javax.crypto.*;
import javax.crypto.spec.*;
import static java.nio.charset.StandardCharsets.UTF_8;

public class Main extends Activity {
 final String ORIGIN="https://appassets.androidplatform.net", API="https://cn-beijing.maas.qianwenaiapi.com";
 final ExecutorService disk=Executors.newSingleThreadExecutor();
 final ExecutorService pool=Executors.newFixedThreadPool(4);
 final ScheduledExecutorService clock=Executors.newSingleThreadScheduledExecutor();
 final Map<String,HttpURLConnection> calls=new ConcurrentHashMap<>();
 final Set<String> cancelled=ConcurrentHashMap.newKeySet();
 Mobile mobile; Records records; Admin parent;
 static ThreadPoolExecutor lane(int slots,int waiting){
  ThreadPoolExecutor e=new ThreadPoolExecutor(slots,slots,30,TimeUnit.SECONDS,new ArrayBlockingQueue<>(waiting));
  e.allowCoreThreadTimeOut(true);return e;
 }
 final ThreadPoolExecutor solver=lane(2,4),index=lane(1,4),visionLane=lane(1,2),audioLane=lane(2,4);
 final Map<String,String> requestRoles=new ConcurrentHashMap<>();
 final Set<String> runningIds=ConcurrentHashMap.newKeySet();
 final Map<String,Runnable> submissions=new ConcurrentHashMap<>();
 ThreadPoolExecutor route(String role){
  switch(role){case "speech":return audioLane;case "vision":return visionLane;case "embedding":return index;default:return solver;}
 }
 final Set<String> outputSeen=ConcurrentHashMap.newKeySet();
 boolean upgrading;
 volatile boolean refreshing;
 @Override protected void onNewIntent(Intent i){super.onNewIntent(i);mobile.intent(i);}
 boolean originalFamily(){
  try{
   if(new File(data,"snapshot112").exists())return false;
   if(new File(data,"extra").exists()){
    byte[] before=MessageDigest.getInstance("SHA-256").digest(read(new FileInputStream(new File(data,"extra")),32*1024*1024));
    String extraHash=String.format(java.util.Locale.ROOT,"%064x",new java.math.BigInteger(1,before));
    String historyHash=String.format(java.util.Locale.ROOT,"%064x",new java.math.BigInteger(1,MessageDigest.getInstance("SHA-256").digest(read(new FileInputStream(new File(data,"history")),32*1024*1024))));
    return (extraHash.equals("915dd9c8f6ddf19a65f317e1808de1f8924e63f5173712b0c11f9cf00111c449")&&historyHash.equals("48459097a430bf5193653ff1b2a262d4164811ea97faf25715481a82914ccd24"))
      ||(extraHash.equals("082120fce49715728f4aa5f58d199751962707ca58f241e44b798b6c4584b120")&&historyHash.equals("f17bfaa32d12714d3524a48e18fe503e1bf0956a625baa2662870a910d59b924"));
   }
   byte[] h=MessageDigest.getInstance("SHA-256").digest(read(new FileInputStream(new File(data,"history")),32*1024*1024));
   return new java.math.BigInteger(1,h).toString(16).equals("9f3fe0a9e72ec1c56a705f7307c9a96883ab0c4dcc2f413b98b11035c2f0cd30");
  }catch(Exception e){return false;}
 }
 WebView web; File data; volatile JSONObject cfg; MediaPlayer cue;
 static final Uri shot=Uri.parse("content://cn.starplus.tutor.capture/shot.jpg");
 static String enc(byte[] b){return android.util.Base64.encodeToString(b,2);}
 static byte[] dec(String s){return android.util.Base64.decode(s,0);}
 static byte[] read(InputStream raw,int limit)throws IOException{
 try(InputStream in=raw;ByteArrayOutputStream out=new ByteArrayOutputStream()){
 byte[] b=new byte[32768];int n;while((n=in.read(b))!=-1){if(out.size()+n>limit)throw new IOException("文件过大");out.write(b,0,n);}return out.toByteArray();}}
 static void write(File f,byte[] bytes)throws IOException{File t=new File(f+".tmp");try(FileOutputStream out=new FileOutputStream(t)){out.write(bytes);}java.nio.file.Files.move(t.toPath(),f.toPath(),java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
 void emit(String id,String kind,String payload){
 String script="window.receive&&receive("+JSONObject.quote(id)+","+JSONObject.quote(kind)+","+JSONObject.quote(payload)+")";
 runOnUiThread(()->{if(!isDestroyed()&&web!=null)web.evaluateJavascript(script,null);});}
 void toast(String s){runOnUiThread(()->Toast.makeText(this,s,Toast.LENGTH_LONG).show());}
 @Override public void onCreate(Bundle b){
 super.onCreate(b);
 File[] leftovers=getCacheDir().listFiles((dir,n)->n.startsWith("source-")&&n.endsWith(".image"));
 if(leftovers!=null)for(File f:leftovers)f.delete();
 data=new File(getFilesDir(),"family");
 File prev=new File(getFilesDir(),"previous");
 synchronized(setupLock){
  if(!data.exists()&&prev.exists()&&!prev.renameTo(data))toast("家庭数据恢复未完成，请重试");
 }
 try{cfg=unlock();
  boolean trial=cfg!=null&&cfg.optBoolean("emptyProfile");
  upgrading=cfg!=null&&!trial&&originalFamily();
  if(CatalogUpgrade.eligible(data,trial))try(ZipFile apk=new ZipFile(getPackageCodePath())){
   if(CatalogUpgrade.bundled(apk)){
    refreshing=!CatalogUpgrade.matches(data,CatalogUpgrade.revision(apk));
    if(!refreshing)CatalogUpgrade.syncNotice(apk,data);
   }
  }}catch(Exception e){toast("家庭配置暂时无法读取");}
 getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);web=new WebView(this);setContentView(web);
 View container=(View)web.getParent();container.setOnApplyWindowInsetsListener((v,i)->{v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i.consumeSystemWindowInsets();});
 web.setBackgroundColor(0xfff6f8fd);
 WebSettings s=web.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);s.setMediaPlaybackRequiresUserGesture(false);
 web.setWebViewClient(new WebViewClient(){
 public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return !(ORIGIN+"/index.html").equals(r.getUrl().toString());}
 public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
 Uri u=r.getUrl();String path=u.getPath();
 if(ORIGIN.equals(u.getScheme()+"://"+u.getAuthority())&&path!=null&&path.matches("/[a-zA-Z0-9_./-]+")&&!path.contains("..")){
 String name=path.substring(1);try{
 String type=name.endsWith(".css")?"text/css":name.endsWith(".js")?"application/javascript":name.endsWith(".svg")?"image/svg+xml":name.endsWith(".woff2")?"font/woff2":name.endsWith(".html")?"text/html":name.endsWith(".img")?"image/jpeg":"application/json";
 InputStream in;
 if(name.matches("extra|bank|points|links|map|history|nodes|edges|mistakes|[a-f0-9-]{36}\\.img"))in=new FileInputStream(new File(data,name));
 else in=getAssets().open(name);
 return new WebResourceResponse(type,"UTF-8",in);
 }catch(Exception e){}}
 return new WebResourceResponse("text/plain","UTF-8",404,"Not Found",null,new ByteArrayInputStream(new byte[0]));
 }});
 mobile=new Mobile(this);parent=new Admin(this);records=new Records(this);
 web.setWebChromeClient(mobile);web.addJavascriptInterface(parent,"Parent");mobile.intent(getIntent());web.addJavascriptInterface(new Bridge(),"Phone");
 web.loadUrl(ORIGIN+"/index.html");
 }
 @Override public void onBackPressed(){web.evaluateJavascript("window.back?back():false",r->{if(!"true".equals(r))moveTaskToBack(true);});}
 @Override public void onPause(){
  if(cue!=null){cue.release();cue=null;}
  if(web!=null)web.evaluateJavascript("window.pauseTutor?.()",null);
  super.onPause();
 }
 @Override public void onDestroy(){releaseCapture();disk.shutdown();cancelled.addAll(submissions.keySet());visionLane.shutdownNow();audioLane.shutdownNow();solver.shutdownNow();index.shutdownNow();pool.shutdownNow();clock.shutdownNow();for(HttpURLConnection x:calls.values())x.disconnect();if(cue!=null)cue.release();web.destroy();web=null;super.onDestroy();}
 void choose(String what){
 try{
 if(what.equals("import")&&!parent.authorized()){toast("请先验证家长身份");return;}
 if(what.equals("camera")){
 Intent i=new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT,shot).addFlags(3);
 i.setClipData(ClipData.newRawUri("photo",shot));
 new File(getCacheDir(),"shot.jpg").delete();startActivityForResult(i,10);
 }else startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(what.equals("import")?"*/*":"image/*"),what.equals("import")?12:11);
 }catch(Exception e){toast("无法打开，请尝试从相册选择");}}
 protected void onActivityResult(int req,int result,Intent i){
 super.onActivityResult(req,result,i);if(Screen.result(this,req,result,i))return;if(parent.result(req,result,i)||mobile.result(req,result,i))return;
 if(result!=RESULT_OK)return;
 Uri u=req==10?shot:i==null?null:i.getData();
 if(u==null||!"content".equals(u.getScheme()))return;
 if(req==12){if(!parent.authorized()){toast("家长验证已过期");return;}
 EditText field=new EditText(this);field.setInputType(129);field.setSingleLine(true);field.setHint("输入家庭导入密码");field.setPadding(55,32,55,30);
 new AlertDialog.Builder(this).setTitle("导入星奕家庭数据").setView(field).setPositiveButton("导入",(d,k)->{
 String pw=field.getText().toString().trim();field.setText("");emit("sys","busy","正在解密并校验数据…");
 pool.execute(()->{try{if(!parent.authorized())throw new SecurityException();install(u,pw);emit("sys","installed","");}catch(Throwable e){emit("sys","fail","导入未完成，请检查密码、文件和剩余空间");}});}).setNegativeButton("取消",null).show();return;}
 receiveImage(u,req==10);
 }
 File captureSource;
 private int captureWidth,captureHeight;
 synchronized void releaseCapture(){if(captureSource!=null){captureSource.delete();captureSource=null;}}
 private synchronized void publishCapture(File raw,int width,int height,String preview){
  if(isDestroyed()){raw.delete();return;}
  releaseCapture();captureSource=raw;captureWidth=width;captureHeight=height;
  emit("sys","photoOriginal",raw.getName()+"|"+preview);
 }
 void receiveImage(Uri u,boolean camera){
  pool.execute(()->{
   File raw=null;
   try{
    raw=File.createTempFile("source-", ".image",getCacheDir());
    try(InputStream input=getContentResolver().openInputStream(u);FileOutputStream out=new FileOutputStream(raw)){
     byte[] block=new byte[65536];int k;long total=0;
     while((k=input.read(block))>0){if((total+=k)>128L*1024*1024)throw new IOException();out.write(block,0,k);}
    }
    int[] dims=new int[2];
    Bitmap bmp=ImageDecoder.decodeBitmap(ImageDecoder.createSource(raw),(d,info,source)->{
     int w=dims[0]=info.getSize().getWidth(),h=dims[1]=info.getSize().getHeight();
     double r=Math.min(1,Math.min(4608.0/Math.max(w,h),Math.sqrt(13000000.0/w/h)));
     d.setTargetSize(Math.max(1,(int)(w*r)),Math.max(1,(int)(h*r)));d.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
    });
    ByteArrayOutputStream out=new ByteArrayOutputStream();
    try{if(!bmp.compress(Bitmap.CompressFormat.JPEG,95,out))throw new IOException();}finally{bmp.recycle();}
    publishCapture(raw,dims[0],dims[1],enc(out.toByteArray()));raw=null;
   }catch(Throwable x){emit("sys","fail","图片读取失败，请重新选择");}
   finally{if(raw!=null)raw.delete();if(camera)new File(getCacheDir(),"shot.jpg").delete();}
  });
 }
 // The token resolves only the current unmodified capture. Edited images stay on the canvas path.
 synchronized String fullCrop(String token,JSONArray boxes,int limit)throws Exception{
  if(captureSource==null||!captureSource.getName().equals(token)||boxes.length()<1||boxes.length()>32||limit<1||limit>3200)return "";
  int w=captureWidth,h=captureHeight,mw=0,total=0;
  ArrayList<Rect> regions=new ArrayList<>();
  for(int i=0;i<boxes.length();i++){
   JSONArray b=boxes.getJSONArray(i);int[] v=new int[4];
   for(int j=0;j<4;j++)v[j]=(int)Math.round(Math.max(0,Math.min(1,b.getDouble(j)))*((j%2==0)?w:h));
   Rect rect=new Rect(v[0],v[1],v[2],v[3]);if(rect.isEmpty())return "";
   regions.add(rect);mw=Math.max(mw,rect.width());total+=rect.height();
  }
  double factor=Math.min(1,(double)limit/Math.max(mw,total));
  int sw=Math.max(1,(int)Math.round(w*factor)),sh=Math.max(1,(int)Math.round(h*factor));
  Bitmap out=Bitmap.createBitmap(Math.max(1,(int)Math.ceil(mw*factor)),Math.max(1,(int)Math.ceil(total*factor)),Bitmap.Config.ARGB_8888);
  try{
   Canvas canvas=new Canvas(out);canvas.drawColor(Color.WHITE);int y=0,top=0;
   Paint paint=new Paint(Paint.FILTER_BITMAP_FLAG);
   for(Rect rect:regions){
    int x=Math.min(sw-1,(int)Math.round((double)rect.left*sw/w)),t=Math.min(sh-1,(int)Math.round((double)rect.top*sh/h));
    int right=Math.max(x+1,(int)Math.round((double)rect.right*sw/w)),bottom=Math.max(t+1,(int)Math.round((double)rect.bottom*sh/h));
    Bitmap part=ImageDecoder.decodeBitmap(ImageDecoder.createSource(captureSource),(d,info,src)->{
     d.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);d.setTargetSize(sw,sh);d.setCrop(new Rect(x,t,right,bottom));
    });
    int end=(int)Math.round((top+=rect.height())*factor);
    try{canvas.drawBitmap(part,null,new Rect(0,y,Math.max(1,(int)Math.round(rect.width()*factor)),end),paint);}finally{part.recycle();}
    y=end;
   }
   ByteArrayOutputStream stream=new ByteArrayOutputStream();
   if(out.compress(Bitmap.CompressFormat.JPEG,95,stream))return enc(stream.toByteArray());
   return "";
  }finally{out.recycle();}
 }
 SecretKey master()throws Exception{
 KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
 if(ks.containsAlias("SP1"))return (SecretKey)ks.getKey("SP1",null);
 KeyGenerator g=KeyGenerator.getInstance("AES","AndroidKeyStore");g.init(new KeyGenParameterSpec.Builder("SP1",3).setBlockModes("GCM").setEncryptionPaddings("NoPadding").setKeySize(256).build());return g.generateKey();}
 JSONObject unlock()throws Exception{return unlockAt(data);}
 JSONObject unlockAt(File directory)throws Exception{
 File f=new File(directory,"config");if(!f.exists())return null;
 byte[] raw=read(new FileInputStream(f),131072);Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(2,master(),new GCMParameterSpec(128,raw,0,12));return new JSONObject(new String(c.doFinal(raw,12,raw.length-12),UTF_8));}
 void install(Uri u,String pass)throws Exception{
 synchronized(setupLock){try(InputStream in=getContentResolver().openInputStream(u)){unpack(in,pass);}}
 }
 static final Object setupLock=new Object();
 void initializeEmpty(java.util.zip.ZipFile apk)throws Exception{
  if(data.exists())throw new IOException("已有数据目录，禁止覆盖");
  File tmp=new File(getFilesDir(),"empty-profile");
  clear(tmp);if(!tmp.mkdir())throw new IOException();
  for(String name:new String[]{"bank","points","history","nodes","edges","links","mistakes","map"})
   write(new File(tmp,name),"[]".getBytes(UTF_8));
  write(new File(tmp,"extra"),"{\"nodes\":{},\"points\":{},\"difficulty\":{},\"mistakes\":{},\"papers\":[],\"indexes\":[]}".getBytes(UTF_8));
  boolean samples=CatalogUpgrade.bundled(apk);
  if(samples){
   for(String name:CatalogUpgrade.FILES)Files.deleteIfExists(new File(tmp,name).toPath());
   CatalogUpgrade.extract(apk,tmp);
  }else for(String name:new String[]{"pv","qv"})write(new File(tmp,name),new byte[0]);
  JSONObject initial=new JSONObject().put("limits",new JSONArray("[180,180,60]")).put("emptyProfile",true).put("samples",samples);
  for(String name:new String[]{"vision","coach","diagram","embedding"})
   initial.put(name,new JSONObject().put("model","").put("key","").put("temperature",name.equals("vision")?0:0.1));
  initial.put("speech",new JSONObject().put("voice","").put("key","").put("enabled",false).put("rate",1));
  Cipher box=Cipher.getInstance("AES/GCM/NoPadding");box.init(1,master());
  byte[] payload=box.doFinal(initial.toString().getBytes(UTF_8)),iv=box.getIV();
  write(new File(tmp,"config"),ByteBuffer.allocate(iv.length+payload.length).put(iv).put(payload).array());
  if(unlockAt(tmp)==null||!tmp.renameTo(data))throw new IOException();
  cfg=unlock();
 }
 void refreshCatalog()throws Exception{
  if(!CatalogUpgrade.eligible(data,cfg!=null&&cfg.optBoolean("emptyProfile")))return;
  String id=CatalogUpgrade.identity(data);
  boolean merged=CatalogUpgrade.V11_EXAMPLES.equals(id);
  boolean examples=CatalogUpgrade.EXAMPLES.equals(id)||merged;
  // Never replace a restored bank, imported family snapshot or user-edited base.
  if(!CatalogUpgrade.recognized(id))return;
  File stage=new File(getFilesDir(),"catalog-stage");
  clear(stage);
  if(!stage.mkdir())throw new IOException();
  try(ZipFile apk=new ZipFile(getPackageCodePath())){
   String revision=CatalogUpgrade.revision(apk);
   if(revision.endsWith(" "+id)){
    CatalogUpgrade.syncNotice(apk,data);
    write(new File(data,CatalogUpgrade.MARKER),revision.getBytes(UTF_8));
    return;
   }
   CatalogUpgrade.extract(apk,stage);
   File[] files=data.listFiles();
   if(files==null)throw new IOException();
   for(File src:files){
    if(src.getName().equals("catalog-11"))continue;
    File dest=new File(stage,src.getName());
    if(!dest.exists())Files.copy(src.toPath(),dest.toPath());
   }
   if(examples){
    for(int j=0;j<CatalogUpgrade.V11_LENGTHS.length;j++){
     String key=CatalogUpgrade.FILES[j];
     CatalogUpgrade.appendRows(new File(stage,key),new File(data,key),merged?CatalogUpgrade.V11_LENGTHS[j]-1:0);
    }
    JSONObject old=new JSONObject(new String(Files.readAllBytes(new File(data,"extra").toPath()),UTF_8));
    File extraFile=new File(stage,"extra");
    JSONObject extra=new JSONObject(new String(Files.readAllBytes(extraFile.toPath()),UTF_8));
    for(String key:new String[]{"difficulty","points","nodes"}){
     JSONObject rows=old.getJSONObject(key);
     for(Iterator<String> it=rows.keys();it.hasNext();){
      String k=it.next();
      if(extra.getJSONObject(key).has(k))continue;
      extra.getJSONObject(key).put(k,rows.get(k));
      if(key.equals("difficulty"))extra.getJSONObject("versions").put(k,1);
     }
    }
    write(extraFile,extra.toString().getBytes(UTF_8));
   }
   JSONObject verified=unlockAt(stage);
   if(verified==null||!verified.optBoolean("emptyProfile"))throw new IOException();
   File previous=new File(getFilesDir(),"previous");
   if(previous.exists()&&!previous.renameTo(new File(getFilesDir(),"familyRecovery-"+System.currentTimeMillis())))throw new IOException();
   CatalogUpgrade.swap(data,stage,previous);
   cfg=verified;cachedSpace=null;scopes.clear();
   // The new directory is active; retain the old, immutable trial catalog for local recovery.
   previous.renameTo(new File(getFilesDir(),"catalog-before-"+revision.split(" ")[0].substring(8)+"-"+System.currentTimeMillis()));
  }finally{clear(stage);}
 }
 void setup(){
 synchronized(setupLock){
 try {
 File fallback=new File(getFilesDir(),"previous");
 if(!data.exists()&&fallback.exists()&&!fallback.renameTo(data))throw new IOException();
 if(refreshing){
  refreshCatalog();
  refreshing=false;
 }
 else if(!upgrading&&new File(data,"config").exists())cfg=unlock();
 else try(java.util.zip.ZipFile apk=new java.util.zip.ZipFile(getPackageCodePath())){
  ZipEntry entry=apk.getEntry("family.bin");
  if(entry!=null){try(InputStream in=apk.getInputStream(entry)){unpack(in,null);}}
  else if(upgrading){cfg=unlock();upgrading=false;}
  else initializeEmpty(apk);
 }
 if(cfg==null)throw new IOException();
 emit("sys","installed","");
 } catch(Exception ex){emit("sys","setupError","请检查手机剩余空间后重试。已有学习数据将保留。");}
 }
 }
 void unpack(InputStream source,String pass)throws Exception{
 File tmp=new File(getFilesDir(),"incoming");clear(tmp);if(!tmp.mkdir())throw new IOException();
 try(DataInputStream file=new DataInputStream(new BufferedInputStream(source))){
 byte[] transport=new byte[32];if(pass==null)file.readFully(transport);
 byte[] hdr=new byte[24];file.readFully(hdr);
 if(!"SPX2".equals(new String(hdr,0,4,UTF_8)))throw new IOException();
 int size=ByteBuffer.wrap(hdr).getInt(20);
 if(size<100||size>200000000)throw new IOException();
 SecretKeySpec key=new SecretKeySpec(pass==null?transport:SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(new PBEKeySpec(pass.toCharArray(),Arrays.copyOfRange(hdr,4,20),210000,256)).getEncoded(),"AES");
 InputStream plain=new InputStream(){
 int pos=0;ByteArrayInputStream block=new ByteArrayInputStream(new byte[0]);
 public int read()throws IOException{byte[] b=new byte[1];return read(b,0,1)<0?-1:b[0]&255;}
 public int read(byte[] b,int off,int len)throws IOException{
 if(len==0)return 0;
 if(block.available()==0){
 if(pos>=size)return -1;
 byte[] raw=new byte[Math.min(262144,size-pos)+16];file.readFully(raw);
 try{
 Cipher g=Cipher.getInstance("AES/GCM/NoPadding");g.init(2,key,new GCMParameterSpec(128,ByteBuffer.allocate(12).putLong(0).putInt(pos).array()));g.updateAAD(hdr);
 block=new ByteArrayInputStream(g.doFinal(raw));
 pos+=raw.length-16;
 if((pos/262144)%14==0||pos==size)emit("sys","progress","正在导入家庭数据 · "+(100L*pos/size)+"%");
 }catch(Exception err){throw new IOException(err);}
 }
 return block.read(b,off,len);}
 };
 Set<String> entries=new HashSet<>();long count=0;
 try(ZipInputStream zip=new ZipInputStream(new BufferedInputStream(plain,65536))){
 ZipEntry e;byte[] chunk=new byte[32768];while((e=zip.getNextEntry())!=null){
 String n=e.getName();if(!n.matches("config|pv|qv|extra|bank|points|history|nodes|edges|links|mistakes|map|[a-f0-9-]{36}\\.img")||!entries.add(n))throw new IOException();
 try(FileOutputStream out=new FileOutputStream(new File(tmp,n))){
 if(n.equals("config")){
 ByteArrayOutputStream b=new ByteArrayOutputStream();int k;while((k=zip.read(chunk))>0){b.write(chunk,0,k);if(b.size()>65536)throw new IOException();}
 JSONObject config=new JSONObject(b.toString("UTF-8"));for(String role:new String[]{"vision","diagram","coach","embedding","speech"})config.getJSONObject(role).getString("key");
 if(pass==null)write(new File(tmp,"vector-space"),vectorSpace(config.getJSONObject("embedding")).getBytes(UTF_8));
 Cipher box=Cipher.getInstance("AES/GCM/NoPadding");box.init(1,master());out.write(box.getIV());out.write(box.doFinal(b.toByteArray()));
 }else{int k;while((k=zip.read(chunk))>0){count+=k;if(count>320000000)throw new IOException();out.write(chunk,0,k);}}
 }}}
 if(!entries.containsAll(Arrays.asList("config","pv","bank","points","history","qv")))throw new IOException();
 if(pass==null)write(new File(tmp,"snapshot112"),new byte[]{1});
 if(upgrading)write(new File(tmp,"config"),read(new FileInputStream(new File(data,"config")),131072));
 // Validate staged data before the two directory renames. Never delete the sole recovery copy.
 JSONObject next=unlockAt(tmp);if(next==null)throw new IOException();
 if(pass!=null&&!parent.authorized())throw new SecurityException();
 File old=new File(getFilesDir(),"previous");
 if(old.exists()&&!data.exists())throw new IOException();
 if(old.exists()&&!old.renameTo(new File(getFilesDir(),"familyRecovery-"+System.currentTimeMillis())))throw new IOException();
 if(data.exists()&&!data.renameTo(old))throw new IOException();
 if(!tmp.renameTo(data)){
  if(old.exists()&&!old.renameTo(data))throw new IOException("恢复上个快照需要重新启动");
  throw new IOException();
 }
 scopes.clear();cachedSpace=null;cfg=next;
 if(upgrading){old.renameTo(new File(getFilesDir(),"familyBefore112-"+System.currentTimeMillis()));upgrading=false;}else clear(old);}
 }
 void clear(File dir){File[] fs=dir.listFiles();if(fs!=null)for(File f:fs)f.delete();dir.delete();}

 class Bridge {
 @JavascriptInterface public void capture(boolean delay){Screen.ask(Main.this,delay);}
 @JavascriptInterface public void printPage(){mobile.printPage();}
 @JavascriptInterface public void copyText(String v){mobile.copyText(v);}
 @JavascriptInterface public String cropSource(String token,String rects,int limit){
  try{return fullCrop(token,new JSONArray(rects),limit);}catch(Exception|OutOfMemoryError e){return "";}
 }
 @JavascriptInterface public void sharePng(String v){mobile.sharePng(v);}
 @JavascriptInterface public void exportPng(String v){mobile.exportPng(v);}
 @JavascriptInterface public void paste(){mobile.paste();}
 @JavascriptInterface public void ready(){mobile.online();}
 @JavascriptInterface public void theme(boolean dark){mobile.theme(dark);}
 @JavascriptInterface public void pair(String url){mobile.pair(url);}
 @JavascriptInterface public void prepareFamily(){if(cfg==null||upgrading||refreshing)pool.execute(Main.this::setup);}

 @JavascriptInterface public void pick(String type){runOnUiThread(()->choose(type));}
 @JavascriptInterface public void intro(){runOnUiThread(()->{try{
 android.content.res.AssetFileDescriptor f=getAssets().openFd("intro.mp3");cue=new MediaPlayer();cue.setDataSource(f.getFileDescriptor(),f.getStartOffset(),f.getLength());f.close();cue.setOnPreparedListener(p->{if(p==cue&&!isFinishing())p.start();});cue.setOnCompletionListener(p->{if(p==cue){cue=null;p.release();}});cue.prepareAsync();}catch(Exception e){}});}
 @JavascriptInterface public String info(){JSONObject config=cfg;if(config==null||upgrading||refreshing)return "{}";
 try{JSONObject o=new JSONObject();for(String role:new String[]{"vision","diagram","coach","embedding"})o.put(role,config.getJSONObject(role).getString("model"));
 JSONObject sp=config.getJSONObject("speech");
 File editionFile=new File(data,CatalogUpgrade.MARKER);
 if(editionFile.isFile()&&editionFile.length()<256)o.put("catalog",new String(Files.readAllBytes(editionFile.toPath()),UTF_8).split(" ")[0]);
 o.put("initialized",true).put("samples",config.optBoolean("samples")||new File(data,CatalogUpgrade.MARKER).isFile()).put("emptyProfile",config.optBoolean("emptyProfile"));
 if(config.optBoolean("emptyProfile"))for(String role:new String[]{"vision","coach","diagram"}){
  JSONObject model=config.getJSONObject(role);
  if(!model.optBoolean("mock")&&(model.optString("key").isEmpty()||model.optString("model").isEmpty()))o.put("vision","");
 }
 return o.put("cache",sp.optBoolean("cache",true)).put("voice",sp.getString("voice")).put("autoplay",sp.optBoolean("autoplay")).put("speech",sp.optBoolean("enabled")).put("rate",sp.optDouble("rate",1)).toString();}catch(Exception e){return "{}";}}

 @JavascriptInterface public synchronized String stateRead(String k){
  if(!k.matches("lr_[A-Za-z0-9_]{1,48}"))return null;
  File f=new File(getFilesDir(),"study-"+k);
  if(!f.isFile())return null;
  try{return new String(java.nio.file.Files.readAllBytes(f.toPath()),UTF_8);}
  catch(Exception e){toast("学习档案读取异常，原文件已保留");return "!";}
 }
 @JavascriptInterface public synchronized String stateKeys(){
  JSONArray r=new JSONArray();String[] names=getFilesDir().list();
  if(names!=null)for(String n:names)if(n.matches("study-lr_[A-Za-z0-9_]{1,48}"))r.put(n.substring(6));
  return r.toString();
 }
 @JavascriptInterface public synchronized boolean stateWrite(String k,String json){
  if(!k.matches("lr_[A-Za-z0-9_]{1,48}"))return false;
  File f=new File(getFilesDir(),"study-"+k);
  try{if(json==null)return !f.exists()||f.delete();write(f,json.getBytes(UTF_8));return true;}
  catch(Exception e){return false;}
 }
 @JavascriptInterface public String records(){return records.load();}
 @JavascriptInterface public boolean prepareRows(int count){return records.prepareRows(count);}
 @JavascriptInterface public void recordPatch(String order,String keys,String edits){
  disk.execute(()->records.patch(order,keys,edits));
 }
 @JavascriptInterface public void storeRecords(String json){disk.execute(()->records.save(json));}
 @JavascriptInterface public String savePhoto(String name,String jpeg){if(!name.matches("[0-9]{10,18}"))return "";
 try{write(new File(getFilesDir(),name+".jpg"),dec(jpeg));return name;}catch(Exception e){return "";}}
 @JavascriptInterface public String photo(String name){if(!name.matches("[0-9]{10,18}"))return "";
 try{return enc(read(new FileInputStream(new File(getFilesDir(),name+".jpg")),24000000));}catch(Exception e){return "";}}
 @JavascriptInterface public void cancel(String id){
  Runnable r=submissions.get(id);if(r==null)return;
  cancelled.add(id);
  if(solver.remove(r)||visionLane.remove(r)||audioLane.remove(r)||index.remove(r))submissions.remove(id,r);
  if(!submissions.containsKey(id)){cancelled.remove(id);requestRoles.remove(id);}
  HttpURLConnection h=calls.get(id);if(h!=null&&!pool.isShutdown())try{pool.execute(h::disconnect);}catch(RejectedExecutionException ignored){}
 }
 @JavascriptInterface public void request(String id,String role,String payload){
 final long start=SystemClock.elapsedRealtime();
 Runnable job=()->{
 try{
  runningIds.add(id);
  if(!role.matches("embedding|diagram|coach|vision|speech"))throw new IOException();
  long budget=role.equals("vision")?65000L:role.equals("speech")?40000L:role.equals("embedding")?20000L:1000L*cfg.getJSONArray("limits").optInt(role.equals("diagram")?1:0,300);
  for(int attempt=0;attempt<2&&!cancelled.contains(id);attempt++){
   if(SystemClock.elapsedRealtime()>=start+budget)throw new SocketTimeoutException();
   try{requestModel(id,role,new JSONObject(payload),start+budget,attempt);break;}
   catch(IOException e){boolean transientError=e instanceof ConnectException||e instanceof SocketTimeoutException||e instanceof Retryable;
    if(attempt==1||!transientError||outputSeen.contains(id)||SystemClock.elapsedRealtime()+3500>=start+budget)throw e;
    emit(id,"retrying","服务暂时繁忙，正在重试");Thread.sleep(900);
   }
  }
 }
 catch(Exception e){String s=e.getMessage();if(!cancelled.contains(id))emit(id,"error",s!=null&&s.startsWith("提示：")?s.substring(3):e instanceof SocketTimeoutException?"模型响应超时，请重试":e instanceof UnknownHostException?"请连接网络后重试":"请求未完成，请检查网络或模型配置");}
 finally{runningIds.remove(id);requestRoles.remove(id);outputSeen.remove(id);submissions.remove(id);cancelled.remove(id);}
 };
 if(submissions.putIfAbsent(id,job)!=null)return;
 requestRoles.put(id,role);try{route(role).execute(job);}
 catch(RejectedExecutionException full){requestRoles.remove(id);submissions.remove(id,job);cancelled.remove(id);emit(id,"error","当前任务较多，请稍后重试");}
 }
 }
 static class Retryable extends IOException{Retryable(String s){super(s);}}
 void requestModel(String id,String role,JSONObject body,long deadline,int attempt)throws Exception{
 JSONObject config=cfg;if(config==null)throw new IOException("提示：请先导入家庭数据包");
 JSONObject model=config.getJSONObject(role);
 if(model.optBoolean("mock",false)){Admin.mock(this,id,role,body);return;}
 if(model.optString("key").isEmpty())throw new IOException("提示：请家长先配置对应的模型密钥");
 String subject=body.optString("localSubject",""),grade=body.optString("localGrade","");
 body.remove("localSubject");body.remove("localGrade");
 boolean tts=role.equals("speech"),emb=role.equals("embedding"),vision=role.equals("vision");
 JSONArray limits=config.getJSONArray("limits");
 int timeout=vision?65:tts?40:emb?20:limits.optInt(role.equals("diagram")?1:0,300);
 if(tts){if(!model.optBoolean("enabled"))throw new IOException("提示：语音配置未启用");
 body=new JSONObject().put("model","qwen-audio-3.1-tts-flash").put("input",new JSONObject().put("text",body.getString("text")).put("voice",model.getString("voice")).put("format","pcm").put("sample_rate",24000));}
 else{
 body.put("model",model.getString("model"));
 if(emb)body.put("dimensions",768);
 else{body.put("temperature",model.optDouble("temperature",0.1)).put("stream",true);
 if(vision)body.put("enable_thinking",false).put("temperature",0);
 else if(role.equals("diagram")){
  if("qwen3.8-max".equalsIgnoreCase(model.optString("model"))){
   double left=Math.max(0,deadline-SystemClock.elapsedRealtime())/1000.0;
   int nominal=body.optBoolean("complex")?8192:6144,configured=config.optInt("budget",0);
   int budget=configured>0?configured:Math.min(nominal,Math.max(1024,(int)(left*32)));
   if(attempt>0)budget=Math.min(budget,Math.max(1024,(int)(left*28)));
   body.put("enable_thinking",true).put("thinking_budget",budget);
  }
  if(model.optInt("max_tokens",0)>0)body.put("max_tokens",model.getInt("max_tokens"));
 }
 else body.put("max_tokens",model.optInt("max_tokens",0)>0?model.optInt("max_tokens"):12288);
 body.remove("complex");}}
 JSONObject details=new JSONObject();for(String k:new String[]{"model","temperature","enable_thinking","thinking_budget","max_tokens","stream","dimensions"})if(body.has(k))details.put(k,body.get(k));
 details.put("attempt",attempt+1).put("timeout",timeout).put("idle",Math.min(timeout,limits.optInt(2,60)));emit(id,"requestInfo",details.toString());
 URL endpoint=tts?new URL(model.optString("base",API)+"/api/v1/services/audio/tts/SpeechSynthesizer"):Provider.endpoint(model.optString("base",API),emb);
 HttpURLConnection con=(HttpURLConnection)endpoint.openConnection();
 con.setInstanceFollowRedirects(false);con.setRequestMethod("POST");con.setConnectTimeout(15000);con.setReadTimeout(Math.min(timeout,limits.optInt(2,60))*1000);
 con.setRequestProperty("Content-Type","application/json");con.setRequestProperty("Authorization","Bearer "+model.getString("key"));if(tts)con.setRequestProperty("X-DashScope-SSE","enable");
 byte[] request=body.toString().getBytes(UTF_8);con.setDoOutput(true);con.setFixedLengthStreamingMode(request.length);calls.put(id,con);
 ScheduledFuture<?> end=clock.schedule(con::disconnect,Math.max(1,deadline-SystemClock.elapsedRealtime()),TimeUnit.MILLISECONDS);
 try{
 if(cancelled.contains(id))return;
 try(OutputStream stream=con.getOutputStream()){stream.write(request);}
 int status=con.getResponseCode();if(status==429||status==503||status==502)throw new Retryable("提示：服务繁忙，请稍后重试");if(status!=200)throw new IOException("提示："+(status==429?"模型繁忙，稍后重试":status==401||status==403?"请检查模型授权或账户额度":"模型服务返回 "+status));
 if(emb){
 JSONArray v=new JSONObject(new String(read(con.getInputStream(),2000000),UTF_8)).getJSONArray("data").getJSONObject(0).getJSONArray("embedding");
 if(v.length()!=768)throw new IOException();
 float[] q=new float[768];for(int i=0;i<768;i++)q[i]=(float)v.getDouble(i);
 String space=vectorSpace(model);
 JSONObject changes=new JSONObject(parent.overlay());
 boolean compatible=space.equals(snapshotSpace());
 JSONArray points=search("pv",q,256,id,scope("points",changes,subject,grade),space,compatible);
 if(cancelled.contains(id))return;
 if(!space.equals(vectorSpace(cfg.getJSONObject("embedding"))))throw new IOException("提示：向量模型已切换，请重试");
 // A point card does not need the larger related-question scan.
 emit(id,"part",new JSONObject().put("points",points).put("baseActive",compatible).toString());
 JSONArray related=search("qv",q,300,id,scope("bank",changes,subject,grade),space,compatible);
 if(!space.equals(vectorSpace(cfg.getJSONObject("embedding"))))throw new IOException("提示：向量模型已切换，请重试");
 emit(id,"done",new JSONObject().put("points",points).put("related",related).put("baseActive",compatible).toString());return;
 }
 StringBuilder output=new StringBuilder();ByteArrayOutputStream pcm=new ByteArrayOutputStream();long last=0;StreamState streamState=new StreamState();
 try(BufferedReader br=new BufferedReader(new InputStreamReader(con.getInputStream(),UTF_8))){
 String line;
 while((line=br.readLine())!=null){
 if(cancelled.contains(id))return;
 if(!line.startsWith("data:"))continue;String value=line.substring(5).trim();
 if(value.equals("[DONE]")){streamState.complete=true;break;}if(value.isEmpty())continue;
 JSONObject pkt=new JSONObject(value);
 if(pkt.has("error")&&!pkt.isNull("error"))throw new IOException("提示：模型服务返回错误，未生成完整内容");
 if(tts){
  JSONObject o=pkt.getJSONObject("output"),a=o.optJSONObject("audio");
  if(a!=null&&!a.isNull("data")){
   byte[] bytes=dec(a.getString("data"));pcm.write(bytes);
   streamState.delta("","",bytes.length);
   if(streamState.started())outputSeen.add(id);
  }
  streamState.finish(o.optString("finish_reason",""));
  if(streamState.complete)break;
  continue;
 }
 JSONArray choices=pkt.optJSONArray("choices");if(choices==null||choices.length()==0)continue;
 JSONObject ch=choices.getJSONObject(0),d=ch.optJSONObject("delta");
 if(d!=null){
  if(!d.isNull("refusal")&&!d.optString("refusal","").isEmpty())streamState.finish("refusal");
  String part=d.isNull("content")?"":d.optString("content","");
  String thought=d.isNull("reasoning_content")?"":d.optString("reasoning_content","");
  if(thought.isEmpty()&&!d.isNull("reasoning"))thought=d.optString("reasoning","");
  streamState.delta(part,thought,0);
  if(streamState.started())outputSeen.add(id);
  output.append(part);
 }
 streamState.finish(ch.optString("finish_reason",""));
 if(!vision&&output.length()>0&&SystemClock.uptimeMillis()-last>140){emit(id,"part",output.toString());last=SystemClock.uptimeMillis();}
 }}
 streamState.requireComplete(tts);
 emit(id,"done",tts?enc(pcm.toByteArray()):output.toString());
 }finally{calls.remove(id);end.cancel(false);con.disconnect();}
 }
 static class Hit{String id;double score;Hit(String i,double s){id=i;score=s;}}
 // Build compact scope metadata once. Never send local filters to the embedding provider.
 final Map<String,Map<String,String[]>> scopes=new ConcurrentHashMap<>();
 volatile String cachedSpace;
 String vectorSpace(JSONObject model)throws Exception{
  return Provider.space(model.optString("base",API),model.getString("model"));
 }
 String snapshotSpace(){
  if(cachedSpace!=null)return cachedSpace;
  try{
   File marker=new File(data,"vector-space");
   if(marker.exists())return cachedSpace=new String(read(new FileInputStream(marker),2048),UTF_8);
   // Older packaged snapshots have a single shared embedding configuration.
   // One table may omit its model; conflicting or unknown metadata is never searched.
   JSONArray indexes=new JSONObject(new String(read(new FileInputStream(new File(data,"extra")),32000000),UTF_8)).getJSONArray("indexes");
   String name="",space="";
   Set<String> tables=new HashSet<>();
   boolean current=new File(data,CatalogUpgrade.MARKER).isFile();
   for(int i=0;i<indexes.length();i++){
    JSONObject row=indexes.getJSONObject(i);
    if(row.getInt("dimensions")!=768||!"ready".equals(row.getString("status")))return "";
    String m=row.optString("model","");
    if(current&&!tables.add(row.getString("name")))return "";
    String provider=row.optString("provider","");
    if(current&&(m.isEmpty()||provider.isEmpty()))return "";
    if(m.isEmpty())continue;
    String candidate=Provider.snapshot(provider,m,API);
    if(!space.isEmpty()&&!space.equals(candidate))return "";
    space=candidate;
    if(!name.isEmpty()&&!name.equals(m))return "";
    name=m;
   }
   if(current&&!(tables.size()==2&&tables.contains("haystack_questions_vec")&&tables.contains("haystack_exam_points_vec")))return "";
   if(!space.isEmpty())return cachedSpace=space;
  }catch(Exception ignored){}
  return "";
 }
 static boolean accepts(String[] row,String subject,String grade){
  return row!=null&&(subject.isEmpty()||subject.equals(row[0]))&&(grade.isEmpty()||grade.equals(row[1]));
 }
 Set<String> scope(String kind,JSONObject changes,String subject,String grade)throws Exception{
  Map<String,String[]> base=scopes.get(kind);
  if(base==null){
   base=new LinkedHashMap<>();
   try(android.util.JsonReader reader=new android.util.JsonReader(new InputStreamReader(new BufferedInputStream(new FileInputStream(new File(data,kind))),UTF_8))){
    reader.beginArray();
    while(reader.hasNext()){
     reader.beginArray();String uuid=reader.nextString();String[] fields=new String[2];
     for(int j=0;j<2;j++){if(reader.peek()==android.util.JsonToken.STRING)fields[j]=reader.nextString();else reader.skipValue();}
     while(reader.hasNext())reader.skipValue();reader.endArray();
     base.put(uuid,fields);
    }
    reader.endArray();
   }
   scopes.put(kind,base);
  }
  Set<String> allowed=new HashSet<>();
  for(Map.Entry<String,String[]> e:base.entrySet())if(accepts(e.getValue(),subject,grade))allowed.add(e.getKey());
  JSONArray rows=changes.optJSONArray(kind);
  if(rows!=null)for(int i=0;i<rows.length();i++){
   JSONArray row=rows.getJSONArray(i);String key=row.getString(0);
   if(accepts(new String[]{row.optString(1),row.optString(2)},subject,grade))allowed.add(key);else allowed.remove(key);
  }
  return allowed;
 }
 JSONArray search(String file,float[] q,int n,String id,Set<String> allowed,String space,boolean compatible)throws Exception{
 PriorityQueue<Hit> top=new PriorityQueue<>((a,b)->Double.compare(a.score,b.score));double norm=0;for(float a:q)norm+=a*a;
 if(compatible){
  Map<String,String[]> order=scopes.get(file.equals("pv")?"points":"bank");
  Set<String> ordered=order!=null&&new File(data,CatalogUpgrade.MARKER).isFile()?order.keySet():null;
  final double queryNorm=norm;
  VectorRows.visit(new File(data,file),ordered,allowed,()->cancelled.contains(id),(uuid,row)->{
   ByteBuffer floats=ByteBuffer.wrap(row).order(ByteOrder.LITTLE_ENDIAN);
   double dot=0,m=0;floats.position(36);
   for(int i=0;i<768;i++){float x=floats.getFloat();dot+=q[i]*x;m+=x*x;}
   double score=dot/Math.sqrt(queryNorm*m);
   if(score>0&&(top.size()<n||score>top.peek().score)){top.offer(new Hit(uuid,score));if(top.size()>n)top.poll();}
  },top::clear);
 }
 JSONArray out=new JSONArray();while(!top.isEmpty()){Hit h=top.poll();out.put(new JSONArray().put(h.id).put(h.score));}return Admin.rank(this,file,q,out,n,allowed,space);
 }
}

package cn.starplus.tutor;
import android.app.Activity;
import android.content.*;
import android.net.Uri;
import android.graphics.Color;
import android.os.*;
import android.print.*;
import android.provider.MediaStore;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import org.json.*;
import java.util.*;
import java.io.*;
import java.nio.file.Files;
import java.security.MessageDigest;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Native functions scoped to local student UI. No WebView file or LAN access. */
class Mobile extends WebChromeClient {
 final Main a;
 ValueCallback<Uri[]> chooser;
 boolean ready;
 Uri sharing;
 Mobile(Main a){this.a=a;}
 @Override public boolean onShowFileChooser(WebView view,ValueCallback<Uri[]> sink,FileChooserParams p){
  if(chooser!=null)chooser.onReceiveValue(null);
  chooser=sink;
  try{
   String[] mime=p.getAcceptTypes();
   boolean image=mime.length>0&&mime[0].startsWith("image/");
   Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT).setType(image?"image/*":"*/*")
     .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_ALLOW_MULTIPLE,p.getMode()==FileChooserParams.MODE_OPEN_MULTIPLE);
   if(image){
    Intent cam=new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT,Main.shot).addFlags(3);
    cam.setClipData(ClipData.newRawUri("photo",Main.shot));
    new File(a.getCacheDir(),"shot.jpg").delete();
    intent=Intent.createChooser(intent,"选择照片").putExtra(Intent.EXTRA_INITIAL_INTENTS,new Intent[]{cam});
   }
   a.startActivityForResult(intent,61);
  }catch(Exception e){chooser=null;sink.onReceiveValue(null);a.toast("没有可用的文件选择器");}
  return true;
 }
 boolean result(int req,int result,Intent i){
  if(req!=61)return false;
  ArrayList<Uri> list=new ArrayList<>();
  if(result==Activity.RESULT_OK){
   if(i!=null&&i.getClipData()!=null){ClipData c=i.getClipData();for(int k=0;k<c.getItemCount();k++)list.add(c.getItemAt(k).getUri());}
   else if(i!=null&&i.getData()!=null)list.add(i.getData());
   else if(new File(a.getCacheDir(),"shot.jpg").isFile())list.add(Main.shot);
  }
  list.removeIf(u->u==null||!"content".equals(u.getScheme()));
  if(chooser!=null){chooser.onReceiveValue(list.isEmpty()?null:list.toArray(new Uri[0]));chooser=null;}
  return true;
 }
 void intent(Intent i){
  if(i!=null&&Intent.ACTION_SEND.equals(i.getAction())&&i.getType()!=null&&i.getType().startsWith("image/")){
   Object x=i.getParcelableExtra(Intent.EXTRA_STREAM);
   if(x instanceof Uri)sharing=(Uri)x;
   i.removeExtra(Intent.EXTRA_STREAM);deliver();
  }
 }
 void deliver(){
  if(ready&&sharing!=null&&"content".equals(sharing.getScheme())&&!a.getPackageName().equals(sharing.getAuthority())){
   Uri u=sharing;sharing=null;a.receiveImage(u,false);
  }
 }
 @JavascriptInterface public void online(){a.runOnUiThread(()->{ready=true;deliver();});}
 @JavascriptInterface public void paste(){a.runOnUiThread(()->{
  ClipData d=a.getSystemService(ClipboardManager.class).getPrimaryClip();
  if(d==null||d.getItemCount()==0){a.toast("剪贴板中没有题目");return;}
  ClipData.Item x=d.getItemAt(0);
  if(x.getUri()!=null&&"content".equals(x.getUri().getScheme()))a.receiveImage(x.getUri(),false);
  else if(x.getText()!=null)a.emit("sys","pasted",x.getText().toString());
  else a.toast("可从相册选择截图");
 });}
 @JavascriptInterface public void copyText(String text){a.runOnUiThread(()->a.getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("星奕辅导",text)));}
 @JavascriptInterface public void printPage(){a.runOnUiThread(()->{
  try {a.getSystemService(PrintManager.class).print("星奕辅导练习卷",a.web.createPrintDocumentAdapter("星奕辅导练习卷"),null);}
  catch(Exception e){a.toast("请开启系统打印服务");}
 });}
 @JavascriptInterface public void exportPng(String data){writePng(data,false);}
 public void sharePng(String data){writePng(data,true);}
 private void writePng(String data,boolean share){
  a.disk.execute(()->{
   ContentResolver r=a.getContentResolver();Uri u=null;
   try{
    byte[] bytes=Main.dec(data.substring(data.indexOf(',')+1));if(bytes.length<8||bytes[0]!=(byte)137)throw new IOException();
    ContentValues v=new ContentValues();v.put(MediaStore.MediaColumns.DISPLAY_NAME,"StarPlus-"+System.currentTimeMillis()+".png");
    v.put(MediaStore.MediaColumns.MIME_TYPE,"image/png");v.put(MediaStore.MediaColumns.RELATIVE_PATH,"Pictures/StarPlus");
    v.put(MediaStore.MediaColumns.IS_PENDING,1);
    u=r.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI,v);
    try(OutputStream out=r.openOutputStream(u)){out.write(bytes);}
    v.clear();v.put(MediaStore.MediaColumns.IS_PENDING,0);r.update(u,v,null,null);
    if(share){
     final Uri saved=u;
     a.runOnUiThread(()->{
      try{
       Intent send=new Intent(Intent.ACTION_SEND).setType("image/png")
        .putExtra(Intent.EXTRA_STREAM,saved).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
       send.setClipData(ClipData.newRawUri("星奕辅导",saved));
       a.startActivity(Intent.createChooser(send,"分享解答图片"));
      }catch(Exception e){a.toast("图片已保存到相册，无法打开分享菜单");}
     });
    }else a.toast("解答图片已保存到相册");
   }catch(Exception e){if(u!=null)r.delete(u,null,null);a.toast("长图保存失败，请检查可用空间");}
  });
 }
 @JavascriptInterface public void theme(boolean dark){a.runOnUiThread(()->{
  Window w=a.getWindow();int color=dark?0xff08132b:0xfff5f7fc;
  w.getDecorView().setBackgroundColor(color);((View)a.web.getParent()).setBackgroundColor(color);w.setStatusBarColor(color);w.setNavigationBarColor(color);w.getDecorView().setSystemUiVisibility(dark?0:View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
 });}
 @JavascriptInterface public void pair(String address){
  try{
   Uri u=Uri.parse(address);String h=u.getHost();
   if(!"http".equals(u.getScheme())||h==null||u.getUserInfo()!=null||!h.matches("(?:192\\.168|10\\.\\d{1,3}|172\\.(?:1[6-9]|2\\d|3[01]))\\.\\d{1,3}\\.\\d{1,3}")||u.getPort()<1||u.getPort()>65535||
      !address.matches("http://[0-9.]+:[0-9]{1,5}/phone#[a-zA-Z0-9_-]{43}"))throw new IOException();
   a.runOnUiThread(()->new android.app.AlertDialog.Builder(a).setTitle("连接家庭电脑").setMessage("请核对电脑地址 "+h+"。将在浏览器中打开电脑的传图页，仅在可信家庭网络使用。").setPositiveButton("打开",(d,k)->{
    try{a.startActivity(new Intent(Intent.ACTION_VIEW,u).addCategory(Intent.CATEGORY_BROWSABLE));}catch(Exception e){a.toast("请使用系统相机扫码");}
   }).setNegativeButton("取消",null).show());
  }catch(Exception e){a.toast("请扫描电脑首页当前的手机拍照二维码");}
 }
}

/** Immutable per-run files and a single atomic index. Previous generation is recoverable. */
class Records {
 final Main a; final File dir,head,prev,legacy;
 volatile boolean damaged;
 Records(Main a){this.a=a;dir=new File(a.getFilesDir(),"runs");dir.mkdirs();head=new File(dir,"head");prev=new File(dir,"previous");legacy=new File(a.getFilesDir(),"records.json");}
 String read(File f)throws Exception{return new String(Files.readAllBytes(f.toPath()),UTF_8);}
 String get(File f)throws Exception{
  JSONArray index=new JSONArray(read(f));StringBuilder s=new StringBuilder("[");
  MessageDigest digest=MessageDigest.getInstance("SHA-256");
  for(int i=0;i<index.length();i++){
   String name=index.getString(i);
   if(!name.matches("[0-9a-f]{64}"))throw new IOException();
   byte[] stored=Files.readAllBytes(new File(dir,name).toPath());
   if(!name.equals(hash(stored,digest)))throw new IOException();
   if(i>0)s.append(',');s.append(new String(stored,UTF_8));
  }
  return s.append(']').toString();
 }
 synchronized String load(){
  try{if(head.exists())return get(head);
   if(prev.exists())throw new IOException();
   if(legacy.exists()){String v=read(legacy);new JSONArray(v);return v;}
   return "";
  }catch(Exception e){damaged=true;a.toast("学习记录需要恢复，已停止覆盖原文件");try{return get(prev);}catch(Exception ignore){return "";}}
 }
 private final Map<String,String> hashes=new HashMap<>();
 private final Map<String,String> pending=new HashMap<>();
 synchronized boolean prepareRows(int count){
  if(damaged||!head.exists())return false;
  try{
   JSONArray old=new JSONArray(read(head));if(old.length()!=count)return false;
   hashes.clear();pending.clear();
   for(int i=0;i<count;i++)hashes.put(String.valueOf(i),old.getString(i));return true;
  }catch(Exception e){return false;}
 }
 static String hash(byte[] raw,MessageDigest digest){
  final String alphabet="0123456789abcdef";
  StringBuilder out=new StringBuilder(64);
  for(byte b:digest.digest(raw))out.append(alphabet.charAt((b>>4)&15)).append(alphabet.charAt(b&15));
  return out.toString();
 }
 private String commitRow(String json,MessageDigest digest)throws Exception{
  byte[] raw=json.getBytes(UTF_8);
  String id=hash(raw,digest);
  File f=new File(dir,id);
  if(!f.exists()||!Arrays.equals(Files.readAllBytes(f.toPath()),raw))Main.write(f,raw);
  return id;
 }
 synchronized void patch(String ids,String keys,String edits){
  try{
   if(damaged)throw new IOException();
   JSONArray order=new JSONArray(ids),changed=new JSONArray(keys),rows=new JSONArray(edits);
   if(changed.length()!=rows.length())throw new IOException();
   Map<String,String> batch=new HashMap<>();Set<String> slots=new HashSet<>();
   for(int i=0;i<order.length();i++)if(!slots.add(order.getString(i)))throw new IOException();
   if(!slots.containsAll(hashes.keySet()))throw new IOException();
   for(int i=0;i<rows.length();i++){
    String key=changed.getString(i);
    if(!slots.contains(key)||batch.put(key,rows.getJSONObject(i).toString())!=null)throw new IOException();
   }
   pending.putAll(batch);
   MessageDigest digest=MessageDigest.getInstance("SHA-256");
   JSONArray next=new JSONArray();Set<String> keep=new HashSet<>();
   Map<String,String> plan=new HashMap<>();
   for(int i=0;i<order.length();i++){
    String k=order.getString(i),id=hashes.get(k);
    if(pending.containsKey(k))id=commitRow(pending.get(k),digest);
    if(id==null||plan.put(k,id)!=null)throw new IOException();
    next.put(id);keep.add(id);
   }
   publish(next,keep);hashes.clear();hashes.putAll(plan);pending.clear();
  }catch(Exception e){a.toast("记录保存失败，原记录已保留");}
 }
 synchronized void save(String json){
  try{
   if(damaged)throw new IOException();
   JSONArray entries=new JSONArray(json),next=new JSONArray();
   MessageDigest digest=MessageDigest.getInstance("SHA-256");
   Set<String> keep=new HashSet<>();
   for(int i=0;i<entries.length();i++){
    String id=commitRow(entries.getJSONObject(i).toString(),digest);
    next.put(id);keep.add(id);
   }
   publish(next,keep);hashes.clear();pending.clear();
  }catch(Exception e){a.toast("记录保存失败，原记录已保留");}
 }
 private void publish(JSONArray next,Set<String> keep)throws Exception{
  String serialized=next.toString();JSONArray retired=null;
  if(head.isFile()){
   String current=read(head);
   if(current.equals(serialized))return;
   if(prev.exists())try{retired=new JSONArray(read(prev));}catch(Exception ignored){}
   JSONArray old=new JSONArray(current);for(int i=0;i<old.length();i++)keep.add(old.getString(i));
   Main.write(prev,current.getBytes(UTF_8));
  }
  Main.write(head,serialized.getBytes(UTF_8));
  if(retired!=null)for(int i=0;i<retired.length();i++){
   String f=retired.getString(i);
   if(!keep.contains(f)&&f.matches("[0-9a-f]{64}"))new File(dir,f).delete();
  }
 }
}

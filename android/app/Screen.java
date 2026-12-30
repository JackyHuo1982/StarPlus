package cn.starplus.tutor;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.view.WindowManager;
import java.io.ByteArrayOutputStream;
import java.lang.ref.WeakReference;
import java.nio.ByteBuffer;

/** A single system-approved frame. No files, microphone, projection reuse or service restart. */
public final class Screen extends Service {
 private static final int NOW=901,LATER=902,NOTICE=9251;
 private static final String CHANNEL="starplus.single.frame";
 private static final String CANCEL="cn.starplus.tutor.CANCEL_FRAME";
 private static final String FALLBACK="未能取得屏幕画面。请用系统截屏，再从相册选取或分享给星奕辅导。";
 private static WeakReference<Main> requester=new WeakReference<>(null);
 private static boolean pending;
 private final Handler ui=new Handler(Looper.getMainLooper());
 private MediaProjection projection;
 private VirtualDisplay display;
 private ImageReader reader;
 private boolean finished;
 private Main target(){
  Main a=requester.get();
  return a==null||a.isDestroyed()||a.isFinishing()?null:a;
 }
 static void ask(Main a,boolean delay){
  a.runOnUiThread(()->{
   if(pending){a.toast("请先结束当前截屏");return;}
   try{
    if(!a.hasWindowFocus()){a.toast("请返回前台再操作");return;}
    MediaProjectionManager mgr=a.getSystemService(MediaProjectionManager.class);
    pending=true;requester=new WeakReference<>(a);
    a.startActivityForResult(mgr.createScreenCaptureIntent(),delay?LATER:NOW);
   }catch(RuntimeException error){pending=false;requester.clear();a.toast(FALLBACK);}
  });
 }
 static boolean result(Main a,int request,int status,Intent data){
  if(request!=NOW&&request!=LATER)return false;
  if(status!=Activity.RESULT_OK||data==null||!pending||requester.get()!=a){
   pending=false;requester.clear();a.toast("已取消截屏。也可以直接分享系统截图。");return true;
  }
  try{
   Intent intent=new Intent(a,Screen.class).putExtra("consent",data).putExtra("delay",request==LATER);
   a.startForegroundService(intent);
  }catch(RuntimeException error){pending=false;requester.clear();a.toast(FALLBACK);}
  return true;
 }
 @Override public IBinder onBind(Intent intent){return null;}
 @Override public int onStartCommand(Intent intent,int flags,int id){
  if(intent==null||CANCEL.equals(intent.getAction())||!pending||target()==null){finish(null);return START_NOT_STICKY;}
  try{
   boolean delay=intent.getBooleanExtra("delay",false);
   NotificationManager manager=getSystemService(NotificationManager.class);
   manager.createNotificationChannel(new NotificationChannel(CHANNEL,"单次截屏",NotificationManager.IMPORTANCE_LOW));
   PendingIntent cancel=PendingIntent.getService(this,NOTICE,new Intent(this,Screen.class).setAction(CANCEL),
           PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
   Notification note=new Notification.Builder(this,CHANNEL)
     .setSmallIcon(android.R.drawable.ic_menu_camera)
     .setContentTitle("星奕辅导 · 单次截屏")
     .setContentText(delay?"3 秒后仅截一帧，随后自动停止共享":"只截一帧，随后自动停止共享")
     .setOngoing(true).addAction(new Notification.Action.Builder(android.R.drawable.ic_menu_close_clear_cancel,"取消",cancel).build())
     .build();
   startForeground(NOTICE,note,ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
   Intent data=intent.getParcelableExtra("consent");
   projection=getSystemService(MediaProjectionManager.class).getMediaProjection(Activity.RESULT_OK,data);
   projection.registerCallback(callback,ui);
   ui.postDelayed(this::startFrame,delay?3000:350);
   ui.postDelayed(()->finish(FALLBACK),delay?8500:5500);
  }catch(RuntimeException failure){finish(FALLBACK);}
  return START_NOT_STICKY;
 }
 private final MediaProjection.Callback callback=new MediaProjection.Callback(){
  @Override public void onStop(){finish(null);}
 };
 private void startFrame(){
  if(finished||target()==null){finish(null);return;}
  try{
   WindowManager wm=target().getWindowManager();
   int width,height,dpi=getResources().getConfiguration().densityDpi;
   if(Build.VERSION.SDK_INT>=30){
    Rect r=wm.getMaximumWindowMetrics().getBounds();width=r.width();height=r.height();
   }else{
    DisplayMetrics m=new DisplayMetrics();wm.getDefaultDisplay().getRealMetrics(m);
    width=m.widthPixels;height=m.heightPixels;dpi=m.densityDpi;
   }
   double scale=Math.min(1,2560d/Math.max(width,height));
   int w=Math.max(1,(int)(width*scale)),h=Math.max(1,(int)(height*scale));
   reader=ImageReader.newInstance(w,h,PixelFormat.RGBA_8888,2);
   reader.setOnImageAvailableListener(this::capture,ui);
   display=projection.createVirtualDisplay("StarPlusSingleFrame",w,h,dpi,
     DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,reader.getSurface(),null,ui);
   if(display==null)finish(FALLBACK);
  }catch(RuntimeException|OutOfMemoryError e){finish(FALLBACK);}
 }
 private void capture(ImageReader incoming){
  if(finished||incoming!=reader)return;
  Main a=target();
  if(a==null){finish(null);return;}
  Bitmap bitmap=null;
  try(Image image=incoming.acquireLatestImage()){
   if(image==null)return;
   Image.Plane plane=image.getPlanes()[0];
   if(plane.getPixelStride()!=4)throw new IllegalArgumentException();
   int w=image.getWidth(),h=image.getHeight(),rowBytes=w*4;
   ByteBuffer raw=plane.getBuffer();
   bitmap=Bitmap.createBitmap(w,h,Bitmap.Config.ARGB_8888);
   if(plane.getRowStride()==rowBytes)bitmap.copyPixelsFromBuffer(raw);
   else{
    ByteBuffer packed=ByteBuffer.allocateDirect(rowBytes*h);
    for(int y=0;y<h;y++){
     raw.clear();raw.position(y*plane.getRowStride());raw.limit(raw.position()+rowBytes);packed.put(raw);
    }
    packed.flip();bitmap.copyPixelsFromBuffer(packed);
   }
  }catch(RuntimeException|OutOfMemoryError e){if(bitmap!=null)bitmap.recycle();finish(FALLBACK);return;}
  finish(null);
  final Bitmap frame=bitmap;
  try{
   a.pool.execute(()->{
    try{
     ByteArrayOutputStream bytes=new ByteArrayOutputStream();
     if(!frame.compress(Bitmap.CompressFormat.JPEG,96,bytes))throw new IllegalStateException();
     a.emit("sys","photo",Main.enc(bytes.toByteArray()));
    }catch(RuntimeException|OutOfMemoryError e){a.toast(FALLBACK);}
    finally{frame.recycle();}
   });
  }catch(RuntimeException e){frame.recycle();}
 }
 private void finish(String message){
  if(finished)return;
  finished=true;ui.removeCallbacksAndMessages(null);
  Main a=target();
  if(a!=null&&message!=null)a.toast(message);
  try{if(display!=null)display.release();}catch(RuntimeException ignored){}
  try{if(reader!=null){reader.setOnImageAvailableListener(null,null);reader.close();}}catch(RuntimeException ignored){}
  try{if(projection!=null){projection.unregisterCallback(callback);projection.stop();}}catch(RuntimeException ignored){}
  requester.clear();pending=false;stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();
 }
 @Override public void onDestroy(){finish(null);super.onDestroy();}
}

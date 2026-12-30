package cn.starplus.tutor;
import android.content.*;
import android.database.*;
import android.os.*;
import android.net.Uri;
import java.io.*;
public class Capture extends ContentProvider {
 public boolean onCreate(){return true;}
 public ParcelFileDescriptor openFile(Uri u,String m)throws FileNotFoundException{
 if(!"/shot.jpg".equals(u.getPath()))throw new FileNotFoundException();
 return ParcelFileDescriptor.open(new File(getContext().getCacheDir(),"shot.jpg"),ParcelFileDescriptor.parseMode(m));}
 public String getType(Uri u){return "image/jpeg";}
 public Cursor query(Uri u,String[] p,String w,String[] a,String s){
 String[] cols=p!=null?p:new String[]{"_display_name","_size"};MatrixCursor c=new MatrixCursor(cols);
 MatrixCursor.RowBuilder row=c.newRow();for(String k:cols)row.add("_display_name".equals(k)?"shot.jpg":"_size".equals(k)?new File(getContext().getCacheDir(),"shot.jpg").length():null);return c;}
 public Uri insert(Uri u,ContentValues c){return null;}
 public int delete(Uri u,String w,String[] a){return 0;}
 public int update(Uri u,ContentValues c,String w,String[] a){return 0;}
}

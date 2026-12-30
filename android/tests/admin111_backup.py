"""Execute the APK's actual Java backup stream and preview code in a temporary JVM.
Android key store, UI, records and JSON access are synthetic. No application data or network.
"""
from pathlib import Path
import tempfile, subprocess
root=Path(__file__).resolve().parents[1]
jdk=next((root/'tools').glob('jdk-17*'))/'bin'
src=(root/'app'/'Admin.java').read_text('utf-8')
def part(start,end):
    off=src.index(start)
    return src[off:src.index(end,off)]
test=r"""
import java.io.*;
import java.nio.*;
import java.util.*;
import java.security.*;
import java.nio.file.*;
import java.util.zip.*;
import javax.crypto.*;
import javax.crypto.spec.*;
import static java.nio.charset.StandardCharsets.UTF_8;
public class PortableBackup {
 static final int MAX=24*1024*1024;
 static final SecureRandom RNG=new SecureRandom();
 static class Main {
  File data=new File("snapshot");
  String cfg="fixture-secret";
  File getCacheDir(){return new File("cache");}
  File getFilesDir(){return new File("local");}
  SecretKey master(){return new SecretKeySpec(new byte[32],"AES");}
  void clear(File f){if(f==null)return;if(f.isDirectory())for(File c:f.listFiles())clear(c);f.delete();}
  static byte[] read(InputStream in,int limit)throws Exception{try(in){byte[] arr=in.readAllBytes();if(arr.length>limit)throw new IOException();return arr;}}
 }
 Main a=new Main();File preview;
 void notifyJS(String name,String val){}
 void check(){}
 static class JSONArray{
  String optString(int n){return "12345678901230001";}
  int length(){return 1;}
  JSONObject getJSONObject(int n){return new JSONObject();}
 }
 static class JSONObject{
  JSONObject(){}
  JSONObject(String json){}
  JSONObject getJSONObject(String k){return this;}
  JSONObject optJSONObject(String k){return this;}
  JSONObject put(String k,Object o){return this;}
  Object get(String k){return k;}
  void remove(String k){}
  JSONArray optJSONArray(String k){return new JSONArray();}
  JSONArray getJSONArray(String k){return new JSONArray();}
  boolean has(String k){return true;}
  String optString(String k){return "1234567890123";}
  public String toString(){return "fixture-json";}
 }
"""
test+=part(" private static byte[] random"," private String read(")
test+=part(" private static final class Pending"," private void openPicker")
test+=part(" private static final byte[] MAGIC"," // The active version")
test+=r"""
 void run()throws Exception{
  a.data.mkdir();a.getFilesDir().mkdir();a.getCacheDir().mkdir();
  for(String n:new String[]{"extra","history","mistakes","bank","points","nodes","edges","map","links","qv","pv"}){
   byte[] b=new byte[n.equals("bank")?820000:128];RNG.nextBytes(b);Files.write(new File(a.data,n).toPath(),b);
  }
  Files.writeString(new File(a.getFilesDir(),"12345678901230001.jpg").toPath(),"diagram");
  Files.writeString(new File(a.getFilesDir(),"1234567890123.jpg").toPath(),"photo");
  Files.writeString(file("plugins").toPath(),"fixture-plugin");
  Files.writeString(file("parent-auth").toPath(),"never-include");
  for(String kind:new String[]{"study","book","bank","full"}){
   Pending p=new Pending();p.kind=kind;p.password="testing-only";p.body=new JSONObject();
   ByteArrayOutputStream out=new ByteArrayOutputStream();
   backup(out,p);
   byte[] raw=out.toByteArray();
   preview(new ByteArrayInputStream(raw),p.password);
   boolean full=kind.equals("full"),bank=kind.equals("bank")||full,study=kind.equals("study")||full;
   assert new File(preview,"config").exists()==full;
   assert new File(preview,"guardian-plugins").exists()==full;
   assert !new File(preview,"guardian-parent-auth").exists();
   assert new File(preview,"bank").exists()==bank;
   if(bank) assert Files.mismatch(new File(a.data,"bank").toPath(),new File(preview,"bank").toPath())==-1;
   if(bank) assert (Files.mismatch(new File(a.data,"extra").toPath(),new File(preview,"extra").toPath())==-1)==full;
   assert new File(preview,"history").exists()==study;
   assert new File(preview,"12345678901230001.jpg").exists()!=kind.equals("bank");
   assert new File(preview,"1234567890123.jpg").exists()!=kind.equals("bank");
   System.out.println(kind+" ok");
   if(full){
    try{preview(new ByteArrayInputStream(raw),"wrong-password");throw new AssertionError();}catch(IOException expected){}
    try{preview(new ByteArrayInputStream(Arrays.copyOf(raw,raw.length-5)),p.password);throw new AssertionError();}catch(IOException expected){}
    assert preview==null;
    System.out.println("wrong password, interrupted restore rejected");
   }
  }
 }
 public static void main(String[] args)throws Exception{new PortableBackup().run();}
}
"""
with tempfile.TemporaryDirectory() as d:
    Path(d,'PortableBackup.java').write_text(test,encoding='utf8')
    subprocess.run([jdk/'javac.exe','-encoding','UTF-8','PortableBackup.java'],cwd=d,check=True)
    subprocess.run([jdk/'java.exe','-ea','PortableBackup'],cwd=d,check=True)

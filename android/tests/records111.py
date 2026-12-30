"""Exercise the native Records implementation with a fixture array parser and a temporary private directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
src=Path('app/Mobile.java').read_text('utf8')
src=src[src.index('class Records {'):]
with TemporaryDirectory() as folder:
 p=Path(folder)
 jdk=next(Path('tools').glob('jdk-17*/bin')).resolve()
 code=r'''import java.io.*;import java.util.*;import java.nio.file.Files;import java.security.MessageDigest;import static java.nio.charset.StandardCharsets.UTF_8;
class JSONArray{
 List<String> list=new ArrayList<>();JSONArray(){}
 JSONArray(String x){if(!x.startsWith("[")||!x.endsWith("]"))throw new IllegalArgumentException();if(x.length()>2)list.addAll(Arrays.asList(x.substring(1,x.length()-1).split(",")));}
 String getJSONObject(int i){return list.get(i);}String getString(int i){return list.get(i);}void put(String s){list.add(s);}int length(){return list.size();}public String toString(){return "["+String.join(",",list)+"]";}
}
class Main{
 File getFilesDir(){return new File(".");}int warnings;void toast(String s){warnings++;}
 boolean fail;
 static boolean outOfSpace;
 static void write(File f,byte[] bytes)throws IOException{if(outOfSpace&&f.getName().equals("head"))throw new IOException();
 File t=new File(f+".tmp");try(FileOutputStream out=new FileOutputStream(t)){out.write(bytes);}java.nio.file.Files.move(t.toPath(),f.toPath(),java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
 public static void main(String[] argv)throws Exception{
 Main a=new Main();StringJoiner items=new StringJoiner(",","[","]");for(int i=0;i<10000;i++)items.add("{\"i\":"+i+"}");
 String original=items.toString();
 Files.writeString(new File("records.json").toPath(),original);
 Records store=new Records(a);assert store.load().equals(original);store.save(original);assert store.head.exists();assert store.load().equals(original);
 items.add("{\"i\":10000}");String next=items.toString();outOfSpace=true;store.save(next);assert a.warnings==1;assert new Records(a).load().equals(original);
 outOfSpace=false;store.save(next);assert new Records(a).load().equals(next);
 Files.writeString(store.head.toPath(),"broken");store=new Records(a);assert store.load().equals(original);assert store.damaged;store.save(next);assert Files.readString(store.head.toPath()).equals("broken");
 Main b=new Main(){File getFilesDir(){return new File("patch");}};
 Records delta=new Records(b);delta.save(original);assert delta.prepareRows(10000);
 StringJoiner order=new StringJoiner(",","[","]");order.add("10000");for(int i=0;i<10000;i++)order.add(""+i);
 delta.patch(order.toString(),"[10000]","[{\"i\":10000}]");String expanded="[{\"i\":10000},"+original.substring(1);
 assert new Records(b).load().equals(expanded);
 outOfSpace=true;delta.patch(order.toString(),"[3]","[{\"i\":30001}]");assert b.warnings==1;assert new Records(b).load().equals(expanded);
 outOfSpace=false;delta.patch(order.toString(),"[4]","[{\"i\":30002}]");assert new Records(b).load().equals(expanded.replace("{\"i\":3}","{\"i\":30001}").replace("{\"i\":4}","{\"i\":30002}"));
 System.out.println("106 sparse prepend, failed write, pending retry, isolated two edits, 10000 rows passed");
 System.out.println("106 legacy 10000 + failed head write + cold reload + previous index fallback + blocked overwrite passed");
 Main c=new Main(){File getFilesDir(){return new File("integrity");}};
 Records files=new Records(c);files.save("[{\"n\":1}]");files.save("[{\"n\":2}]");
 String row=new JSONArray(files.read(files.head)).getString(0);
 File bad=new File(files.dir,row);Files.writeString(bad.toPath(),"{\"n\":9}");
 Records fixed=new Records(c);assert fixed.load().equals("[{\"n\":1}]")&&fixed.damaged;
 Files.delete(files.head.toPath());fixed=new Records(c);assert fixed.load().equals("[{\"n\":1}]")&&fixed.damaged;
 Main d=new Main(){File getFilesDir(){return new File("reject");}};
 Records safe=new Records(d);safe.save("[{\"n\":1}]");assert safe.prepareRows(1);
 safe.patch("[]","[]","[]");safe.patch("[0]","[0,0]","[{\"n\":8},{\"n\":9}]");safe.patch("[0]","[]","[]");
 assert safe.load().equals("[{\"n\":1}]")&&d.warnings==2;
 System.out.println("106 changed row, missing head, accidental truncation and duplicate patch rejected");
 }}
'''
 (p/'Main.java').write_text(code+src,'utf8')
 subprocess.run([jdk/'javac','-encoding','UTF-8','Main.java'],cwd=p,check=True)
 subprocess.run([jdk/'java','-ea','Main'],cwd=p,check=True)


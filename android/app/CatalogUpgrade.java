package cn.starplus.tutor;

import java.io.*;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.*;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Update only immutable trial catalogs. All personal files stay outside this replacement set. */
final class CatalogUpgrade {
 static final String MARKER="catalog.current";
 static final String V11="635ebd8826a977499b6ddf01b1d95427110c3dd28f2a062b85f7b744e1276abb";
 // Signed 9 → 11/12 migration retains the original eighteen published examples.
 static final String V11_EXAMPLES="4245d90a173c94acfc00dfa949ce93258ebf8b241a9b0726c0045dfaf95a6178";
 static final int[] V11_LENGTHS={4903664,1494059,1102124,301361,1141761,1437750};
 static boolean recognized(String digest){
  return EMPTY.equals(digest)||EXAMPLES.equals(digest)||V10.equals(digest)||V11.equals(digest)||V11_EXAMPLES.equals(digest);
 }
 static String revision(ZipFile apk)throws IOException{
  ZipEntry entry=apk.getEntry("assets/catalog.properties");
  if(entry==null)throw new IOException("Catalog metadata missing");
  Properties p=new Properties();
  try(InputStream in=apk.getInputStream(entry)){p.load(in);}
  String r=p.getProperty("release",""),id=p.getProperty("digest","");
  if(!r.matches("catalog[.][0-9]+")||!id.matches("[0-9a-f]{64}"))throw new IOException("Invalid catalog metadata");
  return r+" "+id;
 }
 static boolean matches(File data,String revision)throws IOException{
  File marker=new File(data,MARKER);
  return marker.isFile()&&marker.length()<256&&new String(Files.readAllBytes(marker.toPath()),UTF_8).equals(revision);
 }
 static void syncNotice(ZipFile apk,File data)throws IOException{
  ZipEntry notice=apk.getEntry("assets/catalog/NOTICE.txt");
  if(notice==null||notice.getSize()<1||notice.getSize()>1048576)throw new IOException("Missing notice");
  File target=new File(data,"NOTICE.txt");
  byte[] bytes=new byte[(int)notice.getSize()];
  try(DataInputStream in=new DataInputStream(apk.getInputStream(notice))){in.readFully(bytes);}
  if(target.length()==bytes.length&&Arrays.equals(bytes,Files.readAllBytes(target.toPath())))return;
  File tmp=File.createTempFile("notice-",".tmp",data);
  try{
   Files.write(tmp.toPath(),bytes);
   Files.move(tmp.toPath(),target.toPath(),java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);
  }finally{tmp.delete();}
 }
 static final String[] FILES={"bank","points","nodes","map","links","edges","extra","pv","qv"};
 // SHA-256 of the nine individual SHA-256 digests in FILES order, from released APKs.
 static final String EMPTY="563136e7c42a6aed887a4534a6d2272610395a88fb04e19a9760291483115dc5";
 static final String EXAMPLES="8f0b22346808d9b27a702df9702f0539728d53a61b51ba15c812c4dd67696194";
 static final String V10="87d9d3f5964a37a0bd05b23c9d0b44e93f5f6f5c2d73c8dfff60e616f1345de0";

 static String identity(File from)throws Exception{
  MessageDigest group=MessageDigest.getInstance("SHA-256"),one=MessageDigest.getInstance("SHA-256");
  byte[] buffer=new byte[65536];
  for(String name:FILES){
   File f=new File(from,name);
   if(!f.isFile())return "";
   try(InputStream in=new FileInputStream(f)){
    for(int n;(n=in.read(buffer))!=-1;)one.update(buffer,0,n);
   }
   group.update(one.digest());
  }
  return String.format(Locale.ROOT,"%064x",new java.math.BigInteger(1,group.digest()));
 }
 static boolean bundled(ZipFile apk){return apk.getEntry("assets/catalog/bank")!=null;}
 static boolean eligible(File data,boolean trial){
  return trial&&!new File(data,"snapshot112").exists()&&!new File(data,"vector-space").exists();
 }
 static void extract(ZipFile apk,File target)throws Exception{
  for(String name:FILES)extractOne(apk,target,name);
  extractOne(apk,target,"NOTICE.txt");
  String current=revision(apk);
  if(!current.endsWith(" "+identity(target)))throw new IOException("Teaching snapshot mismatch");
  Files.write(new File(target,MARKER).toPath(),current.getBytes(UTF_8));
 }
 static void extractOne(ZipFile apk,File target,String name)throws IOException{
  ZipEntry e=apk.getEntry("assets/catalog/"+name);
  if(e==null)throw new IOException("Incomplete teaching catalog");
  try(InputStream in=apk.getInputStream(e)){
   if(Files.copy(in,new File(target,name).toPath())!=e.getSize())throw new EOFException();
  }
 }
 // Keep the 18 old trial items addressable by their original IDs in saved exercises.
 static void appendRows(File target,File examples)throws IOException{
  appendRows(target,examples,0);
 }
 static void appendRows(File target,File examples,int offset)throws IOException{
  byte[] old;
  try(RandomAccessFile source=new RandomAccessFile(examples,"r")){
   if(offset<0||source.length()-offset<3||source.length()-offset>1048576)throw new IOException();
   old=new byte[(int)source.length()-offset];
   source.seek(offset);source.readFully(old);
   if(offset>0){if(old[0]!=',')throw new IOException();old[0]='[';}
  }
  try(RandomAccessFile f=new RandomAccessFile(target,"rw")){
   f.seek(f.length()-1);
   if(f.read()!=']'||old.length<3||old[0]!='['||old[old.length-1]!=']')throw new IOException();
   f.seek(f.length()-1);
   f.write(',');
   f.write(old,1,old.length-1);
  }
 }
 // Only prune static payloads. Config, user records and the newest recovery copy always survive.
 static File[] backups(File root){
  File[] files=root.listFiles(f->f.isDirectory()&&f.getName().matches("catalog-before-[0-9]+-[0-9]+")&&new File(f,"bank").isFile());
  if(files==null)return new File[0];
  Arrays.sort(files,Comparator.comparingLong((File f)->Long.parseLong(f.getName().substring(f.getName().lastIndexOf('-')+1))).reversed());
  return files;
 }
 static long prune(File root,boolean clean)throws Exception{
  File[] dirs=backups(root);
  long bytes=0;
  for(int i=1;i<dirs.length;i++){
   File dir=dirs[i];
   if(clean&&!recognized(identity(dir)))continue;
   for(String part:FILES){
    File file=new File(dir,part);
    long size=file.length();
    if(!clean||file.delete())bytes+=size;
   }
  }
  return bytes;
 }
 static void swap(File data,File stage,File previous)throws IOException{
  if(previous.exists()||!data.renameTo(previous))throw new IOException("Cannot stage catalog backup");
  if(!stage.renameTo(data)){
   if(!previous.renameTo(data))throw new IOException("Restart to restore previous catalog");
   throw new IOException("Cannot activate catalog");
  }
 }
}

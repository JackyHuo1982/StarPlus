package cn.starplus.tutor;

import java.io.*;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.*;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Update only immutable trial catalogs. All personal files stay outside this replacement set. */
final class CatalogUpgrade {
 static final String MARKER="catalog-11";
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
  return trial&&!new File(data,MARKER).exists()&&!new File(data,"snapshot112").exists()&&!new File(data,"vector-space").exists();
 }
 static void extract(ZipFile apk,File target)throws IOException{
  for(String name:FILES)extractOne(apk,target,name);
  extractOne(apk,target,"NOTICE.txt");
  Files.createFile(new File(target,MARKER).toPath());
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
  byte[] old=Files.readAllBytes(examples.toPath());
  try(RandomAccessFile f=new RandomAccessFile(target,"rw")){
   f.seek(f.length()-1);
   if(f.read()!=']'||old.length<3||old[0]!='['||old[old.length-1]!=']')throw new IOException();
   f.seek(f.length()-1);
   f.write(',');
   f.write(old,1,old.length-1);
  }
 }
 static void swap(File data,File stage,File previous)throws IOException{
  if(previous.exists()||!data.renameTo(previous))throw new IOException("Cannot stage catalog backup");
  if(!stage.renameTo(data)){
   if(!previous.renameTo(data))throw new IOException("Restart to restore previous catalog");
   throw new IOException("Cannot activate catalog");
  }
 }
}

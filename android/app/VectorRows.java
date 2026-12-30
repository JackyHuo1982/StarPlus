package cn.starplus.tutor;

import java.io.*;
import java.util.Set;
import java.util.function.BooleanSupplier;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Catalog builds verify that JSON and vector rows share the same UUID order.
 * Family snapshots can use arbitrary order or have pending vectors, so scan those sequentially. */
final class VectorRows {
 static final int BYTES=36+768*4;
 interface Sink {void accept(String id,byte[] row);}
 static void check(BooleanSupplier cancelled)throws IOException{
  if(cancelled.getAsBoolean()||Thread.currentThread().isInterrupted())throw new InterruptedIOException();
 }
 static long visit(File file,Set<String> order,Set<String> allowed,BooleanSupplier cancelled,
                   Sink sink,Runnable reset)throws IOException{
  check(cancelled);
  if(allowed.isEmpty())return 0;
  byte[] row=new byte[BYTES];
  long count=file.length()/BYTES,read=0;
  if(file.length()%BYTES!=0)throw new EOFException("Incomplete vector record");
  if(order!=null&&count<=order.size()&&allowed.size()*4L<count){
   // Read only the selected rows in ascending file order. A stale layout falls back to a scan.
   boolean valid=true;
   try(RandomAccessFile input=new RandomAccessFile(file,"r")){
    long i=0;
    for(String key:order){
     if(i>=count)break; // Older sample rows retained at the end have no static vectors.
     long offset=(i++)*BYTES;
     if(!allowed.contains(key))continue;
     check(cancelled);
     input.seek(offset);input.readFully(row);read+=BYTES;
     if(!key.equals(new String(row,0,36,UTF_8))){valid=false;break;}
     sink.accept(key,row);
    }
   }
   if(valid)return read;
   reset.run();
  }
  try(DataInputStream input=new DataInputStream(new BufferedInputStream(new FileInputStream(file),65536))){
   for(long i=0;i<count;i++){
    check(cancelled);
    input.readFully(row);read+=BYTES;
    String key=new String(row,0,36,UTF_8);
    if(allowed.contains(key))sink.accept(key,row);
   }
  }
  return read;
 }
}

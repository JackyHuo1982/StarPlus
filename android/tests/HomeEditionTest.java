package cn.starplus.tutor;

import java.io.*;
import java.nio.file.*;
import java.util.zip.ZipFile;
import java.util.*;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Run in an isolated directory from home_edition.py. No network. */
public final class HomeEditionTest {
 interface Op{void run()throws Exception;}
 static void rejects(Op action)throws Exception{
  try{action.run();throw new AssertionError("Unexpected success");}catch(IOException expected){}
 }
 public static void main(String[] args)throws Exception{
  String base="https://host.example";
  assert Provider.endpoint(base,false).toString().equals(base+"/compatible-mode/v1/chat/completions");
  assert Provider.endpoint(base+"/v1/",false).toString().equals(base+"/v1/chat/completions");
  assert Provider.endpoint(base+"/Custom/v2",true).toString().equals(base+"/Custom/v2/embeddings");
  assert Provider.space(base,"embed").equals(Provider.space(base+"/compatible-mode/v1","embed"));
  assert !Provider.space(base+"/ABC","embed").equals(Provider.space(base+"/abc","embed"));
  for(String invalid:new String[]{"http://test.example","https://u@host.example/",base+"?key=value",base+"#fragment",base+"/a/../v1",base+"/v1/chat/completions",base+"/embeddings"})
   rejects(()->Provider.normalize(invalid));

  assert Provider.snapshot("host.example","embed","https://other.example").equals(Provider.space(base,"embed"));
  assert !Provider.snapshot("host.example/v2","embed",base).equals(Provider.space(base,"embed"));
  assert !Provider.snapshot("other.example","embed",base).equals(Provider.space(base,"embed"));
  rejects(()->Provider.snapshot("http://host.example","embed",base));
  StreamState st=new StreamState();
  st.delta("  ","",0);st.finish("null");assert !st.started();
  st.delta("","thought",0);assert st.started();rejects(()->st.requireComplete(false));
  st.delta("step","",0);
  rejects(()->st.requireComplete(false));
  for(String reason:new String[]{"length","content_filter","refusal","safety","tool_calls","error","other"})
   rejects(()->st.finish(reason));
  st.finish("stop");st.requireComplete(false);
  StreamState audio=new StreamState();
  audio.finish("stop");rejects(()->audio.requireComplete(true));
  audio.delta("","",20);assert audio.started();audio.requireComplete(true);

  File current=new File("live"),stage=new File("stage"),previous=new File("previous");
  assert current.mkdir()&&stage.mkdir();
  assert !CatalogUpgrade.eligible(current,false);
  assert CatalogUpgrade.eligible(current,true);
  for(String marker:new String[]{"vector-space","snapshot112"}){
   File f=new File(current,marker);assert f.createNewFile();
   assert !CatalogUpgrade.eligible(current,true);assert f.delete();
  }
  assert CatalogUpgrade.identity(new File("empty")).equals(CatalogUpgrade.EMPTY);
  assert CatalogUpgrade.identity(new File("example")).equals(CatalogUpgrade.EXAMPLES);
  Files.write(new File("empty","bank").toPath(),"[1]".getBytes(UTF_8));
  assert !CatalogUpgrade.identity(new File("empty")).equals(CatalogUpgrade.EMPTY);
  Files.write(new File(current,"config").toPath(),new byte[]{1});
  rejects(()->CatalogUpgrade.swap(current,new File("missing"),previous));
  assert new File(current,"config").isFile()&&!previous.exists();
  File row=new File(stage,"bank");
  Files.write(row.toPath(),"[[1]]".getBytes(UTF_8));
  CatalogUpgrade.appendRows(row,new File("example","bank"));
  assert new String(Files.readAllBytes(row.toPath()),UTF_8).startsWith("[[1],[");
  CatalogUpgrade.swap(current,stage,previous);
  assert new File(previous,"config").isFile()&&new File(current,"bank").isFile();
  File vectors=new File("qv");
  List<String> ids=new ArrayList<>();
  try(DataOutputStream out=new DataOutputStream(new FileOutputStream(vectors))){
   for(int i=0;i<500;i++){
    String key=UUID.randomUUID().toString();ids.add(key);
    out.writeBytes(key);out.writeInt(i);out.write(new byte[VectorRows.BYTES-40]);
   }
  }
  Set<String> order=new LinkedHashSet<>(ids),allowed=new HashSet<>(ids.subList(2,15));
  List<Integer> hits=new ArrayList<>();
  VectorRows.Sink sink=(id,bytes)->hits.add(java.nio.ByteBuffer.wrap(bytes).getInt(36));
  long scoped=VectorRows.visit(vectors,order,allowed,()->false,sink,hits::clear);
  assert scoped==13*VectorRows.BYTES;
  List<Integer> expected=new ArrayList<>(hits);hits.clear();
  long full=VectorRows.visit(vectors,null,allowed,()->false,sink,hits::clear);
  assert full==500*VectorRows.BYTES&&expected.equals(hits);hits.clear();
  Collections.swap(ids,9,17);
  VectorRows.visit(vectors,new LinkedHashSet<>(ids),allowed,()->false,sink,hits::clear);
  assert expected.equals(hits);
  rejects(()->VectorRows.visit(vectors,order,allowed,()->true,sink,hits::clear));
  System.out.println("PASS scoped bytes "+scoped+" vs "+full+", same hits on SPX fallback and reordered catalog");
  String currentId="catalog.4 "+CatalogUpgrade.V10;
  Files.write(new File(current,CatalogUpgrade.MARKER).toPath(),currentId.getBytes(UTF_8));
  assert CatalogUpgrade.matches(current,currentId)&&!CatalogUpgrade.matches(current,"catalog.5 "+CatalogUpgrade.V10);
  File copies=new File("backups");assert copies.mkdir();
  for(int t=1;t<=3;t++){
   File dir=new File(copies,"catalog-before-11-"+t);assert dir.mkdir();
   for(String part:CatalogUpgrade.FILES)Files.copy(new File("example",part).toPath(),new File(dir,part).toPath());
   Files.write(new File(dir,"config").toPath(),new byte[]{1});
   if(t==2)Files.write(new File(dir,"bank").toPath(),new byte[]{1});
  }
  assert CatalogUpgrade.prune(copies,true)>0;
  assert new File(copies,"catalog-before-11-1/config").exists();
  assert !new File(copies,"catalog-before-11-1/bank").exists();
  assert new File(copies,"catalog-before-11-2/bank").exists();
  assert new File(copies,"catalog-before-11-3/bank").exists();
  if(args.length==1)try(ZipFile apk=new ZipFile(args[0])){
   File target=new File("released");assert target.mkdir()&&CatalogUpgrade.bundled(apk);
   for(String part:CatalogUpgrade.FILES)CatalogUpgrade.extractOne(apk,target,part);
   CatalogUpgrade.syncNotice(apk,target);
   assert new File(target,"NOTICE.txt").length()>0;
   assert CatalogUpgrade.identity(target).equals(CatalogUpgrade.V10);
  }
  System.out.println("PASS API paths, vector spaces, stream outcomes, immutable upgrade inputs and rollback");
 }
}

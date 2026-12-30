package cn.starplus.tutor;

import java.io.IOException;
import java.net.*;
import java.util.Locale;

/** Shared by live requests, tests and reindexing. A bare origin keeps the legacy API prefix. */
final class Provider {
 static String normalize(String input)throws IOException{
  String s=input.trim().replaceAll("/+$","");
  try{
   URI u=new URI(s);
   if(!"https".equalsIgnoreCase(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||
      u.getRawQuery()!=null||u.getRawFragment()!=null||u.getPort()>65535||u.getPort()==0||
      !u.getRawPath().matches("(?:/[a-zA-Z0-9_.~-]+)*")||!u.normalize().equals(u)||
      s.endsWith("/chat/completions")||s.endsWith("/embeddings"))
    throw new IOException("提示：请填写 HTTPS 服务地址或 API 前缀，不含具体请求端点");
   return s;
  }catch(URISyntaxException e){throw new IOException("提示：请检查模型服务地址");}
 }
 static String prefix(String base)throws IOException{
  String s=normalize(base);
  return new URL(s).getPath().isEmpty()?s+"/compatible-mode/v1":s;
 }
 static URL endpoint(String base,boolean embedding)throws IOException{
  return new URL(prefix(base)+(embedding?"/embeddings":"/chat/completions"));
 }
 static String snapshot(String provider,String model,String legacyBase)throws IOException{
  if(provider.isEmpty())return space(legacyBase,model);
  String base=provider.contains("://")?provider:"https://"+provider;
  return space(base,model);
 }
 static String space(String base,String model)throws IOException{
  String path=prefix(base),suffix="/compatible-mode/v1";
  URL u=new URL(path);
  String origin="https://"+u.getAuthority().toLowerCase(Locale.ROOT);
  return origin+(suffix.equals(u.getPath())?"":u.getPath())+"|768|"+model;
 }
}

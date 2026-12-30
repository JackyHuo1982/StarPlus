package cn.starplus.tutor;

import java.io.IOException;

/** Receipt of an SSE header, role or empty delta alone does not consume the retry. */
final class StreamState {
 boolean complete,visible,audio,reasoning;
 void delta(String content,String thought,int samples){
  visible|=!content.trim().isEmpty();
  reasoning|=!thought.trim().isEmpty();
  audio|=samples>0;
 }
 boolean started(){return visible||audio||reasoning;}
 void finish(String reason)throws IOException{
  if(reason.isEmpty()||"null".equals(reason))return;
  switch(reason){
   case "stop":complete=true;return;
   case "length":throw new IOException("提示：返回内容达到模型上限，请分小问重试");
   case "content_filter":case "safety":case "refusal":throw new IOException("提示：模型服务限制了此内容，未生成完整解答");
   default:throw new IOException("提示：模型没有正常结束，未生成完整内容");
  }
 }
 void requireComplete(boolean tts)throws IOException{
  if(!complete||!(tts?audio:visible))throw new IOException("提示：模型未返回完整内容，请重试");
 }
}

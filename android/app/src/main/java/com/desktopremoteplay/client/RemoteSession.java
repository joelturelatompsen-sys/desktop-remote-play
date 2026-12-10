package com.desktopremoteplay.client;

import android.os.SystemClock;
import android.view.Surface;
import org.json.JSONObject;
import java.io.IOException;
import java.util.ArrayDeque;
import javax.net.ssl.SSLException;

final class RemoteSession implements AutoCloseable {
    interface Listener {void status(String text);void focus(boolean active);}
    static final class Options {
        final String host,fp,token,size;final int port,fps,mbps,volume;final boolean audio;
        Options(String h,int p,String f,String t,String s,int fps,int rate,boolean a,int v){
            host=h;port=p;fp=f;token=t;size=s;this.fps=fps;mbps=rate;audio=a;volume=v;
        }
    }
    private final Options options;
    private final Surface surface;
    private final Listener listener;
    private final Thread worker;
    private volatile boolean stopped=false,focused=false;
    private volatile Wire wire;
    private final Object queueLock=new Object();
    private final ArrayDeque<JSONObject> inputs=new ArrayDeque<>();
    RemoteSession(Options o,Surface s,Listener l){options=o;surface=s;listener=l;worker=new Thread(this::run,"drp-network");}
    void start(){worker.start();}
    static JSONObject json(Object... args){
        JSONObject j=new JSONObject();
        try{for(int i=0;i<args.length;i+=2)j.put((String)args[i],args[i+1]);}
        catch(Exception e){throw new IllegalArgumentException(e);}return j;
    }
    void input(Object... values){
        if(!focused||stopped)return;
        JSONObject j=json(values);
        try{j.put("type","input");}catch(Exception e){return;}
        synchronized(queueLock){
            JSONObject last=inputs.peekLast();
            if(last!=null&&j.optString("action").equals("relative")&&last.optString("action").equals("relative")){
                int dx=last.optInt("dx")+j.optInt("dx"),dy=last.optInt("dy")+j.optInt("dy");
                if(Math.abs(dx)<=32767&&Math.abs(dy)<=32767){
                    inputs.removeLast();j=json("type","input","action","relative","dx",dx,"dy",dy);
                }
            }
            if(inputs.size()>=128){Wire w=wire;if(w!=null)w.close();return;}
            inputs.add(j);queueLock.notifyAll();
        }
    }
    void release(){
        synchronized(queueLock){
            inputs.clear();
            if(wire!=null&&!stopped){inputs.add(json("type","input","action","release"));queueLock.notifyAll();}
        }
    }
    private void setFocus(boolean value){
        focused=value;
        if(!value){synchronized(queueLock){inputs.clear();}}
        listener.focus(value);
    }
    private void writer(Wire w){
        long beat=0;
        try{
            while(!stopped&&wire==w){
                JSONObject j;
                synchronized(queueLock){
                    if(inputs.isEmpty())queueLock.wait(20);
                    j=inputs.pollFirst();
                }
                if(j!=null)w.send(j);
                long now=SystemClock.elapsedRealtime();
                if(now-beat>=1000){w.send(json("type","heartbeat","sent",now/1000.0));beat=now;}
            }
        }catch(Exception ignored){w.close();}
    }
    private static final class Permanent extends IOException{Permanent(String message){super(message);}}
    private void run(){
        int fails=0,delay=1000;
        while(!stopped&&surface.isValid()){
            Wire w=null;Thread sender=null;AvcDecoder video=null;PcmPlayer audio=null;
            try{
                listener.status(fails==0?"Conectando…":"Reconectando…");
                w=new Wire(options.host,options.port,options.fp);
                wire=w;
                if(stopped)break;
                int rate=Math.max(2,options.mbps/(1<<Math.min(fails,2)));
                w.send(json("type","auth","version",3,"token",options.token,"audio",options.audio,
                    "quality",json("size",options.size,"fps",options.fps,"mbps",rate)));
                JSONObject ready;
                while(true){
                    Wire.Frame f=w.receive();
                    if(f.kind!=Wire.JSON)throw new IOException("Resposta inesperada");
                    ready=f.json();String type=ready.optString("type");
                    if(type.equals("status")){listener.status(ready.optString("message"));continue;}
                    if(type.equals("error")){
                        String code=ready.optString("code"),message=ready.optString("message","Host recusou");
                        if(code.equals("auth")||code.equals("version"))throw new Permanent(message);
                        throw new IOException(message);
                    }
                    break;
                }
                if(!ready.optString("type").equals("ready")||ready.optInt("version")!=3||!ready.optString("codec").equals("h264/mpegts"))throw new Permanent("Host incompatível com protocolo 3");
                int width=ready.optInt("width"),height=ready.optInt("height"),fps=ready.optInt("fps",30);
                if(width<1||width>4096||height<1||height>2160||fps<1||fps>120)throw new IOException("Formato de vídeo inválido");
                wire=w;final Wire connection=w;
                sender=new Thread(()->writer(connection),"drp-input");sender.start();
                w.socket.setSoTimeout(35000);
                String encoder="",audioState=ready.optBoolean("audio")?"aguardando":"desligado";
                long lastStats=0;int lastRendered=0;double rtt=-1;
                listener.status("Aguardando captura…");
                while(!stopped&&surface.isValid()){
                    Wire.Frame f=w.receive();
                    if(f.kind==Wire.VIDEO){
                        if(video==null)throw new IOException("Vídeo sem inicialização");
                        video.feed(f.data);
                        if(video.rendered>0){fails=0;delay=1000;}
                    }else if(f.kind==Wire.AUDIO){
                        if(f.data.length!=1920)throw new IOException("Áudio inválido");
                        if(audio!=null)audio.feed(f.data);
                    }else{
                        JSONObject j=f.json();String type=j.optString("type");
                        switch(type){
                            case "focus":setFocus(j.optBoolean("active"));break;
                            case "pong":rtt=Math.max(0,SystemClock.elapsedRealtime()-j.optDouble("sent",0)*1000);break;
                            case "status":listener.status(j.optString("message"));break;
                            case "paused":
                                if(video!=null){video.close();video=null;}
                                if(audio!=null){audio.close();audio=null;}
                                listener.status(j.optString("message","Pausado"));break;
                            case "stream":
                                if(video!=null)video.close();
                                if(audio!=null){audio.close();audio=null;}
                                video=new AvcDecoder(surface,width,height,fps);lastRendered=0;lastStats=0;
                                encoder=j.optString("encoder");listener.status("Iniciando H.264…");break;
                            case "audio_status":
                                if(audio!=null){audio.close();audio=null;}
                                audioState=j.optBoolean("active")?"ativo":"indisponível: "+j.optString("message");
                                if(j.optBoolean("active")&&options.audio){
                                    try{audio=new PcmPlayer(options.volume);}catch(Exception e){audioState="erro: "+e.getMessage();}
                                }break;
                        }
                    }
                    long now=SystemClock.elapsedRealtime();
                    if(video!=null&&video.rendered>0&&now-lastStats>=1000){
                        double actual=lastStats==0?0:(video.rendered-lastRendered)*1000.0/(now-lastStats);
                        lastStats=now;lastRendered=video.rendered;
                        listener.status(width+"×"+height+" | "+Math.round(actual)+"/"+fps+" FPS | "+encoder+" | "+(rtt<0?"ping …":Math.round(rtt)+" ms")+" | áudio "+audioState+(focused?"":" | foco pausado"));
                    }
                }
            }catch(SSLException|Permanent e){if(!stopped)listener.status("Erro: "+e.getMessage());break;}
            catch(Exception e){if(!stopped){fails++;listener.status("Reconexão: "+e.getMessage());}}
            finally{
                setFocus(false);wire=null;if(w!=null)w.close();
                if(sender!=null){sender.interrupt();try{sender.join(500);}catch(InterruptedException ignored){}}
                if(video!=null)video.close();if(audio!=null)audio.close();
                synchronized(queueLock){inputs.clear();}
            }
            if(!stopped){try{Thread.sleep(delay);}catch(InterruptedException ignored){}delay=Math.min(delay*2,10000);}
        }
    }
    public void close(){stopped=true;focused=false;Wire w=wire;if(w!=null)w.close();worker.interrupt();synchronized(queueLock){inputs.clear();queueLock.notifyAll();}}
}

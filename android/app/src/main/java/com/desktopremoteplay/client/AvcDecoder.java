package com.desktopremoteplay.client;

import android.media.*;
import android.view.Surface;
import java.nio.ByteBuffer;
import java.util.Arrays;

final class AvcDecoder implements AutoCloseable {
    private final Surface surface;
    private final int width,height,fps;
    private final TsDemux demux;
    private MediaCodec codec;
    private byte[] sps,pps;
    private boolean started=false;
    private long lastPts=0;
    int rendered=0;
    AvcDecoder(Surface surface,int w,int h,int fps){
        this.surface=surface;this.width=w;this.height=h;this.fps=fps;
        demux=new TsDemux(this::sample);
    }
    void feed(byte[] bytes) throws Exception {demux.feed(bytes);drain();}
    static int nal(byte[] d,int from){
        for(int i=from;i+3<d.length;i++)if(d[i]==0&&d[i+1]==0&&(d[i+2]==1||d[i+2]==0&&d[i+3]==1))return i;
        return -1;
    }
    private void sample(byte[] data,long pts) throws Exception {
        boolean idr=false, picture=false;
        int pos=nal(data,0);
        while(pos>=0){
            int head=pos+(data[pos+2]==1?3:4);if(head>=data.length)break;
            int next=nal(data,head+1);int end=next<0?data.length:next;
            int type=data[head]&31;
            if(type==7||type==8){
                byte[] csd=new byte[end-head+4];csd[3]=1;System.arraycopy(data,head,csd,4,end-head);
                if(type==7)sps=csd;else pps=csd;
            }
            if(type==5)idr=true;
            if(type>=1&&type<=5)picture=true;
            pos=next;
        }
        if(!started){
            if(!idr||sps==null||pps==null)return;
            MediaFormat format=MediaFormat.createVideoFormat("video/avc",width,height);
            format.setByteBuffer("csd-0",ByteBuffer.wrap(sps));format.setByteBuffer("csd-1",ByteBuffer.wrap(pps));
            format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,Math.max(1024*1024,width*height));
            format.setInteger(MediaFormat.KEY_FRAME_RATE,fps);
            if(android.os.Build.VERSION.SDK_INT>=30)format.setInteger(MediaFormat.KEY_LOW_LATENCY,1);
            codec=MediaCodec.createDecoderByType("video/avc");
            try{codec.configure(format,surface,null,0);}catch(Exception e){
                codec.release();codec=MediaCodec.createDecoderByType("video/avc");
                if(android.os.Build.VERSION.SDK_INT>=30)format.removeKey(MediaFormat.KEY_LOW_LATENCY);
                codec.configure(format,surface,null,0);
            }
            codec.start();started=true;
        }
        if(!picture)return;
        drain();
        int index=codec.dequeueInputBuffer(20000);
        if(index<0){drain();index=codec.dequeueInputBuffer(20000);}
        if(index<0)throw new IllegalStateException("Decoder não acompanha o vídeo");
        ByteBuffer buf=codec.getInputBuffer(index);
        if(buf==null||buf.capacity()<data.length)throw new IllegalStateException("Quadro excede buffer do decoder");
        buf.clear();buf.put(data);
        long timestamp=pts>=0?pts:lastPts+1000000L/Math.max(1,fps);
        lastPts=timestamp;
        codec.queueInputBuffer(index,0,data.length,timestamp,0);
        drain();
    }
    private void drain(){
        if(!started)return;
        MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
        int latest=-1;
        for(int n=0;n<16;n++){
            int index=codec.dequeueOutputBuffer(info,0);
            if(index==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED||index==MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED)continue;
            if(index<0)break;
            if(latest>=0)codec.releaseOutputBuffer(latest,false);
            latest=index;
        }
        if(latest>=0){codec.releaseOutputBuffer(latest,true);rendered++;}
    }
    public void close(){
        started=false;
        if(codec!=null){try{codec.stop();}catch(Exception ignored){}try{codec.release();}catch(Exception ignored){}codec=null;}
    }
}

package com.desktopremoteplay.client;

import java.io.ByteArrayOutputStream;
import java.util.Arrays;

/** Single AVC video program from FFmpeg MPEG-TS. Retains packet fragments across TLS messages. */
final class TsDemux {
    interface Sink { void sample(byte[] data,long ptsUs) throws Exception; }
    private final Sink sink;
    private byte[] tail = new byte[0];
    private final ByteArrayOutputStream pes = new ByteArrayOutputStream();
    private int pid=-1, cc=-1, expected=-1;
    private boolean started=false;
    private static final int LIMIT=8*1024*1024;
    TsDemux(Sink sink){this.sink=sink;}
    void feed(byte[] chunk) throws Exception {
        byte[] data=new byte[tail.length+chunk.length];
        System.arraycopy(tail,0,data,0,tail.length);
        System.arraycopy(chunk,0,data,tail.length,chunk.length);
        int i=0;
        while(data.length-i>=188){
            if((data[i]&255)!=0x47 || (data.length-i>=376 && (data[i+188]&255)!=0x47)){i++; continue;}
            packet(data,i); i+=188;
        }
        tail=Arrays.copyOfRange(data,i,data.length);
    }
    private void packet(byte[] d,int o) throws Exception {
        if((d[o+1]&128)!=0 || (d[o+3]&192)!=0)return;
        int p=((d[o+1]&31)<<8)|(d[o+2]&255);
        boolean start=(d[o+1]&64)!=0;
        int control=(d[o+3]>>4)&3, counter=d[o+3]&15;
        if((control&1)==0)return;
        int end=o+188, at=o+4;
        if((control&2)!=0){int n=d[at]&255;at+=1+n;}
        if(at>=end)return;
        boolean videoStart=start && end-at>=6 && d[at]==0 && d[at+1]==0 && d[at+2]==1 && (d[at+3]&240)==224;
        if(pid<0 && videoStart)pid=p;
        if(p!=pid)return;
        if(cc==counter)return;
        if(cc>=0 && ((cc+1)&15)!=counter){pes.reset();started=false;expected=-1;}
        cc=counter;
        if(start){
            if(started)emit();
            pes.reset(); expected=-1; started=videoStart;
        }
        if(!started)return;
        if(pes.size()+end-at>LIMIT)throw new IllegalArgumentException("Quadro H.264 excede limite");
        pes.write(d,at,end-at);
        if(expected<0 && pes.size()>=6){
            byte[] h=pes.toByteArray(); int n=((h[4]&255)<<8)|(h[5]&255);
            expected=n==0?0:n+6;
        }
        if(expected>0 && pes.size()>=expected)emit();
    }
    private void emit() throws Exception {
        byte[] d=pes.toByteArray(); pes.reset(); started=false;
        if(d.length<9 || (expected>0 && d.length<expected))return;
        int end=expected>0?Math.min(expected,d.length):d.length;
        int pos=9+(d[8]&255);
        if(pos>=end)return;
        long pts=-1;
        if((d[7]&128)!=0 && pos>=14){
            pts=((long)(d[9]&14)<<29)|((long)(d[10]&255)<<22)|((long)(d[11]&254)<<14)|((long)(d[12]&255)<<7)|((d[13]&254)>>1);
            pts=pts*1000000L/90000L;
        }
        sink.sample(Arrays.copyOfRange(d,pos,end),pts);
    }
    void finish() throws Exception {if(started)emit();}
}

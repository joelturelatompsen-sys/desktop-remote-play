package com.desktopremoteplay.client;

import android.media.*;
import java.util.concurrent.ArrayBlockingQueue;

final class PcmPlayer implements AutoCloseable {
    private final AudioTrack track;
    private final ArrayBlockingQueue<byte[]> queue=new ArrayBlockingQueue<>(6);
    private volatile boolean running=true;
    private final Thread worker;
    PcmPlayer(int volume){
        int min=AudioTrack.getMinBufferSize(48000,AudioFormat.CHANNEL_OUT_STEREO,AudioFormat.ENCODING_PCM_16BIT);
        if(min<=0)throw new IllegalStateException("Saída de áudio indisponível");
        track=new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(48000).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build())
                .setBufferSizeInBytes(Math.max(min,5760)).setTransferMode(AudioTrack.MODE_STREAM).setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY).build();
        if(track.getState()!=AudioTrack.STATE_INITIALIZED){track.release();throw new IllegalStateException("AudioTrack não inicializado");}
        track.setVolume(Math.max(0,Math.min(100,volume))/100f);
        worker=new Thread(()->{
            try{
                track.play();
                while(running){byte[] data=queue.take();int at=0;while(running&&at<data.length){int n=track.write(data,at,data.length-at,AudioTrack.WRITE_BLOCKING);if(n<=0)break;at+=n;}}
            }catch(Exception ignored){}finally{try{track.stop();}catch(Exception ignored){}track.release();}
        },"drp-audio");worker.start();
    }
    void feed(byte[] packet){if(packet.length==1920&&running&&!queue.offer(packet)){queue.poll();queue.offer(packet);}}
    public void close(){running=false;queue.clear();try{track.pause();track.flush();}catch(Exception ignored){}worker.interrupt();try{worker.join(500);}catch(InterruptedException e){Thread.currentThread().interrupt();}}
}

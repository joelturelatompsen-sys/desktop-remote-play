package com.desktopremoteplay.client;
import java.nio.file.*;
import java.util.*;
public final class DemuxCheck {
 public static void main(String[] args) throws Exception {
    byte[] file=Files.readAllBytes(Path.of(args[0]));int[] count={0},idr={0},sps={0};long[] last={-1};
    TsDemux demux=new TsDemux((d,pts)->{
      if(d.length<5)throw new AssertionError("short sample");
      count[0]++;
      if(pts<last[0])throw new AssertionError("PTS reversed");
      last[0]=pts;
      for(int i=0;i+4<d.length;i++)if(d[i]==0&&d[i+1]==0&&d[i+2]==1){
        if((d[i+3]&31)==5)idr[0]++;
        if((d[i+3]&31)==7)sps[0]++;
      }
    });
    Random rng=new Random(42);for(int i=0;i<file.length;){int n=Math.min(file.length-i,1+rng.nextInt(4096));demux.feed(Arrays.copyOfRange(file,i,i+n));i+=n;}demux.finish();
    if(count[0]!=60||idr[0]<2||sps[0]<2)throw new AssertionError("samples="+count[0]+" idr="+idr[0]+" sps="+sps[0]);
    System.out.println("MPEG-TS: "+count[0]+" samples; "+idr[0]+" IDR NALs; "+sps[0]+" SPS NALs");
 }
}

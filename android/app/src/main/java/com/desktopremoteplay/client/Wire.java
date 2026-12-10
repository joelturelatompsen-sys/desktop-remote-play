package com.desktopremoteplay.client;

import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.*;
import javax.net.ssl.*;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

final class Wire implements Closeable {
    static final int JSON=1, VIDEO=2, AUDIO=3, MAX=262144;
    final SSLSocket socket;
    private final DataInputStream input;
    private final DataOutputStream output;
    static final class Frame {
        final int kind; final byte[] data;
        Frame(int kind,byte[] data){this.kind=kind;this.data=data;}
        JSONObject json() throws Exception {return new JSONObject(new String(data,StandardCharsets.UTF_8));}
    }
    static String normalize(String fp){
        String s=fp.replace(":","").replaceAll("\\s","").toLowerCase(Locale.ROOT);
        if(!s.matches("[0-9a-f]{64}"))throw new IllegalArgumentException("Fingerprint SHA-256 deve ter 64 caracteres");
        return s;
    }
    Wire(String host,int port,String fingerprint) throws Exception {
        final String expected=normalize(fingerprint);
        X509TrustManager trust=new X509TrustManager(){
            public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
            public void checkClientTrusted(X509Certificate[] chain,String auth) throws CertificateException {throw new CertificateException("Client certificate unsupported");}
            public void checkServerTrusted(X509Certificate[] chain,String auth) throws CertificateException {
                try {
                    if(chain==null||chain.length==0)throw new CertificateException("Certificado ausente");
                    byte[] hash=MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded());
                    byte[] pin=new byte[32];for(int i=0;i<32;i++)pin[i]=(byte)Integer.parseInt(expected.substring(i*2,i*2+2),16);
                    if(!MessageDigest.isEqual(hash,pin))throw new CertificateException("Fingerprint diferente do Host; nenhum PIN foi enviado");
                } catch(CertificateException e){throw e;} catch(Exception e){throw new CertificateException(e);}
            }
        };
        SSLContext context=SSLContext.getInstance("TLS");
        context.init(null,new TrustManager[]{trust},new SecureRandom());
        Socket raw=new Socket();
        SSLSocket tls=null;
        try{
            raw.connect(new InetSocketAddress(host,port),10000);
            raw.setTcpNoDelay(true); raw.setKeepAlive(true);raw.setReceiveBufferSize(65536);
            tls=(SSLSocket)context.getSocketFactory().createSocket(raw,host,port,true);
            tls.setEnabledProtocols(java.util.Arrays.stream(tls.getSupportedProtocols()).filter(s->s.equals("TLSv1.2")||s.equals("TLSv1.3")).toArray(String[]::new));
            tls.setSoTimeout(15000); tls.startHandshake();tls.setSoTimeout(120000);
            socket=tls;input=new DataInputStream(new BufferedInputStream(tls.getInputStream(),16384));output=new DataOutputStream(tls.getOutputStream());
        }catch(Exception e){try{if(tls!=null)tls.close();else raw.close();}catch(Exception ignored){}throw e;}
    }
    Frame receive() throws Exception {
        int kind=input.readUnsignedByte(), n=input.readInt();
        if(kind<1||kind>3||n<0||n>MAX)throw new IOException("Pacote inválido");
        byte[] data=new byte[n];input.readFully(data);return new Frame(kind,data);
    }
    synchronized void send(JSONObject json) throws Exception{
        byte[] data=json.toString().getBytes(StandardCharsets.UTF_8);
        if(data.length>MAX)throw new IOException("Mensagem excessiva");
        ByteArrayOutputStream bytes=new ByteArrayOutputStream(data.length+5);
        DataOutputStream frame=new DataOutputStream(bytes);
        frame.writeByte(JSON);frame.writeInt(data.length);frame.write(data);output.write(bytes.toByteArray());output.flush();
    }
    JSONObject reply() throws Exception {
        Frame frame=receive();if(frame.kind!=JSON)throw new IOException("Resposta inesperada");
        JSONObject j=frame.json();if(j.optString("type").equals("error"))throw new IOException(j.optString("message","Erro do Host"));return j;
    }
    public void close(){try{socket.close();}catch(Exception ignored){}}
}

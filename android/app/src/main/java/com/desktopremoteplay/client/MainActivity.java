package com.desktopremoteplay.client;

import android.app.Activity;
import android.os.Bundle;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.*;
import android.widget.*;
import android.text.InputType;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import java.util.*;
import org.json.JSONObject;

public final class MainActivity extends Activity {
    private SharedPreferences prefs;
    private EditText host,port,fp,pin,bitrate;
    private Spinner quality,fps;
    private CheckBox audio,controls;
    private SeekBar volume;
    private TextView status,overlay;
    private Button pair,probe,play;
    private volatile RemoteSession session;
    private RemoteSession.Options activeOptions;
    private boolean playing=false,controlFocus=false,operation=false;
    private int generation=0;
    private boolean showControls=true;
    private FrameLayout videoRoot,controlLayer;
    private SurfaceView video;
    private final Set<Integer> held=new HashSet<>();
    private final Set<Integer> joystick=new HashSet<>();
    private final String[] sizes={"480p","720p","1080p","1440p","2160p"};
    private final int[] rates={4,8,15,25,40};
    private final String[] fpsValues={"30","60","90","120"};
    private int dp(float x){return (int)(x*getResources().getDisplayMetrics().density+.5f);}
    private TextView label(String value,int size){TextView v=new TextView(this);v.setText(value);v.setTextSize(size);v.setTextColor(Color.WHITE);return v;}
    private GradientDrawable background(int color,int radius){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
    @Override public void onCreate(Bundle state){super.onCreate(state);prefs=getSharedPreferences("drp",MODE_PRIVATE);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);showSetup();}
    private void showSetup(){
        playing=false;controlFocus=false;generation++;
        setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        getWindow().getDecorView().setSystemUiVisibility(0);
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);scroll.setBackgroundColor(0xff111827);
        scroll.setOnApplyWindowInsetsListener((v,insets)->{if(android.os.Build.VERSION.SDK_INT>=30){android.graphics.Insets i=insets.getInsets(WindowInsets.Type.systemBars());v.setPadding(i.left,i.top,i.right,i.bottom);}else v.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());return insets;});
        LinearLayout panel=new LinearLayout(this);panel.setOrientation(LinearLayout.VERTICAL);panel.setPadding(dp(20),dp(24),dp(20),dp(24));scroll.addView(panel);
        TextView title=label("Desktop Remote Play",25);title.setTypeface(null,Typeface.BOLD);panel.addView(title);
        TextView sub=label("ANDROID · v0.5.1 preview",13);sub.setTextColor(0xff9ca3af);panel.addView(sub);
        host=field(panel,"IP ou nome do Host",prefs.getString("host",""),InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);
        port=field(panel,"Porta TCP",prefs.getString("port","47990"),InputType.TYPE_CLASS_NUMBER);
        fp=field(panel,"Fingerprint SHA-256 (copie do Host)",prefs.getString("fp",""),InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        pin=field(panel,"PIN (somente para parear)","",InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        LinearLayout buttons=new LinearLayout(this);panel.addView(buttons);
        probe=new Button(this);probe.setText("Testar");buttons.addView(probe,new LinearLayout.LayoutParams(0,-2,1));
        pair=new Button(this);pair.setText("Parear");buttons.addView(pair,new LinearLayout.LayoutParams(0,-2,1));
        probe.setOnClickListener(v->operation(false));pair.setOnClickListener(v->operation(true));
        quality=spinner(panel,"Resolução",new String[]{"854 × 480 — SD","1280 × 720 — HD","1920 × 1080 — Full HD","2560 × 1440 — QHD","3840 × 2160 — 4K"},prefs.getInt("size",1));
        fps=spinner(panel,"FPS",fpsValues,prefs.getInt("fps",1));
        bitrate=field(panel,"Bitrate de vídeo (Mbps, 2–50)",prefs.getString("bitrate","8"),InputType.TYPE_CLASS_NUMBER);
        final boolean[] first={true};
        quality.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){
            public void onNothingSelected(android.widget.AdapterView<?> p){}
            public void onItemSelected(android.widget.AdapterView<?> p,View v,int pos,long id){if(first[0])first[0]=false;else bitrate.setText(""+rates[pos]);}
        });
        audio=new CheckBox(this);audio.setText("Receber áudio do Host");audio.setChecked(prefs.getBoolean("audio",true));panel.addView(audio);
        panel.addView(label("Volume",14));volume=new SeekBar(this);volume.setMax(100);volume.setProgress(prefs.getInt("volume",100));panel.addView(volume);
        controls=new CheckBox(this);controls.setText("Mostrar controles virtuais (teclado e mouse)");controls.setChecked(prefs.getBoolean("controls",true));panel.addView(controls);
        play=new Button(this);play.setText("JOGAR");panel.addView(play);play.setOnClickListener(v->begin());
        status=label("Use o IP LAN, Tailscale ou IP externo do Host. Pareie com um PIN novo.",14);panel.addView(status);
        setContentView(scroll);
        if(operation)setBusy(true);
    }
    private EditText field(LinearLayout panel,String name,String value,int type){
        TextView l=label(name,14);l.setPadding(0,dp(10),0,0);panel.addView(l);
        EditText e=new EditText(this);e.setSingleLine(true);e.setInputType(type);e.setText(value);e.setTextSize(16);panel.addView(e);return e;
    }
    private Spinner spinner(LinearLayout panel,String title,String[] items,int index){
        TextView l=label(title,14);l.setPadding(0,dp(10),0,0);panel.addView(l);
        Spinner s=new Spinner(this);ArrayAdapter<String> a=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,items);a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);s.setAdapter(a);s.setSelection(Math.max(0,Math.min(index,items.length-1)));panel.addView(s);return s;
    }
    private String address(){String h=host.getText().toString().trim();if(h.isEmpty()||h.length()>253)throw new IllegalArgumentException("Informe o IP ou nome do Host");return h;}
    private int number(EditText field,int min,int max){int n=Integer.parseInt(field.getText().toString().trim());if(n<min||n>max)throw new IllegalArgumentException("Valor deve estar entre "+min+" e "+max);return n;}
    private void setBusy(boolean busy){operation=busy;pair.setEnabled(!busy);probe.setEnabled(!busy);play.setEnabled(!busy);}
    private void operation(boolean pairing){
        if(operation)return;
        try{
            String h=address(),fingerprint=Wire.normalize(fp.getText().toString()),code=pin.getText().toString().trim();int p=number(port,1,65535);
            if(pairing&&!code.matches("[0-9]{6}"))throw new IllegalArgumentException("Informe o PIN de seis dígitos");
            setBusy(true);status.setText("Conectando…");final int current=generation;
            new Thread(()->{
                String message;
                try(Wire w=new Wire(h,p,fingerprint)){
                    w.send(pairing?RemoteSession.json("type","pair","pin",code):RemoteSession.json("type","probe"));
                    JSONObject j=w.reply();
                    if(pairing){
                        String token=j.optString("token");
                        if(!j.optString("type").equals("paired")||!token.matches("[0-9a-f]{64}"))throw new IllegalStateException("Pareamento inválido");
                        prefs.edit().putString("token:"+fingerprint,token).putString("host",h).putString("port",""+p).putString("fp",fingerprint).apply();
                        message="Pareado! Agora selecione a qualidade e toque em JOGAR.";
                    }else{
                        if(!j.optString("type").equals("probe")||j.optInt("version")!=3)throw new IllegalStateException("Host incompatível");
                        message=j.optBoolean("busy")?"TLS OK — Host ocupado":"TLS OK — certificado confirmado";
                    }
                }catch(Exception e){message="Erro: "+e.getMessage();}
                final String result=message;
                runOnUiThread(()->{if(!isDestroyed()){operation=false;if(current==generation&&!playing){setBusy(false);status.setText(result);if(pairing&&result.startsWith("Pareado"))pin.setText("");}}});
            },"drp-pair").start();
        }catch(Exception e){status.setText(e.getMessage());}
    }
    private void begin(){
        try{
            String h=address(),fingerprint=Wire.normalize(fp.getText().toString());int p=number(port,1,65535),rate=number(bitrate,2,50);
            String token=prefs.getString("token:"+fingerprint,"");if(token.isEmpty())throw new IllegalArgumentException("Pareie este Host primeiro");
            int qi=quality.getSelectedItemPosition(),fi=fps.getSelectedItemPosition();
            showControls=controls.isChecked();
            activeOptions=new RemoteSession.Options(h,p,fingerprint,token,sizes[qi],Integer.parseInt(fpsValues[fi]),rate,audio.isChecked(),volume.getProgress());
            prefs.edit().putString("host",h).putString("port",""+p).putString("fp",fingerprint).putInt("size",qi).putInt("fps",fi).putString("bitrate",""+rate).putBoolean("audio",audio.isChecked()).putInt("volume",volume.getProgress()).putBoolean("controls",showControls).apply();
            playing=true;generation++;setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
            immersive();buildPlayer();
        }catch(Exception e){status.setText(e.getMessage());}
    }
    private void immersive(){getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_LAYOUT_STABLE);}
    private void buildPlayer(){
        videoRoot=new FrameLayout(this);videoRoot.setBackgroundColor(Color.BLACK);
        video=new SurfaceView(this);
        FrameLayout.LayoutParams videoParams=new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER);
        videoRoot.addView(video,videoParams);
        videoRoot.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{
            int w=r-l,h=b-t;if(w<=0||h<=0)return;
            int vw=Math.min(w,h*16/9),vh=Math.min(h,w*9/16);
            FrameLayout.LayoutParams lp=(FrameLayout.LayoutParams)video.getLayoutParams();
            if(lp.width!=vw||lp.height!=vh){lp.width=vw;lp.height=vh;video.setLayoutParams(lp);}
        });
        controlLayer=new FrameLayout(this);videoRoot.addView(controlLayer,new FrameLayout.LayoutParams(-1,-1));
        overlay=label("Conectando…",12);overlay.setPadding(dp(8),dp(5),dp(8),dp(5));overlay.setBackground(background(0xa0000000,6));
        FrameLayout.LayoutParams info=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.START);info.setMargins(dp(8),dp(8),dp(110),0);videoRoot.addView(overlay,info);
        Button exit=new Button(this);exit.setText("Sair");FrameLayout.LayoutParams ep=new FrameLayout.LayoutParams(dp(76),dp(48),Gravity.TOP|Gravity.END);videoRoot.addView(exit,ep);exit.setOnClickListener(v->end());
        Button toggle=new Button(this);toggle.setText("Controles");FrameLayout.LayoutParams tp=new FrameLayout.LayoutParams(dp(105),dp(48),Gravity.TOP|Gravity.END);tp.rightMargin=dp(78);videoRoot.addView(toggle,tp);toggle.setOnClickListener(v->{releaseAll();showControls=!showControls;controlLayer.setVisibility(showControls?View.VISIBLE:View.GONE);});
        buildControls();controlLayer.setVisibility(showControls?View.VISIBLE:View.GONE);
        video.setOnTouchListener(new View.OnTouchListener(){
            float x,y;int pointer=-1;
            public boolean onTouch(View v,MotionEvent e){
                int action=e.getActionMasked();
                if(action==MotionEvent.ACTION_DOWN){pointer=e.getPointerId(0);x=e.getX();y=e.getY();return true;}
                if(action==MotionEvent.ACTION_MOVE&&pointer>=0){int i=e.findPointerIndex(pointer);if(i>=0){float nx=e.getX(i),ny=e.getY(i);relative(nx-x,ny-y);x=nx;y=ny;}return true;}
                if(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_CANCEL){pointer=-1;return true;}
                return true;
            }
        });
        final int g=generation;
        video.getHolder().addCallback(new SurfaceHolder.Callback(){
            public void surfaceCreated(SurfaceHolder holder){
                if(!playing||generation!=g)return;
                RemoteSession old=session;if(old!=null)old.close();
                session=new RemoteSession(activeOptions,holder.getSurface(),new RemoteSession.Listener(){
                    public void status(String text){runOnUiThread(()->{if(playing&&generation==g)overlay.setText(text);});}
                    public void focus(boolean active){runOnUiThread(()->{if(playing&&generation==g){controlFocus=active;if(!active){held.clear();joystick.clear();}}});}
                });session.start();
            }
            public void surfaceChanged(SurfaceHolder holder,int format,int width,int height){}
            public void surfaceDestroyed(SurfaceHolder holder){if(generation==g){RemoteSession s=session;session=null;if(s!=null)s.close();}}
        });
        setContentView(videoRoot);
    }
    private void key(int vk,boolean down){RemoteSession s=session;if(s==null||!controlFocus)return;if(down?held.add(vk):held.remove(vk))s.input("action","key","vk",vk,"down",down);}
    private void mouse(int button,boolean down){RemoteSession s=session;if(s!=null&&controlFocus)s.input("action","button","button",button,"down",down);}
    private void relative(float dx,float dy){RemoteSession s=session;if(s!=null&&controlFocus){int x=Math.max(-32767,Math.min(32767,Math.round(dx*1.6f))),y=Math.max(-32767,Math.min(32767,Math.round(dy*1.6f)));if(x!=0||y!=0)s.input("action","relative","dx",x,"dy",y);}}
    private void releaseAll(){held.clear();joystick.clear();RemoteSession s=session;if(s!=null)s.release();}
    private Button touchButton(String name,int vk,int mouseButton){
        Button b=new Button(this);b.setText(name);b.setTextSize(12);b.setPadding(0,0,0,0);b.setTextColor(Color.WHITE);b.setBackground(background(0x90203040,12));
        b.setOnTouchListener((v,e)->{
            int a=e.getActionMasked();if(a==MotionEvent.ACTION_DOWN){if(mouseButton>0)mouse(mouseButton,true);else key(vk,true);b.setAlpha(.6f);return true;}
            if(a==MotionEvent.ACTION_UP||a==MotionEvent.ACTION_CANCEL){if(mouseButton>0)mouse(mouseButton,false);else key(vk,false);b.setAlpha(1);return true;}return true;
        });return b;
    }
    private void place(Button b,int gravity,int x,int y,int w,int h){
        FrameLayout.LayoutParams p=new FrameLayout.LayoutParams(dp(w),dp(h),gravity);if((gravity&Gravity.HORIZONTAL_GRAVITY_MASK)==Gravity.RIGHT)p.rightMargin=dp(x);else p.leftMargin=dp(x);
        if((gravity&Gravity.VERTICAL_GRAVITY_MASK)==Gravity.BOTTOM)p.bottomMargin=dp(y);else p.topMargin=dp(y);controlLayer.addView(b,p);
    }
    private void updateJoystick(float x,float y){
        Set<Integer> next=new HashSet<>();if(x<-.28f)next.add(65);if(x>.28f)next.add(68);if(y<-.28f)next.add(87);if(y>.28f)next.add(83);
        for(int k:new HashSet<>(joystick))if(!next.contains(k))key(k,false);
        for(int k:next)if(!joystick.contains(k))key(k,true);joystick.clear();joystick.addAll(next);
    }
    private final class VirtualStick extends View {
        private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);private float x=0,y=0;
        VirtualStick(){super(MainActivity.this);setContentDescription("Analógico de movimento WASD");}
        protected void onDraw(Canvas canvas){float cx=getWidth()/2f,cy=getHeight()/2f,r=Math.min(cx,cy)*.94f;paint.setColor(0x80203040);canvas.drawCircle(cx,cy,r,paint);paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(dp(2));paint.setColor(0xb0ffffff);canvas.drawCircle(cx,cy,r,paint);paint.setStyle(Paint.Style.FILL);paint.setColor(0xbbc5d4e5);canvas.drawCircle(cx+x*r*.60f,cy+y*r*.60f,r*.36f,paint);}
        public boolean onTouchEvent(MotionEvent e){int a=e.getActionMasked();if(a==MotionEvent.ACTION_UP||a==MotionEvent.ACTION_CANCEL){x=y=0;updateJoystick(0,0);}else if(a==MotionEvent.ACTION_DOWN||a==MotionEvent.ACTION_MOVE){float r=Math.min(getWidth(),getHeight())/2f;x=(e.getX()-getWidth()/2f)/r;y=(e.getY()-getHeight()/2f)/r;float len=(float)Math.hypot(x,y);if(len>1){x/=len;y/=len;}updateJoystick(x,y);}invalidate();return true;}
    }
    private void buildControls(){
        int left=Gravity.BOTTOM|Gravity.LEFT,right=Gravity.BOTTOM|Gravity.RIGHT;
        FrameLayout.LayoutParams stick=new FrameLayout.LayoutParams(dp(144),dp(144),left);stick.leftMargin=dp(12);stick.bottomMargin=dp(58);controlLayer.addView(new VirtualStick(),stick);
        place(touchButton("SHIFT",16,0),left,4,6,80,48);place(touchButton("CTRL",17,0),left,88,6,80,48);
        place(touchButton("E",69,0),right,60,110,52,48);place(touchButton("F",70,0),right,4,60,52,48);
        place(touchButton("PULAR",32,0),right,60,60,62,48);place(touchButton("R",82,0),right,128,60,48,48);
        place(touchButton("MIRA",0,3),right,88,6,80,48);place(touchButton("ATIRAR",0,1),right,4,6,80,48);
        place(touchButton("ESC",27,0),Gravity.TOP|Gravity.LEFT,8,44,64,40);
        place(touchButton("TAB",9,0),Gravity.TOP|Gravity.LEFT,78,44,64,40);
    }
    private int mapKey(int k){
        if(k>=KeyEvent.KEYCODE_A&&k<=KeyEvent.KEYCODE_Z)return 65+k-KeyEvent.KEYCODE_A;
        if(k>=KeyEvent.KEYCODE_0&&k<=KeyEvent.KEYCODE_9)return 48+k-KeyEvent.KEYCODE_0;
        if(k>=KeyEvent.KEYCODE_F1&&k<=KeyEvent.KEYCODE_F12)return 112+k-KeyEvent.KEYCODE_F1;
        switch(k){
            case KeyEvent.KEYCODE_SPACE:case KeyEvent.KEYCODE_BUTTON_A:return 32;
            case KeyEvent.KEYCODE_BUTTON_B:return 70;
            case KeyEvent.KEYCODE_BUTTON_X:return 69;
            case KeyEvent.KEYCODE_BUTTON_Y:return 82;
            case KeyEvent.KEYCODE_BUTTON_L1:return 16;
            case KeyEvent.KEYCODE_BUTTON_R1:return 17;
            case KeyEvent.KEYCODE_BUTTON_START:case KeyEvent.KEYCODE_ESCAPE:return 27;
            case KeyEvent.KEYCODE_BUTTON_SELECT:case KeyEvent.KEYCODE_TAB:return 9;
            case KeyEvent.KEYCODE_DPAD_UP:return 38;case KeyEvent.KEYCODE_DPAD_DOWN:return 40;
            case KeyEvent.KEYCODE_DPAD_LEFT:return 37;case KeyEvent.KEYCODE_DPAD_RIGHT:return 39;
            case KeyEvent.KEYCODE_SHIFT_LEFT:case KeyEvent.KEYCODE_SHIFT_RIGHT:return 16;
            case KeyEvent.KEYCODE_CTRL_LEFT:case KeyEvent.KEYCODE_CTRL_RIGHT:return 17;
            case KeyEvent.KEYCODE_ALT_LEFT:case KeyEvent.KEYCODE_ALT_RIGHT:return 18;
            case KeyEvent.KEYCODE_ENTER:return 13;case KeyEvent.KEYCODE_DEL:return 8;
            default:return -1;
        }
    }
    @Override public boolean dispatchKeyEvent(KeyEvent e){
        if(playing){
            if(e.getKeyCode()==KeyEvent.KEYCODE_BUTTON_L2||e.getKeyCode()==KeyEvent.KEYCODE_BUTTON_R2){if(e.getRepeatCount()==0)mouse(e.getKeyCode()==KeyEvent.KEYCODE_BUTTON_L2?3:1,e.getAction()==KeyEvent.ACTION_DOWN);return true;}
            int vk=mapKey(e.getKeyCode());if(vk>=0){if(e.getRepeatCount()==0)key(vk,e.getAction()==KeyEvent.ACTION_DOWN);return true;}
        }return super.dispatchKeyEvent(e);
    }
    @Override public boolean onGenericMotionEvent(MotionEvent e){
        if(playing&&(e.getSource()&InputDevice.SOURCE_JOYSTICK)==InputDevice.SOURCE_JOYSTICK&&e.getAction()==MotionEvent.ACTION_MOVE){
            if(!controlFocus)return true;float x=e.getAxisValue(MotionEvent.AXIS_X),y=e.getAxisValue(MotionEvent.AXIS_Y);
            updateJoystick(x,y);
            float rx=e.getAxisValue(MotionEvent.AXIS_Z),ry=e.getAxisValue(MotionEvent.AXIS_RZ);
            relative(Math.abs(rx)>.2f?rx*14:0,Math.abs(ry)>.2f?ry*14:0);return true;
        }return super.onGenericMotionEvent(e);
    }
    private void end(){releaseAll();RemoteSession s=session;session=null;if(s!=null)s.close();showSetup();}
    @Override public void onBackPressed(){if(playing)end();else super.onBackPressed();}
    @Override public void onPause(){super.onPause();if(playing)end();}
    @Override public void onDestroy(){RemoteSession s=session;if(s!=null)s.close();super.onDestroy();}
    @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);if(playing)immersive();}
}

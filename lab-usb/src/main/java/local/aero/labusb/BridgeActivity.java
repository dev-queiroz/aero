package local.aero.labusb;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Explicit user-visible launcher for the video-only USB relay. */
public final class BridgeActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(32, 32, 32, 32);
        TextView title = new TextView(this);
        title.setText("AERO • Ponte de vídeo UDP 8080\n\nSomente vídeo. Nenhum comando de voo é permitido.");
        panel.addView(title);
        Button start = new Button(this);
        start.setText("Iniciar relay USB de vídeo");
        start.setOnClickListener(view -> startRelay());
        panel.addView(start);
        Button stop = new Button(this);
        stop.setText("Parar relay");
        stop.setOnClickListener(view -> stopRelay());
        panel.addView(stop);
        setContentView(panel);

        handleIntent(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    private void handleIntent(Intent intent) {
        if (intent.getBooleanExtra("stop", false)) {
            stopRelay();
            finish();
        } else if (intent.getBooleanExtra("auto", false)) {
            startRelay();
        }
    }

    private void startRelay() {
        Intent service = new Intent(this, UdpBridgeService.class);
        service.putExtra("port", getIntent().getIntExtra("port", 47808));
        service.putExtra("drone", getIntent().getStringExtra("drone") == null
                ? "192.168.4.153" : getIntent().getStringExtra("drone"));
        startForegroundService(service);
    }

    private void stopRelay() { stopService(new Intent(this, UdpBridgeService.class)); }
}

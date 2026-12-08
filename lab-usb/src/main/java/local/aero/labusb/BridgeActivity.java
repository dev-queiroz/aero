package local.aero.labusb;

import android.app.Activity;
import android.app.AlertDialog;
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
        title.setText("AERO • Ponte USB do T6\n\nVídeo e ensaio supervisionado de bancada.");
        panel.addView(title);
        Button start = new Button(this);
        start.setText("Iniciar relay USB de vídeo");
        start.setOnClickListener(view -> startRelay());
        panel.addView(start);
        Button stop = new Button(this);
        stop.setText("Parar relay");
        stop.setOnClickListener(view -> stopRelay());
        panel.addView(stop);
        TextView separator = new TextView(this);
        separator.setText("\nENSAIO DE BANCADA • hélices removidas\n" +
                "Destino fixo 192.168.4.153:8090 • eixos neutros • sequência WiFi_CAM: 51 quadros OneKeyFlight/50 Hz e quadro neutro.");
        panel.addView(separator);
        Button fly = new Button(this);
        fly.setText("Testar sequência OneKeyFlight (uma vez)");
        fly.setOnClickListener(view -> confirmOneKeyFlightTest());
        panel.addView(fly);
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

    private void confirmOneKeyFlightTest() {
        if (getFileStreamPath("one-key-flight-test-v2-consumed").exists()) {
            new AlertDialog.Builder(this).setTitle("Ensaio já consumido")
                    .setMessage("A tentativa OneKeyFlight já foi reservada neste app. O AERO bloqueia repetições para evitar novo comando físico.")
                    .setPositiveButton("OK", null).show();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("Teste OneKeyFlight de bancada")
                .setMessage("O APK WiFi_CAM mantém o flag por 51 quadros a 50 Hz. Este teste envia a mesma sequência com eixos neutros e limpa o flag com um quadro neutro. Os motores podem responder durante cerca de 1 segundo. Mantenha as quatro hélices removidas e o interruptor físico à mão.")
                .setNegativeButton("Cancelar", (dialog, which) -> dialog.dismiss())
                .setPositiveButton("Enviar uma vez", (dialog, which) -> {
                    startForegroundService(new Intent(this, OneKeyFlightBenchService.class));
                }).show();
    }
}

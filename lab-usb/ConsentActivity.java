package local.aero.labusb;

import android.app.Activity;
import android.content.Intent;
import android.net.VpnService;
import android.os.Bundle;
import android.widget.TextView;

public final class ConsentActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        TextView message = new TextView(this);
        message.setText("AERO: a VPN local captura apenas WiFi_CAM e não encaminha tráfego.");
        setContentView(message);
        Intent consent = VpnService.prepare(this);
        if (consent != null) startActivityForResult(consent, 1);
        else launch();
    }

    private void launch() {
        startForegroundService(new Intent(this, LabVpn.class));
        finish();
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == 1 && result == RESULT_OK) launch();
        else finish();
    }
}
